"""Tests for bin/update_oscal_specifications.py (#66).

Archives are built in memory and every network call is patched, so no test opens a
connection.
"""

from __future__ import annotations

import io
import json
import zipfile
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

from bin import update_oscal_specifications as uos

if TYPE_CHECKING:
    from pathlib import Path

COMMIT = "e061961c7702afeabffdf5e59894d35e748dade1"
XSLT = "22387295d646425ff4f281c5cac6ff9a799f5a73"
META = "37fd650b01610b274de60da261e4cbb77a404086"
TAG_OBJECT = "0f52a3554807814573a5b9150eea743f35ca0ff8"
NS = uos.SPECML_NS
SPEC = f'<SPECIFICATION xmlns="{NS}"><section id="s"><head>S</head></section></SPECIFICATION>'
BINDINGS = f'<TESTSETS xmlns="{NS}"/>'
XSD = '<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"/>'
BASE = f"OSCAL-{COMMIT}/src/specifications/profile-resolution/"


def _archive(members: dict[str, str], comment: str = COMMIT) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, text in members.items():
            zf.writestr(name, text)
        zf.comment = comment.encode("ascii")
    return buf.getvalue()


def _members(**extra: str) -> dict[str, str]:
    return {
        BASE + uos.SPEC_FILE: SPEC,
        BASE + uos.BINDINGS_FILE: BINDINGS,
        BASE + uos.SPEC_TESTS_FILE: "[]",
        BASE + "requirement-tests/req-a.xml": "<profile/>",
        BASE + "requirement-tests/catalogs/c.xml": "<catalog/>",
        BASE + "requirement-tests/output-expected/req-a_RESOLVED.xml": "<catalog/>",
        # Not selected:
        BASE + "requirement-tests/output-actual/req-a_RESOLVED.xml": "<catalog/>",
        BASE + "requirement-tests/illustrations/x.html": "<html/>",
        BASE + "lib/specml.css": "",
        BASE + "readme.md": "",
        f"OSCAL-{COMMIT}/src/metaschema/oscal_catalog_metaschema.xml": "<METASCHEMA/>",
        **extra,
    }


class TestSelectSpecMembers:
    def test_selects_exactly_the_wanted_files(self):
        selected = uos.select_spec_members(_archive(_members()), COMMIT)
        assert sorted(selected) == [
            "profile-resolution/profile-resolution-specml.xml",
            "profile-resolution/requirement-tests/catalogs/c.xml",
            "profile-resolution/requirement-tests/output-expected/req-a_RESOLVED.xml",
            "profile-resolution/requirement-tests/req-a.xml",
            "profile-resolution/resolution-testing.xml",
            "profile-resolution/spec-tests.json",
        ]
        assert selected["profile-resolution/profile-resolution-specml.xml"] == SPEC.encode()

    def test_wrong_zip_comment_fails(self):
        with pytest.raises(uos.UpdateError) as exc:
            uos.select_spec_members(_archive(_members(), comment="0" * 40), COMMIT)
        assert exc.value.step == "check zip comment"

    def test_missing_required_file_fails(self):
        members = _members()
        del members[BASE + uos.SPEC_TESTS_FILE]
        with pytest.raises(uos.UpdateError, match=r"spec-tests\.json"):
            uos.select_spec_members(_archive(members), COMMIT)

    def test_not_a_zip_fails(self):
        with pytest.raises(uos.UpdateError) as exc:
            uos.select_spec_members(b"not a zip", COMMIT)
        assert exc.value.step == "open archive"


class TestCheckFiles:
    def _spec(self, **override: bytes) -> dict[str, bytes]:
        files = {
            "profile-resolution/" + uos.SPEC_FILE: SPEC.encode(),
            "profile-resolution/" + uos.BINDINGS_FILE: BINDINGS.encode(),
            "profile-resolution/" + uos.SPEC_TESTS_FILE: b"[]",
        }
        files.update({"profile-resolution/" + k: v for k, v in override.items()})
        return files

    def test_accepts_the_expected_forms(self):
        uos.check_files(self._spec(), XSD.encode())

    @pytest.mark.parametrize(
        ("override", "datatypes"),
        [
            ({uos.SPEC_FILE: b"<other/>"}, XSD.encode()),
            ({uos.BINDINGS_FILE: b'<!DOCTYPE x [<!ENTITY a "b">]><x/>'}, XSD.encode()),
            ({uos.SPEC_TESTS_FILE: b"{}"}, XSD.encode()),
            ({uos.SPEC_TESTS_FILE: b"not json"}, XSD.encode()),
            ({}, b"<schema/>"),
        ],
    )
    def test_rejects_other_forms(self, override: dict[str, bytes], datatypes: bytes):
        with pytest.raises(uos.UpdateError) as exc:
            uos.check_files(self._spec(**override), datatypes)
        assert exc.value.step == "check files"


def _api(responses: dict[str, dict]):
    def fake(path: str, step: str) -> dict:
        if path not in responses:
            raise uos.UpdateError(step, f"unexpected {path}")
        return responses[path]

    return fake


PIN_RESPONSES = {
    f"usnistgov/OSCAL/contents/build/metaschema-xslt?ref={COMMIT}": {
        "type": "submodule",
        "sha": XSLT,
    },
    f"usnistgov/metaschema-xslt/contents/support/metaschema?ref={XSLT}": {
        "type": "submodule",
        "sha": META,
    },
    "usnistgov/metaschema/git/ref/tags/v0.9.1": {"object": {"type": "tag", "sha": TAG_OBJECT}},
    f"usnistgov/metaschema/git/tags/{TAG_OBJECT}": {"object": {"type": "commit", "sha": META}},
}


class TestCheckPins:
    def test_chain_and_annotated_tag_pass(self):
        with patch.object(uos, "_api_json", _api(PIN_RESPONSES)):
            uos.check_pins(COMMIT, XSLT, META, "v0.9.1")

    def test_moved_submodule_fails(self):
        responses = dict(PIN_RESPONSES)
        key = f"usnistgov/metaschema-xslt/contents/support/metaschema?ref={XSLT}"
        responses[key] = {"type": "submodule", "sha": "1" * 40}
        with (
            patch.object(uos, "_api_json", _api(responses)),
            pytest.raises(uos.UpdateError, match="support/metaschema") as exc,
        ):
            uos.check_pins(COMMIT, XSLT, META, "v0.9.1")
        assert exc.value.step == "check submodule pin"

    def test_tag_on_another_commit_fails(self):
        responses = dict(PIN_RESPONSES)
        responses[f"usnistgov/metaschema/git/tags/{TAG_OBJECT}"] = {
            "object": {"type": "commit", "sha": "2" * 40}
        }
        with (
            patch.object(uos, "_api_json", _api(responses)),
            pytest.raises(uos.UpdateError) as exc,
        ):
            uos.check_pins(COMMIT, XSLT, META, "v0.9.1")
        assert exc.value.step == "check tag"

    @pytest.mark.parametrize("tag", ["main", "v1", "v1.2.3; rm", "../x"])
    def test_malformed_tag_fails_before_any_request(self, tag: str):
        with (
            patch.object(uos, "_api_json", side_effect=AssertionError("no request")),
            pytest.raises(uos.UpdateError, match="expected a tag"),
        ):
            uos.tag_commit("usnistgov/metaschema", tag)

    def test_malformed_commit_fails(self):
        with pytest.raises(uos.UpdateError):
            uos.check_pins("v1.2.3", XSLT, META, "v0.9.1")


class TestFetch:
    def test_refuses_a_non_https_url(self):
        with pytest.raises(uos.UpdateError, match="https"):
            uos.ums.fetch("http://example.com/x", step="x")

    def test_api_response_must_be_an_object(self):
        with (
            patch.object(uos.ums, "fetch", return_value=b"[]"),
            pytest.raises(uos.UpdateError, match="not a JSON object"),
        ):
            uos._api_json("x", "step")


class TestReplaceBundles:
    def _run(self, spec_dest: Path, datatypes_dest: Path, archive: bytes) -> None:
        with (
            patch.object(uos, "check_pins"),
            patch.object(uos.ums, "download", return_value=archive),
            patch.object(uos, "fetch_datatypes", return_value=XSD.encode()),
        ):
            uos.replace_bundles("1.2.3", COMMIT, XSLT, META, "v0.9.1", spec_dest, datatypes_dest)

    def test_writes_byte_identical_files_and_provenance(self, tmp_path: Path):
        spec_dest, datatypes_dest = tmp_path / "spec", tmp_path / "types"
        spec_dest.mkdir()
        (spec_dest / "hashes.json").write_text("{}", encoding="utf-8")
        (spec_dest / "stale.txt").write_text("old", encoding="utf-8")
        self._run(spec_dest, datatypes_dest, _archive(_members()))

        assert (spec_dest / "profile-resolution" / uos.SPEC_FILE).read_text() == SPEC
        assert not (spec_dest / "stale.txt").exists()
        assert (spec_dest / "hashes.json").read_text() == "{}"  # carried over
        prov = json.loads((spec_dest / "provenance.json").read_text())
        assert prov["tag"] == "v1.2.3"
        assert prov["commit"] == COMMIT
        assert prov["files"]["profile-resolution/spec-tests.json"] == (
            "src/specifications/profile-resolution/spec-tests.json"
        )
        assert (datatypes_dest / uos.DATATYPES_FILE).read_text() == XSD
        types_prov = json.loads((datatypes_dest / "provenance.json").read_text())
        assert types_prov["commit"] == META
        assert types_prov["tag"] == "v0.9.1"
        assert COMMIT in types_prov["pinned-by"]
        assert XSLT in types_prov["pinned-by"]
        assert "Retrieved:" in (datatypes_dest / "README.md").read_text()

    def test_failed_check_leaves_bundles_untouched(self, tmp_path: Path):
        spec_dest, datatypes_dest = tmp_path / "spec", tmp_path / "types"
        spec_dest.mkdir()
        (spec_dest / "keep.txt").write_text("keep", encoding="utf-8")
        with pytest.raises(uos.UpdateError):
            self._run(spec_dest, datatypes_dest, _archive(_members(), comment="0" * 40))
        assert (spec_dest / "keep.txt").read_text() == "keep"
        assert not datatypes_dest.exists()
        assert [p.name for p in tmp_path.iterdir()] == ["spec"]

    def test_main_reports_the_failed_step(self, tmp_path: Path, capsys):
        with patch.object(uos, "replace_bundles", side_effect=uos.UpdateError("check tag", "x")):
            status = uos.main(
                [
                    "--version", "1.2.3", "--commit", COMMIT,
                    "--metaschema-xslt-commit", XSLT, "--metaschema-commit", META,
                    "--metaschema-tag", "v0.9.1",
                    "--spec-dest", str(tmp_path / "s"), "--datatypes-dest", str(tmp_path / "t"),
                ]
            )  # fmt: skip
        assert status == 1
        assert "ERROR: check tag: x" in capsys.readouterr().err
