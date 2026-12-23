# Tasks

Run every command through `hatch`. Do not prefix a command with `cd`.

## 1. Branch and budget

- [x] 1.1 Create a feature branch for #79 as `.kiro/steering/git-strategy.md` requires. Verify
      that `git branch --show-current` names the branch and `git status` shows no staged file
      of another change.
- [x] 1.2 Write the final tool description and the `Subject` parameter alias in
      `tools/descriptions.py`. Verify with `tool_budget.check_total` that the 18,941 characters of
      today plus a stub schema of the tool stay at or below 20,230, and that the description is
      500 characters or fewer.

## 2. The `ledger` field

- [x] 2.1 Add `ledger` to `Review`, `load_reviews`, and `findings_document` in
      `bin/nist_findings/output.py`. Verify with tests in `tests/nist_findings/test_review_gate.py`
      that a published finding lists the ids of its review and lists `[]` when the review has none.
- [x] 2.2 Add tests in `tests/nist_findings/test_ledger_oracle.py`. Verify that each of these
      fails and names the review key and the id: a review that lacks an entry that `COVERED` maps
      to it, a review that lists an entry that `COVERED` does not map to it, and a review that
      lists `D-999`.
- [x] 2.3 Write the `ledger` lists in `data/nist_findings/reviews.yaml` from `COVERED`, not from
      the text of the reasons. Run `hatch run find-nist-defects` and `hatch run rehash`. Verify
      that the `combine` finding lists `D-003` and `D-009`, that `D-005` appears only on the
      reviews that `COVERED` maps to it, and that `hatch test` passes for `tests/nist_findings`
      and `tests/tools/test_nist_findings.py`.
- [x] 2.4 Make `Finding` in `tools/nist_findings.py` read `ledger`. Verify with a test that the
      loaded `combine` finding has the ids `D-003` and `D-009`.

## 3. JSON Schema index (tier A.2)

- [x] 3.1 Move `JsonShapes`, `Names.short`, `json_child_name`, `pointer_token`,
      `resolve_pointer`, and `project` from `bin/nist_findings` into the package, and import them
      from `bin/`. Verify that the existing candidate tests pass and that `candidates.json` is
      byte-identical.
- [x] 3.2 Write `tools/json_schema_index.py` on the moved code: the object of a definition, the
      member names, and the `format` values. Verify with tests on `combine`, `party` (an array
      under `parties`), `URIDatatype`, and a definition with no JSON object.

## 4. Standards table (tier B)

- [x] 4.1 Write `tools/standards.py`: the table, the match of names and `format` values in
      source text, and the map from finding rule family to an unbundled source. Verify with
      tests for RFC 3986 from `URIDatatype`, RFC 3339 from `format: date-time`, and HTTPS URLs
      with unique names.
- [x] 4.2 Add a test that scans the bundled Metaschema, JSON Schema, and XSD for RFC names and
      `format` values. Verify that it fails when a person removes one table entry.

## 5. Inputs of tiers A.1, A.3, C and D

- [x] 5.1 Add `SpecificationIndex.mentions(term)` for whole-word matches. Verify with tests that
      `uri` does not match `security`, that a hyphenated id matches, that the match ignores case,
      and that the `search` tests pass without change.
- [x] 5.2 Move the code that builds the tests of a requirement out of `requirement_result` into
      a function that both tools can call. Verify that the `get_requirement` tests pass without
      change.
- [x] 5.3 Make `datatype_index` record the line of each pattern and of the description. Keep the
      line of the datatype. Verify with a test that the line text of each `URIDatatype` pattern
      contains the pattern value, and that the `get_definition` tests pass without change.
- [x] 5.4 Give `Markup` in `metaschema_index` a public line. Verify with a test that the source
      line of the description of `combine` contains the start of its text, and that the
      `get_definition` tests pass without change.

## 6. Findings for the comparison

- [x] 6.1 Add a `FindingsIndex` method that returns findings of every class and finds them by the
      subject locations and by the Metaschema and XSD source locations. Add an option to
      `Finding.entry()` for the quote of Metaschema and XSD sources and for the ledger ids.
      Verify that the default entry and `for_subject` give the same output as before, that the
      new method returns a `restriction` finding, and that the line of the `method` flag finds
      the `combine` finding.

## 7. The tool

- [x] 7.1 Write `tools/find_oscal_fact.py` with subject resolution for the four kinds, the
      datatype match by `datatype_key`, the model scope, subject ids, and the error with nearest
      names. Verify with tests for each kind, a shared name, a constraint id on two definitions,
      `uri` and `URIDatatype`, and free text. The error must not repeat the input or contain a
      path.
- [x] 7.2 Add the entries of tiers A.1, A.2 and A.3 with verbatim line quotes, locations, and the
      datatypes that a subject uses. Verify with tests: `combine` gives the `method` flag and a
      JSON object with no `method` member, a definition with a `uri` flag gives the `URIDatatype`
      pattern and description at their lines, and each quote equals its source line.
- [x] 7.3 Add tier B entries and the `restriction` notes. Verify with tests: `URIDatatype` gives
      RFC 3986, `DateDatatype` gives the `1899-12-31` note and lists the offset finding without a
      note, and `DateTimeWithTimezoneDatatype` gives RFC 3339 and the `24:00:00` note.
- [x] 7.4 Add tier C and D entries from `mentions` and the shared test builder, with the quote
      rule for tests. Verify with tests: `req-merge-flat` gives its D2 tests and lists D1 without
      evidence, `req-uri-resolve` gives its D1 test, a test with no description quotes its
      binding line, and `uri` gives no requirement that has `uri` only inside another word.
- [x] 7.5 Add the verdict, the findings, and `also-not-read` of each subject, with the coverage
      rule. Verify with tests: `combine` and its `method` flag give `disagree` with the ledger
      ids, `req-merge-flat` gives `no-known-disagreement`, a defect-only subject gives
      `no-known-disagreement` and lists the finding, a definition with a flag of a datatype that
      has a finding is not covered by it, and a regex-anchoring finding lists the Metaschema
      specification.
- [x] 7.6 Build the pages: entries added one at a time, the subject data and findings of the
      subjects on the page, the release, the unread tiers, and the `origin`. Verify with tests
      that `start` and `uuid` without a model stay within `RESPONSE_BUDGET` on every page, that
      a finding appears once on a page, that a later page carries the data of its subjects, and
      that the `origin` lists each cited file.

## 8. Wiring and documents

- [x] 8.1 Add the tool to `get_tool_list()`, add a sentence to the Routing_Guide, and update
      `tools/README.md`. Update the counts and sets in `tests/test_tool_registry.py` (lines 66
      and 215, and the name snapshot), `tests/test_tool_budget.py` (the `+ 1` at line 538),
      `tests/removed_tools.py` (`ADDED_TOOLS`), and `tests/test_author_labels.py`. Verify that
      the budget, registry, parity, removed-tools, and author tests pass.
- [x] 8.2 Add the tool to `tests/test_path_leak.py`. Verify that no result and no error message
      for a subject of each kind contains a filesystem path.
- [x] 8.3 Add the tool to `conf/powers/oscal/POWER.md` (tool table), `DEVELOPING.md` (source
      tree), the code map of `AGENTS.md`, and `README.md` if it lists tools. Verify with
      `grep find_oscal_fact` that each file lists it.

## 9. Integration

- [x] 9.1 Call the tool on the bundled sources for each acceptance criterion of #79. Verify that
      `combine` gives `disagree`, `req-merge-flat` gives its requirement and its D2 tests,
      `req-uri-resolve` gives its D1 test, a `uri` definition gives `URIDatatype` and RFC 3986,
      `DateDatatype` gives the `1899-12-31` note, each page lists its unread tiers, and no result
      names the server as a source.
- [x] 9.2 Run `hatch run tests`. Verify that mypy, both test runs, and bandit pass.

## Workflow follow-up

- Archive the change after the review of the change passes.
