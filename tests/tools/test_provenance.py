"""Tests for the NIST origin of bundled content (#63).

Covers the bundled ``provenance.json`` files, the origin builders in
``tools/provenance.py``, ``about``'s ``nist-sources``, the DB build step that records the
OSCAL-Pages commit, and ``bin/write_schema_provenance.py``.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import io
import json
import re
import zipfile
from pathlib import Path

import pytest

from bin import write_schema_provenance as wsp
from bin.build_oscal_db import record_sources
from mcp_server_for_oscal.tools import provenance, sources
from mcp_server_for_oscal.tools.metaschema_index import get_index
from mcp_server_for_oscal.tools.oscal_store import ORIGIN_BUNDLED, ContentSource, OscalStore
from mcp_server_for_oscal.tools.utils import (
    INTEGRITY_ERRORS,
    RESPONSE_BUDGET,
    get_bundled_oscal_version,
)
from tests.provenance_oracle import (
    METASCHEMA_DIR,
    SCHEMAS_DIR,
    SERVER_VERSION,
    metaschema_origin_oracle,
    read_provenance,
    sha256_of,
)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
UPDATE_SCRIPT = REPO_ROOT / "bin" / "update-oscal-schemas.sh"
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def _script_var(name: str) -> str:
    """The value of ``NAME="..."`` in bin/update-oscal-schemas.sh."""
    match = re.search(
        rf'^{name}="([^"]+)"$', UPDATE_SCRIPT.read_text(encoding="utf-8"), re.MULTILINE
    )
    assert match, name
    return match.group(1)


@pytest.fixture(autouse=True)
def _fresh_provenance_cache():
    provenance.bundle_provenance.cache_clear()
    yield
    provenance.bundle_provenance.cache_clear()


# --------------------------------------------------------------------------------------
# Bundled provenance.json files
# --------------------------------------------------------------------------------------


class TestBundledProvenance:
    def test_schema_provenance_matches_the_pinned_release(self):
        """The schema bundle names the release that update-oscal-schemas.sh pins and
        verifies, and the OSCAL version the schemas themselves report."""
        prov = read_provenance(SCHEMAS_DIR)
        version = _script_var("CURRENT_RELEASE_VERSION")
        assert version == get_bundled_oscal_version()
        assert prov["repository"] == "https://github.com/usnistgov/OSCAL"
        assert prov["tag"] == f"v{version}"
        assert prov["commit"] == _script_var("CURRENT_RELEASE_COMMIT")
        assert prov["release-asset"] == f"oscal-{version}.zip"
        assert prov["release-asset-sha256"] == _script_var("CURRENT_RELEASE_SHA256")

    def test_schema_provenance_lists_every_schema_file(self):
        prov = read_provenance(SCHEMAS_DIR)
        on_disk = sorted(p.name for p in SCHEMAS_DIR.iterdir() if p.suffix in {".json", ".xsd"})
        on_disk.remove("hashes.json")
        on_disk.remove("provenance.json")
        assert sorted(prov["files"]) == on_disk
        for name, path in prov["files"].items():
            folder = "json/schema/" if name.endswith(".json") else "xml/schema/"
            assert path == folder + name

    def test_metaschema_provenance_lists_every_source_file(self):
        """Every Metaschema source file maps to src/metaschema/<file> at the README's tag
        and commit."""
        prov = read_provenance(METASCHEMA_DIR)
        readme = (METASCHEMA_DIR / "README.md").read_text(encoding="utf-8")
        assert f"Tag: {prov['tag']}\n" in readme
        assert f"Commit: {prov['commit']}\n" in readme
        assert prov["repository"] == "https://github.com/usnistgov/OSCAL"
        assert sorted(prov["files"]) == sorted(get_index().source_files())
        assert all(path == f"src/metaschema/{rel}" for rel, path in prov["files"].items())
        assert prov["commit"] == _script_var("CURRENT_RELEASE_COMMIT")


# --------------------------------------------------------------------------------------
# Origin builders
# --------------------------------------------------------------------------------------


class TestOrigins:
    @pytest.mark.parametrize("name", sorted(read_provenance(SCHEMAS_DIR)["files"]), ids=lambda n: n)
    def test_schema_origin_of_each_file(self, name):
        prov = read_provenance(SCHEMAS_DIR)
        assert provenance.schema_origin(name) == {
            "server-version": SERVER_VERSION,
            "author": "nist",
            "repository": prov["repository"],
            "tag": prov["tag"],
            "commit": prov["commit"],
            "release-asset": prov["release-asset"],
            "release-asset-sha256": prov["release-asset-sha256"],
            "path": prov["files"][name],
            "sha256": sha256_of(SCHEMAS_DIR / name),
        }

    def test_unknown_schema_file_gets_server_version_and_author_only(self):
        assert provenance.schema_origin("nope.json") == {
            "server-version": SERVER_VERSION,
            "author": "nist",
        }

    def test_metaschema_origin_lists_only_known_cited_files(self):
        files = ["oscal_catalog_metaschema.xml", "shared-constraints/not-there.ent"]
        assert provenance.metaschema_origin(files) == metaschema_origin_oracle(files)
        assert list(provenance.metaschema_origin(files)["files"]) == [files[0]]

    def test_missing_or_malformed_provenance_degrades_to_server_version(
        self, tmp_path, monkeypatch, caplog
    ):
        """At runtime a bad provenance.json is logged, not raised (startup refuses it)."""
        (tmp_path / "hashes.json").write_text('{"file_hashes": {}}', encoding="utf-8")
        monkeypatch.setattr(provenance, "METASCHEMA_DIR", tmp_path)
        monkeypatch.setattr(provenance, "SCHEMAS_DIR", tmp_path)
        bare = {"server-version": SERVER_VERSION, "author": "nist"}
        assert provenance.schema_origin("a.json") == bare
        assert provenance.metaschema_origin(["a.xml"]) == bare
        assert "unavailable" in caplog.text
        # No local path in the log message's own text (#45)
        assert str(tmp_path) not in caplog.messages[0]

        provenance.bundle_provenance.cache_clear()
        (tmp_path / "provenance.json").write_text('{"repository": "x"}', encoding="utf-8")
        assert provenance.schema_origin("a.json") == bare

    def test_file_without_a_hash_is_left_out(self, tmp_path):
        (tmp_path / "hashes.json").write_text(
            json.dumps({"file_hashes": {"a.xml": "ab" * 32}}), encoding="utf-8"
        )
        provenance.write_provenance(
            tmp_path,
            {
                "repository": "r",
                "tag": "t",
                "commit": "c",
                "files": {"a.xml": "src/a.xml", "b.xml": "src/b.xml"},
            },
        )
        bundle = provenance.bundle_provenance(tmp_path)
        assert bundle is not None
        assert bundle.files == {"a.xml": ("src/a.xml", "ab" * 32)}
        assert bundle.source == {"repository": "r", "tag": "t", "commit": "c"}

    def test_content_origin_without_source(self):
        assert provenance.content_origin(None, None) == {"server-version": SERVER_VERSION}
        assert provenance.content_origin(None, "user") == {
            "server-version": SERVER_VERSION,
            "author": "user",
        }

    def test_content_origin_with_source(self):
        source = ContentSource("https://r", COMMIT, "src/a.md", "ab" * 32, "nist")
        assert provenance.content_origin(source, "ignored") == {
            "server-version": SERVER_VERSION,
            "author": "nist",
            "repository": "https://r",
            "commit": COMMIT,
            "path": "src/a.md",
            "sha256": "ab" * 32,
        }


# --------------------------------------------------------------------------------------
# Startup check of provenance.json (#64, decision 3)
# --------------------------------------------------------------------------------------


class TestVerifyBundleProvenance:
    def test_bundled_files_pass(self):
        provenance.verify_bundle_provenance(SCHEMAS_DIR.parent)

    def _bundle(self, root: Path, name: str, text: str | None) -> None:
        folder = root / name
        folder.mkdir()
        (folder / "hashes.json").write_text('{"file_hashes": {}}', encoding="utf-8")
        if text is not None:
            (folder / "provenance.json").write_text(text, encoding="utf-8")

    @pytest.mark.parametrize(
        ("bad", "error"),
        [
            (None, OSError),
            ("not json", ValueError),
            ("[]", ValueError),
            ('{"repository": "r", "tag": "t", "commit": "c"}', ValueError),
            ('{"repository": "r", "tag": "t", "commit": "c", "files": []}', ValueError),
            ('{"repository": 1, "tag": "t", "commit": "c", "files": {}}', ValueError),
        ],
        ids=["missing", "not-json", "not-object", "no-files", "files-not-object", "bad-key"],
    )
    @pytest.mark.parametrize("broken", ["oscal_schemas", "oscal_metaschema"])
    def test_missing_or_malformed_file_fails(self, tmp_path, broken, bad, error):
        good = '{"repository": "r", "tag": "t", "commit": "c", "files": {}}'
        for name in provenance.PROVENANCE_BUNDLES:
            self._bundle(tmp_path, name, bad if name == broken else good)
        with pytest.raises(error):
            provenance.verify_bundle_provenance(tmp_path)

    def test_failure_is_an_integrity_error(self):
        """main() exits with 2 on every error type verify_bundle_provenance raises."""
        assert issubclass(OSError, INTEGRITY_ERRORS)
        assert issubclass(ValueError, INTEGRITY_ERRORS)


# --------------------------------------------------------------------------------------
# Validation origin and the contract table (#64, decision 9)
# --------------------------------------------------------------------------------------


class TestValidationOrigin:
    def test_installed_bindings_version_has_a_contract_entry(self):
        """A version bump of oscal-bindings cannot ship without its contract version.

        Look the value up in the release's openspec/traceability.json (``pin.archive``) and
        add it to ``CONTRACT_VERSIONS``.
        """
        installed = importlib.metadata.version("oscal-bindings")
        assert installed in provenance.CONTRACT_VERSIONS, (
            f"CONTRACT_VERSIONS has no entry for oscal-bindings {installed}"
        )

    def test_contract_versions_name_the_pinned_oscal_version(self):
        oscal = get_bundled_oscal_version()
        for contract in provenance.CONTRACT_VERSIONS.values():
            assert re.fullmatch(r"\d+\.\d+\.\d+\+oscal\.\d+\.\d+\.\d+", contract)
        installed = importlib.metadata.version("oscal-bindings")
        assert provenance.CONTRACT_VERSIONS[installed].endswith(f"+oscal.{oscal}")

    def test_validation_origin(self):
        installed = importlib.metadata.version("oscal-bindings")
        assert provenance.validation_origin() == {
            "server-version": SERVER_VERSION,
            "oscal-bindings-version": installed,
            "contract-version": provenance.CONTRACT_VERSIONS[installed],
        }

    def test_unknown_bindings_version_reports_null(self, monkeypatch):
        monkeypatch.setattr(provenance, "bindings_version", lambda: "99.0.0")
        assert provenance.validation_origin()["contract-version"] is None


class TestPaginateWithOrigin:
    def test_page_with_origin_stays_within_budget(self):
        """Items that fill the budget on their own still leave room for the origin."""
        files = sorted(read_provenance(METASCHEMA_DIR)["files"])
        items = [
            {"source-file": files[i % len(files)], "line": i, "description": "x" * 1500}
            for i in range(60)
        ]
        offset = 0
        seen = 0
        while True:
            page = provenance.paginate_with_origin(items, offset, 100, truncatable=("description",))
            assert len(json.dumps(page)) <= RESPONSE_BUDGET
            cited = {item["source-file"] for item in page["items"]}
            assert page["origin"] == metaschema_origin_oracle(cited)
            seen += len(page["items"])
            if not page["hasMore"]:
                break
            offset += len(page["items"])
        assert seen == len(items)

    def test_second_file_key_is_cited(self):
        items = [
            {
                "source-file": "oscal_catalog_metaschema.xml",
                "index-source-file": "oscal_ssp_metaschema.xml",
            }
        ]
        page = provenance.paginate_with_origin(
            items, 0, 10, truncatable=(), file_keys=("source-file", "index-source-file")
        )
        assert sorted(page["origin"]["files"]) == [
            "oscal_catalog_metaschema.xml",
            "oscal_ssp_metaschema.xml",
        ]


# --------------------------------------------------------------------------------------
# about: nist-sources
# --------------------------------------------------------------------------------------


def _store_with_pages_doc(tmp_path: Path, text: str) -> OscalStore:
    docs = tmp_path / "docs" / "OSCAL-Pages-main" / "src"
    docs.mkdir(parents=True)
    (docs / "a.md").write_bytes(text.encode("utf-8"))
    store = OscalStore(db_path=str(tmp_path / "s.db"), cache_size=4, seed_from_bundled=False)
    store.scan_directory(tmp_path / "docs", origin=ORIGIN_BUNDLED)
    return store


class TestNistSources:
    def test_bundles_without_store(self):
        schemas, metaschema, specifications, datatypes = provenance.nist_sources(None)
        # #66: the specification with its NIST tests, and the datatypes XSD
        assert specifications["repository"] == "https://github.com/usnistgov/OSCAL"
        assert datatypes["repository"] == "https://github.com/usnistgov/metaschema"
        assert datatypes["pinned-by"].startswith("https://github.com/usnistgov/OSCAL v")
        prov = read_provenance(SCHEMAS_DIR)
        assert metaschema["author"] == "nist"
        assert schemas == {
            "author": "nist",
            "repository": prov["repository"],
            "tag": prov["tag"],
            "commit": prov["commit"],
            "release-asset": prov["release-asset"],
            "release-asset-sha256": prov["release-asset-sha256"],
            "files": {
                path: sha256_of(SCHEMAS_DIR / name)
                for name, path in sorted(prov["files"].items(), key=lambda kv: kv[1])
            },
        }
        assert metaschema["files"] == {
            f"src/metaschema/{rel}": sha256_of(METASCHEMA_DIR / rel)
            for rel in sorted(get_index().source_files())
        }

    def test_docs_from_store(self, tmp_path):
        text = "# A\n\nbody\n"
        store = _store_with_pages_doc(tmp_path, text)
        try:
            store.set_doc_source(
                sources.OSCAL_PAGES_NAME_PREFIX, sources.OSCAL_PAGES_REPOSITORY_URL, COMMIT
            )
            docs = provenance.nist_sources(store)[-1]
        finally:
            store.close()
        assert docs == {
            "author": "nist",
            "repository": "https://github.com/usnistgov/OSCAL-Pages",
            "commit": COMMIT,
            "files": {"src/a.md": hashlib.sha256(text.encode("utf-8")).hexdigest()},
        }

    def test_other_sources_leave_out_nist(self, tmp_path):
        store = _store_with_pages_doc(tmp_path, "# A\n")
        try:
            store.set_doc_source(
                sources.OSCAL_PAGES_NAME_PREFIX, sources.OSCAL_PAGES_REPOSITORY_URL, COMMIT
            )
            assert provenance.other_sources(store) == []
            assert provenance.other_sources(None) == []
        finally:
            store.close()

    def test_store_without_doc_source_adds_nothing(self, tmp_path):
        store = _store_with_pages_doc(tmp_path, "# A\n")
        try:
            assert len(provenance.nist_sources(store)) == len(provenance.PROVENANCE_BUNDLES)
        finally:
            store.close()


# --------------------------------------------------------------------------------------
# bin/build_oscal_db.py: record_sources
# --------------------------------------------------------------------------------------

OTHER_COMMIT = "fedcba9876543210fedcba9876543210fedcba98"


class TestRecordSources:
    def _commit_file(self, root: Path, text: str) -> None:
        folder = root / "OSCAL-Pages-main"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "SOURCE_COMMIT").write_text(text, encoding="ascii")

    def test_records_the_commit(self, tmp_path):
        text = "# A\n"
        store = _store_with_pages_doc(tmp_path, text)
        try:
            self._commit_file(tmp_path / "docs", COMMIT + "\n")
            assert record_sources(store, {"oscal_docs": tmp_path / "docs"}) == {"nist": COMMIT}
            [source] = store.content_sources()
        finally:
            store.close()
        assert (source.repository, source.commit, source.path, source.author) == (
            "https://github.com/usnistgov/OSCAL-Pages",
            COMMIT,
            "src/a.md",
            "nist",
        )

    def test_records_archive_and_renamed_file_sources(self, tmp_path):
        """AWS zip members keep their upstream paths; awesome-oscal.md is README.md."""
        cdefs = tmp_path / "cdefs"
        cdefs.mkdir()
        member = json.dumps(
            {
                "component-definition": {
                    "uuid": "11111111-2222-4333-8444-555555555555",
                    "metadata": {
                        "title": "T",
                        "last-modified": "2024-01-01T00:00:00Z",
                        "version": "1",
                        "oscal-version": "1.2.3",
                    },
                }
            }
        ).encode("utf-8")
        with zipfile.ZipFile(cdefs / "aws-oscal-content-v9.9.9.zip", "w") as zf:
            zf.writestr("component-definitions/x.oscal.json", member)
        (cdefs / "aws-oscal-content.SOURCE_COMMIT").write_text(OTHER_COMMIT + "\n")
        docs = tmp_path / "docs"
        docs.mkdir()
        (docs / "awesome-oscal.md").write_text("# Awesome\n", encoding="utf-8")
        (docs / "awesome-oscal.SOURCE_COMMIT").write_text(COMMIT + "\n")
        store = OscalStore(db_path=str(tmp_path / "s.db"), cache_size=4, seed_from_bundled=False)
        try:
            store.scan_directory(cdefs, origin=ORIGIN_BUNDLED)
            store.scan_directory(docs, origin=ORIGIN_BUNDLED)
            recorded = record_sources(store, {"component_definitions": cdefs, "oscal_docs": docs})
            found = {s.author: s for s in store.content_sources()}
        finally:
            store.close()
        assert recorded == {"awslabs": OTHER_COMMIT, "oscal-club": COMMIT}
        aws, club = found["awslabs"], found["oscal-club"]
        assert (aws.repository, aws.commit, aws.path, aws.sha256) == (
            sources.AWS_CONTENT_REPOSITORY_URL,
            OTHER_COMMIT,
            "component-definitions/x.oscal.json",
            hashlib.sha256(member).hexdigest(),
        )
        assert (club.repository, club.path) == (sources.AWESOME_OSCAL_REPOSITORY_URL, "README.md")

    def test_missing_file_records_nothing(self, tmp_path, caplog):
        store = _store_with_pages_doc(tmp_path, "# A\n")
        try:
            assert record_sources(store, {"oscal_docs": tmp_path / "docs"}) == {}
            assert store.content_sources() == []
        finally:
            store.close()
        assert "SOURCE_COMMIT" in caplog.text

    @pytest.mark.parametrize(
        "bad", ["", "main", COMMIT.upper(), COMMIT + "0", f"{COMMIT}\n{COMMIT}"]
    )
    def test_invalid_commit_raises(self, tmp_path, bad):
        store = _store_with_pages_doc(tmp_path, "# A\n")
        try:
            self._commit_file(tmp_path / "docs", bad)
            with pytest.raises(ValueError, match="40-character"):
                record_sources(store, {"oscal_docs": tmp_path / "docs"})
            assert store.content_sources() == []
        finally:
            store.close()


# --------------------------------------------------------------------------------------
# bin/write_schema_provenance.py
# --------------------------------------------------------------------------------------


def _release_zip(path: Path, members: dict[str, bytes]) -> str:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    path.write_bytes(buf.getvalue())
    return hashlib.sha256(buf.getvalue()).hexdigest()


class TestWriteSchemaProvenance:
    def test_writes_member_paths(self, tmp_path):
        asset = tmp_path / "local-name.zip"
        digest = _release_zip(
            asset,
            {
                "json/schema/oscal_a_schema.json": b"{}",
                "xml/schema/oscal_a_schema.xsd": b"<x/>",
                "json/convert/oscal_a_xml-to-json-converter.xsl": b"",
                "README.md": b"",
            },
        )
        dest = tmp_path / "dest"
        dest.mkdir()
        argv = ["--version", "9.9.9", "--commit", COMMIT, "--asset", str(asset)]
        argv += ["--asset-sha256", digest, "--dest", str(dest)]
        assert wsp.main(argv) == 0
        assert json.loads((dest / "provenance.json").read_text(encoding="utf-8")) == {
            "repository": "https://github.com/usnistgov/OSCAL",
            "tag": "v9.9.9",
            "commit": COMMIT,
            # The release's name, not the local file name
            "release-asset": "oscal-9.9.9.zip",
            "release-asset-sha256": digest,
            "files": {
                "oscal_a_schema.json": "json/schema/oscal_a_schema.json",
                "oscal_a_schema.xsd": "xml/schema/oscal_a_schema.xsd",
            },
        }

    def test_duplicate_file_name_is_refused(self, tmp_path):
        asset = tmp_path / "a.zip"
        digest = _release_zip(asset, {"json/a.json": b"{}", "other/a.json": b"{}"})
        with pytest.raises(ValueError, match="two release members"):
            wsp.build_state("1.0.0", COMMIT, asset, digest)

    def test_hash_mismatch_is_refused(self, tmp_path):
        asset = tmp_path / "a.zip"
        _release_zip(asset, {"json/a.json": b"{}"})
        with pytest.raises(ValueError, match="asset SHA-256 is"):
            wsp.build_state("1.0.0", COMMIT, asset, "0" * 64)

    @pytest.mark.parametrize(("commit", "digest"), [("main", "0" * 64), (COMMIT, "xyz")])
    def test_bad_arguments_are_refused(self, tmp_path, commit, digest):
        asset = tmp_path / "a.zip"
        _release_zip(asset, {"json/a.json": b"{}"})
        with pytest.raises(ValueError, match="lowercase hex"):
            wsp.build_state("1.0.0", commit, asset, digest)

    def test_cli_reports_errors_without_writing(self, tmp_path, capsys):
        asset = tmp_path / "a.zip"
        _release_zip(asset, {"README.md": b""})
        argv = ["--version", "1", "--commit", COMMIT, "--asset", str(asset)]
        argv += ["--asset-sha256", hashlib.sha256(asset.read_bytes()).hexdigest()]
        argv += ["--dest", str(tmp_path)]
        assert wsp.main(argv) == 1
        assert "no JSON or XSD schema" in capsys.readouterr().err
        assert not (tmp_path / "provenance.json").exists()
