# Developing MCP Server for OSCAL


### Install from Source

1. Clone the repository:
```bash
git clone https://github.com/dfkunstler/mcp-server-for-oscal.git
cd mcp-server-for-oscal
```

2. [Install Hatch](https://hatch.pypa.io/latest/install/). (e.g., `pipx install hatch`)

3. [Install uv](https://docs.astral.sh/uv/getting-started/installation/) (e.g., `pipx install uv`)

4. Setup the default environment and install project in dev mode
```bash
hatch env create
```

## Configuration

The server can be configured through environment variables or command-line arguments.

### Environment Variables

Create a `.env` file from the template and set the relevant values:
```
cp dotenv.example .env
```

See [dotenv.example](dotenv.example) for available options. Key environment variables:

| Variable | Description | Default |
|----------|-------------|---------|
| `BEDROCK_MODEL_ID` | Bedrock model for agent features | `us.anthropic.claude-sonnet-4-20250514-v1:0` |
| `OSCAL_KB_ID` | AWS Bedrock Knowledge Base ID (enables `query_oscal_documentation`) | _(empty — tool not registered)_ |
| `AWS_PROFILE` | AWS profile for Bedrock access | _(default credentials)_ |
| `AWS_REGION` | AWS region | _(SDK default)_ |
| `LOG_LEVEL` | Server log level | `INFO` |
| `OSCAL_MCP_SERVER_NAME` | Server name | `OSCAL` |
| `OSCAL_MCP_TRANSPORT` | Transport protocol (`stdio` or `streamable-http`) | `stdio` |
| `OSCAL_MCP_HOST` | Server host (for streamable-http) | `127.0.0.1` |
| `OSCAL_MCP_STATELESS_HTTP` | Stateless HTTP mode | `false` |
| `OSCAL_ALLOW_REMOTE_URIS` | Allow `validate_oscal_file` to fetch remote URIs | `false` |
| `OSCAL_REQUEST_TIMEOUT` | Timeout for remote requests (seconds) | `30` |
| `OSCAL_MAX_URI_DEPTH` | Max URI depth for remote loading | `3` |
| `OSCAL_COMPONENT_DEFINITIONS_DIR` | **Deprecated**, no effect. Use `OSCAL_DOCUMENTS_DIR`. | `component_definitions` |
| `OSCAL_DOCUMENTS_DIR` | Directory containing your own OSCAL JSON files (catalogs, SSPs, profiles, etc.) | _(empty — not scanned)_ |
| `OSCAL_STORE_DB_PATH` | Path to a persistent SQLite database (reused across restarts when set) | _(empty — in-memory only)_ |
| `OSCAL_STORE_CACHE_SIZE` | Max parsed OSCAL documents in the in-memory LRU cache | `100` |
| `OSCAL_AGENT_MAX_TOKENS` | Agent max tokens | `4096` |
| `OSCAL_AGENT_MAX_RETRY_ATTEMPTS` | Agent retry attempts | `4` |
| `OSCAL_AGENT_RETRY_INITIAL_DELAY` | Initial retry delay (seconds) | `2` |
| `OSCAL_AGENT_RETRY_MAX_DELAY` | Max retry delay (seconds) | `60` |
| `OSCAL_AGENT_SESSION_STORAGE` | Session storage backend (`file` or `s3`) | _(empty — disabled)_ |
| `OSCAL_AGENT_SESSION_DIR` | Local directory for file-based session storage | `.oscal_sessions` |
| `OSCAL_AGENT_SESSION_S3_BUCKET` | S3 bucket for S3-based session storage | _(empty)_ |
| `OSCAL_AGENT_SESSION_S3_PREFIX` | S3 key prefix for session storage | `oscal-agent-sessions/` |
| `OSCAL_AGENT_CONVERSATION_MANAGER` | Conversation manager type (`sliding-window`, `summarizing`, or `null`) | _(empty — SDK default)_ |

### AWS Setup

AWS credentials are required for the OSCAL agent (`oscal-agent`) and optional for the MCP server:

1. **AWS Credentials**: Configure AWS credentials using AWS CLI, environment variables, or IAM roles
2. **Bedrock Access**: Ensure your AWS account has access to Amazon Bedrock (required for the OSCAL agent; optional for the MCP server)
3. **Knowledge Base** _(optional)_: Set `OSCAL_KB_ID` to enable the `query_oscal_documentation` tool with a Bedrock Knowledge Base

The MCP server runs without AWS credentials by default — all bundled content (schemas, component definitions, documentation) is available locally. AWS is only needed if you enable the documentation query tool or use the standalone agent.

## Usage

### Running the Server

Start the MCP server:

```bash
# Using hatch (for development, streamable-http transport)
hatch run http-server

# With custom configuration
python -m mcp_server_for_oscal.main --aws-profile myprofile --log-level DEBUG
```

### Running the Agent

The package also includes a standalone OSCAL agent (requires AWS Bedrock access):

```bash
# Via entry point
oscal-agent

# Or via module
python -m mcp_server_for_oscal.oscal_agent

# With session persistence (file-based)
oscal-agent --session-storage file

# Resume a previous session
oscal-agent --session-storage file --session-id <your-session-id>

# With S3 session storage
oscal-agent --session-storage s3 --session-s3-bucket my-bucket

# With conversation management
oscal-agent --session-storage file --conversation-manager summarizing
```

### Command Line Options

```bash
python -m mcp_server_for_oscal.main --help
```

Available options:
- `--aws-profile`: AWS profile name for authentication
- `--log-level`: Logging level (DEBUG, INFO, WARNING, ERROR)
- `--bedrock-model-id`: Override the Bedrock model ID
- `--knowledge-base-id`: Override the knowledge base ID

Agent-specific options (for `oscal-agent`):
- `--session-id`: Session ID for resuming a previous conversation
- `--session-storage`: Session storage backend (`file` or `s3`)
- `--session-dir`: Local directory for file-based session storage
- `--session-s3-bucket`: S3 bucket for S3-based session storage
- `--session-s3-prefix`: S3 key prefix for session storage
- `--conversation-manager`: Conversation manager type (`sliding-window`, `summarizing`, or `null`)
- `--query`: Run a single query and exit (non-interactive mode)
- `--max-tokens`: Maximum tokens for agent responses

### Setup Development Environment

```bash

# Or using hatch
hatch shell
```

### Running Tests

```bash
# Run full test suite (invokes type checking, security scan, pytest, code coverage, etc.)
hatch run tests

# Run a specific test
hatch test tests/tools/test_validate_oscal_content.py::TestValidateOscalContent
```

### Code Quality

```bash
# Type checking
hatch run typing

# Opinionated formatting and linting using Ruff (drop --fix to check only)
hatch check fmt --fix
hatch check code --fix
```

### Updating Bundled Content

```bash
# Update bundled OSCAL schemas from NIST
hatch run update-oscal-schemas

# Regenerate hash manifests for bundled content
hatch run rehash
```

### Updating OSCAL Schemas

To update the bundled OSCAL schemas manually:

```bash
./bin/update-oscal-schemas.sh
```

### Updating the findings about the NIST sources

The Metaschema tools report accepted findings about the bundled NIST sources (#65). The detectors in `bin/nist_findings/` read only the bundled NIST files and the fixed oracles in `data/nist_findings/` (`sample_values.json`, `utc_offsets.json`). A person reviews every candidate in `data/nist_findings/reviews.yaml`, and `src/mcp_server_for_oscal/oscal_findings/findings.json` is the published join. After a NIST bump, run these steps in this order. The detectors load the Metaschema through its manifest, so the NIST manifests must be current first:

```bash
hatch run update-oscal-schemas   # 1. new NIST files
hatch run rehash                 # 2. NIST manifests
hatch run find-nist-defects      # 3. writes candidates.json; lists the candidates to review and exits 1
# 4. edit data/nist_findings/reviews.yaml: one record per candidate (key, digest, decision, class, reason)
hatch run find-nist-defects      # 5. publishes findings.json; exits 0 when every candidate is reviewed
hatch run rehash                 # 6. manifest of oscal_findings/
```

A review record stores the digest of its candidate's content, so changed NIST text needs a new review, and a record whose candidate is gone (NIST fixed the defect) must be removed. The tests fail until both hold. `update-oscal-schemas` does not run the detectors. The server checks at startup that `findings.json` was computed from the bundled NIST files.

## Project Structure

```
mcp-server-for-oscal/
├── src/mcp_server_for_oscal/       # Main package
│   ├── __init__.py
│   ├── __main__.py                 # Module entry point
│   ├── main.py                     # MCP server setup, CLI arg parsing, startup integrity checks
│   ├── config.py                   # Config class — loads env vars, CLI overrides, singleton config
│   ├── oscal_agent.py              # Strands agent integration (CLI + session management)
│   ├── oscal_store.db              # Pre-built SQLite database with bundled OSCAL content index
│   ├── hashes.json                 # Hash manifest for package-level bundled content
│   ├── oscal_schemas/              # Bundled OSCAL JSON & XSD schemas + hashes.json manifest
│   ├── oscal_metaschema/           # Bundled OSCAL Metaschema modules + shared-constraints/ + hashes.json manifests
│   ├── oscal_specifications/       # Profile resolution specification + NIST tests at the release tag (#66)
│   ├── oscal_datatypes/            # metaschema-datatypes.xsd at the commit the release pins (#66)
│   ├── oscal_findings/             # accepted findings about the NIST sources + hashes.json (#65)
│   └── tools/                      # MCP tool implementations (one tool per file)
│       ├── __init__.py             # get_tool_list() — canonical tool registry
│       ├── utils.py                # Shared: OSCALModelType enum, schema loading, hash verification
│       ├── get_allowed_values.py   # Metaschema allowed-values lookup
│       ├── get_constraints.py      # Metaschema constraint lookup (all constraint types)
│       ├── find_references_to.py   # Metaschema key references to an assembly (index-has-key)
│       ├── get_definition.py       # Metaschema definition lookup (docs, flags, model, constraints)
│       ├── get_metaschema_source.py # Bounded line range of a bundled NIST source file
│       ├── get_requirement.py      # Profile resolution requirement with its NIST tests
│       ├── find_oscal_fact.py      # Evidence about one subject from the NIST sources, in tier order
│       ├── json_schema_index.py    # Index of the bundled JSON Schema (objects, datatypes, formats)
│       ├── model_graph.py          # Graph of the Metaschema model shared with the findings detectors
│       ├── standards.py            # Names and URLs of the standards that the NIST sources cite
│       ├── specification_index.py  # Index of the bundled specification and NIST tests
│       ├── datatype_index.py       # Index of the bundled datatypes XSD
│       ├── safe_xml.py             # pyexpat reader with no DTD or entities
│       ├── get_schema.py
│       ├── list_models.py
│       ├── list_oscal_resources.py
│       ├── metaschema_common.py    # Helpers shared by the Metaschema tools
│       ├── metaschema_index.py     # Safe loader and index of the bundled Metaschema modules
│       ├── metaschema_paths.py     # Constraint target / Target_Selector string algorithms
│       ├── oscal_store.py          # OscalStore — SQLite-backed content indexing and FTS5 search
│       ├── query_component_definition.py
│       ├── query_documentation.py
│       ├── query_oscal_models.py   # Query/list tools for all OSCAL model types
│       └── validate_oscal_content.py
├── data/                           # Bundled content (not in src package)
│   ├── component_definitions/      # AWS component definitions (zip) + hashes.json
│   └── oscal_docs/                 # OSCAL documentation + hashes.json
├── tests/                          # Test suite (mirrors src structure)
│   ├── conftest.py                 # Shared fixtures, pytest markers (unit, integration, slow)
│   ├── fixtures/                   # JSON test fixtures
│   └── tools/                      # Per-tool test files
├── bin/                            # Utility scripts (update_hashes.py, update-oscal-schemas.sh)
├── conf/
│   ├── agentcore/                  # Dockerfile for Bedrock AgentCore deployment (local dev only)
│   ├── mcpb/                       # MCP Bundle template (manifest.json, pyproject.toml, src/server.py)
│   └── powers/oscal/               # Kiro Power config (POWER.md, mcp.json)
├── private/docs/                   # Generated reports (coverage, bandit) — not committed
├── pyproject.toml                  # Project metadata, dependencies, hatch config, tool settings
├── server.json                     # MCP Registry server metadata
├── _version.py                     # Auto-generated version file (hatch-vcs)
└── requirements.txt                # Pinned dependencies for reproducible builds
```

## Build system (Hatch)

This uses the [hatch](https://hatch.pypa.io/latest/) build system.

A number of scripts and commands exist in `pyproject.toml` under the `scripts`
configurations with more documentation in the comments of `pyproject.toml`.
Running a script for a specific environment is simply running 
`hatch run <env_name>:<script>`.  You can omit the `<env_name>` for those under
the `default` environment. 

`hatch run tests`
This is the primary test command. It runs typing (mypy), security scanning (bandit), pytest, and coverage.

`hatch run release`
This is the release command. It runs the full test suite (`hatch run tests`), then `hatch run package`.

`hatch run package`
The packaging half of `release`, without tests: refreshes the NIST docs, builds the DB, builds the wheel, and builds the MCP Bundle. CI's `build` job runs this.

`hatch run build-mcpb`
Packages the most recently built wheel in `build/` as an [MCP Bundle](https://github.com/modelcontextprotocol/mcpb) (`build/mcp-server-for-oscal-<version>.mcpb`) for one-click installation in Claude Desktop and other MCPB-compatible hosts. Run `hatch build` first. Requires `uv` and `npx` (Node.js) on your PATH. The bundle template lives in `conf/mcpb/`: `manifest.json` (metadata and user-configurable settings), `pyproject.toml` (installs the bundled wheel), and `src/server.py` (entry point). The bundle uses the MCPB `uv` server type, so the host installs Python and the dependencies pinned in the generated `uv.lock`; no platform-specific packages are shipped in the bundle. Attach the `.mcpb` file to the GitHub release so users can download it.

`hatch test`
This runs pytest and coverage directly.

`hatch run typing`
This runs mypy for static type checking.

`hatch check fmt --fix` / `hatch check code --fix`
Formats and lints your code using ruff (replaces the deprecated `hatch fmt`). Omit `--fix` to report without changing files.

`hatch run rehash`
Regenerates SHA-256 hash manifests for all bundled content directories, including `oscal_metaschema/`, `oscal_metaschema/shared-constraints/`, `oscal_specifications/` (one manifest per subdirectory), `oscal_datatypes/`, and `oscal_findings/`. Manifests must match this generated format byte for byte, so don't edit them by hand.

`hatch run update-oscal-schemas`
Downloads and updates the bundled OSCAL schemas, Metaschema modules, profile resolution specification with its NIST tests, and datatypes XSD from NIST. Set `CURRENT_RELEASE_VERSION`, `CURRENT_RELEASE_COMMIT` (the full commit SHA that tag `v<version>` points to), and `CURRENT_RELEASE_SHA256` (SHA-256 of the release asset `oscal-<version>.zip`; the script fails on a mismatch) in `bin/update-oscal-schemas.sh` first. Also set `METASCHEMA_XSLT_COMMIT`, `METASCHEMA_COMMIT`, and `METASCHEMA_TAG` to the submodule chain the release pins (the script shows how to read them; `bin/update_oscal_specifications.py` checks them through the GitHub API). Then run `hatch run rehash`.

`hatch run find-nist-defects`
Runs the detectors over the bundled NIST files, writes `data/nist_findings/candidates.json`, joins it with `data/nist_findings/reviews.yaml`, and writes `oscal_findings/findings.json`. Exits 1 while a candidate has no review, a review's digest no longer matches, or a review names no current candidate (see "Updating the findings about the NIST sources"). Run `hatch run rehash` afterwards.

`hatch run update`
Re-locks `requirements.txt` and syncs the default env. It compiles with `--upgrade`, so it bumps every dependency to the latest version `pyproject.toml` allows, not only the one you changed. After raising a pin in `pyproject.toml`, the first run fails: the default env syncs against the old `requirements.txt` under `UV_CONSTRAINT` before the script runs. Hand-edit that pin in `requirements.txt` to the new version first, then run `hatch run update`.

`hatch run http-server`
Starts the MCP server with `streamable-http` transport (development only).

