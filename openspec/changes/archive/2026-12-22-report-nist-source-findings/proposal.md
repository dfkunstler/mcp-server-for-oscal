# Proposal

## Why

The server bundles NIST sources that contradict each other or themselves, and its results show one side without the other (#65). For example, `get_definition combine` shows a `method` flag that the JSON Schema rejects, and nothing says so. A spike showed that generic detectors over the bundled files find these defects mechanically. Scored against the departures ledger of oscal-bindings-specs, two independent rule sets together found every `corrects-defect` entry and D-009, plus 5 distinct real problems (25 findings) that the ledger does not record (see `design.md` and `spike/triage.md`).

## What Changes

- **Detector scripts in `bin/`** read only the bundled NIST files and write candidate findings. There are four families:
  - F1: Metaschema vs JSON Schema structure, including lost `required` members.
  - F2: constraint soundness against the model graph.
  - F3: date and date-time patterns against a calendar and time-zone oracle.
  - F4: sample values that the XSD and the JSON Schema of the same datatype answer differently, compared in the JSON value space and with ECMA-262 pattern semantics (#65 example 2).
- **A committed review file** records a person's decision on each candidate: accepted or rejected, and its class. The record is tied to the candidate's key and to a digest of its content. The class is one of `disagreement` (two NIST sources), `defect` (one source contradicts itself), `restriction` (stricter than a standard a NIST source names or declares), or `ambiguity` (NIST is silent on a point that changes results).
- **A published findings bundle** (`oscal_findings/`), built from the candidates and the reviews. It records the OSCAL release and the digest of each NIST file it was computed from. At startup the server checks its `hashes.json`, and checks that those digests match the bundled NIST files.
- **The Metaschema tools report accepted findings** for the subjects in their results: on items of `get_definition` (definitions and datatypes) and `get_constraints`, and once per page in `get_allowed_values`. They match each item by the source file and line of a finding's subject (for `get_allowed_values`, the constraint behind the item). The report shows `defect`, `disagreement` and accepted `ambiguity` findings, and leaves `restriction` findings to #79.
- **Tests:**
  - regenerating the candidates, and the published findings, gives the committed files;
  - every candidate has a review with a matching digest, and every review names a current candidate, so an entry fails when NIST fixes the defect or changes its content;
  - the detectors produce the exact candidates listed for each covered ledger entry.
- **The ledger is a test oracle only.** It is a vendored copy of `docs/oscal-departures.json`, pinned by commit, because no released contract version contains it yet. Results do not link departure ids in this change.
- **Out of scope** (follow-up issues):
  - RFC 3986 and email oracles (#65 example 3, D-008, D-013, D-017);
  - checks of specification prose against constraints (#65 example 5, D-010, D-011);
  - hygiene findings (duplicate ids, missing ids, typos), which are never shown in results;
  - `find_oscal_fact` itself (#79).

## Capabilities

### New Capabilities
- `nist-source-findings`: how findings about the bundled NIST sources are detected, reviewed, classified, published and kept current with the bundled release.
- `nist-source-finding-reports`: how tool results report the accepted findings that touch their subjects.

### Modified Capabilities
(none: the project has no specs yet)

## Impact

- **New code:**
  - `bin/find_nist_defects.py` and a detector package under `bin/nist_findings/`;
  - `data/nist_findings/` with `candidates.json` and `reviews.yaml`;
  - `src/mcp_server_for_oscal/oscal_findings/` with `findings.json` and `hashes.json`;
  - `tools/nist_findings.py`, the loader and subject index.
- **Changed tools:**
  - `get_definition` and `get_constraints` gain an optional `nist-findings` key on matching items. `get_allowed_values` gains it on the page.
  - Page `origin` lists the files that findings cite.
  - This changes the tool results, but not the tools' descriptions or parameters.
- **Registry and checks:**
  - `tools/sources.py` gains an author for the server's own analysis.
  - `utils.BUNDLED_CONTENT_DIRS` gains the new bundle; it is not a provenance bundle (`PROVENANCE_BUNDLES`).
  - The startup check gains the digest check.
  - A new hatch script `find-nist-defects` regenerates the bundle, and `rehash` covers it.
  - `pyyaml` and `xmlschema` become explicit dependencies of `devtest` and of the `hatch-test` env. The server does not use them.
- **Tests:**
  - new detector, review-gate and ledger-oracle tests;
  - updates to `test_author_labels.py`, `test_path_leak.py`, the response-budget tests of the three tools, and the two tests that assert the exact `BUNDLED_CONTENT_DIRS` tuple.
- **Docs:** `tools/README.md` and DEVELOPING.md (the bump order: NIST rehash, detect, review, publish, rehash).
