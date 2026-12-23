# Tasks

## 1. Branch and scaffolding

- [x] 1.1 Create a feature branch for #65 from `main`, and verify with `git branch --show-current`
- [x] 1.2 Add `pyyaml` and `xmlschema` to the `devtest` dependency group and to the `hatch-test` `extra-dependencies`, then run `hatch run update`. Verify that `requirements.txt` lists both "via mcp-server-for-oscal (pyproject.toml:devtest)", and that `hatch test` can import both
- [x] 1.3 Create the `bin/nist_findings/` package (walker, rules, oracles, keys, output) and the `data/nist_findings/` folder, and verify that `hatch run python -c "import bin.nist_findings"` succeeds

## 2. Path walker

- [x] 2.1 Port the spike walker (`spike/first-rule-set/f2_targets.py`) into `bin/nist_findings/walker.py`: steps resolved by XML name, flags, union steps, `//`, and predicate conditions mapped to the step they filter. Verify with unit tests on bundled targets that use each form (`//(control|group|part)`, `(.|statement|.//by-component)/prop`, `(.)[@type=...]/prop`)
- [x] 2.2 Make the walker report each target it cannot parse, and verify with a test that the count of unparsed targets on OSCAL 1.2.3 is a stated number (0 or the listed exceptions)

## 3. Keys, subjects and detector rules

- [x] 3.1 Implement keys (design decision 4: definition path with type, id and ordinal for constraints; datatype and model keys), subjects, and sources located by file and line or by file and pointers. Verify with tests that:
  - keys are unique on OSCAL 1.2.3, including the two `oscal-system-characteristics-prop-name-values` constraints and the two id-less `flag:type` constraints of `oscal-mapping-common`;
  - a finding on a `flag ref` has the referring definition as its subject, and a datatype pattern source has the `xs:pattern` line;
  - each pointer resolves in `oscal_complete_schema.json` and keeps its `anyOf` index;
  - inserting lines into a copy of a module changes no key and no content digest
- [x] 3.2 Implement F1 (member missing in either direction, required member not required in JSON). Verify with tests that find `combine/method` with pointers for each `anyOf` branch, and the `party` `uuid` and `type`, and that report the checked counts (314 definitions at OSCAL 1.2.3)
- [x] 3.3 Implement the F2 rules of design decision 3, with default classes (regex anchoring `ambiguity`). Verify with tests that:
  - the rules find D-001, D-002, D-004, D-005, D-006 and D-007 by key;
  - they find the closed-list exclusions of `defined-component` and `system-component`;
  - they check all 340 constraints
- [x] 3.4 Implement F3 with the calendar oracle (`accepts-invalid` at any year, `rejects-valid` split at the pattern's own year range) and the committed UTC offset table (zone and period per offset). Verify with tests that:
  - the 24 leap days, and `19-02-29` and `19-02-29T00:00:00Z` in the JSON patterns, default to `defect`;
  - `-02:30` and `+13:45` are found;
  - years before 1900 and `24:00:00` default to `restriction`

- [x] 3.5 Implement the two pattern layers of decision 13: ECMA-262 with the `u` flag for JSON patterns (`^`, `$`, `.`, `\s`, `\S`), and the XSD `\s`/`\S` rewrite of an in-memory copy of the datatypes XSD for `xmlschema`. Report patterns that use a construct neither layer handles. Verify with unit tests on known results:
  - `^\S(.*\S)?$` rejects `a` followed by a line feed (ECMA);
  - U+FEFF is white space and U+0085 is not (ECMA);
  - the XSD side accepts U+00A0 followed by `a` for `StringDatatype`
- [x] 3.6 Implement F4 (decision 13): the committed sample-value file, XSD evaluation with `xmlschema` through the layer of 3.5, JSON evaluation with the server's validator class through the layer of 3.5, the value-space rule for non-string JSON types, and one candidate per datatype and direction with all witnesses, sorted. Verify with tests that:
  - the empty `URIReferenceDatatype` value and `QQ=` for `Base64Datatype` are found;
  - `01`, `1e3` and `1.0` for `IntegerDatatype`, and `a` followed by a line feed for `StringDatatype`, give no candidate;
  - all 14 datatypes defined in both schemas are checked;
  - every sample code point is assigned in Unicode 15.1;
  - the candidates are byte-identical on the Python 3.13 and 3.14 hatch-test environments

## 4. Candidates, reviews, and the published bundle

- [x] 4.1 Write `bin/find_nist_defects.py`. It writes `data/nist_findings/candidates.json` deterministically, with a content digest per candidate. It joins the candidates with `reviews.yaml` into `src/mcp_server_for_oscal/oscal_findings/findings.json`, with exact quotes (JSON quotes as shallow projections), the OSCAL release, and the SHA-256 of each NIST file read, but no server version or date. Verify that two runs give byte-identical files
- [x] 4.2 Add the hatch script `find-nist-defects` and add `oscal_findings/` to `rehash`. Verify that, after a NIST rehash, `hatch run find-nist-defects && hatch run rehash` leaves a clean `git diff` on a second run
- [x] 4.3 Write the first `reviews.yaml` from `spike/triage.md`: accept or reject each candidate with its digest, a reason, a class and an upstream URL where known. Verify that `find-nist-defects` reports zero unreviewed or re-review candidates
- [x] 4.4 Add `oscal_findings` to `BUNDLED_CONTENT_DIRS` (not to `PROVENANCE_BUNDLES`), and add the startup digest check of decision 11. Update `tests/test_verify_bundled_content.py` and `tests/test_file_integrity_integration.py`. Verify with tests that a tampered `findings.json`, and a NIST file digest that differs from the one recorded, each make startup exit 2
- [x] 4.5 Add the review-gate tests:
  - regenerated candidates equal the committed file, and the regenerated published file equals the committed `findings.json`;
  - every candidate has a review with a matching digest;
  - every review names a current candidate;
  - every accepted review has a class;
  - every Metaschema or XSD quote occurs at its file and line, and every JSON quote equals the projection of the value at its pointer.

  Verify that each test fails on a hand-made violation, then passes
- [x] 4.6 Vendor `docs/oscal-departures.json` at commit `6e294e7952d4bfa45e2e10e8d494bab76cb584cd` into `tests/fixtures/oscal_departures/`, with a `SOURCE_COMMIT` file. Add the ledger-oracle test: a table that maps D-001 to D-007, D-009 and D-012 to exact candidate keys, plus a check that each listed id exists in the vendored copy. Verify that it passes, and that disabling the leap-day rule alone fails D-012
- [x] 4.7 Document the bump order of decision 12 in DEVELOPING.md, and the new script in the AGENTS.md script table. Verify that the documented commands run as written

## 5. Reporting in tool results

- [x] 5.1 Add `AUTHOR_SERVER_ANALYSIS` to `tools/sources.py`, and verify that the registry tests pass
- [x] 5.2 Write `tools/nist_findings.py`, a loader and index keyed by subject `(source-file, line)`, used once per process, which leaves out `restriction` findings for the tools. Verify with unit tests, including the scenario where two constraints share an id
- [x] 5.3 Add `nist-findings` to `get_definition` items (definitions and datatypes). Verify with the `combine` (model `profile`) scenario, which must include the JSON pointers and quote, the `control` (model `catalog`) no-key scenario, and the `DateTimeWithTimezoneDatatype` restriction scenario
- [x] 5.4 Add `nist-findings` to `get_constraints` items, and once per page to `get_allowed_values`, looked up by the location of the constraint behind each item, not the enum line. Verify with the `oscal-metadata-action-type-values` scenario, the same-id other-definition scenario, and the closed-list page scenario
- [x] 5.5 Add every file that a finding cites to the page `origin` files of the three tools, including `oscal_complete_schema.json`. Verify with the origin scenario and `tests/tools/test_provenance.py`
- [x] 5.6 Keep the pages within budget: JSON quotes only, and never truncated. Verify with the response-budget tests of the three tools on subjects with findings, including `defined-component/prop/@name` for `get_allowed_values`
- [x] 5.7 Update `tests/test_author_labels.py` (the entry author) and `tests/test_path_leak.py` (the three tools on subjects with findings), and verify that both pass
- [x] 5.8 Document the `nist-findings` key in `tools/README.md`, and verify that `test_tool_budget.py` and the README sync tests pass

## 6. Integration

- [x] 6.1 Run `hatch run tests` (mypy, the full matrix with coverage, and bandit), and verify that it passes
- [x] 6.2 Run the stdio smoke test, then call `get_definition` with `combine` and model `profile` through the real server, and verify that the result has the `nist-findings` entry

## Workflow follow-up

- Report the ledger gaps found by the spike in an issue of oscal-bindings-specs:
  - the `required` gap;
  - the closed lists;
  - the regex dialect;
  - the UTC offsets;
  - the D-012 prose;
  - the XSD locators.
- Open follow-up issues for the out-of-scope families:
  - the RFC 3986 and email oracles;
  - specification prose vs constraints.
- The server bug the F4 probe showed (the validator accepts a trailing line feed that the NIST pattern rejects) is #80. The translation layer of task 3.5 can be reused there.
- When a contract release pinned by `CONTRACT_VERSIONS` contains the ledger, open an issue to link departure ids in results.
- Archive the change after review and merge.
