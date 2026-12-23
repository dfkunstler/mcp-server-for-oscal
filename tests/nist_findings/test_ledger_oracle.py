"""The departures ledger as a test oracle for the detectors (#65, design decision 7).

The ledger of oscal-bindings-specs is vendored at a pinned commit in
``tests/fixtures/oscal_departures/``. The detectors never read it. This test holds a table that
maps each covered entry to the exact candidate keys that must exist for it, so disabling one rule
fails exactly the entries that depend on it, and a ledger refresh that renames or removes an
entry is caught. A candidate that no entry names does not fail anything; its review decides it.
"""

from __future__ import annotations

import json
import socket
from collections.abc import Mapping
from pathlib import Path
from unittest.mock import patch

import pytest

from bin.nist_findings import rules
from bin.nist_findings.keys import Candidate
from bin.nist_findings.output import REVIEWS_FILE, Review, load_reviews
from bin.nist_findings.rules import Context, run_f3
from tests.nist_findings.conftest import preserved_stats

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "oscal_departures"
PINNED_COMMIT = "6e294e7952d4bfa45e2e10e8d494bab76cb584cd"

_AV = "allowed-values"
_LEAP = "F3.date-rejects-valid:datatype:{}/in-range"

COVERED: dict[str, tuple[str, ...]] = {
    "D-001": (
        f"F2.target-selects-nothing:oscal-metadata/assembly:action/{_AV}:oscal-metadata-action-type-values#0/type",
        f"F2.target-selects-nothing:oscal-metadata/assembly:action/{_AV}:oscal-metadata-action-system-values#0/system",
    ),
    "D-002": (
        "F2.predicate-flag-absent:oscal-implementation-common/assembly:inventory-item/"
        f"{_AV}:oscal-inventory-item-hardware-service-software-prop-name-values#0/@type",
    ),
    "D-003": ("F1.member-missing-in-json:oscal-profile/assembly:merge/assembly:combine/method",),
    "D-004": (
        "F2.cardinality-context-filter:oscal-assessment-common/assembly:assessment-part/"
        "has-cardinality:oscal-assesment-part-objective-cardinality#0",
    ),
    "D-005": (
        "F2.name-excluded-by-closed-list:oscal-assessment-common/assembly:local-objective/"
        "has-cardinality:oscal-assessment-method-id-cardinality#0/prop:method-id",
    ),
    "D-006": (
        "F2.namespace-on-node-without-ns:oscal-mapping-common/assembly:map/field:relationship/"
        f"{_AV}:-#0",
        "F2.namespace-on-node-without-ns:oscal-mapping-common/assembly:confidence-score/"
        f"field:category/{_AV}:-#0",
    ),
    "D-007": tuple(
        f"F2.reference-key-cannot-equal-index-key:oscal-ssp/assembly:system-implementation/"
        f"index-has-key:{cid}#0/@href"
        for cid in (
            "oscal-system-implementation-component-depends-on-link-index",
            "oscal-index-system-implementation-component-uuid-service",
            "oscal-system-implementation-validation-index",
        )
    ),
    "D-009": ("F1.member-missing-in-json:oscal-profile/assembly:merge/assembly:combine/method",),
    # The leap days of every date pattern: the two JSON patterns the entry names, and the XSD
    # patterns of the file it cites.
    "D-012": tuple(
        _LEAP.format(f"{name}/{schema}")
        for name, schema in (
            ("DateDatatype", "json-schema"),
            ("DateTimeWithTimezoneDatatype", "json-schema"),
            ("DateDatatype", "xsd"),
            ("DateTimeDatatype", "xsd"),
            ("DateTimeWithTimezoneDatatype", "xsd"),
            ("DateWithTimezoneDatatype", "xsd"),
        )
    ),
}


def ledger_ids() -> set[str]:
    document = json.loads((FIXTURE_DIR / "oscal-departures.json").read_text(encoding="utf-8"))
    return {entry["id"] for entry in document["entries"]}


def ledger_problems(
    keys: set[str], table: dict[str, tuple[str, ...]], known_ids: set[str]
) -> dict[str, list[str]]:
    """Entry id -> what is wrong: an unknown id, or the candidate keys that are missing."""
    out: dict[str, list[str]] = {}
    for entry, expected in table.items():
        problems = [] if entry in known_ids else [f"{entry} is not in the vendored ledger"]
        problems += [f"missing candidate {k}" for k in expected if k not in keys]
        if problems:
            out[entry] = problems
    return out


def review_ledger_problems(
    reviews: list[Review], table: Mapping[str, tuple[str, ...]], known_ids: set[str]
) -> list[str]:
    """What is wrong with the ``ledger`` lists of the reviews, each naming the review key and the
    entry id. ``table`` (COVERED) is the authority; the free text of a reason is not read."""
    expected: dict[str, set[str]] = {}
    for entry, keys in table.items():
        for key in keys:
            expected.setdefault(key, set()).add(entry)
    listed = {review.key: set(review.ledger) for review in reviews}
    problems: list[str] = []
    for key in sorted(set(expected) | set(listed)):
        want, have = expected.get(key, set()), listed.get(key, set())
        problems += [f"{key}: does not list {entry}" for entry in sorted(want - have)]
        problems += [f"{key}: lists {entry}, which COVERED does not map to it" for entry in sorted(have - want)]
        problems += [f"{key}: lists {entry}, which is not in the vendored ledger" for entry in sorted(have - known_ids)]
    return problems


class TestVendoredLedger:
    def test_the_copy_is_pinned_by_commit(self) -> None:
        assert (FIXTURE_DIR / "SOURCE_COMMIT").read_text(encoding="utf-8").strip() == PINNED_COMMIT

    def test_every_covered_entry_exists_in_it(self) -> None:
        assert set(COVERED) <= ledger_ids()

    def test_covered_entries_are_the_ones_that_correct_a_defect_or_choose_between_sources(
        self,
    ) -> None:
        document = json.loads((FIXTURE_DIR / "oscal-departures.json").read_text(encoding="utf-8"))
        defects = {e["id"] for e in document["entries"] if e["kind"] == "corrects-defect"}
        assert defects <= set(COVERED)


class TestDetectorsFindCoveredEntries:
    def test_every_listed_key_exists(self, candidates: dict[str, Candidate]) -> None:
        assert ledger_problems(set(candidates), COVERED, ledger_ids()) == {}

    def test_a_missed_entry_is_named(self, candidates: dict[str, Candidate]) -> None:
        keys = set(candidates) - set(COVERED["D-004"])
        assert list(ledger_problems(keys, COVERED, ledger_ids())) == ["D-004"]

    def test_an_entry_missing_from_the_vendored_ledger_is_named(
        self, candidates: dict[str, Candidate]
    ) -> None:
        table = {**COVERED, "D-099": ("F1.nothing",)}
        problems = ledger_problems(set(candidates), table, ledger_ids())
        assert "D-099" in problems and "not in the vendored ledger" in problems["D-099"][0]

    def test_a_candidate_outside_the_ledger_fails_nothing(
        self, candidates: dict[str, Candidate]
    ) -> None:
        listed = {k for keys in COVERED.values() for k in keys}
        assert set(candidates) - listed, "the detectors find more than the ledger records"
        assert ledger_problems(set(candidates), COVERED, ledger_ids()) == {}

    def test_disabling_the_leap_day_rule_alone_fails_d012(self, ctx: Context) -> None:
        real = rules._date_results

        def without_leap_days(source, kind, zone):
            result = real(source, kind, zone)
            result["rejects-valid-inside"] = []
            return result

        with preserved_stats(ctx), patch.object(rules, "_date_results", without_leap_days):
            keys = {c.key for c in run_f3(ctx)}
        # The other date rules still report on DateTimeWithTimezoneDatatype.
        assert any(k.startswith("F3.utc-offset-rejected:datatype:DateTimeWithTimezoneDatatype") for k in keys)
        covered_keys = {k for entry in COVERED.values() for k in entry}
        f3_only = {k for k in covered_keys if k.startswith("F3.")}
        problems = ledger_problems(keys | (covered_keys - f3_only), COVERED, ledger_ids())
        assert list(problems) == ["D-012"]


class TestReviewsListTheEntriesTheyCover:
    COMBINE = "F1.member-missing-in-json:oscal-profile/assembly:merge/assembly:combine/method"
    D004_KEY = COVERED["D-004"][0]

    @staticmethod
    def review(key: str, ledger: list[str]) -> Review:
        return Review(key, "0" * 64, "accepted", "reason", "defect", ledger=ledger)

    def test_the_committed_reviews_list_exactly_the_entries_covered_maps_to_them(self) -> None:
        reviews = load_reviews(REVIEWS_FILE)
        assert review_ledger_problems(reviews, COVERED, ledger_ids()) == []

    def test_a_review_that_lacks_a_covered_entry_is_named(self) -> None:
        reviews = [self.review(self.COMBINE, ["D-003"]), self.review(self.D004_KEY, ["D-004"])]
        table = {"D-003": (self.COMBINE,), "D-009": (self.COMBINE,), "D-004": (self.D004_KEY,)}
        problems = review_ledger_problems(reviews, table, ledger_ids())
        assert problems == [f"{self.COMBINE}: does not list D-009"]

    def test_a_review_that_lists_an_entry_covered_does_not_map_to_it_is_named(self) -> None:
        table = {"D-003": (self.COMBINE,)}
        reviews = [self.review(self.COMBINE, ["D-003", "D-005"])]
        problems = review_ledger_problems(reviews, table, ledger_ids())
        assert problems == [f"{self.COMBINE}: lists D-005, which COVERED does not map to it"]

    def test_a_review_that_lists_an_unknown_id_is_named(self) -> None:
        reviews = [self.review(self.COMBINE, ["D-999"])]
        problems = review_ledger_problems(reviews, {}, ledger_ids())
        assert f"{self.COMBINE}: lists D-999, which is not in the vendored ledger" in problems

    def test_a_covered_key_with_no_review_is_named(self) -> None:
        problems = review_ledger_problems([], {"D-003": (self.COMBINE,)}, ledger_ids())
        assert problems == [f"{self.COMBINE}: does not list D-003"]


class TestDetectionIsIndependentOfTheLedger:
    def test_no_detector_code_reads_the_ledger(self) -> None:
        root = Path(__file__).resolve().parents[2]
        for path in [*(root / "bin" / "nist_findings").glob("*.py"), root / "bin" / "find_nist_defects.py"]:
            text = path.read_text(encoding="utf-8")
            assert "oscal_departures" not in text and "oscal-departures" not in text, path

    def test_detection_runs_without_network(self, ctx: Context) -> None:
        def refuse(*_a, **_k):
            raise AssertionError("the detectors must not open a network connection")

        with preserved_stats(ctx), patch.object(socket.socket, "connect", refuse):
            assert list(rules.run_f1(ctx))
            assert list(rules.run_f4(ctx))


@pytest.mark.parametrize("entry", sorted(COVERED))
def test_each_entry_lists_keys(entry: str) -> None:
    assert COVERED[entry]
