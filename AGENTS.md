# AGENTS.md

<!-- tags: agents, navigation, entry-point -->

Starting point for AI agents working in this repo. Detailed generated docs are in `.agents/summary/` (start with `index.md`). For product usage see [README.md](README.md); for setup and the env var table see [DEVELOPING.md](DEVELOPING.md); for process see [CONTRIBUTING.md](CONTRIBUTING.md).

## Contents

- [Rules that always apply](#rules-that-always-apply): hatch-only execution, no `cd`, oscal-bindings-first, git and branch policy (pointers to `.kiro/steering`)
- [Code map](#code-map): where each subsystem lives and its entry points
- [How a tool is wired](#how-a-tool-is-wired): summary of adding or changing an MCP tool, with a link to the full authoring rules
- [OscalStore essentials](#oscalstore-essentials): DB modes, lazy indexing, integrity
- [Repo-specific scripts](#repo-specific-scripts): hatch scripts that are not obvious
- [Non-obvious conventions and gotchas](#non-obvious-conventions-and-gotchas)
- [CI and release facts](#ci-and-release-facts)
- [Custom Instructions](#custom-instructions)

## Rules that always apply

<!-- tags: steering, policy, hatch, git -->

These rules are defined in `.kiro/steering/`. Read the files for detail; they take precedence over this summary.

| Rule | Source |
|---|---|
| Run all Python through `hatch` (`hatch test`, `hatch run <script>`, `hatch run python ...`). Never call `python`, `pytest`, `mypy`, `ruff`, or `bandit` directly, and pass pytest flags after `--` | `hatch.md` |
| Never prefix commands with `cd`; set the working directory instead. Repeat this rule to any subagent you delegate to | `~/.kiro/steering/no-cd-prefix.md` |
| Use `oscal-bindings` for OSCAL models, validation, and serialization: model classes only via `MODEL_MAP` (`model_validate`), and the typed `parse_*` helpers where full validity (metaschema constraints, duplicate keys) is needed; document why if you don't | `oscal-bindings.md` |
| Follow the tool authoring rules (wiring steps, Description_Shape, `ParamDoc` parameters, size budgets, sync targets) when adding or changing an MCP tool | `tool-authoring.md` |
| Work on a feature branch tied to a GitHub issue, put `#<issue>` in commits, run `hatch run tests` before committing, and stage only your own files. Never commit to `main` or push without explicit approval | `git-strategy.md` |
| `structure.md`, `product.md`, and `tech.md` are partly stale (see `.agents/summary/review_notes.md`). Prefer this file and the code | |

## Code map

<!-- tags: layout, components, entry-points -->

| Path | What lives there | Entry point |
|---|---|---|
| `src/mcp_server_for_oscal/main.py` | MCP server (`build_server()` creates the `MCPServer` with `SERVER_INSTRUCTIONS`, MCP SDK v2), CLI args, startup integrity check, store init, tool registration, `about` tool | `main()`; console scripts `mcp-server-for-oscal`, `server` |
| `src/mcp_server_for_oscal/oscal_agent.py` | Strands + Bedrock agent: `create_oscal_agent()`, `agent_tools()` (the Agent gets tool copies with `ctx` stripped from their specs), session (file/S3) and conversation managers, observability hook | `main()`; `oscal-agent` |
| `src/mcp_server_for_oscal/config.py` | `Config` singleton `config`, read from env and `.env` at import | |
| `src/mcp_server_for_oscal/tools/__init__.py` | `get_tool_list()`: the single tool registry used by both server and agent | |
| `tools/descriptions.py` | `ParamDoc`, shared `Annotated` parameter aliases, `ABOUT_DESCRIPTION`, the Routing_Guide and `SERVER_INSTRUCTIONS` | |
| `tools/tool_budget.py` | Budget_Module: `tools/list` size limits and pure checks used by `tests/test_tool_budget.py` and `bin/build_mcpb.py` | |
| `tools/oscal_store.py` | `OscalStore`: SQLite + FTS5 index of all OSCAL docs, lazy child extraction, oscal-bindings model parsing with an LRU cache, document provenance (Origin, Relative_Name, Doc_ID) and in-place schema upgrade | |
| `tools/fts_query.py` | Pure FTS5 query normalization: caller text → deduplicated Search_Terms (stop words dropped, at most 16) → quoted, column-scoped phrases, plus `LIKE` patterns for the fallback. No caller character reaches FTS5 as syntax | |
| `tools/query_component_definition.py` | Two Component Definition tools: `query_component_definition` (capability-first, scoped by cdef UUID or exact title) and `get_capability`. Listing Component Definitions, components, and capabilities goes through `list_documents` and `list_child_elements` | |
| `tools/query_oscal_models.py` | Five tools: `list_documents` and `query_documents` (take `model_type`, any of the 8 model types), `list_child_elements` (takes `element_type`, optional `parent_doc_uuid`; items carry `sizeInBytes`), `text_search_oscal`, `get_child_element`. Search and fetch pair: a `text_search_oscal` child hit's `entity_id` and `parentDocumentUuid` go to `get_child_element` | |
| `tools/validate_oscal_content.py` | 4-level validation: JSON → JSON Schema (`regex` pattern handler; `author: nist`; pattern violations are warnings) → `bindings_model` (oscal-bindings via `MODEL_MAP`; `author: oscal-bindings`) → constraints (per-entry `author`) (typed oscal-bindings `parse_*`: metaschema constraints, duplicate keys, limits) | |
| `tools/metaschema_index.py` | Safe `pyexpat` loader and index of the bundled Metaschema modules: definitions, constraints, import graph, `ModelScope`; process-wide `get_index()` singleton | |
| `tools/metaschema_paths.py` | Pure string algorithms: constraint target → normalized paths and conditions; Target_Selector validate/parse/compose | |
| `tools/get_allowed_values.py` | `get_allowed_values` tool: `allowed-values` lookup by model and Target_Selector (structural match, paginated) | |
| `tools/get_constraints.py` | `get_constraints` tool: all constraint types (`allowed-values`, `matches`, `index`, `index-has-key`, `is-unique`, `has-cardinality`, `expect`) by model and Target_Selector, optional type filter, source file and line per item (paginated within a response budget) | |
| `tools/find_references_to.py` | `find_references_to` tool: fields, flags, props, and links that must reference a given assembly by key, from `index`/`index-has-key` constraint pairs, optionally scoped to a model, with source file and line for both sides and a `cross-document` flag (paginated within a response budget) | |
| `tools/get_definition.py` | `get_definition` tool: Metaschema definitions by exact name, optionally scoped to a model and kind, with formal name, description, remarks, flags, model children, and constraint summaries, source file and line per match (paginated within a response budget; long remarks truncated). Also datatypes of the datatypes XSD (#66), by XSD name or `as-type` name, for `kind="datatype"` or when no definition has the name, so `uuid` keeps its flag results | |
| `tools/get_metaschema_source.py` | `get_metaschema_source` tool: verbatim line range of a bundled NIST source file (Metaschema module, `metaschema-datatypes.xsd`, specification and test files), looked up by exact match in the indexes' allowlists, or the file list with line counts (and a `kind` per specification file) when `file` is omitted; lines come from the indexes, never a direct file read (paged by line range within a response budget) | |
| `tools/get_requirement.py` | `get_requirement` tool (#66): a profile resolution requirement by exact id with level, statement, section, line, and its NIST tests labeled by kind (`implementation-test`, `expected-output`, `spec-test`) with an `evidence` note per kind | |
| `tools/find_oscal_fact.py` | `find_oscal_fact` tool (#79): evidence about one subject (a definition, datatype, constraint id, or requirement id) in tier order, from the Metaschema (A.1), JSON Schema (A.2), datatypes XSD (A.3), standards and `restriction` notes (B), specification (C), and NIST tests (D1, D2). Each subject has a `decision` block (`cases` of the Find OSCAL facts process, `supplied`, `remaining`; author `mcp-server-for-oscal`), and each page names the `process` (pinned URL) and lists D3, E and F as `evidence-of-intent-not-read` with URLs. Findings carry a `ledger` list. Helpers: `tools/json_schema_index.py` (runtime JSON Schema index, also used by `bin/nist_findings`), `tools/model_graph.py` (`Graph`), `tools/standards.py` (standards registry) | |
| `tools/specification_index.py` | Index of `oscal_specifications/` (#66): requirements of the specml file, test bindings of `resolution-testing.xml`, scenarios of `spec-tests.json`, file kinds, requirement search; reads only provenance-listed files through `safe_xml`; `get_specification_index()` singleton | |
| `tools/datatype_index.py` | Index of `oscal_datatypes/metaschema-datatypes.xsd` (#66): each `xs:simpleType` with description, base, patterns; `datatype_key` matches XSD and `as-type` names | |
| `tools/safe_xml.py` | Stdlib-only `pyexpat` reader: refuses any DOCTYPE (so no entities), caps depth, keeps local names, attributes, text, and start lines | |
| `tools/provenance.py` | Origin of results (#63, #64): `origin` builders for schema, Metaschema, and stored-document results, `paginate_with_origin` (reserves budget for the `origin`), `about`'s `nist-sources` and `other-sources`, the validation `origin` with the `CONTRACT_VERSIONS` table, and `verify_bundle_provenance` (startup: missing or malformed `provenance.json` exits 2). Reads each bundle's `provenance.json` and its verified `hashes.json`, and the store's `doc_sources` | |
| `tools/sources.py` | Registry of `author` values (#64): `nist`, `oscal-bindings`, `user`, `knowledge-base`, and one entry per other bundled source (`BUNDLED_SOURCES`: Relative_Name prefix, repository, commit file under `data/`). No package imports, so the store uses it too | |
| `tools/nist_findings.py` | Findings about the NIST sources (#65): startup check that `oscal_findings/findings.json` was computed from the bundled NIST files, loader and subject index (`(source-file, line)`), `attach` adds the `nist-findings` key (author `mcp-server-for-oscal`, no `restriction` class) to `get_definition` and `get_constraints` items; `get_allowed_values` lists findings once per page | |
| `tools/metaschema_common.py` | Helpers shared by the Metaschema tools: model/selector/page argument checks, unknown-definition messages, structural target matching | |
| `tools/query_documentation.py` | Documentation search and fetch pair. `query_oscal_documentation`: paged `{title, snippet, docId?, version}` items from the Bedrock KB (when `OSCAL_KB_ID` is set) interleaved with user docs from `OSCAL_DOCUMENTS_DIR`, or from local FTS over all docs; KB hits have no `docId` (full-text KB fetch is #47). Matching specification requirements (`requirementId`, #66) are interleaved first, and the page then carries the specification `origin`; with no requirement hit the old path runs unchanged. `get_oscal_documentation`: verbatim line range of a doc by `docId`, with `version` in its `origin` | |
| `tools/list_oscal_resources.py` | awesome-oscal list read from the DB | |
| `tools/utils.py` | `OSCALModelType`, `MODEL_MAP` (the single source of oscal-bindings model classes per model type), schema loading, bundled OSCAL version, `verify_package_integrity`, `paginate`, MCP client logging | |
| `src/mcp_server_for_oscal/oscal_schemas/` | NIST JSON/XSD schemas, byte-identical to the release asset (never reformat them), + `provenance.json` (repository, tag, commit, release asset, member path per file) + `hashes.json` (verified at startup; exit 2 on mismatch) | |
| `src/mcp_server_for_oscal/oscal_specifications/` | NIST profile resolution specification, `resolution-testing.xml`, `spec-tests.json`, and `requirement-tests/` at the release tag, byte-identical, with `provenance.json` and a `hashes.json` per directory (#66). Written by `bin/update_oscal_specifications.py` | |
| `src/mcp_server_for_oscal/oscal_datatypes/` | `metaschema-datatypes.xsd` from `usnistgov/metaschema` at the commit the release pins (`build/metaschema-xslt` -> `support/metaschema`), with `provenance.json` (`pinned-by`) and `hashes.json` (#66) | |
| `src/mcp_server_for_oscal/oscal_findings/` | `findings.json` (accepted findings, with the digest of each NIST file they were computed from) + `hashes.json` (verified at startup; exit 2 on mismatch). Written by `hatch run find-nist-defects` from `bin/nist_findings/` detectors and `data/nist_findings/reviews.yaml`; never hand-edit | |
| `src/mcp_server_for_oscal/oscal_metaschema/` | NIST Metaschema modules + `shared-constraints/*.ent`, provenance `README.md` and `provenance.json`, a `hashes.json` in each dir (verified at startup by `verify_bundled_content`; exit 2 on mismatch). Written by `bin/update_oscal_metaschema.py` | |
| `data/` | Source content for the bundled DB (AWS cdef zip, awesome-oscal, fetched OSCAL-Pages). Not shipped in the wheel | |
| `bin/` | DB build, hash, MCPB, and content-update scripts | |
| `conf/mcpb/`, `conf/agentcore/`, `conf/powers/oscal/` | MCP Bundle template, AgentCore Dockerfile, Kiro Power | |
| `tests/` | pytest + hypothesis; `tools/` mirrors `src/.../tools`; shared fixtures in `conftest.py` and `fixture_store.py` | |
| `.kiro/specs/<feature>/` | Requirements/design/tasks history for past features; read before reworking a feature | |

## How a tool is wired

<!-- tags: mcp-tools, registration, extension -->

- Write a Strands `@tool` function in `tools/<module>.py` and add it to `get_tool_list()` (server, agent, and `.mcpb` manifest all read it).
- Write the docstring in the Description_Shape and each parameter as `Annotated[..., ParamDoc(...)]` (shared aliases in `tools/descriptions.py`).
- Sync `tools/README.md` and the registry tests (`test_tool_registry.py`, `test_query_oscal_models_child_elements.py`).
- `tests/test_tool_budget.py` enforces the description and `tools/list` size limits from `tools/tool_budget.py`.
- Full wiring steps and authoring rules: [`.kiro/steering/tool-authoring.md`](.kiro/steering/tool-authoring.md).

## OscalStore essentials

<!-- tags: store, sqlite, integrity, data -->

- DB modes: `bundled` (default; the verified `oscal_store.db` is copied to a temp dir), `persistent` (`OSCAL_STORE_DB_PATH`; seeded from the bundled DB if the file is missing), `ephemeral` (empty temp DB when the bundled DB is missing or fails its hash check). A hash mismatch is not fatal; it only falls back.
- The bundled DB and its manifest (`src/mcp_server_for_oscal/oscal_store.db`, `src/mcp_server_for_oscal/hashes.json`) are gitignored build artifacts. Run `hatch run build-db` to create them locally. Without them the server starts with an empty store.
- Scanning (`scan_directory`) ingests `.json`, `.zip` members, and `.md` (as `model_type='documentation'`), validates through the oscal-bindings model class from `MODEL_MAP`, and stores `raw_json` with `indexed=0`. Child elements and FTS rows are extracted on first access (`_ensure_indexed`).
- Every document row records an Origin (`bundled` for build inputs, `user` for `OSCAL_DOCUMENTS_DIR`) and a Relative_Name (NFC, `/`-joined path under the scanned root; zip members are `<zip>/<member>`). Documentation rows are keyed by a Doc_ID, `uuid5(DOC_ID_NAMESPACE, "<origin>:<relative name>")`, so IDs are stable across machines and releases. In KB mode, `query_oscal_documentation` merges only `user` docs into the KB hits.
- The schema version lives in `PRAGMA user_version` (`SCHEMA_VERSION` = 2). `_migrate()` upgrades older persistent DBs in place in one `BEGIN IMMEDIATE` transaction: v0 → v1 adds Origin/Relative_Name, re-keys docs to Doc_IDs, and re-extracts catalogs for control prose; v1 → v2 rebuilds `fts_index` with an `element_id` column, so `text_search_oscal` matches Element_IDs and Document_UUIDs. A failed upgrade raises and leaves the DB unchanged.
- `doc_sources` (`name_prefix`, `repository`, `commit_sha`) records the upstream commit of bundled docs whose Relative_Name starts with the prefix; `build-db` fills it from `data/oscal_docs/OSCAL-Pages-main/SOURCE_COMMIT`. It is additive (`CREATE TABLE IF NOT EXISTS`, created after `_migrate()` so a failed upgrade still changes nothing) and needs no `SCHEMA_VERSION` bump; an older DB just has no doc origins. A doc's `sha256` is its `content_hash` (SHA-256 of the file bytes).
- Path hygiene: `file_path` stays internal to the store (change detection only). No tool result or client-facing message may contain a filesystem path or storage location; `tests/test_path_leak.py` enforces this.
- Child types per model live in `CHILD_ELEMENT_TYPES`. Catalog controls are extracted recursively through nested groups.
- SQLite connections are thread-local (MCP runs sync tools on worker threads). Use the public store API; tests reject private-attribute access from cdef tools.
- Dynamic SQL composes internal fragments only, with values bound. Each site has `# nosec B608`.

## Repo-specific scripts

<!-- tags: hatch-scripts, build, content -->

All of these are defined under `[tool.hatch.envs.default.scripts]` in `pyproject.toml`.

| Script | Use when |
|---|---|
| `hatch run tests` | Required before commit: mypy, `hatch test --exitfirst --all --cover` (3.13 + 3.14), bandit. Reports go to `private/docs/` |
| `hatch run build-db` | After changing `data/` content or store schema/extraction logic; rebuilds `oscal_store.db` and its hash |
| `hatch run find-nist-defects` | After a NIST bump (between two `rehash` runs, see DEVELOPING.md) or after editing `data/nist_findings/reviews.yaml`; regenerates `candidates.json` and `oscal_findings/findings.json`, exits 1 while a candidate is unreviewed |
| `hatch run rehash` | After changing files in `oscal_schemas/`, `oscal_metaschema/`, `oscal_findings/`, or `data/*`; regenerates `hashes.json` (both metaschema manifests included) and runs `git add` on the manifests |
| `hatch run update-oscal-schemas` | After bumping `CURRENT_RELEASE_VERSION`, `CURRENT_RELEASE_COMMIT` (full 40-hex SHA that tag `v<version>` points to), and `CURRENT_RELEASE_SHA256` (SHA-256 of the release asset `oscal-<version>.zip`) in `bin/update-oscal-schemas.sh`; then `rehash`. It first downloads the release zip and stops on a SHA-256 mismatch, then runs `bin/update_oscal_metaschema.py`, which downloads the commit's archive into `oscal_metaschema/`, then `bin/update_oscal_specifications.py` (checks the submodule chain to `METASCHEMA_COMMIT` and `METASCHEMA_TAG` through the GitHub API; writes `oscal_specifications/` and `oscal_datatypes/`), copies the schemas unchanged, and runs `bin/write_schema_provenance.py`. Both bundles get a new `provenance.json`; `tests/tools/test_provenance.py` checks it against these three variables. That variable also drives the README OSCAL badge and `TestBundledOscalVersion`. Also requires a matching `oscal-bindings` release: `TestBundledOscalVersion` fails unless `oscal_bindings.__oscal_schema_version__` equals the bundled schema version |
| `hatch run update` | Re-lock `requirements.txt` after editing dependencies (`UV_CONSTRAINT` pins every env to it) |
| `hatch run package` | What CI's `build` job runs: fetch NIST docs, build-db, build, build-mcpb, no tests (needs `uv` and `npx`) |
| `hatch run release` | `hatch run tests`, then `hatch run package`: the whole pipeline locally |
| `hatch run http-server` / `hatch run oscal-agent` | Dev-only streamable-http server (no auth) / agent CLI (needs Bedrock) |

## Non-obvious conventions and gotchas

<!-- tags: conventions, gotchas, lint, testing -->

- Ruff: line length 100, double quotes. The ignored rules are listed with rationale in `pyproject.toml` (broad excepts, lazy imports, and f-string logging are deliberate). Prefer a targeted `# noqa: RULE - reason` over a new global ignore.
- `.git-blame-ignore-revs` lists the repo-wide ruff format commit.
- The `MCPServer` and `config` are created at import time, so tests patch `mcp_server_for_oscal.<module>.config` rather than environment variables.
- `MODEL_MAP` in `tools/utils.py` is the single source of OSCAL model classes; the store and validator both read it. Don't map or import model classes elsewhere.
- Tools return stored OSCAL JSON (child `raw_json`) with hyphenated keys. Never return Pydantic models from tools. Since oscal-bindings 0.2.0, models serialize to valid OSCAL by default; explicit `by_alias=True, exclude_none=True` is optional.
- Bundled `hashes.json` manifests must be byte-identical to `utils.manifest_bytes` (the format `bin/update_hashes.py` writes). Don't hand-edit or reformat them; run `hatch run rehash`.
- The OSCAL version reported by `about` comes from the schema `$id` and is never hard-coded.
- `README.md` must keep its first-line `<!-- mcp-name: io.github.dfkunstler/mcp-server-for-oscal -->`, which must match `server.json` `name` (tested).
- Env vars are declared in `config.py`, `dotenv.example`, DEVELOPING.md, and partially in `server.json` and `conf/mcpb/manifest.json` + `conf/mcpb/src/server.py` (`USER_CONFIG_ENV`). Keep them in sync.
- `OSCAL_COMPONENT_DEFINITIONS_DIR` is deprecated and has no effect; use `OSCAL_DOCUMENTS_DIR`.
- Known bugs are listed in `.agents/summary/review_notes.md`. Check there before "fixing" behavior that tests appear to rely on.
- `tests/test_integration_stdio_smoke.py` starts the real server over stdio. By default it launches the installed console script; `OSCAL_SMOKE_SERVER_CMD` (JSON argv array) overrides the command, and `OSCAL_SMOKE_BUNDLE_DIR` launches an unpacked `.mcpb` bundle from its manifest (the CI `mcpb` job uses this).
- `query_oscal_documentation` tests that expect documentation hits only use the `no_requirement_hits` fixture (`tests/conftest.py`); otherwise real specification requirements that match the query are interleaved into the page.
- Every content-bearing tool result carries an `author` (`tools/sources.py`). `tests/test_author_labels.py` classifies each tool as content-bearing or metadata-only and calls every content-bearing one; a new tool needs an entry there. A new bundled source needs a `BUNDLED_SOURCES` entry and a commit file its update script writes.
- Bumping `oscal-bindings` needs a `CONTRACT_VERSIONS` entry in `tools/provenance.py` (the oscal-bindings-specs release that version pins, from its `openspec/traceability.json`); `tests/tools/test_provenance.py` fails without it.
- `tests/test_python_version_sites.py` guards every Python-version site (pyproject, CI, docs). Update it when bumping the supported versions.
- After the default env moved to Python 3.14, existing local envs need `hatch env remove default` once.
- `OSCAL_TEST_MAX_EXAMPLES=<n>` caps every Hypothesis test's `max_examples` (including explicit `@settings`) via `tests/conftest.py`. CI sets it to 10 on Windows only, where each example's temp files and SQLite setup are slow; leave it unset locally and on Linux/macOS.

## CI and release facts

<!-- tags: ci, release, github-actions -->

- `build.yml` runs on pushes to `main`, `v*` tags, and PRs to `main`. It validates `server.json` with `mcp-publisher`, then runs `hatch run package` on Python 3.14 (`build` job: packaging only, no tests). The `static` job runs mypy and bandit (`hatch run typing`, `hatch run bandito`). The `test` job runs `hatch test` on Linux, macOS, and Windows × 3.13/3.14; the Ubuntu 3.14 cell also collects coverage and uploads the `coverage` artifact. pytest-xdist is already on everywhere (`parallel = true` in the `hatch-test` env). Windows cells point `TEMP`/`TMP` at `D:\tmp`, which cut them from 6-7.5 min to 2-3 min. The `mcpb` job checks the bundle on macOS and Windows: it downloads the build's `.mcpb`, validates/packs/unpacks it, runs `uv sync`, and runs the stdio smoke test. Tag builds create a draft GitHub release (`draft-release` needs `build`, `static`, `test`, and `mcpb`); the tag must be on `main`.
- Publishing the draft triggers `release.yml`: PyPI trusted publishing, then the MCP Registry (version rewritten from the tag; `continue-on-error`).
- Every build re-downloads OSCAL-Pages from unpinned `main`, so bundled docs can change between builds.
- Dependabot (uv) runs weekly: minor and patch grouped, majors ignored.

## Custom Instructions
<!-- This section is for human and agent-maintained operational knowledge.
     Add repo-specific conventions, gotchas, and workflow rules here.
     This section is preserved exactly as-is when re-running codebase-summary. -->
