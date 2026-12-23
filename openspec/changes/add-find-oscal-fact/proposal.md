# Proposal

## Why

The "Find OSCAL facts" process of `oscal-bindings-specs` has 4 steps. The steps are: fix the
release, read the sources in tier order, quote each source, and compare the sources. The server
holds most of these sources. An agent must call 5 or more tools and must know the tier order
itself. No result says which tiers it read. No result says which tiers the server does not hold.
No result says if a reviewed finding covers the subject (#79).

The findings of #65 exist (#83). The server can now do the compare step.

## What Changes

1. Add the tool `find_oscal_fact`. It runs steps 1 to 4 of the process for one subject. A subject
   is a Metaschema definition name, a datatype, a constraint id, or a requirement id.
2. Return evidence items in tier order for the tiers that the server holds: A.1 (Metaschema),
   A.2 (JSON Schema), A.3 (datatypes XSD), C (specification requirements), D1 and D2 (NIST
   tests). Each item has a tier, a location, a short exact quote, and an `author`.
3. Return tier B as the name and URL of each standard that an A source names or declares, with
   the quote that reaches the standard. Return each finding of class `restriction` that covers
   the subject as a tier B note.
4. List D3, E and F as "not read", each with its upstream URL. List also each source that a
   finding needs and the server does not bundle.
5. Compare. Return the verdict `disagree` or `no-known-disagreement`. List each covering finding
   of class `disagreement`, `defect` or `ambiguity`, whatever the verdict.
6. Add the work that the tool needs:
   1. A runtime index of the JSON Schema definitions, for tier A.2. It uses the mapping code
      that the detectors already have.
   2. The line of each datatype pattern and each datatype description, for the quotes of tier A.3.
   3. A committed table that maps a named standard or a `format` value to its name and URL, for
      tier B.
   4. A requirement matcher that matches whole words, for tier C. The `search` method of the
      specification index matches substrings and stays unchanged.
   5. A `ledger` field in the review records and in the published findings.

No change is breaking.

The tool follows the rules of #79 for its input, its output, and its verdict. The verdict rules
are the decision in the comments of #79.

## Capabilities

### New Capabilities

- `oscal-fact-lookup`: the tool `find_oscal_fact`. It covers the subject input, the evidence in
  tier order, the list of tiers not read, the comparison with the published findings, and the
  response budget.

### Modified Capabilities

- `nist-source-findings`: a review record and a published finding carry the ids of the
  departures ledger entries that they cover. The published findings stay a verified bundle.
- `nist-source-finding-reports`: the requirement "Reported classes" names the three Metaschema
  tools, so that it does not forbid the new tool to report `restriction` findings.

## Impact

1. New code: `tools/find_oscal_fact.py`, `tools/json_schema_index.py`, and the standards table.
2. Changed code: `tools/specification_index.py` (new matcher), `tools/datatype_index.py` (lines),
   `tools/nist_findings.py` and `bin/nist_findings/output.py` (`ledger` field),
   `bin/nist_findings/rules.py` and `keys.py` (the JSON mapping code moves into the package),
   `tools/__init__.py` (tool registry).
3. Changed data: `data/nist_findings/reviews.yaml` (ledger ids), and the regenerated
   `oscal_findings/findings.json` with its `hashes.json`.
4. Sync targets of the tool authoring rules: `tools/README.md`, the Routing_Guide, the registry
   and tool-count tests, `tests/test_author_labels.py`, `tests/removed_tools.py`,
   `conf/powers/oscal/POWER.md`, `DEVELOPING.md`, and the tool budget. The `tools/list` response
   has 1,289 characters of headroom under the budget today.
5. Issues: #79 (this change), #65 and #83 (the findings), #63 and #64 (origin and author), #66
   (specification and datatypes sources).
