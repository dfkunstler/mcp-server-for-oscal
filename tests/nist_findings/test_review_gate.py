"""Review gate of the NIST source findings (#65, design decisions 2 and 8).

Each check is a function of the committed files and the regenerated ones, and each is also run
against a hand-made violation, so a gate that cannot fail is caught.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from bin.nist_findings.keys import Candidate
from bin.nist_findings.output import (
    CANDIDATES_FILE,
    FINDINGS_FILE,
    REVIEWS_FILE,
    Review,
    candidates_document,
    check_reviews,
    diff_candidates,
    findings_document,
    load_reviews,
    quote_problems,
    serialize,
)
from bin.nist_findings.rules import Context


@pytest.fixture(scope="module")
def candidate_list(candidates: dict[str, Candidate]) -> list[Candidate]:
    return [candidates[k] for k in sorted(candidates)]


@pytest.fixture(scope="module")
def reviews() -> list[Review]:
    return load_reviews(REVIEWS_FILE)


@pytest.fixture(scope="module")
def committed_findings() -> dict[str, Any]:
    return json.loads(FINDINGS_FILE.read_text(encoding="utf-8"))


class TestGeneratedFilesAreCurrent:
    """Regenerating on this Python gives the committed bytes, so the files are the same on
    Python 3.13 and 3.14: the matrix runs this test on both."""

    def test_regenerated_candidates_equal_the_committed_file(
        self, ctx: Context, candidate_list: list[Candidate]
    ) -> None:
        regenerated = candidates_document(ctx, candidate_list)
        committed = json.loads(CANDIDATES_FILE.read_text(encoding="utf-8"))
        diff = diff_candidates(committed, regenerated)
        assert not any(diff.values()), f"candidates are stale (run find-nist-defects): {diff}"
        assert serialize(regenerated) == CANDIDATES_FILE.read_text(encoding="utf-8")

    def test_regenerated_findings_equal_the_committed_file(
        self, ctx: Context, candidate_list: list[Candidate], reviews: list[Review]
    ) -> None:
        regenerated = findings_document(ctx, candidate_list, reviews)
        assert serialize(regenerated) == FINDINGS_FILE.read_text(encoding="utf-8"), (
            "findings.json is out of date: run `hatch run find-nist-defects`"
        )

    def test_a_removed_candidate_is_named(
        self, ctx: Context, candidate_list: list[Candidate]
    ) -> None:
        regenerated = candidates_document(ctx, candidate_list)
        committed = copy.deepcopy(regenerated)
        gone = committed["candidates"].pop(3)
        committed["candidates"][0]["digest"] = "0" * 64
        diff = diff_candidates(committed, regenerated)
        assert diff["added"] == [gone["key"]]
        assert diff["changed"] == [regenerated["candidates"][0]["key"]]

    def test_review_decision_without_republishing_is_caught(
        self, ctx: Context, candidate_list: list[Candidate], reviews: list[Review]
    ) -> None:
        changed = copy.deepcopy(reviews)
        accepted = next(r for r in changed if r.decision == "accepted")
        accepted.decision = "rejected"
        regenerated = serialize(findings_document(ctx, candidate_list, changed))
        assert regenerated != FINDINGS_FILE.read_text(encoding="utf-8")


class TestLedgerIdsArePublished:
    def test_a_finding_lists_the_ledger_ids_of_its_review(
        self, ctx: Context, candidate_list: list[Candidate], reviews: list[Review]
    ) -> None:
        changed = copy.deepcopy(reviews)
        accepted = next(r for r in changed if r.decision == "accepted")
        accepted.ledger = ["D-003", "D-009"]
        document = findings_document(ctx, candidate_list, changed)
        finding = next(f for f in document["findings"] if f["key"] == accepted.key)
        assert finding["ledger"] == ["D-003", "D-009"]

    def test_a_finding_whose_review_has_no_ledger_ids_lists_none(
        self, ctx: Context, candidate_list: list[Candidate], reviews: list[Review]
    ) -> None:
        changed = copy.deepcopy(reviews)
        accepted = next(r for r in changed if r.decision == "accepted")
        accepted.ledger = []
        document = findings_document(ctx, candidate_list, changed)
        finding = next(f for f in document["findings"] if f["key"] == accepted.key)
        assert finding["ledger"] == []

    def test_a_review_record_without_the_key_has_an_empty_list(self, tmp_path: Path) -> None:
        path = tmp_path / "reviews.yaml"
        path.write_text(
            "reviews:\n"
            "  - key: F1.a\n    digest: d\n    decision: accepted\n    reason: r\n"
            "    class: defect\n"
            "  - key: F1.b\n    digest: d\n    decision: accepted\n    reason: r\n"
            "    class: defect\n    ledger: [D-003, D-009]\n",
            encoding="utf-8",
        )
        first, second = load_reviews(path)
        assert first.ledger == []
        assert second.ledger == ["D-003", "D-009"]


class TestEveryCandidateIsReviewed:
    def test_every_candidate_has_a_review_with_a_matching_digest(
        self, candidate_list: list[Candidate], reviews: list[Review]
    ) -> None:
        problems = check_reviews(candidate_list, reviews)
        assert not problems.unreviewed, problems.unreviewed
        assert not problems.changed, problems.changed

    def test_every_review_names_a_current_candidate(
        self, candidate_list: list[Candidate], reviews: list[Review]
    ) -> None:
        assert check_reviews(candidate_list, reviews).stale == []

    def test_every_accepted_review_has_a_class_and_every_review_a_reason(
        self, candidate_list: list[Candidate], reviews: list[Review]
    ) -> None:
        assert check_reviews(candidate_list, reviews).invalid == []

    def test_a_candidate_without_a_review_is_named(
        self, candidate_list: list[Candidate], reviews: list[Review]
    ) -> None:
        problems = check_reviews(candidate_list, reviews[1:])
        assert problems.unreviewed == [reviews[0].key]

    def test_changed_content_under_a_stable_key_needs_a_new_review(
        self, candidate_list: list[Candidate], reviews: list[Review]
    ) -> None:
        stale = copy.deepcopy(reviews)
        stale[2].digest = "f" * 64
        problems = check_reviews(candidate_list, stale)
        assert problems.changed == [stale[2].key]
        assert not problems.unreviewed

    def test_a_review_of_a_candidate_that_is_gone_is_stale(
        self, candidate_list: list[Candidate], reviews: list[Review]
    ) -> None:
        extra = [*reviews, Review("F9.fixed-upstream:x", "0" * 64, "accepted", "gone", "defect")]
        assert check_reviews(candidate_list, extra).stale == ["F9.fixed-upstream:x"]

    def test_an_accepted_review_without_a_class_fails(
        self, candidate_list: list[Candidate], reviews: list[Review]
    ) -> None:
        broken = copy.deepcopy(reviews)
        next(r for r in broken if r.decision == "accepted").cls = None
        assert check_reviews(candidate_list, broken).invalid

    def test_a_review_without_a_reason_fails(
        self, candidate_list: list[Candidate], reviews: list[Review]
    ) -> None:
        broken = copy.deepcopy(reviews)
        broken[0].reason = ""
        assert check_reviews(candidate_list, broken).invalid

    def test_a_rejected_candidate_is_not_published(
        self, committed_findings: dict[str, Any], reviews: list[Review]
    ) -> None:
        rejected = {r.key for r in reviews if r.decision == "rejected"}
        assert rejected
        assert not rejected & {f["key"] for f in committed_findings["findings"]}


class TestQuotesAreExact:
    def test_every_published_quote_is_exact(
        self, ctx: Context, committed_findings: dict[str, Any]
    ) -> None:
        assert quote_problems(ctx, committed_findings["findings"]) == []

    def test_a_metaschema_quote_not_at_its_line_fails(
        self, ctx: Context, committed_findings: dict[str, Any]
    ) -> None:
        findings = copy.deepcopy(committed_findings["findings"])
        source = next(s for f in findings for s in f["sources"] if "line" in s)
        source["line"] += 1
        assert quote_problems(ctx, findings)

    def test_a_json_quote_that_differs_from_the_projection_fails(
        self, ctx: Context, committed_findings: dict[str, Any]
    ) -> None:
        findings = copy.deepcopy(committed_findings["findings"])
        source = next(s for f in findings for s in f["sources"] if s.get("pointers"))
        source["quote"] = {**source["quote"], "invented": True}
        assert quote_problems(ctx, findings)

    def test_a_pointer_that_does_not_resolve_fails(
        self, ctx: Context, committed_findings: dict[str, Any]
    ) -> None:
        findings = copy.deepcopy(committed_findings["findings"])
        source = next(s for f in findings for s in f["sources"] if s.get("pointers"))
        source["pointers"][0] += "/nope"
        assert quote_problems(ctx, findings)

    def test_json_quotes_are_shallow(self, committed_findings: dict[str, Any]) -> None:
        for finding in committed_findings["findings"]:
            for source in finding["sources"]:
                if source.get("pointers"):
                    kept = set(source.get("kept-in-full", []))
                    for key, value in source["quote"].items():
                        if isinstance(value, dict | list):
                            assert key in kept, (finding["key"], key)


class TestPublishedBundleShape:
    def test_records_the_release_and_a_digest_per_nist_file(
        self, committed_findings: dict[str, Any], ctx: Context
    ) -> None:
        assert committed_findings["oscal-release"] == "1.2.3"
        files = committed_findings["nist-files"]
        assert "oscal_schemas/oscal_complete_schema.json" in files
        assert "oscal_datatypes/metaschema-datatypes.xsd" in files
        assert len(files) == len(ctx.index.source_files()) + 2

    def test_has_no_server_version_or_date(self) -> None:
        text = FINDINGS_FILE.read_text(encoding="utf-8")
        assert "server-version" not in text
        assert "generated" not in text

    def test_findings_are_sorted_by_key_and_carry_a_class(
        self, committed_findings: dict[str, Any]
    ) -> None:
        keys = [f["key"] for f in committed_findings["findings"]]
        assert keys == sorted(keys)
        assert {f["class"] for f in committed_findings["findings"]} <= {
            "disagreement",
            "defect",
            "restriction",
            "ambiguity",
        }
