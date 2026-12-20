"""Tests for local documentation search feature.

Covers schema migration, markdown indexing, documentation-scoped search,
and query_documentation module refactoring.
"""

import hashlib
import json
import logging
import os
import re
import sqlite3
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NoReturn
from unittest.mock import MagicMock, patch

import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from mcp_server_for_oscal.config import Config
from mcp_server_for_oscal.tools import query_documentation
from mcp_server_for_oscal.tools.fts_query import normalize_query
from mcp_server_for_oscal.tools.oscal_store import ORIGINS, Origin, OscalStore

from .test_fts_query_properties import _QUERIES

# Pages here hold documentation hits only; requirement hits are tested on their own (#66).
pytestmark = pytest.mark.usefixtures("no_requirement_hits")

# Stored as a file_path value in test rows; never opened or created.
FAKE_DOC_PATH = "/tmp/x.json"  # nosec B108 # never touched on disk


class TestContentHashSchemaMigration:
    """Tests for content_hash column addition and migration (Req 6.5, 6.6)."""

    def test_new_db_has_content_hash_column(self, tmp_path):
        """A freshly created DB should include the content_hash column."""
        db_path = str(tmp_path / "new.db")
        store = OscalStore(db_path=db_path, seed_from_bundled=False)
        try:
            row = store._conn.execute("PRAGMA table_info(documents)").fetchall()
            col_names = [r["name"] for r in row]
            assert "content_hash" in col_names
        finally:
            store.close()

    def test_migration_adds_content_hash_to_existing_db(self, tmp_path):
        """Opening an old DB (without content_hash) should migrate it."""
        db_path = str(tmp_path / "legacy.db")

        # Create a legacy DB without content_hash
        conn = sqlite3.connect(db_path)
        conn.execute("""
            CREATE TABLE documents (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                uuid        TEXT    NOT NULL UNIQUE,
                title       TEXT    NOT NULL,
                model_type  TEXT    NOT NULL,
                file_path   TEXT    NOT NULL UNIQUE,
                file_size   INTEGER NOT NULL,
                file_mtime  REAL    NOT NULL,
                raw_json    TEXT    NOT NULL,
                indexed     INTEGER NOT NULL DEFAULT 0,
                created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
                updated_at  TEXT    NOT NULL DEFAULT (datetime('now'))
            )
        """)
        conn.execute(
            "INSERT INTO documents "
            "(uuid, title, model_type, file_path, file_size, file_mtime, raw_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("test-uuid", "Test", "component-definition", FAKE_DOC_PATH, 100, 1.0, "{}"),
        )
        conn.commit()
        conn.close()

        # Open with OscalStore — migration should add content_hash
        store = OscalStore(db_path=db_path, seed_from_bundled=False)
        try:
            row = store._conn.execute("PRAGMA table_info(documents)").fetchall()
            col_names = [r["name"] for r in row]
            assert "content_hash" in col_names

            # Existing row should have NULL content_hash
            doc = store._conn.execute(
                "SELECT content_hash FROM documents WHERE uuid = ?",
                ("test-uuid",),
            ).fetchone()
            assert doc["content_hash"] is None
        finally:
            store.close()

    def test_null_content_hash_forces_reindex(self, tmp_path):
        """_unchanged_row() returns None when content_hash is NULL."""
        db_path = str(tmp_path / "test.db")
        store = OscalStore(db_path=db_path, seed_from_bundled=False)
        try:
            # Insert a row with NULL content_hash
            store._conn.execute(
                "INSERT INTO documents "
                "(uuid, title, model_type, file_path, file_size, "
                "file_mtime, raw_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("u1", "T", "component-definition", FAKE_DOC_PATH, 50, 2.0, "{}"),
            )
            store._conn.commit()

            # Even with a valid hash, the row counts as changed when stored hash is NULL
            assert store._unchanged_row(FAKE_DOC_PATH, "abc123") is None
        finally:
            store.close()

    def test_migration_is_idempotent(self, tmp_path):
        """Calling _init_schema twice should not raise."""
        db_path = str(tmp_path / "idem.db")
        store = OscalStore(db_path=db_path, seed_from_bundled=False)
        try:
            # Call _init_schema again — should not raise
            store._init_schema()

            row = store._conn.execute("PRAGMA table_info(documents)").fetchall()
            col_names = [r["name"] for r in row]
            assert col_names.count("content_hash") == 1
        finally:
            store.close()


# ---------------------------------------------------------------------------
# Property-Based Tests (Hypothesis)
# ---------------------------------------------------------------------------


# Strategy: non-empty markdown content (must survive content.strip() check)
_nonempty_md = st.text(
    alphabet=st.characters(blacklist_categories=["Cs"]),
    min_size=1,
).filter(lambda s: s.strip())


@st.composite
def _same_length_pair(draw):
    """Draw two distinct ASCII strings of the same length (≥1 non-whitespace)."""
    length = draw(st.integers(min_value=1, max_value=50))
    # Use printable ASCII to guarantee 1 byte per char
    alpha = st.characters(
        whitelist_categories=("L", "N", "P", "S"),
        whitelist_characters=" ",
    )
    a = draw(st.text(alphabet=alpha, min_size=length, max_size=length))
    b = draw(st.text(alphabet=alpha, min_size=length, max_size=length))
    assume(a != b)
    assume(a.strip())
    assume(b.strip())
    return a, b


class TestSHA256ChangeDetectionProperty:
    """Property 3: SHA-256 Change Detection.

    *For any* file content, scanning the same unchanged file twice SHALL
    result in the second scan returning 0 new documents (idempotence).
    *For any* two distinct file contents written to the same path, scanning
    after replacing the first content with the second SHALL result in
    re-indexing (the stored ``content_hash`` updates to match the new
    content), even if the two contents have the same byte length.

    **Validates: Requirements 1.3, 6.4**
    """

    @given(
        content_a=_nonempty_md,
        content_b=_nonempty_md,
    )
    # Each example opens a SQLite store and rescans files; I/O time is too
    # load-dependent for Hypothesis's 200 ms default deadline.
    @settings(max_examples=100, deadline=None)
    def test_sha256_change_detection(self, content_a, content_b):
        """Scanning after content change re-indexes; scanning unchanged is idempotent.

        **Validates: Requirements 1.3, 6.4**
        """
        assume(content_a != content_b)

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            doc_dir = tmp_path / "docs"
            doc_dir.mkdir()
            md_file = doc_dir / "test-doc.md"

            db_path = str(tmp_path / "test.db")
            store = OscalStore(db_path=db_path, seed_from_bundled=False)
            try:
                # --- Phase 1: Write first content and scan ---
                # newline="" keeps the on-disk bytes equal to content.encode() on
                # every OS (Windows text mode writes "\n" as "\r\n"); the store
                # hashes raw file bytes.
                md_file.write_text(content_a, encoding="utf-8", newline="")
                count_first = store.scan_directory(doc_dir)
                assert count_first == 1, "First scan should ingest the new file"

                # Verify stored content_hash matches content_a
                expected_hash_a = hashlib.sha256(content_a.encode("utf-8")).hexdigest()
                row_a = store._conn.execute(
                    "SELECT content_hash, raw_json FROM documents "
                    "WHERE model_type = 'documentation'"
                ).fetchone()
                assert row_a is not None, "Document row should exist after first scan"
                assert row_a["content_hash"] == expected_hash_a

                # --- Phase 2: Scan same file again (idempotence) ---
                count_noop = store.scan_directory(doc_dir)
                assert count_noop == 0, "Second scan of unchanged file should return 0"

                # --- Phase 3: Replace content and scan again ---
                md_file.write_text(content_b, encoding="utf-8", newline="")
                count_update = store.scan_directory(doc_dir)
                assert count_update == 1, "Scan after content change should re-index the file"

                # Verify content_hash updated to match content_b
                expected_hash_b = hashlib.sha256(content_b.encode("utf-8")).hexdigest()
                row_b = store._conn.execute(
                    "SELECT content_hash, raw_json FROM documents "
                    "WHERE model_type = 'documentation'"
                ).fetchone()
                assert row_b is not None
                assert row_b["content_hash"] == expected_hash_b
                assert row_b["content_hash"] != expected_hash_a, (
                    "Hash must differ after content change"
                )
            finally:
                store.close()

    @given(pair=_same_length_pair())
    @settings(max_examples=100, deadline=None)
    def test_same_length_different_content_detected(self, pair):
        """Even when byte lengths are identical, different content triggers re-index.

        **Validates: Requirements 1.3, 6.4**
        """
        content_a, content_b = pair

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            doc_dir = tmp_path / "docs"
            doc_dir.mkdir()
            md_file = doc_dir / "same-len.md"

            db_path = str(tmp_path / "test.db")
            store = OscalStore(db_path=db_path, seed_from_bundled=False)
            try:
                # Write first content, scan
                md_file.write_text(content_a, encoding="utf-8", newline="")
                count_first = store.scan_directory(doc_dir)
                assert count_first == 1

                # Write second content (same byte length), scan
                md_file.write_text(content_b, encoding="utf-8", newline="")
                count_update = store.scan_directory(doc_dir)
                assert count_update == 1, (
                    "Same byte length but different content must trigger re-index"
                )

                expected_hash_b = hashlib.sha256(content_b.encode("utf-8")).hexdigest()
                row = store._conn.execute(
                    "SELECT content_hash FROM documents WHERE model_type = 'documentation'"
                ).fetchone()
                assert row is not None
                assert row["content_hash"] == expected_hash_b
            finally:
                store.close()


# --- Strategies for Property 2: Title Derivation ---

# Strategy: markdown content that starts with a heading line
_heading_level = st.integers(min_value=1, max_value=6).map(lambda n: "#" * n)
_heading_text = st.text(
    alphabet=st.characters(
        whitelist_categories=("L", "N", "P", "S", "Z"),
        blacklist_characters="\r\n\x00",
    ),
    min_size=1,
    max_size=80,
).filter(lambda t: t.strip())

_body_text = st.text(
    alphabet=st.characters(blacklist_categories=["Cs"]),
    min_size=0,
    max_size=200,
)

heading_strategy = st.tuples(_heading_level, _heading_text, _body_text).map(
    lambda t: f"{t[0]} {t[1]}\n{t[2]}"
)

# Strategy: markdown content with no heading at all (no line starting with #)
no_heading_strategy = st.text(
    alphabet=st.characters(
        blacklist_characters="#\x00",
        blacklist_categories=["Cs"],  # exclude surrogates
    ),
    min_size=1,
    max_size=200,
).filter(lambda t: t.strip())

# Strategy: filenames (valid stem chars + .md extension)
_filename_chars = st.characters(
    whitelist_categories=("L", "N"),
    whitelist_characters="-_",
)
filename_strategy = (
    st.text(alphabet=_filename_chars, min_size=1, max_size=40)
    .filter(lambda s: s.strip() and s.strip("-_"))
    .map(lambda s: s + ".md")
)


class TestTitleDerivationProperty:
    """Property 2: Title Derivation from Markdown Content.

    Validates: Requirements 1.2
    """

    @given(
        content=st.one_of(heading_strategy, no_heading_strategy),
        filename=filename_strategy,
    )
    # Each example opens a SQLite store; I/O time varies too much (especially on
    # Windows) for Hypothesis's 200 ms default deadline.
    @settings(max_examples=100, deadline=None)
    def test_title_derivation_matches_spec(self, content, filename):
        """For any markdown content, the derived title SHALL equal the text
        of the first markdown heading if one exists; otherwise the title
        SHALL equal the filename with .md stripped and hyphens/underscores
        replaced by spaces.

        **Validates: Requirements 1.2**
        """
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)

            # Write the markdown file
            md_file = tmp_path / filename
            md_file.write_text(content, encoding="utf-8")

            # Compute expected title using the same regex as the implementation
            heading_match = re.search(r"^#{1,6}\s+(.+)", content, re.MULTILINE)
            if heading_match:
                expected_title = heading_match.group(1).strip()
            else:
                expected_title = md_file.stem.replace("-", " ").replace("_", " ")

            # Create a fresh store and scan the directory
            db_path = str(tmp_path / "test.db")
            store = OscalStore(db_path=db_path, seed_from_bundled=False)
            try:
                store.scan_directory(tmp_path)

                # Retrieve the indexed document title
                row = store._conn.execute(
                    "SELECT title FROM documents WHERE file_path = ?",
                    (str(md_file),),
                ).fetchone()

                assert row is not None, f"Document not indexed for file {filename}"
                assert row["title"] == expected_title, (
                    f"Title mismatch: got {row['title']!r}, expected {expected_title!r}"
                )
            finally:
                store.close()


# ---------------------------------------------------------------------------
# Property-Based Tests (Hypothesis)
# ---------------------------------------------------------------------------


class TestMarkdownIndexingRoundTripProperty:
    """Feature: local-documentation-search, Property 1: Markdown indexing round-trip.

    *For any* valid markdown file with non-empty content, after
    ``scan_directory()`` processes it, the ``documents`` table SHALL contain a
    row with ``model_type="documentation"``, ``raw_json`` equal to the file's
    text content, and a correct SHA-256 ``content_hash``; AND the
    ``fts_index`` table SHALL contain a corresponding row with
    ``entity_type="documentation"`` and ``description`` equal to the full
    markdown body text.

    **Validates: Requirements 1.1, 1.4, 6.1**
    """

    @pytest.mark.slow
    @settings(
        max_examples=100,
        suppress_health_check=[HealthCheck.too_slow],
        deadline=None,
    )
    @given(
        content=st.text(
            alphabet=st.characters(
                blacklist_characters="\r",
                blacklist_categories=("Cs",),  # type: ignore[arg-type]
            ),
            min_size=1,
        ).filter(lambda s: s.strip())
    )
    def test_markdown_round_trip(self, content, tmp_path_factory):
        """After scanning a directory with a markdown file, the documents
        table has a row with model_type='documentation', correct content_hash,
        and the fts_index has a matching entity_type='documentation' entry
        with the full body in description.

        **Validates: Requirements 1.1, 1.4, 6.1**
        """
        tmp_path = tmp_path_factory.mktemp("prop1")
        db_path = str(tmp_path / "test.db")
        doc_dir = tmp_path / "docs"
        doc_dir.mkdir()

        # Write the generated markdown content to a temp file
        md_file = doc_dir / "test_doc.md"
        md_file.write_text(content, encoding="utf-8")

        # Compute expected SHA-256 hash
        expected_hash = hashlib.sha256(md_file.read_bytes()).hexdigest()

        store = OscalStore(db_path=db_path, seed_from_bundled=False)
        try:
            ingested = store.scan_directory(doc_dir)
            assert ingested == 1, f"Expected 1 ingested file, got {ingested}"

            # Verify documents table row
            doc_row = store._conn.execute(
                "SELECT model_type, raw_json, content_hash, file_path "
                "FROM documents WHERE model_type = 'documentation'"
            ).fetchone()
            assert doc_row is not None, "No documentation row in documents table"
            assert doc_row["model_type"] == "documentation"
            assert doc_row["raw_json"] == content
            assert doc_row["content_hash"] == expected_hash
            assert doc_row["file_path"] == str(md_file)

            # Verify fts_index row
            doc_id_row = store._conn.execute(
                "SELECT id FROM documents WHERE model_type = 'documentation'"
            ).fetchone()
            fts_row = store._conn.execute(
                "SELECT entity_type, description, model_type "
                "FROM fts_index WHERE entity_type = 'documentation' "
                "AND entity_id = ?",
                (str(doc_id_row["id"]),),
            ).fetchone()
            assert fts_row is not None, "No documentation row in fts_index"
            assert fts_row["entity_type"] == "documentation"
            assert fts_row["description"] == content
            assert fts_row["model_type"] == "documentation"
        finally:
            store.close()


# ---------------------------------------------------------------------------
# Unit Tests for search_documentation() (Task 4.1)
# ---------------------------------------------------------------------------


class TestSearchDocumentation:
    """Unit tests for OscalStore.search_documentation().

    Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.5, 2.6
    """

    @pytest.fixture
    def store_with_docs(self, tmp_path):
        """Create a store with indexed markdown documentation files."""
        db_path = str(tmp_path / "test.db")
        doc_dir = tmp_path / "docs"
        doc_dir.mkdir()

        # Create several markdown files with known content
        (doc_dir / "oscal-overview.md").write_text(
            "# OSCAL Overview\n\nOSCAL is a framework for security compliance.\n"
            "It provides machine-readable formats for security controls.",
            encoding="utf-8",
        )
        (doc_dir / "getting-started.md").write_text(
            "# Getting Started with OSCAL\n\nThis guide helps you get started.\n"
            "Learn about catalogs, profiles, and component definitions.",
            encoding="utf-8",
        )
        (doc_dir / "component-definitions.md").write_text(
            "# Component Definitions\n\nComponent definitions describe security "
            "capabilities.\nThey map controls to implementations.",
            encoding="utf-8",
        )

        store = OscalStore(db_path=db_path, seed_from_bundled=False)
        store.scan_directory(doc_dir)
        yield store
        store.close()

    def test_empty_query_returns_empty_response(self, store_with_docs):
        """Empty/whitespace queries return empty page response.

        Validates: Requirement 2.4
        """
        result = store_with_docs.search_documentation("")
        assert result["items"] == []
        assert result["total"] == 0
        assert result["hasMore"] is False

        result_ws = store_with_docs.search_documentation("   ")
        assert result_ws["items"] == []
        assert result_ws["total"] == 0

    def test_search_returns_matching_results(self, store_with_docs):
        """Search with a valid query returns matching documentation.

        Validates: Requirements 2.1, 2.2
        """
        result = store_with_docs.search_documentation("OSCAL")
        assert result["total"] > 0
        assert len(result["items"]) > 0

    def test_result_item_structure(self, store_with_docs):
        """Each result item is exactly docId, title, and snippet (no ``source``).

        Validates: search-fetch-pairs Requirements 3.3, 10.3
        """
        result = store_with_docs.search_documentation("OSCAL")
        assert result["items"]
        for item in result["items"]:
            assert list(item) == ["docId", "title", "snippet", "author"]
            assert isinstance(item["docId"], str)
            assert isinstance(item["title"], str)
            assert isinstance(item["snippet"], str)

    def test_snippet_max_200_chars(self, store_with_docs):
        """Snippets are at most 200 characters.

        Validates: Requirement 2.3
        """
        result = store_with_docs.search_documentation("OSCAL")
        for item in result["items"]:
            assert len(item["snippet"]) <= 200

    def test_page_response_structure(self, store_with_docs):
        """Response has items, total, offset, limit, hasMore keys.

        Validates: Requirement 2.6
        """
        result = store_with_docs.search_documentation("OSCAL")
        assert "items" in result
        assert "total" in result
        assert "offset" in result
        assert "limit" in result
        assert "hasMore" in result
        assert isinstance(result["items"], list)
        assert isinstance(result["total"], int)
        assert isinstance(result["offset"], int)
        assert isinstance(result["limit"], int)
        assert isinstance(result["hasMore"], bool)

    def test_pagination_offset_and_limit(self, store_with_docs):
        """Offset and limit control pagination correctly.

        Validates: Requirement 2.6
        """
        result_all = store_with_docs.search_documentation("OSCAL", offset=0, limit=100)
        total = result_all["total"]

        if total > 1:
            result_page = store_with_docs.search_documentation("OSCAL", offset=0, limit=1)
            assert len(result_page["items"]) == 1
            assert result_page["hasMore"] is True

            result_offset = store_with_docs.search_documentation("OSCAL", offset=total, limit=10)
            assert len(result_offset["items"]) == 0
            assert result_offset["hasMore"] is False

    def test_limit_not_capped(self, store_with_docs):
        """The store has no internal limit cap; the tool validates ``limit``.

        Validates: search-fetch-pairs design section 6
        """
        result = store_with_docs.search_documentation("OSCAL", limit=200)
        assert result["limit"] == 200

    def test_fts5_fallback_to_like_on_bad_syntax(self, store_with_docs):
        """Invalid FTS5 syntax falls back to LIKE search.

        Validates: Requirement 2.5
        """
        # FTS5 syntax like unbalanced quotes should trigger OperationalError
        result = store_with_docs.search_documentation('"unclosed quote')
        # Should not raise — falls back to LIKE
        assert "items" in result
        assert "total" in result

    def test_doc_id_resolves_to_documentation(self, store_with_docs):
        """Each hit's docId is a stored Doc_ID that get_documentation resolves.

        Validates: search-fetch-pairs Requirements 10.3, 12.4
        """
        result = store_with_docs.search_documentation("OSCAL")
        assert result["items"]
        for item in result["items"]:
            doc = store_with_docs.get_documentation(item["docId"])
            assert doc is not None
            assert doc.title == item["title"]

    def test_only_documentation_results(self, tmp_path):
        """search_documentation only returns documentation, not OSCAL models.

        Validates: Requirement 2.1
        """
        db_path = str(tmp_path / "mixed.db")
        doc_dir = tmp_path / "mixed"
        doc_dir.mkdir()

        # Create a markdown doc
        (doc_dir / "test-doc.md").write_text(
            "# Security Controls\n\nThis document describes security controls.",
            encoding="utf-8",
        )

        store = OscalStore(db_path=db_path, seed_from_bundled=False)
        try:
            store.scan_directory(doc_dir)

            # Manually insert a non-documentation FTS entry to simulate OSCAL model
            store._conn.execute(
                """
                INSERT INTO fts_index
                    (entity_type, entity_id, title, description, model_type)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    "document",
                    "999",
                    "Security Controls Catalog",
                    "A catalog of security controls for testing",
                    "catalog",
                ),
            )
            store._conn.commit()

            # Search should only return documentation entries
            result = store.search_documentation("security")
            assert [i["title"] for i in result["items"]] == ["Security Controls"]
            assert result["total"] == 1
        finally:
            store.close()


class TestSearchDocumentationRankingAndFetch:
    """search_documentation ranking, Origin scope, snippets, and get_documentation.

    Validates: search-fetch-pairs Requirements 3.3, 8.1, 8.5, 8.6, 10.3, 11.2, 11.7,
    12.4, 12.6
    """

    BUNDLED_TEXT = "# Profile Resolution\n\nHow profile resolution works.\nSecond line.\n"
    USER_TEXT = "# Profile Guide\n\nWriting a profile by hand.\n"
    TITLE_ONLY_TEXT = "# Back-Matter Notes\n\n" + "x " * 200

    @pytest.fixture
    def two_origin_store(self, tmp_path):
        """A store with one bundled and two user documentation files."""
        bundled_dir = tmp_path / "bundled"
        user_dir = tmp_path / "user"
        bundled_dir.mkdir()
        user_dir.mkdir()
        (bundled_dir / "resolution.md").write_text(self.BUNDLED_TEXT, encoding="utf-8")
        (user_dir / "guide.md").write_text(self.USER_TEXT, encoding="utf-8")
        (user_dir / "notes.md").write_text(self.TITLE_ONLY_TEXT, encoding="utf-8")
        store = OscalStore(db_path=str(tmp_path / "t.db"), seed_from_bundled=False)
        store.scan_directory(bundled_dir, origin="bundled")
        store.scan_directory(user_dir, origin="user")
        yield store
        store.close()

    def test_all_terms_first_then_any_term(self, two_origin_store):
        result = two_origin_store.search_documentation("profile resolution")
        assert [i["title"] for i in result["items"]] == ["Profile Resolution", "Profile Guide"]
        assert result["total"] == 2

    def test_stop_words_dropped(self, two_origin_store):
        long_q = two_origin_store.search_documentation("how does profile resolution work")
        short_q = two_origin_store.search_documentation("profile resolution")
        short_ids = {i["docId"] for i in short_q["items"]}
        assert short_ids <= {i["docId"] for i in long_q["items"]}

    def test_origins_filter(self, two_origin_store):
        user_only = two_origin_store.search_documentation("profile", origins=("user",))
        assert [i["title"] for i in user_only["items"]] == ["Profile Guide"]
        bundled_only = two_origin_store.search_documentation("profile", origins=("bundled",))
        assert [i["title"] for i in bundled_only["items"]] == ["Profile Resolution"]
        assert two_origin_store.search_documentation("profile", origins=())["total"] == 0

    def test_hyphenated_title_only_match_snippet_is_description_start(self, two_origin_store):
        result = two_origin_store.search_documentation("back-matter")
        assert result["total"] == 1
        snippet = result["items"][0]["snippet"]
        assert 0 < len(snippet) <= 200
        assert "x" in snippet

    def test_fts_syntax_is_literal(self, two_origin_store):
        result = two_origin_store.search_documentation('"profile* AND (resolution')
        assert result["items"][0]["title"] == "Profile Resolution"

    def test_like_fallback_has_same_shape(self, two_origin_store, caplog):
        original = two_origin_store._doc_fts_search

        def failing(*args, **kwargs):
            raise sqlite3.OperationalError("simulated")

        two_origin_store._doc_fts_search = failing
        try:
            with caplog.at_level(logging.WARNING):
                result = two_origin_store.search_documentation("profile resolution")
        finally:
            two_origin_store._doc_fts_search = original
        assert [i["title"] for i in result["items"]] == ["Profile Resolution", "Profile Guide"]
        for item in result["items"]:
            assert list(item) == ["docId", "title", "snippet", "author"]
            assert len(item["snippet"]) <= 200
        assert "profile resolution" in result["items"][0]["snippet"].lower()
        assert any("falling back to LIKE" in m for m in caplog.messages)

    def test_get_documentation_returns_verbatim_lines(self, two_origin_store):
        hit = two_origin_store.search_documentation("resolution")["items"][0]
        doc = two_origin_store.get_documentation(hit["docId"])
        assert doc is not None
        assert doc.doc_id == hit["docId"]
        assert doc.title == "Profile Resolution"
        assert "".join(doc.lines) == self.BUNDLED_TEXT
        assert doc.lines == tuple(self.BUNDLED_TEXT.splitlines(keepends=True))

    def test_get_documentation_unknown_and_oscal_uuid(self, two_origin_store):
        assert two_origin_store.get_documentation("not-a-doc-id") is None
        store = two_origin_store
        store._conn.execute(
            "INSERT INTO documents (uuid, title, model_type, file_path, file_size, "
            "file_mtime, raw_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("11111111-1111-4111-8111-111111111111", "Cat", "catalog", FAKE_DOC_PATH, 1, 0, "{}"),
        )
        store._conn.commit()
        assert store.get_documentation("11111111-1111-4111-8111-111111111111") is None


# ---------------------------------------------------------------------------
# Property 6: Empty Query Returns Empty Response (Task 4.4)
# ---------------------------------------------------------------------------


class TestEmptyQueryReturnsEmptyResponseProperty:
    """Property 6: Empty Query Returns Empty Response.

    *For any* string composed entirely of whitespace characters (including
    the empty string), ``search_documentation()`` SHALL return a page
    response with ``items`` as an empty list, ``total`` of 0, and
    ``hasMore`` of ``False``.

    **Validates: Requirements 2.4, 3.5**
    """

    @given(query=st.from_regex(r"^\s*$", fullmatch=True))
    @settings(max_examples=100)
    def test_whitespace_only_queries_return_empty(self, query, tmp_path_factory):
        """For any whitespace-only string, search_documentation returns an
        empty page response.

        **Validates: Requirements 2.4, 3.5**
        """
        tmp_path = tmp_path_factory.mktemp("prop6")
        db_path = str(tmp_path / "test.db")
        doc_dir = tmp_path / "docs"
        doc_dir.mkdir()

        # Index a real document so the store is non-empty
        (doc_dir / "sample.md").write_text(
            "# Sample\n\nSome searchable content here.",
            encoding="utf-8",
        )

        store = OscalStore(db_path=db_path, seed_from_bundled=False)
        try:
            store.scan_directory(doc_dir)

            result = store.search_documentation(query)

            assert result["items"] == [], (
                f"Expected empty items for query {query!r}, got {result['items']}"
            )
            assert result["total"] == 0, (
                f"Expected total=0 for query {query!r}, got {result['total']}"
            )
            assert result["hasMore"] is False, (
                f"Expected hasMore=False for query {query!r}, got {result['hasMore']}"
            )
        finally:
            store.close()

    def test_empty_string_returns_empty(self, tmp_path):
        """Explicit test: the empty string '' returns an empty page response.

        **Validates: Requirements 2.4, 3.5**
        """
        db_path = str(tmp_path / "test.db")
        doc_dir = tmp_path / "docs"
        doc_dir.mkdir()

        (doc_dir / "sample.md").write_text(
            "# Sample\n\nSome searchable content here.",
            encoding="utf-8",
        )

        store = OscalStore(db_path=db_path, seed_from_bundled=False)
        try:
            store.scan_directory(doc_dir)

            result = store.search_documentation("")

            assert result["items"] == []
            assert result["total"] == 0
            assert result["offset"] == 0
            assert result["limit"] == 10
            assert result["hasMore"] is False
        finally:
            store.close()


# ---------------------------------------------------------------------------
# Property 5: Search Result Structure
# ---------------------------------------------------------------------------


class TestSearchResultStructureProperty:
    """Feature: local-documentation-search, Property 5: Search result structure.

    *For any* non-empty search query that produces results from
    ``search_documentation()``, each result item SHALL contain exactly a ``"docId"``
    string, a ``"title"`` string, and a ``"snippet"`` string of at most 200
    characters (search-fetch-pairs: no ``"source"`` path).  The response dict SHALL
    contain keys ``"items"``, ``"total"``, ``"offset"``, ``"limit"``, and
    ``"hasMore"``.

    **Validates: Requirements 2.3, 2.6**
    """

    @pytest.mark.slow
    @settings(
        max_examples=100,
        suppress_health_check=[HealthCheck.too_slow],
        deadline=None,
    )
    @given(
        body=st.text(
            alphabet=st.characters(blacklist_categories=["Cs"], blacklist_characters="\r"),
            min_size=0,
            max_size=500,
        ),
    )
    def test_search_result_structure(self, body, tmp_path_factory):
        """Index generated markdown with a known keyword, search, and verify
        every result item has title/snippet/source and the response envelope
        has items/total/offset/limit/hasMore.

        **Validates: Requirements 2.3, 2.6**
        """
        # Prepend a known heading so FTS always finds at least one result
        content = "# OSCAL Documentation\n\n" + body
        tmp_path = tmp_path_factory.mktemp("prop5")
        db_path = str(tmp_path / "test.db")
        doc_dir = tmp_path / "docs"
        doc_dir.mkdir()

        md_file = doc_dir / "searchable.md"
        md_file.write_text(content, encoding="utf-8")

        store = OscalStore(db_path=db_path, seed_from_bundled=False)
        try:
            store.scan_directory(doc_dir)
            result = store.search_documentation("OSCAL")

            # --- Response envelope keys ---
            assert "items" in result
            assert "total" in result
            assert "offset" in result
            assert "limit" in result
            assert "hasMore" in result

            assert isinstance(result["items"], list)
            assert isinstance(result["total"], int)
            assert isinstance(result["offset"], int)
            assert isinstance(result["limit"], int)
            assert isinstance(result["hasMore"], bool)

            # We indexed content containing "OSCAL" so expect ≥1 result
            assert result["total"] >= 1, "Expected at least one result for 'OSCAL' query"

            # --- Per-item structure ---
            for item in result["items"]:
                assert list(item) == ["docId", "title", "snippet", "author"], item

                assert isinstance(item["docId"], str)
                assert isinstance(item["title"], str)
                assert isinstance(item["snippet"], str)

                # Snippet must be ≤200 characters
                assert len(item["snippet"]) <= 200, (
                    f"Snippet exceeds 200 chars: {len(item['snippet'])}"
                )
        finally:
            store.close()


# ---------------------------------------------------------------------------
# Property 4: Documentation Search Scoping (Task 4.2)
# ---------------------------------------------------------------------------


class TestDocumentationSearchScopingProperty:
    """Feature: local-documentation-search, Property 4: Documentation search scoping.

    *For any* OscalStore containing both OSCAL model documents and
    documentation entries, calling ``search_documentation()`` with any query
    string SHALL return only results where ``entity_type`` is
    ``"documentation"`` — no OSCAL model content (catalogs, SSPs, etc.)
    SHALL appear in the results.

    **Validates: Requirements 2.1**
    """

    # OSCAL model types that could appear in fts_index
    _oscal_model_types = [
        "catalog",
        "profile",
        "component-definition",
        "system-security-plan",
        "assessment-plan",
        "assessment-results",
        "plan-of-action-and-milestones",
    ]

    @pytest.mark.slow
    @settings(
        max_examples=100,
        suppress_health_check=[HealthCheck.too_slow],
        deadline=None,
    )
    @given(
        md_body=st.text(
            alphabet=st.characters(blacklist_categories=["Cs"], blacklist_characters="\r"),
            min_size=0,
            max_size=300,
        ),
        oscal_model_type=st.sampled_from(_oscal_model_types),
        num_oscal_entries=st.integers(min_value=1, max_value=5),
    )
    def test_search_returns_only_documentation(
        self, md_body, oscal_model_type, num_oscal_entries, tmp_path_factory
    ):
        """Index markdown docs and inject OSCAL model FTS entries sharing
        the same keyword; verify search_documentation() returns only
        documentation-sourced results.

        **Validates: Requirements 2.1**
        """
        keyword = "compliance"
        tmp_path = tmp_path_factory.mktemp("prop4")
        db_path = str(tmp_path / "test.db")
        doc_dir = tmp_path / "docs"
        doc_dir.mkdir()

        # Create a markdown file containing the keyword so search has results
        md_content = f"# {keyword.title()} Guide\n\n{md_body}\n\n{keyword} details."
        (doc_dir / "guide.md").write_text(md_content, encoding="utf-8")

        store = OscalStore(db_path=db_path, seed_from_bundled=False)
        try:
            store.scan_directory(doc_dir)

            # Inject OSCAL model entries into fts_index with the same keyword
            for i in range(num_oscal_entries):
                store._conn.execute(
                    """
                    INSERT INTO fts_index
                        (entity_type, entity_id, title, description, model_type)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        "document",
                        str(9000 + i),
                        f"OSCAL {keyword.title()} {oscal_model_type} #{i}",
                        f"An {oscal_model_type} about {keyword} controls #{i}",
                        oscal_model_type,
                    ),
                )
            store._conn.commit()

            # Search using the shared keyword
            result = store.search_documentation(keyword)

            # Only the markdown guide is returned; injected OSCAL rows never appear
            guide = store.get_documentation(result["items"][0]["docId"])
            assert guide is not None
            assert result["total"] == 1
            assert [i["docId"] for i in result["items"]] == [guide.doc_id]
        finally:
            store.close()


# ---------------------------------------------------------------------------
# Unit Tests for query_documentation refactor (Task 5.4)
# ---------------------------------------------------------------------------


class TestInitStore:
    """Tests for init_store() setting the module-level singleton.

    Validates: Requirements 3.2, 5.1
    """

    def test_init_store_sets_module_singleton(self, tmp_path):
        """init_store() sets the module-level _store variable."""
        db_path = str(tmp_path / "test.db")
        store = OscalStore(db_path=db_path, seed_from_bundled=False)
        try:
            old_store = query_documentation._store
            query_documentation.init_store(store)
            assert query_documentation._store is store
        finally:
            # Restore original state
            query_documentation._store = old_store
            store.close()

    def test_init_store_replaces_previous(self, tmp_path):
        """Calling init_store() again replaces the previous singleton."""
        db1 = str(tmp_path / "db1.db")
        db2 = str(tmp_path / "db2.db")
        store1 = OscalStore(db_path=db1)
        store2 = OscalStore(db_path=db2)
        try:
            old_store = query_documentation._store
            query_documentation.init_store(store1)
            assert query_documentation._store is store1
            query_documentation.init_store(store2)
            assert query_documentation._store is store2
        finally:
            query_documentation._store = old_store
            store1.close()
            store2.close()


class TestQueryLocalErrorHandling:
    """Tests for query_local() when store is not initialized.

    Validates: Requirements 3.2, 3.3
    """

    def test_query_local_returns_error_when_store_none(self):
        """query_local() returns error dict when _store is None."""
        old_store = query_documentation._store
        try:
            query_documentation._store = None
            result = query_documentation.query_local("some query", 0, 10)
            assert result == {"error": "OscalStore has not been initialized"}
        finally:
            query_documentation._store = old_store

    def test_query_local_delegates_to_search_documentation(self, tmp_path):
        """query_local() delegates to store.search_documentation() when store is set."""
        db_path = str(tmp_path / "test.db")
        doc_dir = tmp_path / "docs"
        doc_dir.mkdir()
        (doc_dir / "test.md").write_text(
            "# Test Doc\n\nSome content about OSCAL.",
            encoding="utf-8",
        )

        store = OscalStore(db_path=db_path, seed_from_bundled=False)
        store.scan_directory(doc_dir)

        old_store = query_documentation._store
        try:
            query_documentation.init_store(store)
            result = query_documentation.query_local("OSCAL", 0, 10)
            assert result["total"] == 1
            (item,) = result["items"]
            assert set(item) == {"docId", "title", "snippet", "author", "version"}
            assert item["title"] == "Test Doc"
        finally:
            query_documentation._store = old_store
            store.close()

    def test_query_local_delegates_with_mock(self):
        """query_local() searches both Origins on the store singleton and budgets the page."""
        mock_store = MagicMock()
        items = [{"docId": "d-1", "title": "T", "snippet": "S"}]
        mock_store.search_documentation.return_value = {
            "items": items,
            "total": 3,
            "offset": 2,
            "limit": 1,
            "hasMore": False,
        }

        old_store = query_documentation._store
        try:
            query_documentation._store = mock_store
            result = query_documentation.query_local("test query", 2, 1)
            mock_store.search_documentation.assert_called_once_with("test query", 2, 1)
            assert result == {
                "items": items,
                "total": 3,
                "offset": 2,
                "limit": 1,
                "hasMore": False,
            }
        finally:
            query_documentation._store = old_store


class TestQueryOscalDocumentationRouting:
    """Tests for query_oscal_documentation() routing logic.

    Validates: Requirements 4.2, 4.3, 4.4, 4.5, 4.6
    """

    def test_kb_path_when_knowledge_base_id_set(self):
        """When knowledge_base_id is set, query_kb() is called.

        Validates: Requirement 4.2
        """
        with (
            patch.object(query_documentation, "config") as mock_config,
            patch.object(query_documentation, "query_kb") as mock_kb,
            patch.object(query_documentation, "_store", None),
        ):
            mock_config.knowledge_base_id = "my-kb-id"
            mock_kb.return_value = [{"title": "KB", "snippet": "passage"}]

            fn = query_documentation.query_oscal_documentation
            result = fn(query="test query", ctx=None)

            mock_kb.assert_called_once_with("test query")
            assert result["items"] == [{"title": "KB", "snippet": "passage"}]
            assert result["total"] == 1

    def test_local_path_when_knowledge_base_id_not_set(self):
        """When knowledge_base_id is not set, query_local() is called.

        Validates: Requirement 4.3
        """
        with (
            patch.object(query_documentation, "config") as mock_config,
            patch.object(query_documentation, "query_local") as mock_local,
        ):
            mock_config.knowledge_base_id = ""
            mock_local.return_value = {"items": [], "total": 0}

            fn = query_documentation.query_oscal_documentation
            result = fn(query="test query", ctx=None)

            mock_local.assert_called_once_with("test query", 0, 10)
            assert result == {"items": [], "total": 0}

    def test_kb_failure_falls_back_to_local(self):
        """When query_kb() raises, falls back to query_local().

        Validates: Requirement 4.4
        """
        with (
            patch.object(query_documentation, "config") as mock_config,
            patch.object(query_documentation, "query_kb", side_effect=RuntimeError("KB down")),
            patch.object(query_documentation, "query_local") as mock_local,
        ):
            mock_config.knowledge_base_id = "my-kb-id"
            mock_local.return_value = {"items": [{"title": "Fallback"}], "total": 1}

            fn = query_documentation.query_oscal_documentation
            result = fn(query="test query", ctx=None)

            mock_local.assert_called_once_with("test query", 0, 10)
            assert result["items"][0]["title"] == "Fallback"

    def test_local_path_when_kb_id_empty_string(self):
        """Empty string knowledge_base_id uses local path.

        Validates: Requirement 4.3
        """
        with (
            patch.object(query_documentation, "config") as mock_config,
            patch.object(query_documentation, "query_kb") as mock_kb,
            patch.object(query_documentation, "query_local") as mock_local,
        ):
            # "" is the Config default when OSCAL_KB_ID is unset; it must not reach Bedrock (#14)
            mock_config.knowledge_base_id = ""
            mock_local.return_value = {"items": [], "total": 0}

            fn = query_documentation.query_oscal_documentation
            fn(query="hello", ctx=None)

            mock_local.assert_called_once()
            mock_kb.assert_not_called()


class TestSearchPathLogging:
    """Tests for logging of search path selection.

    Validates: Requirement 4.5
    """

    def test_logs_kb_path_when_kb_id_set(self, caplog):
        """Logs 'Knowledge Base search path' when KB ID is configured.

        Validates: Requirement 4.5
        """
        with (
            patch.object(query_documentation, "config") as mock_config,
            patch.object(query_documentation, "query_kb") as mock_kb,
        ):
            mock_config.knowledge_base_id = "kb-123"
            mock_kb.return_value = []

            with caplog.at_level(
                logging.INFO, logger="mcp_server_for_oscal.tools.query_documentation"
            ):
                fn = query_documentation.query_oscal_documentation
                fn(query="test", ctx=None)

            assert any("Knowledge Base" in msg for msg in caplog.messages)

    def test_logs_local_path_when_kb_id_not_set(self, caplog):
        """Logs 'local documentation search path' when KB ID is not configured.

        Validates: Requirement 4.5
        """
        with (
            patch.object(query_documentation, "config") as mock_config,
            patch.object(query_documentation, "query_local") as mock_local,
        ):
            mock_config.knowledge_base_id = ""
            mock_local.return_value = {"items": [], "total": 0}

            with caplog.at_level(
                logging.INFO, logger="mcp_server_for_oscal.tools.query_documentation"
            ):
                fn = query_documentation.query_oscal_documentation
                fn(query="test", ctx=None)

            assert any("local" in msg.lower() for msg in caplog.messages)
            assert not any("Knowledge Base" in msg for msg in caplog.messages)
            assert not any(r.levelno == logging.WARNING for r in caplog.records)

    def test_logs_fallback_on_kb_failure(self, caplog):
        """Logs fallback warning when KB query fails.

        Validates: Requirements 4.4, 4.5
        """
        with (
            patch.object(query_documentation, "config") as mock_config,
            patch.object(query_documentation, "query_kb", side_effect=RuntimeError("fail")),
            patch.object(query_documentation, "query_local") as mock_local,
        ):
            mock_config.knowledge_base_id = "kb-123"
            mock_local.return_value = {"items": [], "total": 0}

            with caplog.at_level(
                logging.WARNING, logger="mcp_server_for_oscal.tools.query_documentation"
            ):
                fn = query_documentation.query_oscal_documentation
                fn(query="test", ctx=None)

            assert any(
                "falling back" in msg.lower() or "failed" in msg.lower() for msg in caplog.messages
            )


class TestUnconditionalToolRegistration:
    """Test that query_oscal_documentation is always in the tool list.

    Validates: Requirement 4.1
    """

    def test_tool_present_without_kb_id(self):
        """query_oscal_documentation is in get_tool_list() even without KB ID."""
        from mcp_server_for_oscal.tools import get_tool_list

        with patch("mcp_server_for_oscal.config.config") as mock_config:
            mock_config.knowledge_base_id = ""
            tools = get_tool_list()
            tool_names = {t.__name__ for t in tools}
            assert "query_oscal_documentation" in tool_names

    def test_tool_present_with_kb_id(self):
        """query_oscal_documentation is in get_tool_list() when KB ID is set."""
        from mcp_server_for_oscal.tools import get_tool_list

        with patch("mcp_server_for_oscal.config.config") as mock_config:
            mock_config.knowledge_base_id = "some-kb-id"
            tools = get_tool_list()
            tool_names = {t.__name__ for t in tools}
            assert "query_oscal_documentation" in tool_names


# ---------------------------------------------------------------------------
# Property 1: Bug Condition - Blank KB ID routes to local search without AWS (#14)
# ---------------------------------------------------------------------------

_LOCAL_RESULT = {"items": [], "total": 0, "offset": 0, "limit": 10, "hasMore": False}

# Characters str.strip() removes are Unicode whitespace (Zs plus some Cc); the
# filter drops the few Cc characters (e.g. "\x00") that are not whitespace.
_blank_kb_id = st.text(alphabet=st.characters(categories=["Zs", "Cc"])).filter(
    lambda s: not s.strip()
)


class TestBlankKbIdRouting:
    """Property 1: Bug Condition - Blank KB ID routes to local search without AWS.

    *For any* KB ID that is ``""`` or whitespace-only, and any query and context,
    ``query_oscal_documentation`` SHALL return ``query_local(query, offset, limit)``
    (or an empty page without searching when the query is blank), SHALL NOT
    call ``query_kb``, construct a boto3 ``Session``, or call
    ``try_notify_client_error``, and SHALL log only the local-path message.

    **Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.5**
    """

    def test_empty_kb_id_routes_to_local(self):
        """An empty KB ID (the runtime default) uses the local path.

        **Validates: Requirements 2.1**
        """
        with (
            patch.object(query_documentation, "config") as mock_config,
            patch.object(query_documentation, "query_kb") as mock_kb,
            patch.object(query_documentation, "query_local") as mock_local,
        ):
            mock_config.knowledge_base_id = ""
            mock_local.return_value = _LOCAL_RESULT

            result = query_documentation.query_oscal_documentation(query="test query", ctx=None)

            mock_kb.assert_not_called()
            mock_local.assert_called_once_with("test query", 0, 10)
            assert result == _LOCAL_RESULT

    @pytest.mark.parametrize(
        "kb_id",
        [" ", "\t", "\n", " \t\r\n ", "\u00a0", "\u2003"],
        ids=["space", "tab", "newline", "mixed", "nbsp", "em-space"],
    )
    def test_whitespace_kb_id_routes_to_local(self, kb_id):
        """A whitespace-only KB ID is treated as unset.

        **Validates: Requirements 2.5**
        """
        with (
            patch.object(query_documentation, "config") as mock_config,
            patch.object(query_documentation, "query_kb") as mock_kb,
            patch.object(query_documentation, "query_local") as mock_local,
        ):
            mock_config.knowledge_base_id = kb_id
            mock_local.return_value = _LOCAL_RESULT

            result = query_documentation.query_oscal_documentation(query="test query", ctx=None)

            mock_kb.assert_not_called()
            mock_local.assert_called_once_with("test query", 0, 10)
            assert result == _LOCAL_RESULT

    def test_empty_kb_id_makes_no_aws_call_and_no_client_notification(self):
        """With the real query_kb, a blank KB ID creates no Session and sends no error.

        **Validates: Requirements 2.2, 2.4**
        """
        ctx = MagicMock()
        with (
            patch.object(query_documentation, "config") as mock_config,
            patch.object(query_documentation, "Session") as mock_session,
            patch.object(query_documentation, "try_notify_client_error") as mock_notify,
            patch.object(query_documentation, "query_local") as mock_local,
        ):
            mock_config.knowledge_base_id = ""
            mock_config.aws_profile = None
            mock_local.return_value = _LOCAL_RESULT

            result = query_documentation.query_oscal_documentation(query="test query", ctx=ctx)

            mock_session.assert_not_called()
            mock_notify.assert_not_called()
            mock_local.assert_called_once_with("test query", 0, 10)
            assert result == _LOCAL_RESULT

    def test_empty_kb_id_logs_only_local_path(self, caplog):
        """A blank KB ID logs the local-path message, no KB message, and no warning.

        **Validates: Requirements 2.3**
        """
        with (
            patch.object(query_documentation, "config") as mock_config,
            patch.object(query_documentation, "Session"),
            patch.object(query_documentation, "try_notify_client_error"),
            patch.object(query_documentation, "query_local") as mock_local,
        ):
            mock_config.knowledge_base_id = ""
            mock_config.aws_profile = None
            mock_local.return_value = _LOCAL_RESULT

            with caplog.at_level(
                logging.INFO, logger="mcp_server_for_oscal.tools.query_documentation"
            ):
                query_documentation.query_oscal_documentation(query="test", ctx=None)

            assert any("local documentation search path" in msg for msg in caplog.messages)
            assert not any("Knowledge Base" in msg for msg in caplog.messages), caplog.messages
            assert not [r for r in caplog.records if r.levelno == logging.WARNING], [
                r.getMessage() for r in caplog.records if r.levelno == logging.WARNING
            ]

    def test_real_config_default_routes_to_local(self):
        """A real Config() with OSCAL_KB_ID unset routes locally with no AWS call.

        **Validates: Requirements 2.1, 2.2**
        """
        with patch.dict(os.environ, {"PYTHON_DOTENV_DISABLED": "1"}, clear=True):
            cfg = Config()
        assert cfg.knowledge_base_id == ""
        cfg.update_from_args(knowledge_base_id=None)
        assert cfg.knowledge_base_id == ""
        cfg.update_from_args(knowledge_base_id="")
        assert cfg.knowledge_base_id == ""

        with (
            patch.object(query_documentation, "config", cfg),
            patch.object(query_documentation, "Session") as mock_session,
            patch.object(query_documentation, "try_notify_client_error") as mock_notify,
            patch.object(query_documentation, "query_local") as mock_local,
        ):
            mock_local.return_value = _LOCAL_RESULT

            result = query_documentation.query_oscal_documentation(query="test query", ctx=None)

            mock_session.assert_not_called()
            mock_notify.assert_not_called()
            mock_local.assert_called_once_with("test query", 0, 10)
            assert result == _LOCAL_RESULT

    @given(kb_id=_blank_kb_id, query=st.text())
    @settings(deadline=None)
    def test_blank_kb_id_property(self, kb_id, query):
        """For any blank KB ID and any query, routing goes to query_local only.

        **Validates: Requirements 2.1, 2.2, 2.5**
        """
        with (
            patch.object(query_documentation, "config") as mock_config,
            patch.object(query_documentation, "query_kb") as mock_kb,
            patch.object(query_documentation, "Session") as mock_session,
            patch.object(query_documentation, "query_local") as mock_local,
        ):
            mock_config.knowledge_base_id = kb_id
            mock_local.return_value = _LOCAL_RESULT

            result = query_documentation.query_oscal_documentation(query=query, ctx=None)

            mock_kb.assert_not_called()
            mock_session.assert_not_called()
            if query.strip():
                mock_local.assert_called_once_with(query, 0, 10)
                assert result == _LOCAL_RESULT
            else:
                # Requirement 10.7: a blank query returns an empty page without searching.
                mock_local.assert_not_called()
                assert result["items"] == []
                assert result["total"] == 0


# ---------------------------------------------------------------------------
# Property 2: Preservation - Non-blank KB ID keeps the Knowledge Base path (#14)
# ---------------------------------------------------------------------------

# Any KB ID with at least one non-whitespace character, including surrounding
# whitespace and arbitrary Unicode.
_non_blank_kb_id = st.text(min_size=1).filter(lambda s: s.strip())

# Empty Bedrock RetrieveResponse and the page query_oscal_documentation builds from it.
_KB_RESULT: dict[str, list[Any]] = {"retrievalResults": []}
_EMPTY_KB_PAGE = {"items": [], "total": 0, "offset": 0, "limit": 0, "hasMore": False}

# Bedrock retrieve kwargs besides knowledgeBaseId and retrievalQuery (design D5).
_RETRIEVAL_CONFIGURATION = {
    "vectorSearchConfiguration": {"numberOfResults": query_documentation.KB_MAX_RESULTS}
}


class TestNonBlankKbIdPreservation:
    """Property 2: Preservation - Non-blank KB ID keeps the Knowledge Base path.

    *For any* KB ID with at least one non-whitespace character and any non-blank query,
    ``query_oscal_documentation`` SHALL call ``query_kb``, pass the configured ID to
    Bedrock ``retrieve`` unchanged, log the Knowledge Base path message with the ID,
    and on a Bedrock error warn and return ``query_local`` results.

    **Validates: Requirements 3.1, 3.2, 3.3**
    """

    @given(kb_id=_non_blank_kb_id, query=st.text().filter(str.strip))
    @settings(deadline=None)
    def test_non_blank_kb_id_routes_to_kb_property(self, kb_id, query):
        """For any non-blank KB ID, query_kb is called and its items returned.

        **Validates: Requirements 3.1**
        """
        ctx = MagicMock()
        with (
            patch.object(query_documentation, "config") as mock_config,
            patch.object(query_documentation, "query_kb") as mock_kb,
            patch.object(query_documentation, "query_local") as mock_local,
            patch.object(query_documentation, "_store", None),
        ):
            mock_config.knowledge_base_id = kb_id
            mock_kb.return_value = []

            result = query_documentation.query_oscal_documentation(query=query, ctx=ctx)

            mock_kb.assert_called_once_with(query)
            mock_local.assert_not_called()
            assert result == _EMPTY_KB_PAGE

    @given(kb_id=_non_blank_kb_id)
    @settings(deadline=None)
    def test_non_blank_kb_id_passed_to_retrieve_unchanged_property(self, kb_id):
        """For any non-blank KB ID, Bedrock retrieve receives exactly that string.

        **Validates: Requirements 3.1**
        """
        with (
            patch.object(query_documentation, "config") as mock_config,
            patch.object(query_documentation, "Session") as mock_session,
            patch.object(query_documentation, "query_local") as mock_local,
            patch.object(query_documentation, "_store", None),
        ):
            mock_config.knowledge_base_id = kb_id
            mock_config.aws_profile = None
            retrieve = mock_session.return_value.client.return_value.retrieve
            retrieve.return_value = _KB_RESULT

            result = query_documentation.query_oscal_documentation(query="test", ctx=None)

            mock_session.assert_called_once_with()
            mock_session.return_value.client.assert_called_once_with("bedrock-agent-runtime")
            retrieve.assert_called_once_with(
                knowledgeBaseId=kb_id,
                retrievalQuery={"text": "test"},
                retrievalConfiguration=_RETRIEVAL_CONFIGURATION,
            )
            mock_local.assert_not_called()
            assert result == _EMPTY_KB_PAGE

    def test_kb_id_with_surrounding_whitespace_is_not_trimmed(self):
        """A KB ID with surrounding whitespace reaches retrieve untrimmed.

        **Validates: Requirements 3.1**
        """
        with (
            patch.object(query_documentation, "config") as mock_config,
            patch.object(query_documentation, "Session") as mock_session,
            patch.object(query_documentation, "query_local") as mock_local,
            patch.object(query_documentation, "_store", None),
        ):
            mock_config.knowledge_base_id = " ABCD1234 "
            mock_config.aws_profile = None
            retrieve = mock_session.return_value.client.return_value.retrieve
            retrieve.return_value = _KB_RESULT

            result = query_documentation.query_oscal_documentation(query="test", ctx=None)

            retrieve.assert_called_once_with(
                knowledgeBaseId=" ABCD1234 ",
                retrievalQuery={"text": "test"},
                retrievalConfiguration=_RETRIEVAL_CONFIGURATION,
            )
            mock_local.assert_not_called()
            assert result == _EMPTY_KB_PAGE

    def test_non_blank_kb_id_logs_kb_path_with_id(self, caplog):
        """A non-blank KB ID logs the Knowledge Base path message including the ID.

        **Validates: Requirements 3.3**
        """
        with (
            patch.object(query_documentation, "config") as mock_config,
            patch.object(query_documentation, "query_kb") as mock_kb,
            patch.object(query_documentation, "query_local"),
        ):
            mock_config.knowledge_base_id = "ABCD1234"
            mock_kb.return_value = []

            with caplog.at_level(
                logging.INFO, logger="mcp_server_for_oscal.tools.query_documentation"
            ):
                query_documentation.query_oscal_documentation(query="test", ctx=None)

            assert any(
                r.levelno == logging.INFO
                and "Knowledge Base" in r.getMessage()
                and "ABCD1234" in r.getMessage()
                for r in caplog.records
            ), caplog.messages

    def test_bedrock_failure_warns_and_falls_back(self, caplog):
        """With the real query_kb, a Bedrock error logs a warning with the details,
        sends the client only KB_FAILED_MESSAGE as a warning, and returns query_local
        results.

        **Validates: Requirements 3.2**
        """
        ctx = MagicMock()
        with (
            patch.object(query_documentation, "config") as mock_config,
            patch.object(query_documentation, "Session") as mock_session,
            patch.object(query_documentation, "try_notify_client_error") as mock_notify,
            patch.object(query_documentation, "safe_log_mcp") as mock_log_mcp,
            patch.object(query_documentation, "query_local") as mock_local,
        ):
            mock_config.knowledge_base_id = "ABCD1234"
            mock_config.aws_profile = None
            retrieve = mock_session.return_value.client.return_value.retrieve
            retrieve.side_effect = RuntimeError("bedrock down")
            mock_local.return_value = _LOCAL_RESULT

            with caplog.at_level(
                logging.INFO, logger="mcp_server_for_oscal.tools.query_documentation"
            ):
                result = query_documentation.query_oscal_documentation(query="test", ctx=ctx)

            retrieve.assert_called_once()
            mock_notify.assert_not_called()
            mock_log_mcp.assert_called_once_with(
                query_documentation.KB_FAILED_MESSAGE, ctx, "warning"
            )
            (warning,) = [r for r in caplog.records if r.levelno == logging.WARNING]
            assert warning.getMessage() == "Knowledge Base query failed"
            assert warning.exc_info is not None
            assert "bedrock down" in str(warning.exc_info[1])
            mock_local.assert_called_once_with("test", 0, 10)
            assert result == _LOCAL_RESULT


# ---------------------------------------------------------------------------
# Unit Tests for startup wiring in main.py (Task 6.2)
# ---------------------------------------------------------------------------


class TestStartupWiring:
    """Tests for _init_oscal_store() wiring in main.py.

    Validates: Requirements 5.2, 5.3, 5.4
    """

    def test_init_oscal_store_calls_query_documentation_init_store(self):
        """_init_oscal_store() calls query_documentation.init_store(store).

        Validates: Requirement 5.2
        """
        from mcp_server_for_oscal.main import _init_oscal_store

        mock_store = MagicMock()

        with (
            patch(
                "mcp_server_for_oscal.tools.oscal_store.OscalStore",
                return_value=mock_store,
            ),
            patch("mcp_server_for_oscal.main.config") as mock_config,
            patch("mcp_server_for_oscal.tools.list_oscal_resources.init_store"),
            patch("mcp_server_for_oscal.tools.query_component_definition.init_store"),
            patch("mcp_server_for_oscal.tools.query_oscal_models.init_store"),
            patch("mcp_server_for_oscal.tools.query_documentation.init_store") as mock_doc_init,
        ):
            mock_config.oscal_store_db_path = None
            mock_config.oscal_store_cache_size = 100
            mock_config.component_definitions_dir = "component_definitions"
            mock_config.oscal_documents_dir = None

            _init_oscal_store()

            mock_doc_init.assert_called_once_with(mock_store)

    def test_init_oscal_store_does_not_scan_oscal_docs_directory(self):
        """_init_oscal_store() no longer calls scan_directory() on oscal_docs/.

        oscal_docs/ was moved out of the package to data/ (build-time only).
        The bundled DB already contains all indexed content.

        Validates: Requirement 3.2
        """
        from mcp_server_for_oscal.main import _init_oscal_store

        mock_store = MagicMock()

        with (
            patch(
                "mcp_server_for_oscal.tools.oscal_store.OscalStore",
                return_value=mock_store,
            ),
            patch("mcp_server_for_oscal.main.config") as mock_config,
            patch("mcp_server_for_oscal.tools.list_oscal_resources.init_store"),
            patch("mcp_server_for_oscal.tools.query_component_definition.init_store"),
            patch("mcp_server_for_oscal.tools.query_oscal_models.init_store"),
            patch("mcp_server_for_oscal.tools.query_documentation.init_store"),
        ):
            mock_config.oscal_store_db_path = None
            mock_config.oscal_store_cache_size = 100
            mock_config.component_definitions_dir = "component_definitions"
            mock_config.oscal_documents_dir = None

            _init_oscal_store()

            # Verify scan_directory was NOT called with a path ending in "oscal_docs"
            scan_calls = mock_store.scan_directory.call_args_list
            oscal_docs_scanned = any(
                str(c.args[0]).endswith("oscal_docs") for c in scan_calls if c.args
            )
            assert not oscal_docs_scanned, (
                f"Expected scan_directory NOT to be called with a path ending in "
                f"'oscal_docs', but got calls: {scan_calls}"
            )

    def test_init_oscal_store_failure_leaves_store_none(self):
        """If _init_oscal_store() fails, query_documentation._store stays None.

        Validates: Requirement 5.4
        """
        from mcp_server_for_oscal.main import _init_oscal_store

        old_store = query_documentation._store
        try:
            # Reset _store to None before the test
            query_documentation._store = None

            # Make OscalStore constructor raise so _init_oscal_store fails
            with patch(
                "mcp_server_for_oscal.tools.oscal_store.OscalStore",
                side_effect=RuntimeError("DB init failed"),
            ):
                # Should not raise — it catches and logs
                _init_oscal_store()

            # _store should still be None because init_store was never called
            assert query_documentation._store is None
        finally:
            query_documentation._store = old_store

    def test_init_oscal_store_calls_all_init_stores(self):
        """_init_oscal_store() wires the store into all four modules.

        Validates: Requirements 5.2
        """
        from mcp_server_for_oscal.main import _init_oscal_store

        mock_store = MagicMock()

        with (
            patch(
                "mcp_server_for_oscal.tools.oscal_store.OscalStore",
                return_value=mock_store,
            ),
            patch("mcp_server_for_oscal.main.config") as mock_config,
            patch("mcp_server_for_oscal.tools.list_oscal_resources.init_store") as mock_lr_init,
            patch(
                "mcp_server_for_oscal.tools.query_component_definition.init_store"
            ) as mock_cd_init,
            patch("mcp_server_for_oscal.tools.query_oscal_models.init_store") as mock_models_init,
            patch("mcp_server_for_oscal.tools.query_documentation.init_store") as mock_doc_init,
        ):
            mock_config.oscal_store_db_path = None
            mock_config.oscal_store_cache_size = 100
            mock_config.component_definitions_dir = "component_definitions"
            mock_config.oscal_documents_dir = None

            _init_oscal_store()

            mock_lr_init.assert_called_once_with(mock_store)
            mock_cd_init.assert_called_once_with(mock_store)
            mock_models_init.assert_called_once_with(mock_store)
            mock_doc_init.assert_called_once_with(mock_store)


class TestAboutUserDocumentsLoaded:
    """`about` reports the number of documents loaded from OSCAL_DOCUMENTS_DIR."""

    @staticmethod
    def _about_result(main_module) -> dict:
        server = main_module.build_server()  # fresh instance, never main.mcp
        main_module._setup_tools(server)
        # The server sends compact JSON text (#69)
        return json.loads(server._tool_manager.get_tool("about").fn())

    def _run_init(self, main_module, documents_dir: str, db_path: str) -> None:
        with (
            patch("mcp_server_for_oscal.main.config") as mock_config,
            patch("mcp_server_for_oscal.tools.list_oscal_resources.init_store"),
            patch("mcp_server_for_oscal.tools.query_component_definition.init_store"),
            patch("mcp_server_for_oscal.tools.query_oscal_models.init_store"),
            patch("mcp_server_for_oscal.tools.query_documentation.init_store"),
        ):
            mock_config.oscal_store_db_path = db_path
            mock_config.oscal_store_cache_size = 10
            mock_config.oscal_documents_dir = documents_dir
            main_module._init_oscal_store()

    def test_reports_count_from_documents_dir(self, tmp_path, monkeypatch):
        from mcp_server_for_oscal import main as main_module

        monkeypatch.setattr(main_module, "_user_documents_loaded", 0)
        doc_dir = tmp_path / "docs"
        doc_dir.mkdir()
        (doc_dir / "one.md").write_text("# One\n\nText.", encoding="utf-8")
        (doc_dir / "two.md").write_text("# Two\n\nText.", encoding="utf-8")
        db_path = tmp_path / "store.db"
        sqlite3.connect(db_path).close()  # existing file: no bundled seeding

        self._run_init(main_module, str(doc_dir), str(db_path))

        assert self._about_result(main_module)["user-documents-loaded"] == 2

    def test_reports_zero_when_dir_missing(self, tmp_path, monkeypatch):
        from mcp_server_for_oscal import main as main_module

        monkeypatch.setattr(main_module, "_user_documents_loaded", 5)
        db_path = tmp_path / "store.db"
        sqlite3.connect(db_path).close()

        self._run_init(main_module, str(tmp_path / "missing"), str(db_path))

        assert self._about_result(main_module)["user-documents-loaded"] == 0


# ---------------------------------------------------------------------------
# search-fetch-pairs Property 3 (store part, search_documentation) (Task 11.7)
# ---------------------------------------------------------------------------

# Markdown docs whose text shares tokens with the FTS5-hostile query fragments, so
# many generated queries reach the MATCH with real hits.
_P3_BUNDLED_DOCS = {
    "resolution.md": "# Profile Resolution\n\nHow does profile resolution work?\n",
    "back-matter.md": "# Back-Matter Notes\n\nThe back-matter holds resources: urn:x a/b.\n",
}
_P3_USER_DOCS = {
    "operators.md": '# NOT AND OR NEAR\n\nquote " star * colon : caret ^ {title}\n',
    "controls.md": "# AC-2 Account Management\n\nac-2.1 control-implementation it's here.\n",
}

_P3_ORIGIN_SUBSETS = st.lists(st.sampled_from(ORIGINS), unique=True).map(tuple)
_P3_OFFSETS = st.integers(min_value=0, max_value=5)
_P3_LIMITS = st.integers(min_value=1, max_value=100)


def _doc_like_fallback_forbidden(*_args: object, **_kwargs: object) -> NoReturn:
    """Stand-in for ``OscalStore._doc_like_search``: reaching it means MATCH raised."""
    msg = (
        "search_documentation fell back to LIKE: the normalized FTS5 MATCH raised OperationalError"
    )
    raise AssertionError(msg)


@pytest.fixture(scope="module")
def strict_doc_store(tmp_path_factory: pytest.TempPathFactory) -> Iterator[OscalStore]:
    """A store with documentation of both Origins and the LIKE fallback stubbed out.

    Module-scoped so Hypothesis examples share one store; the stub is an instance
    attribute, so no other store is affected.
    """
    root = tmp_path_factory.mktemp("doc-search-property-3")
    dirs: dict[Origin, dict[str, str]] = {"bundled": _P3_BUNDLED_DOCS, "user": _P3_USER_DOCS}
    store = OscalStore(db_path=str(root / "store.db"), seed_from_bundled=False)
    try:
        for origin, docs in dirs.items():
            doc_dir = root / origin
            doc_dir.mkdir()
            for name, text in docs.items():
                (doc_dir / name).write_text(text, encoding="utf-8")
            assert store.scan_directory(doc_dir, origin=origin) == len(docs)
        store._doc_like_search = _doc_like_fallback_forbidden  # type: ignore[method-assign]
        yield store
    finally:
        store.close()


class TestNormalizedQueryRunsAgainstDocStore:
    """Feature: search-fetch-pairs, Property 3 (store part, search_documentation):
    Query normalization never yields FTS5 syntax.

    **Validates: Requirements 8.1, 8.2, 8.3, 8.8**
    """

    @settings(max_examples=200, deadline=None)
    @given(query_text=_QUERIES, origins=_P3_ORIGIN_SUBSETS, offset=_P3_OFFSETS, limit=_P3_LIMITS)
    def test_search_documentation_never_raises_and_empty_terms_give_empty_page(
        self,
        strict_doc_store: OscalStore,
        query_text: str,
        origins: tuple[str, ...],
        offset: int,
        limit: int,
    ) -> None:
        # Raises AssertionError via the stub if the MATCH raised OperationalError (8.1-8.3).
        page = strict_doc_store.search_documentation(
            query_text,
            offset,
            limit,
            origins=origins,  # type: ignore[arg-type]
        )

        assert isinstance(page["items"], list)
        assert page["total"] >= 0
        if not normalize_query(query_text):
            # Requirement 8.8: no Search_Terms means an empty page with total 0.
            assert page["items"] == []
            assert page["total"] == 0
