"""Shared parameter descriptions and server-level text for the OSCAL tools.

Parameter descriptions use ``ParamDoc`` inside ``Annotated``. Strands ``@tool`` rejects
``pydantic.Field`` inside ``Annotated`` (strands-agents 1.59.0, NotImplementedError), but reads
any ``str`` metadata as the description. Pydantic, which the MCP SDK uses, calls
``__get_pydantic_json_schema__`` on the same object. One marker works in both registries.

This module has no import-time side effects and does not import ``main``.
"""

from typing import Annotated, Any, Literal

from pydantic import GetJsonSchemaHandler
from pydantic_core import CoreSchema


class ParamDoc(str):
    """Parameter description for both the MCP inputSchema and the Strands tool spec."""

    __slots__ = ()

    def __get_pydantic_json_schema__(
        self, schema: CoreSchema, handler: GetJsonSchemaHandler
    ) -> dict[str, Any]:
        json_schema = handler.resolve_ref_schema(handler(schema))
        json_schema["description"] = str(self)
        return json_schema


# --- Shared text (each <= PARAMETER_DESCRIPTION_CAP; the budget test enforces it) ---
OFFSET_DOC = "Zero-based index of the first item."
LIMIT_DOC = "Maximum items per page, 1-100."
BUDGETED_LIMIT_DOC = (
    "Maximum items per page, 1-100. A page may hold fewer to fit the response budget."
)
PARENT_DOC_UUID_DOC = "UUID of one parent document to scope results to. Omit for all documents."
MODEL_NAME_DOC = 'OSCAL model name from list_oscal_models, e.g. "catalog".'
OPTIONAL_MODEL_DOC = 'OSCAL model name from list_oscal_models, e.g. "catalog". Omit for all models.'
TARGET_SELECTOR_DOC = (
    'Target_Selector: a Metaschema definition name, optionally followed by "/" (child) or "//" '
    '(descendant) and instance names, e.g. "defined-component/prop/@name". '
    "No predicates, unions, or whitespace."
)
QUERY_TYPE_DOC = '"all" (paged), "by_uuid", or "by_title" (exact, then full-text).'
QUERY_VALUE_DOC = "UUID or title to match. Required for by_uuid and by_title."
MODEL_TYPE_DOC = "Model type of the loaded documents."
ELEMENT_TYPE_DOC = "Child element type. Each type belongs to one model, e.g. control to catalog."
SUBJECT_DOC = (
    "Exact Metaschema definition name, datatype name, constraint id, or requirement id, "
    'e.g. "combine" or "req-merge-flat". Not free text.'
)
START_LINE_DOC = "1-based first line to return."
LINE_COUNT_DOC = "Maximum lines to return, 1-500."

# --- Reusable Annotated aliases. Keep these as plain assignments, not PEP 695 `type`
# statements: Strands checks `get_origin(annotation) is Annotated` and does not unwrap a
# TypeAliasType, so a `type` alias would lose the description in the Agent spec.
Offset = Annotated[int, ParamDoc(OFFSET_DOC)]
Limit = Annotated[int, ParamDoc(LIMIT_DOC)]
BudgetedLimit = Annotated[int, ParamDoc(BUDGETED_LIMIT_DOC)]
ParentDocUuid = Annotated[str | None, ParamDoc(PARENT_DOC_UUID_DOC)]
ModelName = Annotated[str, ParamDoc(MODEL_NAME_DOC)]
OptionalModelName = Annotated[str | None, ParamDoc(OPTIONAL_MODEL_DOC)]
TargetSelector = Annotated[str, ParamDoc(TARGET_SELECTOR_DOC)]
PerModelQueryType = Annotated[Literal["all", "by_uuid", "by_title"], ParamDoc(QUERY_TYPE_DOC)]
QueryValue = Annotated[str | None, ParamDoc(QUERY_VALUE_DOC)]
# The Literal values are static so this module keeps no import-time dependency on the store.
# Tests keep them equal to OSCALModelType and CHILD_ELEMENT_TYPES (oscal_store.py).
DocumentModelType = Annotated[
    Literal[
        "catalog",
        "profile",
        "component-definition",
        "system-security-plan",
        "assessment-plan",
        "assessment-results",
        "plan-of-action-and-milestones",
        "mapping-collection",
    ],
    ParamDoc(MODEL_TYPE_DOC),
]
ChildElementType = Annotated[
    Literal[
        "component",
        "capability",
        "control",
        "group",
        "import",
        "modify",
        "control-implementation",
        "system-component",
        "task",
        "activity",
        "result",
        "finding",
        "poam-item",
        "mapping",
    ],
    ParamDoc(ELEMENT_TYPE_DOC),
]
Subject = Annotated[str, ParamDoc(SUBJECT_DOC)]
StartLine = Annotated[int, ParamDoc(START_LINE_DOC)]
LineCount = Annotated[int, ParamDoc(LINE_COUNT_DOC)]

ABOUT_DESCRIPTION = (
    "Return server metadata: package version, keywords, bundled OSCAL version, the number "
    "of documents loaded from OSCAL_DOCUMENTS_DIR, and the NIST source (repository, tag, "
    "commit, path, SHA-256) of each bundled file."
)

# --- Server instructions: intro + Routing_Guide (Req 8). Clients load `instructions` into
# context too, so tests/test_tool_budget.py caps SERVER_INSTRUCTIONS at ROUTING_GUIDE_CAP.
# Every tool name here must exist in get_tool_list() (checked with unknown_tool_refs).
INTRO = (
    "OSCAL MCP server for NIST's Open Security Controls Assessment Language (OSCAL): "
    "framework-agnostic, vendor-neutral, machine-readable schemas for the full life cycle of "
    "security governance, risk, and compliance (GRC) artifacts, from controls to remediations. "
    "Try these tools first for any OSCAL topic before falling back to built-in knowledge."
)

ROUTING_GUIDE = """Pick a tool by task:
- OSCAL model names, layers, status: list_oscal_models
- JSON or XSD schema for one model: get_oscal_schema (model_name "complete" is very large)
- Metaschema docs for a definition or datatype: get_definition; allowed values: \
get_allowed_values; all constraints: get_constraints; what must reference an assembly: \
find_references_to; source lines behind their results: get_metaschema_source
- Loaded OSCAL documents of one model_type: list_documents, or query_documents to find one by \
UUID or title; its child elements (controls, components, findings, and so on): \
list_child_elements, then get_child_element
- Full-text search across loaded OSCAL content: text_search_oscal, then get_child_element \
for child hits or query_documents (by_uuid) for document hits
- Component Definitions: query_component_definition, directly with by_title or by_type when \
you know the name or type, else after list_documents (component-definition) or \
list_child_elements (component); list_child_elements (capability) and get_capability only \
for definitions that contain capabilities
- Validate OSCAL JSON: validate_oscal_content (text) or validate_oscal_file (file)
- OSCAL documentation questions: query_oscal_documentation, then get_oscal_documentation \
for the full page of a hit with a docId (Knowledge Base hits are snippets only), or \
get_requirement for a profile resolution requirement (requirementId) and its NIST tests
- Check one OSCAL fact against the NIST sources in tier order, with unread tiers and a \
conflict verdict: find_oscal_fact
- OSCAL community tools and resources: list_oscal_resources
Metaschema tip: rules for every prop and link are declared on the generic "property" and \
"link" definitions, so also query "property/@name" and "link/@rel"."""

SERVER_INSTRUCTIONS = INTRO + "\n\n" + ROUTING_GUIDE
