# OSCAL MCP Server Tools

This package contains all tool implementations for the OSCAL MCP server. Each tool is implemented as a Python module with the `@tool` decorator from the `strands` library, making them automatically discoverable by the MCP server (`MCPServer`).

Each tool's description is its docstring: a summary sentence, an optional "Use when" sentence, and an optional constraint, with no `Args:` or `Returns:` sections. Parameter descriptions live in the `inputSchema` (declared with `Annotated[T, ParamDoc("...")]`, shared aliases in `descriptions.py`). Closed value sets are `enum`s. The server `instructions` carry a Routing_Guide that maps common tasks to tools. Size limits are in `tool_budget.py` and enforced by `tests/test_tool_budget.py`.

Over MCP, each tool result is one text content block of compact JSON (`main._setup_tools`), with no `outputSchema` and no `structuredContent` copy. The Strands Agent gets each tool's return value unchanged.

## Available Tools

| Tool | Description |
|------|-------------|
| `list_oscal_models` | List all 8 OSCAL model types with metadata (layer, status, descriptions) |
| `get_oscal_schema` | Retrieve the JSON or XSD schema of one OSCAL model, with its NIST origin (`model_name` required) |
| `get_allowed_values` | Look up the values bundled OSCAL Metaschema `allowed-values` constraints permit at a target (e.g. `defined-component/prop/@name`), with per-value namespace and conditions (paginated) |
| `get_constraints` | List the bundled OSCAL Metaschema constraints (`allowed-values`, `matches`, `index`, `index-has-key`, `is-unique`, `has-cardinality`, `expect`) that apply at a target, with source file and line, optionally filtered by type (paginated) |
| `find_references_to` | Find the fields, flags, props, and links that bundled OSCAL Metaschema `index-has-key` constraints require to reference a given assembly by key (e.g. what refers to a `component` by UUID), optionally scoped to a model, with source file and line (paginated) |
| `get_definition` | Read a bundled OSCAL Metaschema definition (assembly, field, or flag) by name with its formal name, description, remarks, flags, model children, and constraint summaries, optionally scoped to a model or kind, with source file and line; or a datatype of the bundled `metaschema-datatypes.xsd` (by XSD name such as `TokenDatatype` or `as-type` name such as `token`) with its description, base type, and XSD patterns (paginated) |
| `get_metaschema_source` | Read a line range of a bundled NIST source file verbatim (Metaschema module, datatypes XSD, profile resolution specification, or NIST test file), to check a source file and line reported by another tool; call without a file to list the bundled files with line counts, each specification file with its `kind` (paged by line range) |
| `get_requirement` | Get a requirement of the NIST profile resolution specification at the OSCAL release tag by id (e.g. `req-merge-flat`), with level, statement, section, source line, and the NIST tests that bear on it, each labeled by kind and evidence weight |
| `find_oscal_fact` | Find what the bundled NIST sources say about one subject (a definition, datatype, constraint id, or requirement id), in tier order: Metaschema, JSON Schema, datatypes XSD, standards, specification, NIST tests. Each subject has a `decision` block with its `cases` in the Find OSCAL facts process (`sources-disagree`, `source-defect`, `source-ambiguity`, `needs-unbundled-source`, or `no-listed-finding`), what the result `supplied`, and what `remaining` for the caller. Each page names the process (`process`) and lists the evidence of intent that was not read (`evidence-of-intent-not-read`: NIST implementation code, NIST content, upstream issues and discussions), each with URLs |
| `list_oscal_resources` | List curated OSCAL community resources as `{category, text}` entries (paginated) |
| `validate_oscal_content` | Validate OSCAL JSON content through a 4-level pipeline (well-formedness, JSON Schema, oscal-bindings model, constraints), each level labelled with its rules' `author` |
| `validate_oscal_file` | Validate an OSCAL JSON file (local path, or remote URI when the operator enables it) through the same 4-level pipeline |
| `query_component_definition` | Return components (or a matching capability) from loaded Component Definitions by UUID, title, or type (paginated) |
| `get_capability` | Retrieve a single capability by UUID as OSCAL JSON (`uuid` required) |
| `query_oscal_documentation` | Search OSCAL documentation (Bedrock Knowledge Base when configured, plus local docs) and the NIST profile resolution requirements, and return `{title, snippet, docId}` or `{title, snippet, requirementId}` passages, each with its `version` (paginated within the response budget) |
| `get_oscal_documentation` | Read a local OSCAL documentation page by `docId` as a verbatim line range (paged by line range within the response budget) |
| `about` | Server metadata including version, supported OSCAL version, and the NIST source of each bundled file |
| **Generic document tools (all 8 model types)** | |
| `list_documents` | List loaded OSCAL documents of one `model_type` with UUID, title, child count, and size (paginated) |
| `query_documents` | Return loaded OSCAL documents of one `model_type` by UUID or title, or list all, with `childTypeCounts` (paginated) |
| `list_child_elements` | List child elements (controls, components, findings, etc.) of one `element_type` with ID, title, parent document, and size, optionally scoped by parent document UUID (paginated) |
| **Cross-cutting tools** | |
| `text_search_oscal` | Full-text search across loaded OSCAL documents and child elements (not documentation) using SQLite FTS5; hits carry the ID to pass to `query_documents` or `get_child_element` (paginated within the response budget) |
| `get_child_element` | Retrieve a single child element by its identifier (UUID or token ID), with optional parent document scoping |

### Author of results

Every result, or every item of a page that can mix sources, names the party that wrote the content or the rule in an `author` field (#64). The value comes from the registry in `sources.py`:

| `author` | Content |
|---|---|
| `nist` | OSCAL schemas, Metaschema modules, the datatypes XSD, the profile resolution specification and its NIST tests, OSCAL-Pages documentation, Metaschema constraint failures |
| `oscal-bindings` | Rules that the oscal-bindings contract adds (the `bindings_model` level; duplicate-key, lone-surrogate, and limit entries of the `constraints` level) |
| `user` | Documents from `OSCAL_DOCUMENTS_DIR` |
| `awslabs` | The bundled AWS component definitions |
| `oscal-club` | The bundled awesome-oscal list |
| `knowledge-base` | Passages from the operator's Bedrock Knowledge Base, whose authors the server cannot tell |
| `mcp-server-for-oscal` | The server's own analysis: the `author` of each `nist-findings` entry (see [Findings about the NIST sources](#findings-about-the-nist-sources)) |
| `unknown` | A bundled document that no registry entry matches (tests keep the bundle free of these) |

Where the label appears:

- Single-source results put `author` in `origin`: the schema and Metaschema tools, `get_oscal_documentation`, `list_oscal_resources`.
- Pages that can mix sources put `author` on each item: `list_documents`, `query_documents`, `list_child_elements`, `text_search_oscal`, `query_oscal_documentation`. `get_child_element` has `author` on the result.
- `query_component_definition` returns OSCAL JSON components, so their authors are in `authors`, in the same order as `components`. A capability result has `author`. `get_capability` returns `{capability, author}`.
- `validate_oscal_*`: see [Validate OSCAL Content](#9-validate-oscal-content).
- `tests/test_author_labels.py` classifies every tool as content-bearing or metadata-only and fails when a content-bearing result lacks an `author`, or when a bundled document has no registry entry or source record.

### NIST origin of results

A result that comes from NIST material carries an `origin` object, so a client can check it against its own copy of the NIST files (#63). Each `origin` has `server-version` and `author`. The rest depends on the source:

| Tools | `origin` keys |
|---|---|
| `get_oscal_schema` | `repository`, `tag`, `commit`, `release-asset` (e.g. `oscal-1.2.3.zip`), `release-asset-sha256`, `path` (the file's path in the release asset, e.g. `json/schema/oscal_catalog_schema.json`), `sha256` |
| `get_definition`, `get_constraints`, `get_allowed_values`, `find_references_to`, `get_metaschema_source`, `find_oscal_fact` | `repository`, `tag`, `commit`, and `files`: one entry per `source-file` (and `index-source-file`) the response cites, with `path` (e.g. `src/metaschema/oscal_catalog_metaschema.xml`) and `sha256`. A cited file of another bundle also carries that bundle's `repository`, `tag`, and `commit`: for `metaschema-datatypes.xsd`, `usnistgov/metaschema` and `pinned-by` (the OSCAL release and the submodule chain that pin it). `files` also lists every file a `nist-findings` entry cites, including `oscal_complete_schema.json` (a release-asset file with its `release-asset`) |
| `get_requirement`; `query_oscal_documentation` pages with a requirement hit | The same keys for the specification bundle: `repository` `usnistgov/OSCAL`, the release `tag` and `commit`, and `files` for every specification and test file the result cites |
| `get_oscal_documentation` | For a bundled page with a recorded source (OSCAL-Pages, `awesome-oscal.md`): `repository`, `commit`, `path`, `sha256`. For a doc from `OSCAL_DOCUMENTS_DIR`: `server-version` and `author` only. Always `version` (see below) |
| `list_oscal_resources` | `repository`, `commit`, `path` (`README.md`), `sha256` of the bundled awesome-oscal list |

- Paged results carry one `origin` per response, not one per item. Items keep their `source-file` and `line`.
- `sha256` is the SHA-256 of the bundled file, which is byte-identical to the upstream file. A response is a serialization of the file, not its bytes: check a JSON schema by parsing `schema` and comparing it with your copy; an XSD `schema` is the file's exact text.
- `about` lists every bundled NIST file in `nist-sources` and every other bundled file in `other-sources`.
- Sources: `oscal_schemas/provenance.json` (written by `bin/write_schema_provenance.py` from `update-oscal-schemas`), `oscal_metaschema/provenance.json` (written by `bin/update_oscal_metaschema.py`), `oscal_specifications/provenance.json` and `oscal_datatypes/provenance.json` (written by `bin/update_oscal_specifications.py`), and the store's `doc_sources` table, which `build-db` fills from each registry entry's commit file: `data/oscal_docs/OSCAL-Pages-main/SOURCE_COMMIT` (`bin/refresh-nist-docs.sh`), `data/component_definitions/aws-oscal-content.SOURCE_COMMIT` (`bin/update-aws-cdefs.sh`), and `data/oscal_docs/awesome-oscal.SOURCE_COMMIT` (`hatch run update-awesome-oscal`). SHA-256 values of bundled files come from the bundle's `hashes.json`, which is verified at startup.
- Startup exits with code 2 when the `provenance.json` of `oscal_schemas/`, `oscal_metaschema/`, `oscal_specifications/`, or `oscal_datatypes/` is missing or malformed, as for a hash mismatch.
- An `origin` never contains a local filesystem path.

### Findings about the NIST sources

`get_definition`, `get_constraints`, and `get_allowed_values` report defects that the server found in the bundled NIST sources (#65). Each is a `nist-findings` list of entries, present only when something was found:

| Key | Value |
|---|---|
| `key` | Stable id of the finding, e.g. `F1.member-missing-in-json:oscal-profile/assembly:merge/assembly:combine/method` |
| `class` | `defect` (the source is wrong), `disagreement` (two NIST sources differ), or `ambiguity` (the source can be read two ways). Findings of class `restriction` are not reported |
| `summary` | One sentence |
| `author` | `mcp-server-for-oscal`. This is the server's analysis, not NIST's: the `origin` of the result still names the NIST files |
| `upstream` | URL of the upstream issue, when known |
| `sources` | The evidence: `source-file`, `role`, and `line` for a Metaschema or XSD source (read it with `get_metaschema_source`), or `source-file`, `role`, `pointers` (JSON pointers), and `quote` (the object, with nested objects and arrays elided) for a JSON Schema source |

- `get_definition` and `get_constraints` put the list on the item it is about (a definition, an XSD datatype, or a constraint, looked up by `source-file` and `line`). Two constraints that share an `id` in different definitions are separate subjects.
- `get_allowed_values` puts one `nist-findings` list on the page, with each finding of a constraint behind an item on the page once. Its items carry none.
- `find_oscal_fact` lists the findings that cover a subject in the same form, with a verbatim `quote` for each Metaschema or XSD source and a `ledger` list (ids of the entries of the project's defect ledger that the finding covers) when it is not empty. The findings list every `disagreement`, `defect` and `ambiguity` that covers the subject, and each one gives a case in the `decision` block of the subject. The block makes no ruling: a subject with no listed finding has the case `no-listed-finding`, with the tier to cite.
- The findings come from `oscal_findings/findings.json`, which `hatch run find-nist-defects` writes from the detectors and the reviews in `data/nist_findings/reviews.yaml`. Startup exits with code 2 when it, or the NIST files it was computed from, do not match their manifests.

### Version of documentation results

Each documentation result names the version it was built from, or says that no version fixes it (#66), in `version` (on each `query_oscal_documentation` item and in the `get_oscal_documentation` `origin`):

| Result | `version` |
|---|---|
| Requirement hit | `OSCAL v1.2.3`: the release tag of the bundled specification |
| Bundled page (OSCAL-Pages, awesome-oscal) | `OSCAL-Pages commit eeb69d73b286; no release tag fixes this page`. Neither repository has release tags, so the commit is the only version |
| User doc, Knowledge Base passage | `none: no release or commit fixes this content` |

### Specification and NIST tests

`oscal_specifications/` holds the profile resolution specification at the OSCAL release tag, NIST's test bindings (`resolution-testing.xml`), the spec tests (`spec-tests.json`), and `requirement-tests/` (test profiles, catalogs, `output-expected/`), byte-identical to upstream. `get_requirement` labels each test by kind. The tests are evidence of intent, not rules, and they carry different weight (the result's `evidence` says so for each kind it holds):

| Kind | What it shows |
|---|---|
| `spec-test` | A scenario of `spec-tests.json`: only what its selection expressions check |
| `implementation-test` | A test profile that `resolution-testing.xml` binds to the requirement; `pending` when NIST marks it so |
| `expected-output` | The whole catalog NIST expects for a test profile, so it can show more than the requirements that bind it. One that no requirement of the specification binds shows only the reading of its authors (`get_metaschema_source` lists it with a `note`) |

### 1. List OSCAL Models
**Tool**: `list_oscal_models`

Returns metadata about all available OSCAL model types including:
- Model descriptions and purposes
- OSCAL layer (Control, Implementation, Assessment)
- Formal and short names
- Release status (all currently GA)

Covers all 8 OSCAL models: Catalog, Profile, Mapping, Component Definition, System Security Plan, Assessment Plan, Assessment Results, and Plan of Action & Milestones. The model names are the valid values for `model_name`, `model`, and `model_type` parameters of the other tools.

**Parameters**: None

**Returns**: Dictionary mapping model names to their metadata

---

### 2. Get OSCAL Schema
**Tool**: `get_oscal_schema`

Retrieves JSON or XSD schemas for OSCAL models. OSCAL schemas are self-documenting, making this the primary tool for understanding model structure, properties, and requirements.

**Parameters**:
- `model_name` (str, required): OSCAL model name from `list_oscal_models`, or `"complete"` for all models (very large)
- `schema_type` (`"json"` | `"xsd"`, default `"json"`): Other values are rejected by input validation

**Returns**: Compact JSON text `{"origin": {...}, "schema": ...}`. For `json`, `schema` is the JSON schema object; for `xsd`, it is the XSD (XML) text, exactly as bundled. See [NIST origin of results](#nist-origin-of-results). The tool builds the JSON text itself because the MCP SDK serializes dict results with two-space indentation, which would make a JSON schema about 50% larger

---

### 3. List OSCAL Community Resources
**Tool**: `list_oscal_resources`

Lists the curated OSCAL community resources from [Awesome OSCAL](https://github.com/oscal-club/awesome-oscal): tools and software, educational content, example documents, articles, talks, and libraries.

**Parameters**:
- `offset` (int, default=0), `limit` (int, default=10, 1–100): Pagination

**Returns**: The standard paginated response (see [Common Return Format](#common-return-format)). Each item is one top-level list entry from the awesome-oscal markdown:
- `category`: The section heading the entry belongs to (`"General"` before the first heading)
- `text`: The entry's markdown, with continuation lines joined by single spaces

An `offset` past the end returns empty `items` with the correct `total`. A negative `offset` or a `limit` outside 1–100 raises an error.

---

### 4. Query Component Definitions
**Tool**: `query_component_definition`

Returns components (services, software, regions, etc.) and their control implementations from loaded Component Definitions. The main route is `list_documents` (`model_type="component-definition"`) and `list_child_elements` (`element_type="component"`) to find UUIDs and titles, then `query_component_definition`. `by_uuid` and `by_title` queries return a matching capability first, if one exists; use `list_child_elements` (`element_type="capability"`) and `get_capability` only for Component Definitions that contain capabilities.

**Parameters**:
- `component_definition_filter` (str, optional): UUID or exact title (case-insensitive) of one Component Definition to search
- `query_type` (`"all"` | `"by_uuid"` | `"by_title"` | `"by_type"`, default `"all"`): `by_title` matches the title, then property values; `by_type` filters components by their type (this tool only; `query_documents` has no `by_type`)
- `query_value` (str, optional): UUID, title, or component type to match. Required unless `query_type` is `"all"`
- `return_format` (`"raw"`, default `"raw"`): Only OSCAL JSON is supported
- `offset` (int, default=0), `limit` (int, default=10, 1–100): Pagination

**Returns**: When a capability matches, a dictionary with:
- `capability`: The capability as OSCAL JSON
- `component_count`: Number of entries in the capability's `incorporates-components` list (0 if absent)
- `offset`, `limit`, `total`, `hasMore`: Pagination metadata (always 0, 1, 1, false)
- `query_type`, `component_definitions_searched`, `filtered_by`

Otherwise, a dictionary with:
- `components`: Page of matching components as OSCAL JSON
- `total_count`: Total number of matching components across all pages
- `offset`, `limit`, `hasMore`: Pagination metadata
- `query_type`, `component_definitions_searched`, `filtered_by`

Capabilities and components are returned as the element's stored OSCAL JSON: hyphenated OSCAL property names (for example `incorporates-components`, `control-implementations`) with unset fields omitted rather than set to `null`. The output can be embedded in a component definition and validated as-is.

**Features**:
- Loads Component Definitions from local directory (including zip files)
- Supports remote URI loading when `OSCAL_ALLOW_REMOTE_URIS=true`
- Looks up capabilities and components through the OSCAL Store index by UUID, title, and type
- Can search by component properties

---

### 5. List Documents
**Tool**: `list_documents`

Returns a page of loaded OSCAL documents of one model type. Use it to find the UUID or title to pass to `query_documents` or, for Component Definitions, to `query_component_definition` (as `component_definition_filter`).

**Parameters**:
- `model_type` (str, required): One of the 8 OSCAL model types (`catalog`, `profile`, `component-definition`, `system-security-plan`, `assessment-plan`, `assessment-results`, `plan-of-action-and-milestones`, `mapping-collection`)
- `offset` (int, default=0), `limit` (int, default=10, 1–100): Pagination

**Returns**: The standard paginated response. Each item contains:
- `uuid`: Document UUID
- `title`: Document title
- `model_type`: The model type
- `childCount`: Number of child elements in the document. For a Component Definition this is Components plus Capabilities
- `sizeInBytes`: Size of the source document

An empty store, or a model type with no documents, returns an empty page with `total` 0.

---

### 6. Query Documents
**Tool**: `query_documents`

Returns loaded OSCAL documents of one model type with metadata and `childTypeCounts`, found by UUID or title, or all of them. Child elements are not returned inline: use `list_child_elements`, then `get_child_element`.

**Parameters**:
- `model_type` (str, required): As for `list_documents`
- `query_type` (`"all"` | `"by_uuid"` | `"by_title"`, default `"all"`): `by_title` matches the exact title, then falls back to full-text search. Other values (including `"by_type"`) are rejected
- `query_value` (str, optional): UUID or title to match. Required for `by_uuid` and `by_title`
- `offset` (int, default=0), `limit` (int, default=10, 1–100): Pagination

**Returns**: The standard paginated response. Each item contains `uuid`, `title`, `model_type`, `sizeInBytes`, and `childTypeCounts` (see [Query & List Tools](#query--list-tools-oscal-store)).

---

### 7. Query OSCAL Documentation
**Tool**: `query_oscal_documentation`

Searches OSCAL documentation for questions about concepts, best practices, and implementation guidance that the model schemas do not answer. Without a Knowledge Base ID, it runs a full-text search over the local documentation of both Origins: `bundled` (the OSCAL docs built into the bundled DB) and `user` (markdown files in `OSCAL_DOCUMENTS_DIR`). With a Knowledge Base ID, it interleaves Amazon Bedrock Knowledge Base results with local `user` documentation hits; if the Bedrock query fails, it falls back to the local search of both Origins.

**Parameters**:
- `query` (str, required): Question or search terms about OSCAL. Blank text returns an empty page
- `offset` (int, default=0), `limit` (int, default=10, 1–100): Pagination. A page may hold fewer items to fit the response budget

**Returns**: The standard paginated response. Each item contains:
- `title`: Document title
- `snippet`: Matching passage (local snippets are at most 200 characters)
- `docId`: Doc_ID to pass to `get_oscal_documentation`. Present only on local hits; Knowledge Base hits are snippet-only (see #47)

If a single item exceeds the budget, its `snippet` is shortened and the item gets `truncated: true`. Results never contain file paths.

**Bedrock configuration** (optional):
- `OSCAL_KB_ID` environment variable
- AWS credentials configured (via profile or environment)
- Optional: Set `OSCAL_AWS_PROFILE` to use specific AWS profile

---

### 8. Get OSCAL Documentation
**Tool**: `get_oscal_documentation`

Reads a local OSCAL documentation page verbatim, by the `docId` from a `query_oscal_documentation` hit. Use it when a snippet is not enough.

A Doc_ID is a UUID v5 derived from the document's Origin (`bundled` or `user`) and Relative_Name (its path relative to the scanned directory, `/`-separated; for a zip member, the zip's Relative_Name plus `/` and the member name). It stays the same across machines and rebuilds, and the same file name gives different Doc_IDs in the two Origins. OSCAL document UUIDs are not Doc_IDs.

**Parameters**:
- `doc_id` (str, required): `docId` from a `query_oscal_documentation` result
- `start_line` (int, default=1): 1-based first line to return
- `line_count` (int, default=200, 1–500): Maximum lines to return

**Returns**: Dictionary with:
- `docId`, `title`: The document's Doc_ID and title
- `origin`: The NIST source of an OSCAL-Pages page, or `server-version` only for other docs (see [NIST origin of results](#nist-origin-of-results))
- `start-line`, `end-line`: The 1-based, inclusive line range returned
- `total-lines`: Number of lines in the document
- `has-more`: Whether lines follow `end-line`; continue from `end-line` + 1
- `text`: The lines verbatim, with their line endings

**Key behaviors**:
- A response may hold fewer than `line_count` lines to fit the response budget, but always at least one line
- If that one line alone exceeds the budget, its text is shortened and the response gets `truncated: true`
- An unknown `doc_id` raises an error that does not repeat the value; an out-of-range `start_line` or `line_count` raises an error naming the valid range

---

### 9. Validate OSCAL Content
**Tool**: `validate_oscal_content`

Validates OSCAL JSON content through a multi-level pipeline:

| Level | What it checks | Implementation |
|-------|---------------|----------------|
| 1. Well-formedness | Valid JSON, is a dict | `json.loads()` |
| 2. JSON Schema | Conforms to NIST OSCAL schema | `jsonschema.Draft7Validator` with bundled schemas |
| 3. oscal-bindings model | The NIST schema's rules plus the rules the oscal-bindings contract adds (e.g. the RFC 3986 grammar for URI references) | `model_validate()` on the class from `MODEL_MAP` (`oscal_bindings.models`) |
| 4. Constraints | OSCAL metaschema constraints the JSON Schema cannot express (e.g. hash lengths, prop names, dangling references), duplicate JSON keys, lone surrogate escapes, depth and digit limits | typed `parse_<model>()` from `oscal_bindings`; reports `OscalParseError` entries as `{message, type, author}`, where `message` is `<location>: <msg>`, `location` is an RFC 9535 Normalized Path, and a constraint `msg` names its rule id |

Each entry in `levels` carries the level name: `well_formedness`, `json_schema`, `bindings_model`, or `constraints`. Each says whose rules it checks (#64):

- `json_schema` has `author: nist`. Each error names the location of the failing value below the root key (`metadata.last-modified: ...`), as the `bindings_model` level does. A `pattern` violation is a warning (`Pattern warning: ...`) and does not make the result invalid, because some NIST patterns have known defects; any other violation is an error. When the `bindings_model` level also rejects the value, the result is invalid through that level.
- `bindings_model` has `author: oscal-bindings` and `rules`, which states that the level checks the NIST schema's rules plus the contract's additions. Its errors are the lines of the pydantic error and carry no per-error `author` until cairn-proofs/oscal-bindings-specs#283 lets each failure name its rule.
- Each `constraints` entry has `type` (the oscal-bindings entry type, or `duplicate_key`) and `author`: `nist` for a `constraint_failure`, `oscal-bindings` for every other type.
- The result's `origin` has `server-version`, `oscal-bindings-version`, and `contract-version`: the oscal-bindings-specs release that the installed oscal-bindings pins, from the `CONTRACT_VERSIONS` table in `provenance.py` (`null` when the table has no entry). The table goes away when a binding reports its contract version at runtime (cairn-proofs/oscal-bindings-specs#282).

**Parameters**:
- `content` (str, required): OSCAL JSON document as a string
- `model_type` (str, optional): OSCAL model name (e.g. "catalog", "profile"). Auto-detected from the root key if omitted.

**Returns**: Dictionary with:
- `valid`: Overall validity (true only if all non-skipped levels pass)
- `model_type`: Detected or provided model type
- `levels`: Per-level results with `valid`, `errors`, `warnings`, `skipped`, and `skip_reason`, plus `author` (and `rules`) as above. A skipped level did not run: its `valid` is `null`, never `true`
- `origin`: The server, oscal-bindings, and contract versions

**Key behaviors**:
- If Level 1 fails, Levels 2-4 are skipped
- Level 4 needs no external tool. The parser checks constraints only on a document that conforms to the schema, so if Level 3 fails and the parser reports only schema faults, Level 4 is skipped; JSON faults Level 1 misses (duplicate keys, lone surrogates) are still reported
- Constraints that need linked documents (`check_remote_constraints`) are not checked
- The `bindings_model` level runs for all 8 OSCAL model types, including `mapping-collection`
- If the model class cannot be loaded, the `bindings_model` level reports `Failed to load the bundled schema for <model type>`
- Errors capped at 20 per level

---

### 10. Validate OSCAL File
**Tool**: `validate_oscal_file`

Validates an OSCAL JSON file through the same multi-level pipeline as `validate_oscal_content`.

**Parameters**:
- `file_uri` (str, required): Path or URI of an OSCAL JSON file. Remote URIs are rejected unless the server operator enables remote URIs.
- `model_type` (str, optional): OSCAL model name (e.g. "catalog", "profile"). Auto-detected from the root key if omitted.

**Returns**: Same structured validation results as `validate_oscal_content`

**Key behaviors**:
- Supports local file paths and `file://` URIs
- Remote URIs (http/https) are blocked by default; the operator enables them with `OSCAL_ALLOW_REMOTE_URIS=true`
- Remote requests respect `OSCAL_REQUEST_TIMEOUT` (default 30s)
- Delegates to `validate_oscal_content` after reading the file

---

### 11. List Child Elements
**Tool**: `list_child_elements`

Returns a page of child elements of one type (controls, components, capabilities, findings, and so on) across loaded documents. Capabilities are optional in OSCAL, so `element_type="capability"` returns an empty page when no loaded Component Definition contains any.

**Parameters**:
- `element_type` (str, required): One of the 14 child element types: `component`, `capability`, `control`, `group`, `import`, `modify`, `control-implementation`, `system-component`, `task`, `activity`, `result`, `finding`, `poam-item`, `mapping`. Each type belongs to one model (for example `control` to catalog)
- `parent_doc_uuid` (str, optional): UUID of one parent document to scope the listing. When omitted, elements across all documents are returned
- `offset` (int, default=0), `limit` (int, default=10, 1–100): Pagination

**Returns**: The standard paginated response. Each item contains:
- `id`: Element UUID or token ID
- `title`: Element title
- `element_type`: The element type
- `description`: Element description
- `parentDocumentTitle`: Title of the parent document
- `parentDocumentUuid`: UUID of the parent document
- `sizeInBytes`: Size of the element's OSCAL JSON, in UTF-8 bytes (0 when none is stored)

Get the element's OSCAL JSON with `get_child_element`.

---

### 12. Get Capability
**Tool**: `get_capability`

Retrieves a single capability by UUID with its full OSCAL representation. Use it only for Component Definitions that contain capabilities.

**Parameters**:
- `uuid` (str, required): UUID of the capability, from `list_child_elements` with `element_type="capability"`

**Returns**: The capability's stored OSCAL JSON (hyphenated OSCAL property names, unset fields omitted), or null if not found

---

### 13. About
**Tool**: `about`

Returns metadata about the MCP server itself.

**Parameters**: None

**Returns**: Dictionary containing:
- `version`: Server version
- `keywords`: Server keywords
- `oscal-version`: Supported OSCAL version, read from the bundled schemas
- `user-documents-loaded`: Number of documents in the store from `OSCAL_DOCUMENTS_DIR`, counting files unchanged since an earlier scan (0 when unset or the directory is missing)
- `nist-sources`: One entry per upstream NIST source (the schema release asset, the Metaschema sources, the OSCAL-Pages docs), each with `author` (`nist`), `repository`, `tag` where there is one, `commit`, the release asset where there is one, and `files`, which maps each upstream path to the SHA-256 of the bundled file
- `other-sources`: The same for each other bundled source (the AWS component definitions, the awesome-oscal list), with its `author`

---

## Query & List Tools (OSCAL Store)

The OSCAL Store provides a SQLite-backed index of all loaded OSCAL documents and their child elements. Three generic tools read it, and the model type or element type is an argument:

- **`query_documents`**: retrieve document metadata and per-type child element counts for one `model_type`, filtered by UUID or title
- **`list_documents`**: return summary metadata (UUID, title, model type, child count, size) for one `model_type`
- **`list_child_elements`**: list the child elements of one `element_type` (for example `control`, `component`, `finding`), optionally scoped to one parent document

Two cross-cutting tools, `text_search_oscal` and `get_child_element`, operate across all model types. To read a document's child elements, use `list_child_elements`, then `get_child_element`.

### Common Parameters for `query_documents`

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `model_type` | str | _(required)_ | One of the 8 OSCAL model types, for example `"catalog"` or `"component-definition"` |
| `query_type` | `"all"` \| `"by_uuid"` \| `"by_title"` | `"all"` | `by_title` matches the exact title, then falls back to full-text search. Other values (including `"by_type"`) are rejected |
| `query_value` | str | `None` | UUID or title to match (required for `by_uuid` and `by_title`) |
| `offset` | int | `0` | Zero-based pagination offset |
| `limit` | int | `10` | Maximum items to return, 1–100 |

Each `query_documents` item contains `uuid`, `title`, `model_type`, `sizeInBytes`, and `childTypeCounts`: a map from child element type to its count in that document (for example `{"control": 1007, "group": 20}`). Types with no elements are omitted, so a document without child elements has `{}`. Child elements are not returned inline. Items no longer carry `file_path`: tool results and client-facing error messages do not contain server storage locations (the DB path, scanned directories, stored file paths, or KB `s3://` URIs).

### Common Parameters for `list_documents`

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `model_type` | str | _(required)_ | One of the 8 OSCAL model types |
| `offset` | int | `0` | Zero-based pagination offset |
| `limit` | int | `10` | Maximum items to return, 1–100 |

### Common Return Format

`query_documents`, `list_documents`, `list_child_elements`, `list_oscal_resources`, and `text_search_oscal` return a paginated response dict. Budgeted tools (`text_search_oscal`, `query_oscal_documentation`) set `limit` to the number of items returned, so continue from `offset` + `limit`:

| Key | Type | Description |
|-----|------|-------------|
| `items` | list | Page of result objects |
| `total` | int | Total number of matching items |
| `offset` | int | Current pagination offset |
| `limit` | int | Requested page size |
| `hasMore` | bool | Whether additional pages exist beyond the current page |

### `list_child_elements`

`list_child_elements` lists child elements of one `element_type` within loaded documents. In addition to `offset` and `limit`, it accepts:

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `element_type` | str | _(required)_ | One of the 14 child element types (`component`, `capability`, `control`, `group`, `import`, `modify`, `control-implementation`, `system-component`, `task`, `activity`, `result`, `finding`, `poam-item`, `mapping`). Each type belongs to one model. |
| `parent_doc_uuid` | str | `None` | UUID of the parent document to scope the listing. When omitted, child elements across all documents are returned. |

Each returned item contains: `id`, `title`, `element_type`, `description`, `parentDocumentTitle`, `parentDocumentUuid`, `sizeInBytes`.

### `text_search_oscal`

Full-text search across all loaded OSCAL documents and child elements using SQLite FTS5. It matches titles, descriptions, catalog control prose (statement and guidance parts), and element IDs or document UUIDs, and indexes pending documents before searching. Documentation pages are excluded; use `query_oscal_documentation` for them. Results that match every search term come first, then by relevance.

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `query_text` | str | _(required)_ | Full-text search terms |
| `oscal_model_type` | str | `None` | Filter results to a specific OSCAL model type (e.g. `"catalog"`, `"system-security-plan"`). When omitted, all model types are searched. |
| `offset` | int | `0` | Zero-based pagination offset |
| `limit` | int | `10` | Maximum items to return, 1–100. A page may hold fewer to fit the response budget |

Returns the standard paginated response. Each item contains:
- `entity_type`: `document` or `child_element`
- `entity_id`: The Element_ID of a child hit (pass it to `get_child_element`) or the Document_UUID of a document hit (pass it to `query_documents` with `by_uuid`)
- `title`, `model_type`
- `description`: At most 500 characters, then `…`
- `parentDocumentUuid`: Child hits only; pass it to `get_child_element` as `parent_doc_uuid`

Items carry no file paths or internal row IDs.

### `get_child_element`

Retrieve a single child element by its identifier (UUID or token ID), with optional parent document scoping.

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `element_id` | str | _(required)_ | UUID or token ID of the child element (e.g. `"ac-1"` for a catalog control, or a UUID for tasks, findings, etc.). Token IDs are unique only within one document. |
| `parent_doc_uuid` | str | `None` | UUID of the parent document to narrow the search. Recommended for token-based IDs that may not be globally unique. |

Returns a dict with keys: `id`, `title`, `element_type`, `description`, `parentDocumentTitle`, `parentDocumentUuid`, `raw_json`, or `None` if not found. If `element_id` is ambiguous across documents and `parent_doc_uuid` is omitted, returns an error dict with `error: "ambiguous_element_id"` and a list of matching parent document UUIDs.

---

## Implementation Details

### Tool Registration
Tools are registered in `main.py` using the MCP Python SDK's `MCPServer` (formerly `FastMCP`). Tool functions are collected by `get_tool_list()` in `tools/__init__.py`, which gathers the original tools, the generic tools and search tools from `query_oscal_models.py`, and `query_oscal_documentation` and `get_oscal_documentation` from `query_documentation.py` (always included). The `about` tool is registered separately in `main.py` as an MCP-server-only tool, with its description from `descriptions.ABOUT_DESCRIPTION`. The server `instructions` (`descriptions.SERVER_INSTRUCTIONS`) end with the Routing_Guide.

Every tool that takes the MCP context declares `ctx: Context | None = None` as its last parameter. The MCP SDK hides it from the `inputSchema` by type, and `oscal_agent.agent_tools()` gives the Strands Agent copies of the tools with `ctx` removed from their specs, so both expose the same parameters.

### Dependencies
- **strands**: Provides the `@tool` decorator for tool definitions
- **MCPServer** (MCP Python SDK v2): MCP server framework
- **oscal-bindings**: OSCAL Pydantic models (`oscal_bindings.models`), used for model validation and document parsing
- **OscalStore**: SQLite-backed content indexing and full-text search (`oscal_store.py`)
- **boto3**: AWS SDK (for documentation queries)
- **requests**: HTTP client (for remote Component Definition loading)
- **jsonschema**: JSON Schema validation (transitive dependency)

### Utilities
The `utils.py` module provides shared functionality:
- `OSCALModelType`: Enum of OSCAL model types
- `MODEL_MAP`: Mapping of each `OSCALModelType` to its `oscal_bindings.models` class. This is the single source of OSCAL model classes; the validator (`validate_oscal_content.py`) and the store (`oscal_store.py`) both read it
- `schema_names`: Mapping of model names to schema file names
- `ROOT_KEY_TO_MODEL_TYPE`: Reverse mapping from JSON root keys to model types
- `load_oscal_json_schema()`: Load bundled OSCAL JSON schemas
- `paginate()`: Build the standard paginated response from a list
- `paginate_within_budget()`, `budget_page()`: Build a paginated response that fits `RESPONSE_BUDGET`, shortening an oversized single item and marking it `truncated`
- `check_line_range()`, `lines_within_budget()`: Validate and return a budgeted line range (`get_metaschema_source`, `get_oscal_documentation`)
- `try_notify_client_error()`: Helper for error notifications
- `verify_package_integrity()`: Package integrity verification

The `sources.py` module is the registry of authors and bundled sources (#64). The `provenance.py` module builds the `origin` of each result, `about`'s `nist-sources` and `other-sources`, and the validation `origin` (with the `CONTRACT_VERSIONS` table) from the bundles' `provenance.json` and `hashes.json` files and the store's doc sources. `paginate_with_origin()` wraps `paginate_within_budget()` and keeps the page with its `origin` within `RESPONSE_BUDGET`.

The `descriptions.py` module holds the shared tool text: `ParamDoc`, the reusable `Annotated` parameter aliases (`Offset`, `Limit`, `ParentDocUuid`, `TargetSelector`, and others), `ABOUT_DESCRIPTION`, and the Routing_Guide. The `tool_budget.py` module holds the description size limits and the pure checks the budget tests run.

The `fts_query.py` module turns caller text into quoted FTS5 phrases with stop words removed, so hyphenated terms such as `ac-2` work. `text_search_oscal`, `query_oscal_documentation`, and the `by_title` full-text fallback all use it.

The `query_oscal_models.py` module provides the generic tools `list_documents`, `query_documents`, and `list_child_elements`, plus `text_search_oscal` and `get_child_element`.

### Configuration
Tools respect configuration from `config.py`, including:
- `component_definitions_dir`: deprecated, no effect; use `oscal_documents_dir` (`OSCAL_DOCUMENTS_DIR`)
- `allow_remote_uris`: Enable/disable remote URI loading
- `request_timeout`: Timeout for remote requests
- `knowledge_base_id`: Bedrock Knowledge Base ID
- `aws_profile`: AWS profile for Bedrock queries
- `log_level`: Logging level
- `oscal_documents_dir`: Directory containing user OSCAL JSON files
- `oscal_store_db_path`: Path to persistent SQLite database
- `oscal_store_cache_size`: Maximum parsed documents in LRU cache
