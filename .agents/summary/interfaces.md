# Interfaces

<!-- tags: api, mcp-tools, cli, env-vars, integration-points -->

## MCP tools

Every tool except `about` comes from `tools.get_tool_list()`. `ctx: Context | None` is injected by MCP. Store-backed list and query tools take `offset` (≥0) and `limit` (1–100, default 10) and return a page response (see data_models.md).

| Group | Tools | Key params | Backing |
|---|---|---|---|
| Static | `list_oscal_models`, `get_oscal_schema` | `model_name` (default `complete`), `schema_type` `json`/`xsd` | `list_models.py`, `oscal_schemas/` |
| Resources/docs | `list_oscal_resources`, `query_oscal_documentation`, `get_oscal_documentation` | `query`, `offset`, `limit`; `doc_id`, `start_line`, `line_count` | store `documentation` rows; Bedrock KB. Search returns a page of `{title, snippet, docId?}` (KB hits have no `docId`; KB mode merges `user`-Origin docs); fetch returns a verbatim line range with `end-line`/`has-more` |
| Validation | `validate_oscal_content`, `validate_oscal_file` | `content` / `file_uri`, optional `model_type` | schemas, oscal-bindings models and `parse_*` constraint checks |
| Component Definition | `query_component_definition`, `get_capability` | `component_definition_filter`, `query_type` ∈ `all, by_uuid, by_title, by_type`, `query_value`, `uuid` | `OscalStore` + oscal-bindings `ComponentDefinition`; components/capabilities are returned as stored OSCAL JSON (hyphenated keys). To list Component Definitions, components, or capabilities, use `list_documents` (`model_type="component-definition"`) and `list_child_elements` (`element_type` `component` or `capability`) |
| Documents | `list_documents`, `query_documents` | `model_type` (the 8 model types, including `component-definition`), `query_type`, `query_value` | `OscalStore.list_documents` / `OscalStore.query` |
| Child elements | `list_child_elements` | `element_type` (14 values, each belongs to one model type), `parent_doc_uuid` | `OscalStore.list_child_elements`; items carry `sizeInBytes` and no `raw_json` |
| Cross-cutting | `text_search_oscal`, `get_child_element` | `query_text`, `oscal_model_type`; `element_id`, `parent_doc_uuid` | FTS5 over title, description, and element ID (documentation excluded; catalog controls include their prose); child hits carry `entity_id` + `parentDocumentUuid` for `get_child_element`; ambiguous token IDs return `{"error": "ambiguous_element_id", ...}` |
| Server-only | `about` | none | `{version, keywords, oscal-version}` |

### Validation pipeline contract

```mermaid
flowchart LR
    In[content string] --> L1{1. well_formedness<br/>json.loads, root is object}
    L1 -- fail --> Skip[levels 2-4 skipped]
    L1 -- ok --> MT{model_type given<br/>or detected from root key?}
    MT -- no --> Err[invalid result]
    MT -- yes --> L2[2. json_schema<br/>Draft7 + regex pattern handler<br/>max 20 errors]
    L2 --> L3[3. model<br/>oscal-bindings model_validate]
    L3 --> L4{4. constraints<br/>oscal-bindings parse_&lt;model&gt;}
    L4 -- only schema faults after a model failure --> S4[skipped]
    L4 -- else --> R4[constraint failures, duplicate keys, limits<br/>location: msg, max 20 errors]
    S4 --> Out[valid = all non-skipped levels valid]
    R4 --> Out
```

`validate_oscal_file` accepts local paths and `file://` URIs. http(s) is refused unless `OSCAL_ALLOW_REMOTE_URIS=true`, and then uses `OSCAL_REQUEST_TIMEOUT`.

## Command-line entry points (`[project.scripts]`)

| Command | Target | Flags |
|---|---|---|
| `mcp-server-for-oscal`, `mcp_server_for_oscal`, `server` | `main:main` | `--aws-profile`, `--log-level`, `--bedrock-model-id`, `--knowledge-base-id`, `--transport` |
| `oscal-agent`, `oscal_agent` | `oscal_agent:main` | the above plus `--query`, `--max-tokens`, `--session-id`, `--session-storage file\|s3`, `--session-dir`, `--session-s3-bucket`, `--session-s3-prefix`, `--conversation-manager sliding-window\|summarizing\|null` |

CLI values take precedence over env vars. `--aws-profile` is parsed by the server but is not passed to `update_from_args`, so the server only uses the `AWS_PROFILE` env var.

## Environment variables

All are read once by `Config.__init__` (the full table is in DEVELOPING.md; template in `dotenv.example`).

| Group | Variables |
|---|---|
| Server | `OSCAL_MCP_SERVER_NAME`, `OSCAL_MCP_TRANSPORT`, `OSCAL_MCP_HOST`, `OSCAL_MCP_STATELESS_HTTP`, `LOG_LEVEL` |
| Store | `OSCAL_DOCUMENTS_DIR` (relative paths resolve against the package dir), `OSCAL_STORE_DB_PATH`, `OSCAL_STORE_CACHE_SIZE` |
| Remote fetch | `OSCAL_ALLOW_REMOTE_URIS`, `OSCAL_REQUEST_TIMEOUT`, `OSCAL_MAX_URI_DEPTH` |
| AWS | `AWS_PROFILE`, `AWS_REGION`, `BEDROCK_MODEL_ID`, `OSCAL_KB_ID` |
| Agent | `OSCAL_AGENT_MAX_TOKENS`, `OSCAL_AGENT_MAX_RETRY_ATTEMPTS`, `OSCAL_AGENT_RETRY_INITIAL_DELAY`, `OSCAL_AGENT_RETRY_MAX_DELAY`, `OSCAL_AGENT_SESSION_*`, `OSCAL_AGENT_CONVERSATION_MANAGER` |
| Deprecated | `OSCAL_COMPONENT_DEFINITIONS_DIR` (no effect; a warning is logged once at startup) |

Env vars appear in four places: `config.py`, `dotenv.example`, `server.json` (registry, partial list checked by `test_server_json.py`), and `conf/mcpb/manifest.json` + `conf/mcpb/src/server.py` (`USER_CONFIG_ENV`).

## External integration points

```mermaid
graph LR
    S[Server/Agent] -->|bedrock-agent-runtime.retrieve| KB[(Bedrock KB)]
    A[Agent] -->|BedrockModel| BR[(Bedrock runtime)]
    A -->|S3SessionManager| S3[(S3 bucket)]
    V[validate_oscal_file] -->|requests.get, opt-in| Web[(http/https)]
    Build[bin scripts] -->|curl| GH[(GitHub: NIST OSCAL, OSCAL-Pages, awesome-oscal, AWS cdefs)]
    CI[CI] -->|mcp-publisher| Reg[(MCP Registry)]
    CI -->|trusted publishing| PyPI[(PyPI)]
```
