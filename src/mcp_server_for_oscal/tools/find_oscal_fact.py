"""
Tool that runs the "Find OSCAL facts" process of oscal-bindings-specs for one subject (#79).

The process has four steps: fix the release, read the sources in tier order, quote each source,
and compare the sources. The tool does these steps over the NIST sources that the server holds:

* A.1 the Metaschema modules, A.2 the complete JSON Schema, A.3 the datatypes XSD.
* B the standards that an A source names or declares (name and URL only), and the accepted
  findings of class ``restriction`` as notes.
* C the requirements of the profile resolution specification.
* D1 and D2 the NIST tests of those requirements.

Tiers D3, E and F are evidence of intent. The page lists them as not read, each with its URLs
(``evidence-of-intent-not-read``), and names the process with a pinned URL (``process``).

Each subject has a ``decision`` block, a function of its entries and findings only:

* ``cases``: one case for each listed finding, with the class, the process step, the finding key
  and a fixed text. A subject with no listed finding has the case ``no-listed-finding`` of step 4.1,
  with the tier to cite.
* ``supplied``: the work that the result did, each item with its step.
* ``remaining``: the work that only the caller can do, in process order: the sources to read, then
  the evidence of intent, then the decisions.

The tool makes no ruling, does not decide a case, and writes no ledger entry.

All data comes from the indexes of ``metaschema_index``, ``json_schema_index``,
``datatype_index``, ``specification_index`` and ``nist_findings``. A result names a source by
its file name inside a bundle and by line or JSON pointer, never by a filesystem path.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final
from urllib.parse import quote

from mcp.server.mcpserver import Context
from strands import tool

from mcp_server_for_oscal.tools.datatype_index import (
    DATATYPES_FILE,
    Datatype,
    get_datatype_index,
)
from mcp_server_for_oscal.tools.descriptions import (
    BudgetedLimit,
    Offset,
    OptionalModelName,
    Subject,
)
from mcp_server_for_oscal.tools.get_requirement import requirement_tests
from mcp_server_for_oscal.tools.json_schema_index import (
    JSON_SCHEMA_FILE,
    JsonSchemaIndex,
    get_json_schema_index,
)
from mcp_server_for_oscal.tools.metaschema_common import (
    check_model,
    check_page,
    suggest_definition_names,
)
from mcp_server_for_oscal.tools.metaschema_index import (
    Constraint,
    Definition,
    MetaschemaIndex,
    MetaschemaLoadError,
    ModelScope,
    get_index,
)
from mcp_server_for_oscal.tools.nist_findings import Finding, get_findings_index
from mcp_server_for_oscal.tools.provenance import metaschema_origin
from mcp_server_for_oscal.tools.sources import (
    AUTHOR_NIST,
    AUTHOR_SERVER_ANALYSIS,
    DEPARTURES_LEDGER_NAME,
    DEPARTURES_LEDGER_URL,
)
from mcp_server_for_oscal.tools.specification_index import (
    BINDINGS_FILE,
    KIND_EXPECTED_OUTPUT,
    KIND_IMPLEMENTATION_TEST,
    KIND_SPEC_TEST,
    SPEC_FILE,
    SPEC_TESTS_FILE,
    Requirement,
    SpecificationIndex,
    SpecificationLoadError,
    get_specification_index,
)
from mcp_server_for_oscal.tools.standards import (
    standard_for_format,
    standards_in,
    unbundled_source_for,
)
from mcp_server_for_oscal.tools.utils import (
    RESPONSE_BUDGET,
    TRUNCATION_MARK,
    get_bundled_oscal_version,
    try_notify_client_error,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

logger = logging.getLogger(__name__)

MAX_SUBJECT_CHARS: Final = 200
# A text quote is a source line. A line longer than this is shortened and marked `truncated`.
QUOTE_CAPS: Final = (1_000, 300, 100)

TIER_A1: Final = "A.1"
TIER_A2: Final = "A.2"
TIER_A3: Final = "A.3"
TIER_B: Final = "B"
TIER_C: Final = "C"
TIER_D1: Final = "D1"
TIER_D2: Final = "D2"
# The tiers the server reads, in the order of an entry list.
TIER_ORDER: Final = (TIER_A1, TIER_A2, TIER_A3, TIER_B, TIER_C, TIER_D1, TIER_D2)

LISTED_CLASSES: Final = frozenset({"disagreement", "defect", "ambiguity"})
NOTE_CLASS: Final = "restriction"

KIND_DATATYPE: Final = "datatype"
KIND_CONSTRAINT: Final = "constraint"
KIND_REQUIREMENT: Final = "requirement"

OSCAL_REPOSITORY: Final = "https://github.com/usnistgov/OSCAL"
METASCHEMA_REPOSITORY: Final = "https://github.com/usnistgov/metaschema"
CONTENT_REPOSITORY: Final = "https://github.com/usnistgov/oscal-content"

# The "Find OSCAL facts" process of oscal-bindings-specs. No release tag has it, so a commit pin
# keeps its step numbers stable. Update the pin and the STEP_* constants together.
PROCESS_NAME: Final = "Find OSCAL facts"
PROCESS_URL: Final = (
    "https://github.com/cairn-proofs/oscal-bindings-specs/blob/"
    "2c4a18ef90666e843c3212d9714be76dbce85062/CONTRIBUTING.md#find-oscal-facts"
)

TIER_D3: Final = "D3"
TIER_E: Final = "E"
TIER_F: Final = "F"
# Tiers that hold the rule sources, and tiers that hold NIST tests, in process step 3.
RULE_TIERS: Final = (TIER_A1, TIER_A2, TIER_A3, TIER_C)
TEST_TIERS: Final = (TIER_D1, TIER_D2)
# Tiers in which a subject is a profile resolution subject.
RESOLUTION_TIERS: Final = (TIER_C, TIER_D1, TIER_D2)

STEP_READ: Final = "3.1"
STEP_TESTS: Final = "3.2"
STEP_SEARCH: Final = "3.3"
STEP_QUOTE_FINDING: Final = "3.4"
STEP_COMPARE: Final = "4"
STEP_NO_FINDING: Final = "4.1"
STEP_AMBIGUITY: Final = "4.2"
STEP_CONFLICT: Final = "4.3"
STEP_QUOTE_BOTH: Final = "4.3.1"
STEP_INTENT: Final = "4.3.2"

CASE_NONE: Final = "no-listed-finding"
CASE_DISAGREE: Final = "sources-disagree"
CASE_DEFECT: Final = "source-defect"
CASE_UNBUNDLED: Final = "needs-unbundled-source"
CASE_AMBIGUITY: Final = "source-ambiguity"

# The fixed text of each case. Only the case `no-listed-finding` varies, by its `cite` tier.
CASE_TEXTS: Final = {
    CASE_NONE: (
        "No listed finding covers this subject. The quotes of tiers A to C are the answer. "
        "Cite the first source in tier order."
    ),
    CASE_DISAGREE: (
        "The finding quotes two sources that disagree. "
        "Decide which source to follow, by the intent of the standard (step 4.3)."
    ),
    CASE_DEFECT: (
        "The finding reports a defect in a source. "
        "Decide which source to follow, by the intent of the standard (step 4.3)."
    ),
    CASE_UNBUNDLED: (
        "The finding needs a source that the server does not bundle. Read that source first."
    ),
    CASE_AMBIGUITY: (
        "The finding shows a rule with more than one reading. Decide which case applies: "
        "the sources disagree (step 4.3) or NIST is silent (step 4.2)."
    ),
}
# Finding class -> (case, step).
CLASS_CASES: Final = {
    "disagreement": (CASE_DISAGREE, STEP_CONFLICT),
    "defect": (CASE_DEFECT, STEP_CONFLICT),
    "ambiguity": (CASE_AMBIGUITY, STEP_AMBIGUITY),
}


@tool()
def find_oscal_fact(
    subject: Subject,
    model: OptionalModelName = None,
    offset: Offset = 0,
    limit: BudgetedLimit = 10,
    ctx: Context | None = None,
) -> dict:
    """Find what the bundled NIST sources say about one OSCAL subject, in tier order: Metaschema,
    JSON Schema, datatypes, standards, specification, and NIST tests. Use when you must check an
    OSCAL fact against the NIST sources. Each subject has a decision block: its cases in the Find
    OSCAL facts process, what the result supplied, and what remains for you."""
    logger.debug(
        "find_oscal_fact(subject: %s, model: %s, offset: %s, limit: %s)",
        subject,
        model,
        offset,
        limit,
    )
    try:
        model_type = None if model is None else check_model(model)
        check_page(offset, limit)
        if not isinstance(subject, str):
            msg = f"Invalid subject: expected a string, got {type(subject).__name__}"
            raise ValueError(msg)  # noqa: TRY004 - tools raise ValueError for every bad argument
    except ValueError as err:
        try_notify_client_error(str(err), ctx)
        raise

    try:
        index = get_index()
        scope = index.all_modules() if model_type is None else index.scope(model_type)
        spec = get_specification_index()
    except (MetaschemaLoadError, SpecificationLoadError) as err:
        # The message is client-safe by construction (RC-13).
        try_notify_client_error(str(err), ctx)
        raise

    matched = resolve_subjects(subject, scope, spec) if 1 <= len(subject) <= MAX_SUBJECT_CHARS else []
    if not matched:
        msg = _no_match_message(subject, scope, spec)
        try_notify_client_error(msg, ctx)
        raise ValueError(msg)

    evidence = Evidence(index, scope, spec, subject)
    return evidence.page(matched, offset, limit)


# --------------------------------------------------------------------------------------
# Subjects
# --------------------------------------------------------------------------------------


@dataclass(slots=True)
class FactSubject:
    """One match of the caller's subject."""

    id: int
    kind: str  # assembly, field, flag, datatype, constraint, requirement
    name: str
    definition: Definition | None = None
    constraint: Constraint | None = None
    datatype: Datatype | None = None
    requirement: Requirement | None = None


def _datatypes(name: str) -> tuple[Datatype, ...]:
    """Datatypes of the bundled XSD that ``name`` matches by XSD name or ``as-type`` name.

    Datatypes are global: a model does not limit them. The match ignores case, as in
    ``get_definition``, and is the one exception to exact matching.
    """
    try:
        return get_datatype_index().find(name)
    except SpecificationLoadError:
        logger.warning("The bundled datatypes XSD is unavailable", exc_info=True)
        return ()


def _constraints(scope: ModelScope) -> Iterable[tuple[Definition, Constraint]]:
    seen: set[Any] = set()
    for name in scope.definition_names():
        for definition in scope.definitions(name):
            if definition.key in seen:
                continue
            seen.add(definition.key)
            for constraint in definition.constraints:
                yield definition, constraint


def resolve_subjects(
    text: str, scope: ModelScope, spec: SpecificationIndex
) -> list[FactSubject]:
    """Every subject that ``text`` names: definitions, datatypes, constraints, a requirement.

    A definition name, a constraint id and a requirement id match exactly and case-sensitively.
    The ``id`` of a subject is its position in this list, so it stays the same on every page.
    """
    found: list[FactSubject] = []

    def add(kind: str, name: str, **fields: Any) -> None:
        found.append(FactSubject(len(found), kind, name, **fields))

    seen: set[Any] = set()
    for definition in scope.definitions(text):
        if definition.key not in seen:
            seen.add(definition.key)
            add(definition.key.kind, definition.key.name, definition=definition)
    for datatype in _datatypes(text):
        add(KIND_DATATYPE, datatype.name, datatype=datatype)
    for definition, constraint in _constraints(scope):
        if constraint.id == text:
            add(KIND_CONSTRAINT, text, definition=definition, constraint=constraint)
    requirement = spec.requirement(text)
    if requirement is not None:
        add(KIND_REQUIREMENT, requirement.id, requirement=requirement)
    return found


def _no_match_message(text: str, scope: ModelScope, spec: SpecificationIndex) -> str:
    """Client-safe message with the nearest subjects. It never repeats the rejected text, which
    may be a path (#45)."""
    names = set(scope.definition_names()) | set(spec.requirement_ids())
    try:
        names |= set(get_datatype_index().names())
    except SpecificationLoadError:
        pass
    names |= {c.id for _d, c in _constraints(scope) if c.id}
    nearest = ", ".join(suggest_definition_names(text, tuple(sorted(names))))
    if not 1 <= len(text) <= MAX_SUBJECT_CHARS:
        return (
            f"Invalid subject: expected 1-{MAX_SUBJECT_CHARS} characters, got {len(text)}. "
            f"Nearest subjects: {nearest}"
        )
    return (
        "Unknown subject: no Metaschema definition, datatype, constraint id or requirement id "
        "has that exact name. The subject is a name or an id, not free text. "
        f"Nearest subjects: {nearest}"
    )


# --------------------------------------------------------------------------------------
# Evidence
# --------------------------------------------------------------------------------------


def _clip(text: str, cap: int) -> tuple[str, bool]:
    """``text`` shortened to ``cap`` characters with the truncation mark, and whether it was."""
    if len(text) <= cap:
        return text, False
    return text[: cap - 1] + TRUNCATION_MARK, True


@dataclass(slots=True)
class SubjectData:
    """What a page says about one subject, apart from its entries."""

    subject: FactSubject
    entries: list[dict] = field(default_factory=list)
    covering: list[Finding] = field(default_factory=list)

    def tiers_without_evidence(self) -> list[str]:
        present = {e["tier"] for e in self.entries}
        return [t for t in TIER_ORDER if t not in present]

    def listed_findings(self) -> list[Finding]:
        return [f for f in self.covering if f.cls in LISTED_CLASSES]

    def classified(self) -> list[tuple[dict, Finding | None]]:
        """Each case of the subject with its finding, in the order of the finding keys.

        A listed finding gives one case. A subject with no listed finding gives the case
        ``no-listed-finding``. A finding of class ``restriction`` is a tier B note and gives none.
        """
        found: list[tuple[dict, Finding | None]] = []
        for finding in self.listed_findings():
            case, step = CLASS_CASES[finding.cls]
            if finding.cls == "ambiguity" and unbundled_source_for(finding.key) is not None:
                case, step = CASE_UNBUNDLED, STEP_READ
            found.append(
                (
                    {"case": case, "step": step, "finding": finding.key, "text": CASE_TEXTS[case]},
                    finding,
                )
            )
        if not found:
            none: dict = {"case": CASE_NONE, "step": STEP_NO_FINDING, "text": CASE_TEXTS[CASE_NONE]}
            present = {e["tier"] for e in self.entries}
            cite = next((t for t in RULE_TIERS if t in present), None)
            if cite is not None:
                none["cite"] = cite
            found.append((none, None))
        return found

    def cases(self) -> list[dict]:
        return [case for case, _finding in self.classified()]

    def notes(self) -> list[Finding]:
        return [f for f in self.covering if f.cls == NOTE_CLASS]


class Evidence:
    """Builds the entries of every matched subject and assembles budgeted pages."""

    def __init__(
        self, index: MetaschemaIndex, scope: ModelScope, spec: SpecificationIndex, text: str
    ) -> None:
        self.index = index
        self.scope = scope
        self.spec = spec
        self.text = text
        self.release = get_bundled_oscal_version()
        self.findings = get_findings_index()
        self._json: JsonSchemaIndex | None = None
        self._spec_files = frozenset(spec.source_files())
        self._cap = QUOTE_CAPS[0]
        self.intent = self.evidence_of_intent()

    # -- the JSON Schema index is loaded only when a subject needs it ------------------------

    @property
    def json(self) -> JsonSchemaIndex:
        if self._json is None:
            self._json = get_json_schema_index()
        return self._json

    # -- quotes ------------------------------------------------------------------------------

    def line_quote(self, source_file: str, line: int) -> tuple[str, bool]:
        """The source line at ``line`` of a Metaschema module, the XSD or a specification file,
        without its line end and surrounding white space, shortened when it is long."""
        if source_file == DATATYPES_FILE:
            lines = get_datatype_index().source_lines()
        elif source_file in self._spec_files:
            lines = self.spec.source_lines(source_file)
        else:
            lines = self.index.source_lines(source_file)
        return _clip(lines[line - 1].strip(), self._cap)

    def text_entry(
        self, subject: int, tier: str, role: str, source_file: str, line: int, **extra: Any
    ) -> dict:
        quote_text, cut = self.line_quote(source_file, line)
        entry: dict = {
            "subject": subject,
            "tier": tier,
            "role": role,
            "source-file": source_file,
            "line": line,
            **extra,
            "quote": quote_text,
            "author": AUTHOR_NIST,
        }
        if cut:
            entry["truncated"] = True
        return entry

    # -- tier A ------------------------------------------------------------------------------

    def flag_definitions(self, definition: Definition) -> list[tuple[str, Definition]]:
        """The ``(name, flag definition)`` of each flag slot of a definition."""
        found: list[tuple[str, Definition]] = []
        for slot in definition.flags:
            if slot.inline is not None:
                targets = [
                    d for d in self.scope.definitions(slot.inline.name) if d.key == slot.inline
                ]
            elif slot.ref is not None:
                targets = list(self.scope.global_definition("flag", slot.ref))
            else:
                targets = []
            found.extend((slot.effective_name, d) for d in targets[:1])
        return found

    def _definition_entries(self, s: FactSubject, definition: Definition) -> list[dict]:
        out: list[dict] = []
        if definition.description is not None:
            markup = definition.description
            out.append(
                self.text_entry(
                    s.id, TIER_A1, "definition description", markup.source_file, markup.line
                )
            )
        return out

    def a1(self, s: FactSubject) -> list[dict]:
        out: list[dict] = []
        definition = s.definition
        if definition is None:
            return out
        if s.constraint is not None:
            c = s.constraint
            out.append(
                self.text_entry(
                    s.id,
                    TIER_A1,
                    f"{c.type} constraint {c.id}",
                    c.location.source_file,
                    c.location.line,
                )
            )
            out.extend(self._definition_entries(s, definition))
            return out
        out.extend(self._definition_entries(s, definition))
        for name, flag in self.flag_definitions(definition):
            if flag.description is not None:
                markup = flag.description
                out.append(
                    self.text_entry(
                        s.id,
                        TIER_A1,
                        f"flag {name} description",
                        markup.source_file,
                        markup.line,
                    )
                )
        for c in definition.constraints:
            role = f"{c.type} constraint" + (f" {c.id}" if c.id else "")
            out.append(
                self.text_entry(
                    s.id, TIER_A1, role, c.location.source_file, c.location.line
                )
            )
        return out

    def a2(self, s: FactSubject) -> list[dict]:
        out: list[dict] = []
        if s.definition is not None and s.constraint is None:
            for shape in self.json.objects_for(s.definition):
                out.append(
                    {
                        "subject": s.id,
                        "tier": TIER_A2,
                        "role": "JSON Schema object",
                        "source-file": JSON_SCHEMA_FILE,
                        "pointers": list(shape.pointers),
                        "members": list(shape.members),
                        "quote": shape.quote,
                        "author": AUTHOR_NIST,
                    }
                )
        elif s.datatype is not None:
            datatype = self.json.datatype(s.datatype.name)
            if datatype is not None:
                out.append(
                    {
                        "subject": s.id,
                        "tier": TIER_A2,
                        "role": "JSON Schema datatype",
                        "source-file": JSON_SCHEMA_FILE,
                        "pointers": [datatype.pointer],
                        "quote": datatype.quote,
                        "author": AUTHOR_NIST,
                    }
                )
        return out

    def datatypes_used(self, s: FactSubject) -> list[Datatype]:
        """The datatype of the subject, or the datatypes that its ``as-type`` and the
        ``as-type`` of its flags declare."""
        if s.datatype is not None:
            return [s.datatype]
        if s.definition is None or s.constraint is not None:
            return []
        names = [s.definition.as_type] if s.definition.as_type else []
        names += [f.as_type for _n, f in self.flag_definitions(s.definition) if f.as_type]
        found: dict[str, Datatype] = {}
        for name in names:
            for datatype in _datatypes(name):
                found.setdefault(datatype.name, datatype)
        return list(found.values())

    def a3(self, s: FactSubject) -> list[dict]:
        out: list[dict] = []
        for datatype in self.datatypes_used(s):
            if datatype.description_line is not None:
                out.append(
                    self.text_entry(
                        s.id,
                        TIER_A3,
                        "datatype description",
                        DATATYPES_FILE,
                        datatype.description_line,
                        datatype=datatype.name,
                    )
                )
            if datatype.base_line is not None:
                # A base type such as xs:base64Binary restricts the values beyond the patterns.
                out.append(
                    self.text_entry(
                        s.id,
                        TIER_A3,
                        "datatype base type",
                        DATATYPES_FILE,
                        datatype.base_line,
                        datatype=datatype.name,
                    )
                )
            for pattern in datatype.patterns:
                out.append(
                    self.text_entry(
                        s.id,
                        TIER_A3,
                        "datatype pattern",
                        DATATYPES_FILE,
                        pattern.line,
                        datatype=datatype.name,
                    )
                )
        return out

    # -- tier B ------------------------------------------------------------------------------

    def b(self, s: FactSubject, a_entries: Sequence[dict], covering: Sequence[Finding]) -> list[dict]:
        out: list[dict] = []
        seen: set[tuple[str, str, Any]] = set()

        def add(standard: Any, role: str, reached: dict) -> None:
            where = reached.get("line", tuple(reached.get("pointers", ())))
            key = (standard.id, reached["source-file"], where)
            if key in seen:
                return
            seen.add(key)
            out.append(
                {
                    "subject": s.id,
                    "tier": TIER_B,
                    "role": role,
                    "standard": {"name": standard.name, "url": standard.url},
                    **{k: v for k, v in reached.items() if k not in ("subject", "tier", "role")},
                }
            )

        for entry in a_entries:
            quote_value = entry["quote"]
            text = quote_value if isinstance(quote_value, str) else _json_strings(quote_value)
            for standard in standards_in(text):
                add(standard, "standard named by the quoted text", entry)
        if s.datatype is not None:
            datatype = self.json.datatype(s.datatype.name)
            for pointer, value in datatype.formats if datatype is not None else ():
                declared = standard_for_format(value)
                if declared is not None:
                    add(
                        declared,
                        f"standard reached by the JSON Schema format {value}",
                        {
                            "source-file": JSON_SCHEMA_FILE,
                            "pointers": [pointer],
                            "quote": self.json.quote_at(pointer),
                            "author": AUTHOR_NIST,
                        },
                    )
        for finding in covering:
            if finding.cls == NOTE_CLASS:
                out.append(
                    {
                        "subject": s.id,
                        "tier": TIER_B,
                        "role": "restriction note",
                        "finding": finding.key,
                        "note": finding.summary,
                        "sources": self._capped(finding.entry(detail=True))["sources"],
                        "author": AUTHOR_SERVER_ANALYSIS,
                    }
                )
        return out

    # -- tiers C and D -----------------------------------------------------------------------

    def requirements_for(self, s: FactSubject) -> list[Requirement]:
        if s.requirement is not None:
            return [s.requirement]
        terms = [self.text]
        if s.datatype is not None and s.datatype.name not in terms:
            terms.append(s.datatype.name)
        found: dict[str, Requirement] = {}
        for term in terms:
            for requirement in self.spec.mentions(term):
                found.setdefault(requirement.id, requirement)
        return list(found.values())

    def c_and_d(self, s: FactSubject) -> tuple[list[dict], list[dict], list[dict]]:
        c_entries: list[dict] = []
        d1: list[dict] = []
        d2: list[dict] = []
        for requirement in self.requirements_for(s):
            statement, cut = _clip(requirement.statement, self._cap)
            c_entry = self.text_entry(
                s.id,
                TIER_C,
                "requirement",
                SPEC_FILE,
                requirement.line,
                id=requirement.id,
                level=requirement.level,
                section=" > ".join(requirement.section),
                statement=statement,
            )
            if cut:
                c_entry["truncated"] = True
            c_entries.append(c_entry)
            tests, _cited = requirement_tests(self.spec, requirement)
            for test in tests:
                kind = test["kind"]
                if kind == KIND_SPEC_TEST:
                    d1.append(self._spec_test_entry(s.id, requirement.id, test))
                else:
                    d2.append(self._binding_entry(s.id, requirement.id, test, tests))
        return c_entries, d1, d2

    def _spec_test_entry(self, subject: int, requirement_id: str, test: dict) -> dict:
        quote_text, cut = _clip(test["description"], self._cap)
        entry: dict = {
            "subject": subject,
            "tier": TIER_D1,
            "role": "spec test",
            "kind": KIND_SPEC_TEST,
            "requirement": requirement_id,
            "source-file": SPEC_TESTS_FILE,
            "test-file": test["source-profile"],
            "quote": quote_text,
            "author": AUTHOR_NIST,
        }
        if cut:
            entry["truncated"] = True
        return entry

    def _binding_entry(self, subject: int, requirement_id: str, test: dict, tests: list[dict]) -> dict:
        """A D2 entry: an implementation test or an expected output of ``resolution-testing.xml``.

        The quote is the description of the test or, when it has none, the line of the bindings
        file that binds it. An expected output has no line of its own, so it quotes the binding
        line of the test that names it.
        """
        kind = test["kind"]
        if kind == KIND_IMPLEMENTATION_TEST:
            line = test["binding"]["line"]
            description = test.get("description")
            file = test.get("file")
        else:
            file = test["file"]
            binder = next(t for t in tests if t.get("expected-output") == file)
            line = binder["binding"]["line"]
            description = None
        entry = self.text_entry(
            subject,
            TIER_D2,
            "test binding" if kind == KIND_IMPLEMENTATION_TEST else "expected output",
            BINDINGS_FILE,
            line,
            kind=kind,
            requirement=requirement_id,
        )
        if file is not None:
            entry["test-file"] = file
        if description:
            text, cut = _clip(description, self._cap)
            entry["quote"] = text
            if cut:
                entry["truncated"] = True
        return entry

    # -- the comparison ----------------------------------------------------------------------

    def locations(self, s: FactSubject) -> list[tuple[str, int]]:
        """The places in the sources that a finding may name to cover the subject."""
        if s.datatype is not None:
            return [(DATATYPES_FILE, s.datatype.line)]
        if s.constraint is not None:
            loc = s.constraint.location
            return [(loc.source_file, loc.line)]
        if s.definition is None:
            return []
        loc = s.definition.key.location
        places = [(loc.source_file, loc.line)]
        for _name, flag in self.flag_definitions(s.definition):
            places.append((flag.key.location.source_file, flag.key.location.line))
        places += [(c.location.source_file, c.location.line) for c in s.definition.constraints]
        return places

    def covering(self, s: FactSubject) -> list[Finding]:
        found: dict[str, Finding] = {}
        for source_file, line in self.locations(s):
            for finding in self.findings.covering(source_file, line):
                found.setdefault(finding.key, finding)
        return list(found.values())

    # -- subjects ----------------------------------------------------------------------------

    def build(self, matched: Sequence[FactSubject]) -> list[SubjectData]:
        built: list[SubjectData] = []
        for s in matched:
            data = SubjectData(s, covering=self.covering(s))
            a1, a2, a3 = self.a1(s), self.a2(s), self.a3(s)
            c, d1, d2 = self.c_and_d(s)
            b = self.b(s, [*a1, *a2, *a3], data.covering)
            data.entries = [*a1, *a2, *a3, *b, *c, *d1, *d2]
            built.append(data)
        return built

    def subject_item(self, data: SubjectData) -> dict:
        s = data.subject
        item: dict = {"id": s.id, "kind": s.kind, "name": s.name}
        if s.definition is not None:
            key = s.definition.key
            item["scope"] = s.definition.scope
            if s.definition.parent is not None:
                item["parent-definition"] = s.definition.parent.name
            if s.constraint is not None:
                item["constraint-type"] = s.constraint.type
                item["definition"] = key.name
                item["source-file"] = s.constraint.location.source_file
                item["line"] = s.constraint.location.line
            else:
                item["source-file"] = key.location.source_file
                item["line"] = key.location.line
        elif s.datatype is not None:
            item["source-file"] = DATATYPES_FILE
            item["line"] = s.datatype.line
        elif s.requirement is not None:
            item["source-file"] = SPEC_FILE
            item["line"] = s.requirement.line
        item["no-evidence"] = data.tiers_without_evidence()
        item["finding-keys"] = [f.key for f in data.listed_findings()]
        item["decision"] = self.decision(data)
        return item

    # -- the decision ------------------------------------------------------------------------

    def decision(self, data: SubjectData) -> dict:
        """The cases of a subject, the work that the result did, and the work that remains.

        The block is a function of the entries, the covering findings and the subject text. It
        makes no ruling. Its author is the server analysis, as for a finding.
        """
        classified = data.classified()
        return {
            "author": AUTHOR_SERVER_ANALYSIS,
            "cases": [case for case, _finding in classified],
            "supplied": self.supplied(data, classified),
            "remaining": self.remaining(data, classified),
        }

    @staticmethod
    def supplied(
        data: SubjectData, classified: Sequence[tuple[dict, Finding | None]]
    ) -> list[dict]:
        """What the result did, by process step. An item with no tier is left out."""
        present = {e["tier"] for e in data.entries}
        out: list[dict] = []
        rule = [t for t in RULE_TIERS if t in present]
        if rule:
            out.append(
                {
                    "step": STEP_READ,
                    "tiers": rule,
                    "text": "The result quotes the rule sources of these tiers.",
                }
            )
        tests = [t for t in TEST_TIERS if t in present]
        if tests:
            out.append(
                {
                    "step": STEP_TESTS,
                    "tiers": tests,
                    "text": "The result quotes the NIST tests of these tiers.",
                }
            )
        for case, finding in classified:
            if finding is None:
                continue
            both = case["step"] == STEP_CONFLICT and len(finding.sources) >= 2
            out.append(
                {
                    "step": STEP_QUOTE_BOTH if both else STEP_QUOTE_FINDING,
                    "finding": finding.key,
                    "text": (
                        "The finding quotes both sources."
                        if both
                        else "The finding quotes its sources."
                    ),
                }
            )
        return out

    def remaining(
        self, data: SubjectData, classified: Sequence[tuple[dict, Finding | None]]
    ) -> list[dict]:
        """What only the caller can do, in process order: read the sources, then read the
        evidence of intent, then decide."""
        out = self._sources_to_read(data, classified)
        out += self._intent_to_read(data, classified)
        out += self._decisions(classified)
        return out

    def _sources_to_read(
        self, data: SubjectData, classified: Sequence[tuple[dict, Finding | None]]
    ) -> list[dict]:
        out: list[dict] = []
        # 1. Each standard that a tier B entry names. The server cannot tell whether the rule
        # depends on the standard, so the text states the condition.
        named: dict[str, str] = {}
        for entry in data.entries:
            standard = entry.get("standard")
            if entry["tier"] == TIER_B and standard is not None:
                named.setdefault(standard["name"], standard["url"])
        for name, url in named.items():
            out.append(
                {
                    "step": STEP_READ,
                    "standard": name,
                    "urls": [url],
                    "text": (
                        f"Read {name} if the rule depends on it. "
                        "The result names it but does not quote it."
                    ),
                }
            )
        # 2. Each source that a finding needs and the server does not bundle.
        unbundled: dict[str, tuple[str, str]] = {}
        for covering in data.covering:
            source = unbundled_source_for(covering.key)
            if source is not None:
                unbundled.setdefault(source.name, (source.url, covering.key))
        for name, (url, key) in unbundled.items():
            out.append(
                {
                    "step": STEP_READ,
                    "source": name,
                    "finding": key,
                    "urls": [url],
                    "text": (
                        f"Read the {name}. A finding needs it and the server does not bundle it."
                    ),
                }
            )
        # 3. Each datatype of tier A.3 with listed findings that do not cover the subject.
        own = {f.key for f in data.covering}
        in_a3 = {e["datatype"] for e in data.entries if e["tier"] == TIER_A3}
        for datatype in self.datatypes_used(data.subject):
            if datatype.name not in in_a3:
                continue
            others = [
                f
                for f in self.findings.covering(DATATYPES_FILE, datatype.line)
                if f.cls in LISTED_CLASSES and f.key not in own
            ]
            if others:
                out.append(
                    {
                        "step": STEP_READ,
                        "datatype": datatype.name,
                        "text": (
                            f"Call find_oscal_fact with {datatype.name}. "
                            "It has listed findings that this subject does not show."
                        ),
                    }
                )
        # 4. Each case of step 4.3 whose finding quotes only one source.
        for case, finding in classified:
            if finding is not None and case["step"] == STEP_CONFLICT and len(finding.sources) < 2:
                out.append(
                    {
                        "step": STEP_QUOTE_BOTH,
                        "finding": finding.key,
                        "text": (
                            "The finding quotes only the side with the defect. Find, name and "
                            "quote the standard or rule that it contradicts. Start from the "
                            "finding summary and the A.3 and B entries of this subject."
                        ),
                    }
                )
        return out

    def _intent_to_read(
        self, data: SubjectData, classified: Sequence[tuple[dict, Finding | None]]
    ) -> list[dict]:
        """Each tier of evidence of intent that the cases need, once. A subject with no listed
        finding has its answer in the quotes of tiers A to C, so it needs none."""
        if all(finding is None for _case, finding in classified):
            return []
        present = {e["tier"] for e in data.entries}
        wanted = [TIER_E, TIER_F]
        if present & set(RESOLUTION_TIERS):
            wanted.insert(0, TIER_D3)
        steps = {TIER_D3: STEP_TESTS, TIER_E: STEP_TESTS, TIER_F: STEP_SEARCH}
        by_tier = {entry["tier"]: entry for entry in self.intent}
        return [
            {
                "step": steps[tier],
                "tier": tier,
                "urls": by_tier[tier]["urls"],
                "text": f"Read as evidence of intent: {by_tier[tier]['source']}.",
            }
            for tier in wanted
        ]

    @staticmethod
    def _decisions(classified: Sequence[tuple[dict, Finding | None]]) -> list[dict]:
        out: list[dict] = []
        for case, finding in classified:
            if finding is None or case["step"] != STEP_CONFLICT:
                continue
            item: dict = {"step": STEP_INTENT, "finding": finding.key}
            text = (
                "Decide by the intent of the standard. "
                "Use the tiers D, E and F as evidence of intent."
            )
            if finding.ledger:
                item["ledger"] = list(finding.ledger)
                item["urls"] = [DEPARTURES_LEDGER_URL]
                text += (
                    f" The entries {', '.join(finding.ledger)} of {DEPARTURES_LEDGER_NAME} "
                    "cover this finding. Read them before you decide."
                )
            item["text"] = text
            out.append(item)
        for case, finding in classified:
            if finding is not None and case["case"] == CASE_AMBIGUITY:
                out.append(
                    {
                        "step": STEP_AMBIGUITY,
                        "finding": finding.key,
                        "text": (
                            "Decide which case applies. If the quoted sources give different "
                            "rules, the sources disagree: follow step 4.3. If NIST states no "
                            "rule, NIST is silent: follow step 4.2."
                        ),
                    }
                )
        for case, finding in classified:
            if finding is not None and case["case"] == CASE_UNBUNDLED:
                out.append(
                    {
                        "step": STEP_COMPARE,
                        "finding": finding.key,
                        "text": "After you read the source, compare the sources (step 4).",
                    }
                )
        return out

    def _capped(self, entry: dict) -> dict:
        """A finding entry whose text quotes are shortened to the current cap."""
        sources = []
        for source in entry["sources"]:
            source = dict(source)
            if isinstance(source.get("quote"), str):
                source["quote"], cut = _clip(source["quote"], self._cap)
                if cut:
                    source["truncated"] = True
            sources.append(source)
        return {**entry, "sources": sources}

    # -- pages -------------------------------------------------------------------------------

    def evidence_of_intent(self) -> list[dict]:
        """The tiers that the process uses as evidence of intent, which the server did not read."""
        tag = f"v{self.release}"
        subject = quote(self.text, safe="")
        return [
            {
                "tier": TIER_D3,
                "source": "NIST implementation code: the profile resolver pipeline",
                "urls": [f"{OSCAL_REPOSITORY}/tree/{tag}/src/utils/resolver-pipeline"],
            },
            {
                "tier": TIER_E,
                "source": "NIST OSCAL content: the example and the official catalogs and profiles",
                "urls": [CONTENT_REPOSITORY],
            },
            {
                "tier": TIER_F,
                "source": (
                    "NIST OSCAL issues, OSCAL discussions and Metaschema issues, "
                    "searched for the subject"
                ),
                "urls": [
                    f"{OSCAL_REPOSITORY}/issues?q={subject}",
                    f"{OSCAL_REPOSITORY}/discussions?discussions_q={subject}",
                    f"{METASCHEMA_REPOSITORY}/issues?q={subject}",
                ],
            },
        ]

    def page(self, matched: Sequence[FactSubject], offset: int, limit: int) -> dict:
        """One page of entries, kept within ``RESPONSE_BUDGET`` with the subject data, the
        findings and the ``origin`` of the files that the page cites.

        The page holds at least one entry. It stops before the page passes the budget, so no
        entry is cut. If one entry with its subject data does not fit, the text quotes are
        shortened to a smaller cap and the page is built again.
        """
        for cap in QUOTE_CAPS:
            self._cap = cap
            page = self._page(self.build(matched), offset, limit)
            if page is not None:
                return page
        msg = "A page for this subject exceeds the response budget with every quote shortened"
        raise RuntimeError(msg)

    def _page(self, built: list[SubjectData], offset: int, limit: int) -> dict | None:
        items = [entry for data in built for entry in data.entries]
        by_id = {data.subject.id: data for data in built}
        subject_items = {data.subject.id: self.subject_item(data) for data in built}
        finding_entries: dict[str, dict] = {}
        for data in built:
            for finding in data.listed_findings():
                if finding.key not in finding_entries:
                    finding_entries[finding.key] = self._capped(finding.entry(detail=True))
        total = len(items)

        def assemble(count: int) -> dict:
            chosen = items[offset : offset + count]
            ids = {e["subject"] for e in chosen}
            if offset == 0:
                ids |= {i for i, d in by_id.items() if not d.entries}
            subjects = [subject_items[i] for i in sorted(ids)]
            keys = list(dict.fromkeys(k for s in subjects for k in s["finding-keys"]))
            findings = {k: finding_entries[k] for k in keys}
            files = _cited_files(chosen, findings.values())
            return {
                "release": self.release,
                "process": {"name": PROCESS_NAME, "url": PROCESS_URL},
                "evidence-of-intent-not-read": self.intent,
                "subjects": subjects,
                "findings": findings,
                "items": chosen,
                "total": total,
                "offset": offset,
                "limit": len(chosen),
                "hasMore": offset + len(chosen) < total,
                "origin": metaschema_origin(files),
            }

        def fits(count: int) -> bool:
            return len(json.dumps(assemble(count))) <= RESPONSE_BUDGET

        available = max(0, min(limit, total - offset))
        if available == 0:
            return assemble(0)
        if not fits(1):
            return None
        lo, hi = 1, available
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if fits(mid):
                lo = mid
            else:
                hi = mid - 1
        return assemble(lo)


def _json_strings(value: Any) -> str:
    """The string values of a JSON projection, joined, so a standard named in a description
    of a JSON Schema object is found."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return " ".join(_json_strings(v) for v in value.values())
    if isinstance(value, list):
        return " ".join(_json_strings(v) for v in value)
    return ""


def _cited_files(items: Iterable[dict], findings: Iterable[dict]) -> set[str]:
    """Every file that an entry, a note or a finding cites, by its name inside its bundle."""
    files: set[str] = set()
    for item in items:
        for key in ("source-file", "test-file"):
            value = item.get(key)
            if isinstance(value, str):
                files.add(value)
        files.update(s["source-file"] for s in item.get("sources", ()))
    for finding in findings:
        files.update(s["source-file"] for s in finding["sources"])
    return files

