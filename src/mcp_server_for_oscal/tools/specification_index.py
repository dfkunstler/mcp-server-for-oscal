"""Index of the bundled NIST profile resolution specification and its tests (#66).

Reads the ``oscal_specifications`` bundle (``bin/update_oscal_specifications.py``): the
specification at the OSCAL release tag, NIST's test bindings (``resolution-testing.xml``),
the spec tests (``spec-tests.json``) and ``requirement-tests/``. Only files listed in the
bundle's ``provenance.json`` with a verified hash are read, each at most
``MAX_FILE_BYTES``, and XML is parsed with ``safe_xml`` (no DTD, no entities).

NIST tests show how NIST reads a requirement. They are evidence of intent, not rules, and
they carry different weight (``EVIDENCE``):

- ``spec-test``: a scenario of ``spec-tests.json``; it checks only its selection
  expressions.
- ``implementation-test``: a test profile that ``resolution-testing.xml`` binds to a
  requirement; NIST's resolver test runs it.
- ``expected-output``: the resolved catalog NIST expects for a test profile. It shows the
  whole result, so it can show more than the requirement that binds it; one that no
  requirement binds shows only the reading of its authors.
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from mcp_server_for_oscal.tools import safe_xml
from mcp_server_for_oscal.tools.fts_query import normalize_query
from mcp_server_for_oscal.tools.provenance import SPECIFICATIONS_DIR, bundle_provenance

if TYPE_CHECKING:
    from collections.abc import Mapping

MAX_FILE_BYTES: Final = 2 * 1024 * 1024
SPEC_DIR: Final = "profile-resolution/"
SPEC_FILE: Final = SPEC_DIR + "profile-resolution-specml.xml"
BINDINGS_FILE: Final = SPEC_DIR + "resolution-testing.xml"
SPEC_TESTS_FILE: Final = SPEC_DIR + "spec-tests.json"
EXPECTED_DIR: Final = SPEC_DIR + "requirement-tests/output-expected/"
CATALOG_DIR: Final = SPEC_DIR + "requirement-tests/catalogs/"
TEST_DIR: Final = SPEC_DIR + "requirement-tests/"
EXPECTED_SUFFIX: Final = "_RESOLVED.xml"

KIND_SPECIFICATION: Final = "specification"
KIND_BINDINGS: Final = "test-bindings"
KIND_SPEC_TESTS: Final = "spec-tests"
KIND_SPEC_TEST: Final = "spec-test"
KIND_IMPLEMENTATION_TEST: Final = "implementation-test"
KIND_EXPECTED_OUTPUT: Final = "expected-output"
KIND_TEST_CATALOG: Final = "test-catalog"

# What each kind of NIST test shows, given with every test a result names.
EVIDENCE: Final[Mapping[str, str]] = MappingProxyType(
    {
        KIND_SPEC_TEST: "Evidence of intent, not a rule: shows only what its selections check.",
        KIND_IMPLEMENTATION_TEST: (
            "Evidence of intent, not a rule: a test profile that NIST binds to this "
            "requirement in resolution-testing.xml."
        ),
        KIND_EXPECTED_OUTPUT: (
            "Evidence of intent, not a rule: the whole catalog NIST expects, so it can show "
            "more than the requirements that bind it."
        ),
    }
)
UNBOUND_EVIDENCE: Final = (
    "No requirement of the specification binds this expected output; it shows only the "
    "reading of its authors."
)


class SpecificationLoadError(ValueError):
    """The bundle cannot be read. The message is client-safe: no filesystem path."""


@dataclass(frozen=True)
class Requirement:
    """One ``req`` of the specification."""

    id: str
    level: str
    statement: str
    section_id: str
    section: tuple[str, ...]
    line: int


@dataclass(frozen=True)
class ImplementationTest:
    """One ``test`` of ``resolution-testing.xml``. ``file`` is None for a planned test."""

    requirement_id: str
    file: str | None
    description: str
    pending: bool
    line: int
    expected_output: str | None


@dataclass(frozen=True)
class SpecTest:
    """One scenario of ``spec-tests.json``."""

    requirement_id: str
    section_id: str
    description: str
    source_profile: str
    expected_catalog: str
    selections: tuple[str, ...]


def read_bounded(directory: Path, rel: str, allowlist: frozenset[str], noun: str) -> bytes:
    """Read the bundle file ``rel`` if it is in ``allowlist``; at most ``MAX_FILE_BYTES``.

    Raises ``SpecificationLoadError`` with a message that names ``rel`` only.
    """
    if rel not in allowlist:
        raise SpecificationLoadError(f"The bundled {noun} file {rel} is not listed")
    try:
        with (directory / rel).open("rb") as f:
            data = f.read(MAX_FILE_BYTES + 1)
    except OSError as err:
        raise SpecificationLoadError(f"The bundled {noun} file {rel} cannot be read") from err
    if len(data) > MAX_FILE_BYTES:
        raise SpecificationLoadError(f"The bundled {noun} file {rel} is too large")
    return data


def _spec_name(path: object) -> str | None:
    """Bundle name of a path relative to the specification folder, or None if unsafe."""
    if not isinstance(path, str) or not path or "\\" in path:
        return None
    pure = PurePosixPath(path)
    if pure.is_absolute() or ".." in pure.parts:
        return None
    return SPEC_DIR + str(pure)


def file_kind(name: str) -> str | None:
    """Return the kind of a bundled specification file, or None for an unknown name."""
    if name == SPEC_FILE:
        return KIND_SPECIFICATION
    if name == BINDINGS_FILE:
        return KIND_BINDINGS
    if name == SPEC_TESTS_FILE:
        return KIND_SPEC_TESTS
    if name.startswith(EXPECTED_DIR):
        return KIND_EXPECTED_OUTPUT
    if name.startswith(CATALOG_DIR):
        return KIND_TEST_CATALOG
    if name.startswith(TEST_DIR) and "/" not in name[len(TEST_DIR) :]:
        return KIND_IMPLEMENTATION_TEST
    return None


def expected_output_name(test_file: str) -> str:
    """The bundle name of the expected output of a test profile: ``<stem>_RESOLVED.xml``."""
    return EXPECTED_DIR + PurePosixPath(test_file).stem + EXPECTED_SUFFIX


class SpecificationIndex:
    """Requirements, test bindings, and spec tests of the specification bundle."""

    def __init__(
        self,
        root: Path,
        allowlist: frozenset[str],
        requirements: tuple[Requirement, ...],
        implementation_tests: tuple[ImplementationTest, ...],
        spec_tests: tuple[SpecTest, ...],
    ) -> None:
        self._root = root
        self._allowlist = allowlist
        self._requirements = {r.id: r for r in requirements}
        self._impl: dict[str, list[ImplementationTest]] = {}
        for t in implementation_tests:
            self._impl.setdefault(t.requirement_id, []).append(t)
        self._spec: dict[str, list[SpecTest]] = {}
        for s in spec_tests:
            self._spec.setdefault(s.requirement_id, []).append(s)
        # Requirement ids that bind each test profile and its expected output.
        self._bindings: dict[str, list[str]] = {}
        for t in implementation_tests:
            for name in (t.file, t.expected_output):
                if name is not None:
                    ids = self._bindings.setdefault(name, [])
                    if t.requirement_id not in ids:
                        ids.append(t.requirement_id)
        self._lines: dict[str, tuple[str, ...]] = {}
        self._lines_lock = threading.Lock()

    @classmethod
    def load(cls, root: Path, allowlist: frozenset[str]) -> SpecificationIndex:
        """Parse the specification, the test bindings, and the spec tests under ``root``."""

        def read(rel: str) -> bytes:
            return read_bounded(root, rel, allowlist, "specification")

        try:
            spec = safe_xml.parse(read(SPEC_FILE))
            bindings = safe_xml.parse(read(BINDINGS_FILE))
        except safe_xml.XmlRefused as err:
            raise SpecificationLoadError(f"The bundled specification is unreadable: {err}") from err
        try:
            scenarios = json.loads(read(SPEC_TESTS_FILE))
        except ValueError as err:
            raise SpecificationLoadError("The bundled spec-tests.json is not JSON") from err
        requirements = _requirements(spec)
        return cls(
            root,
            allowlist,
            requirements,
            _implementation_tests(bindings, allowlist),
            _spec_tests(scenarios),
        )

    # -- requirements ------------------------------------------------------------------

    def requirement(self, requirement_id: str) -> Requirement | None:
        return self._requirements.get(requirement_id)

    def requirement_ids(self) -> tuple[str, ...]:
        return tuple(self._requirements)

    def implementation_tests(self, requirement_id: str) -> tuple[ImplementationTest, ...]:
        return tuple(self._impl.get(requirement_id, ()))

    def spec_tests(self, requirement_id: str) -> tuple[SpecTest, ...]:
        return tuple(self._spec.get(requirement_id, ()))

    def bound_requirements(self, name: str) -> tuple[str, ...]:
        """Requirement ids that ``resolution-testing.xml`` binds to a test file."""
        return tuple(self._bindings.get(name, ()))

    def search(self, query: str) -> list[Requirement]:
        """Return the requirements that match ``query``, best first.

        A requirement matches when a search term equals its id, or when every search term
        occurs, case-insensitively, in its id, section headings, or statement. Exact id
        matches come first; the rest are ordered by the number of terms in the id (most
        first), then document order.
        """
        terms = [t.casefold() for t in normalize_query(query)]
        if not terms:
            return []
        exact: list[Requirement] = []
        partial: list[tuple[int, int, Requirement]] = []
        for position, req in enumerate(self._requirements.values()):
            req_id = req.id.casefold()
            if req_id in terms:
                exact.append(req)
                continue
            haystack = " ".join((req.id, *req.section, req.statement)).casefold()
            if all(term in haystack for term in terms):
                partial.append((-sum(term in req_id for term in terms), position, req))
        partial.sort(key=lambda entry: entry[:2])
        return exact + [req for _, _, req in partial]

    def mentions(self, term: str) -> list[Requirement]:
        """Return the requirements whose id or statement contains ``term`` as a whole word.

        The match ignores case. A word ends at a character that is not a letter, a digit, or a
        hyphen, so ``uri`` does not match ``security`` or the id ``req-uri-resolve``, and the
        term ``req-merge-flat`` matches that id. The requirements are in document order. Unlike
        ``search``, a term never matches inside another word.
        """
        words = term.strip()
        if not words:
            return []
        pattern = re.compile(rf"(?<![^\W_])(?<!-){re.escape(words)}(?![^\W_])(?!-)", re.IGNORECASE)
        return [
            req
            for req in self._requirements.values()
            if pattern.search(req.id) or pattern.search(req.statement)
        ]

    # -- files -------------------------------------------------------------------------

    def source_files(self) -> tuple[str, ...]:
        """Bundle names of every file a caller may read, sorted."""
        return tuple(sorted(n for n in self._allowlist if file_kind(n) is not None))

    def source_lines(self, name: str) -> tuple[str, ...]:
        """The lines of a bundled file, line endings kept (cached)."""
        with self._lines_lock:
            cached = self._lines.get(name)
            if cached is None:
                data = read_bounded(self._root, name, self._allowlist, "specification")
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError as err:
                    msg = f"The bundled specification file {name} is not UTF-8"
                    raise SpecificationLoadError(msg) from err
                cached = tuple(text.splitlines(keepends=True))
                self._lines[name] = cached
        return cached


def _requirements(spec: safe_xml.Element) -> tuple[Requirement, ...]:
    """Every ``req`` with an ``id``, in document order, with its section headings."""
    found: list[Requirement] = []

    def walk(element: safe_xml.Element, section_id: str, heads: tuple[str, ...]) -> None:
        for child in element.elements():
            if child.name == "section":
                head = child.first("head")
                walk(
                    child,
                    child.attrs.get("id", section_id),
                    (*heads, head.text()) if head is not None else heads,
                )
            elif child.name == "req" and child.attrs.get("id"):
                found.append(
                    Requirement(
                        id=child.attrs["id"],
                        level=child.attrs.get("level", ""),
                        statement=child.text(),
                        section_id=section_id,
                        section=heads,
                        line=child.line,
                    )
                )
            else:
                walk(child, section_id, heads)

    walk(spec, "", ())
    return tuple(found)


def _implementation_tests(
    bindings: safe_xml.Element, allowlist: frozenset[str]
) -> tuple[ImplementationTest, ...]:
    tests: list[ImplementationTest] = []
    for requirement in bindings.descendants("requirement"):
        req_id = requirement.attrs.get("id")
        if not req_id:
            continue
        for test in requirement.elements("test"):
            name = _spec_name(test.attrs.get("file"))
            file = name if name in allowlist else None
            expected = expected_output_name(file) if file is not None else None
            tests.append(
                ImplementationTest(
                    requirement_id=req_id,
                    file=file,
                    description=test.text(),
                    pending=test.attrs.get("status") == "pending",
                    line=test.line,
                    expected_output=expected if expected in allowlist else None,
                )
            )
    return tuple(tests)


def _spec_tests(scenarios: object) -> tuple[SpecTest, ...]:
    tests: list[SpecTest] = []
    for group in scenarios if isinstance(scenarios, list) else ():
        if not isinstance(group, dict) or not isinstance(group.get("requirement_id"), str):
            continue
        for scenario in group.get("scenarios") or ():
            if not isinstance(scenario, dict):
                continue
            selections = scenario.get("selection_expressions") or ()
            tests.append(
                SpecTest(
                    requirement_id=group["requirement_id"],
                    section_id=str(group.get("section_id", "")),
                    description=str(scenario.get("description", "")),
                    source_profile=_spec_name(scenario.get("source_profile_path")) or "",
                    expected_catalog=_spec_name(scenario.get("expected_catalog_path")) or "",
                    selections=tuple(s for s in selections if isinstance(s, str)),
                )
            )
    return tuple(tests)


_index: SpecificationIndex | None = None
_lock = threading.Lock()


def get_specification_index() -> SpecificationIndex:
    """Return the process-wide ``SpecificationIndex``, loading it on first use (thread-safe).

    If loading fails the singleton stays None and the next call retries.
    """
    global _index  # noqa: PLW0603
    idx = _index
    if idx is None:
        with _lock:
            idx = _index
            if idx is None:
                # SPECIFICATIONS_DIR is read from module globals at call time so tests can
                # patch it.
                bundle = bundle_provenance(SPECIFICATIONS_DIR)
                if bundle is None:
                    raise SpecificationLoadError("The bundled specification has no provenance")
                idx = SpecificationIndex.load(SPECIFICATIONS_DIR, frozenset(bundle.files))
                _index = idx
    return idx
