# Design

## Context

See proposal.md (Why). The current state:

- **Tools and items.** The Metaschema tools (`get_definition`, `get_constraints`, `get_allowed_values`) read the bundled Metaschema through `metaschema_index`, and datatypes through `datatype_index`. Each item has `source-file` and `line`. Each page has an `origin` with `author: nist`, built from the item-level `source-file` values only (`provenance._cited_files`) (#63, #64).
- **`get_allowed_values` items are per enum value.** For example, `defined-component/prop/@name` returns about 25 items from one constraint, about 13 KB of a 20 KB budget.
- **Upstream bundles.** `oscal_schemas/`, `oscal_metaschema/`, `oscal_specifications/` and `oscal_datatypes/` are byte-identical upstream copies, each with a `hashes.json`. Their `provenance.json` describes an upstream source (`repository`, `tag`, `commit`, `files`). The startup check requires a provenance file for each bundle in `PROVENANCE_BUNDLES`, and `about` lists them as `nist-sources`.
- **The Metaschema loader trusts the manifest.** It opens only files that `hashes.json` lists (`metaschema_index._read_allowlist`). `bin/update_oscal_metaschema.py` keeps the old manifests until `hatch run rehash`.
- **No source tool serves the JSON Schema by line.** `get_metaschema_source` serves Metaschema modules, the datatypes XSD and specification files, not the JSON Schemas. `get_oscal_schema` returns a whole schema.
- **The ledger is unreleased.** oscal-bindings-specs keeps a departures ledger (`openspec/oscal-departures.yaml`, rendered as `docs/oscal-departures.json`). No release tag has it yet: `v0.12.0+oscal.1.2.3` (the version `CONTRACT_VERSIONS` pins for oscal-bindings 0.7.0) and `v0.13.0+oscal.1.2.3` both lack it. On `main` at commit `6e294e7952d4bfa45e2e10e8d494bab76cb584cd` it has 19 entries.
- **Names are not unique in the bundled Metaschema (OSCAL 1.2.3).**
  - 7 `(constraint id, type)` pairs name more than one constraint. `oscal-system-characteristics-prop-name-values` is used twice on one definition.
  - 11 constraints have no id, and two of them share module, definition and type.
  - Of 498 definitions, 46 `(module, kind, name)` triples are ambiguous. Many are local definitions such as `uuid` and `title`.

### The spike

The spike asked whether generic detectors over the bundled files can find what the ledger records, without reading the ledger. The evidence is in `spike/`:

- `spike/first-rule-set/`: detectors written with knowledge of the ledger, their findings, and `score.txt`.
- `spike/blind-rule-set/`: detectors written by a separate agent that was denied the ledger, the issues, tests and the network, with its `rules.md` (rules, counts, change log) and `score.txt`.
- `spike/triage.md`: a verdict for each blind finding.

The scorer's locator join is loose: it matches constraint ids regardless of type and drops `anyOf` indexes. So each match below was checked by hand. Decision 7 replaces the loose join with exact expectations.

| Ledger entry | Kind | First set | Blind set |
|---|---|---|---|
| D-001 | corrects-defect | target step selects nothing | target-selects-nothing |
| D-002 | corrects-defect | predicate names an absent flag | predicate-path-selects-nothing |
| D-003, D-009 | corrects-defect, chooses-between-sources | flag missing in JSON | property-missing-in-json |
| D-004 | corrects-defect | cardinality with a self-filter | missed (its evaluator ignored predicates) |
| D-005 | corrects-defect | missed | literal-never-allowed |
| D-006 | corrects-defect | namespace test, no `ns` flag | namespace-check-without-ns-flag |
| D-007 | corrects-defect | `uri-reference` key vs `uuid` index | reference-key-without-fragment-pattern |
| D-012 | corrects-defect | dates vs `datetime.date` | dates vs calendar |
| D-008, D-010, D-011, D-013 to D-019 | restricts, fills-silence, prose | not attempted | not attempted |

- The first set had no false positives. It checked 314 definitions (893 memberships), 340 constraints, and every date with a year of 2 to 4 digits.
- Both sets independently reached the same rule for D-007, and both first dropped string-vs-uuid keys as noise.

Triage of the blind set's 119 findings (details in `spike/triage.md`):

| Class | Findings | Distinct problems |
|---|---|---|
| In the ledger | 17 | D-001, D-002, D-003/D-009, D-005, D-006, D-007, D-012 |
| Real, not in the ledger | 25 | (see below) |
| Real, ambiguous or low impact | 15 | 6 |
| Deliberate restriction | 21 | 4: year range, year format, unused offsets, `24:00:00` |
| Hygiene | 41 | 10 kinds, including 13 shared constraint ids |

The 25 real findings outside the ledger are 5 distinct problems:

1. Objects with a choice become `anyOf` in the JSON Schema with no `required`. This affects 6 members, among them `party` `uuid` and `type` (verified).
2. Closed prop-name lists exclude 4 names that constraints of the same definitions use (verified).
3. The `matches` regexes disagree on anchoring: 7 constraints. Its class is `ambiguity`, because the Metaschema specification, which is not bundled, decides which dialect applies.
4. Date-time patterns reject UTC offsets in use, such as `-02:30` and `+13:45`. This is one problem across 6 patterns.
5. The JSON `DateTimeWithTimezoneDatatype` accepts `19-02-29T00:00:00Z`. D-012 describes the `19` year only for `DateDatatype`.

These ledger gaps belong upstream in oscal-bindings-specs, not in this repository.

### The F4 probe

A later probe (`spike/f4-probe/`) ran 61 sample values through both the XSD (with `xmlschema`) and the JSON Schema (with the server's own validator) for the 14 datatypes that both define. It reported 43 disagreements:

| Result | Values | Verdict |
|---|---|---|
| `URIReferenceDatatype`: XSD rejects `""`, `" "` and a tab; JSON (only `format: uri-reference`) accepts them | 3 | real disagreement (#65 example 2) |
| `Base64Datatype`: XSD rejects lengths that are not a multiple of 4 (`a`, `QQ=`); the JSON pattern `^[0-9A-Za-z+/]+={0,2}$` accepts them | 12 | real disagreement, not in the ledger |
| `DateDatatype`: JSON accepts `19-02-29`; the XSD base type rejects it | 1 | real, also found by F3 |
| `Boolean`, `Integer`, `Decimal`, `NonNegativeInteger`, `PositiveInteger`: XSD accepts the lexical value; JSON rejects the string | 24 | false: the JSON Schema types these as `boolean`, `integer` or `number`, so the probe compared a string with a number |
| `String`, `Token`, `Base64` with `a` and a line feed | 3 | false: Python `regex` lets `$` match before a final line feed; ECMA-262 does not (checked with Node: `/^\S(.*\S)?$/u.test("a\n")` is false) |

So F4 works, and needs value-space comparison and ECMA-262 pattern semantics (decision 13).

The probe also shows a server bug outside this change: `validate_oscal_content` evaluates JSON Schema patterns with the same `regex` handler, so it accepts a `StringDatatype` value that ends with a line feed, which the NIST JSON Schema rejects.

## Goals / Non-Goals

**Goals:**
- Findings are regenerated, not hand-maintained, so each OSCAL bump costs one review pass of the candidate diff.
- A person decides what reaches a result. The tests force that decision for every new or changed candidate, and retire every stale one.
- `find_oscal_fact` (#79) can use the published findings as its step-4 source, without changes to them.

**Non-Goals:**
- Deciding which reading of a disagreement is right. The oscal-bindings contract does that, in its ledger.
- Linking ledger departure ids in results (see decision 7).
- Detecting at call time.
- Comparing XSD and JSON Schema pattern text. Many XSD patterns stand for a JSON `type` (`boolean`, `integer`) or a `format` (`uri-reference`), and a different representation is not a disagreement. F4 compares accepted values instead.
- Asserting JSON Schema `format`. Draft-07 makes it an annotation by default, and checking it depends on optional libraries, so results would differ by machine.

## Decisions

### 1. Generate at build time, commit the output
The detectors run as `hatch run find-nist-defects` and their output is committed.

Alternative: run them at startup or per call. Rejected for three reasons:
- F3 alone takes about 14 seconds.
- Results would then depend on detector code, not on reviewed data.
- A human gate needs a file to review.

### 2. Three files: candidates, reviews, published
```
 bundled NIST files --> bin/find_nist_defects.py --> data/nist_findings/candidates.json  (generated)
                                                              |
                         data/nist_findings/reviews.yaml -----+  (human: key -> digest, accept/reject,
                                                              |   class, reason, upstream URL)
                                                              v
                         src/mcp_server_for_oscal/oscal_findings/findings.json  (accepted only,
                                                              + hashes.json)
```
- **`candidates.json`** is pure detector output, so the test can regenerate it and compare bytes.
- **`reviews.yaml`** holds what a person decided, which survives regeneration.
- **`findings.json`** is the shipped join, with exact quotes taken from the bundled files.

Each review record stores the candidate's content digest: the SHA-256 of the canonical JSON of its key, its rule output (class proposal, summary inputs, witnesses) and its quotes. File names and line numbers are left out of the digest. So a line shift needs no new review, but changed NIST text or changed rule output does: the digest no longer matches, and the test fails until a person reviews it again. An old acceptance never carries over to new content.

Alternative: one hand-edited findings file. Rejected: regeneration would overwrite the decisions, or the file would stop being checkable.

`reviews.yaml` is YAML because reviewers write multi-line reasons in it. Only `bin/` and the tests read it, never the server. PyYAML reaches the environments only transitively (bandit, strands-agents, jsonschema-path, the AgentCore toolkit), and the `hatch-test` env does not install the `devtest` group. So `pyyaml` becomes an explicit entry of both `devtest` and the `hatch-test` `extra-dependencies`.

### 3. One merged rule set, built from both spike sets
Rules are kept when they found a ledger entry or a real finding:
- **F1:**
  - member missing in JSON (both directions);
  - required member not required in JSON (blind).
- **F2:**
  - step or flag step selects nothing;
  - predicate names an absent flag;
  - namespace test on a node without `ns`;
  - `has-cardinality` min ≥ 1 with a predicate on the context step;
  - reference key whose datatype cannot equal the index key, with no pattern;
  - prop-name literal excluded by every closed allowed-values list on the same node (blind);
  - `matches` regexes in one model that disagree on anchoring (blind, default class `ambiguity`);
  - repeating key field (blind, `ambiguity`);
  - constraint on an unreachable definition (blind, `ambiguity`);
  - missing peer uniqueness (blind, `ambiguity`).
- **F3:**
  - date and date-time patterns against the calendar (both sets);
  - UTC offsets (blind; fixed oracle table, see decision 9).
- **F4:**
  - sample values that the XSD and the JSON Schema of the same datatype answer differently (the probe; decision 13).

Hygiene rules are dropped.

There is one path walker, ported from the first set. It uses `metaschema_paths` to parse, and adds union steps, `//`, and predicate conditions; the blind set's evaluator lacked predicate filtering, which is why it missed D-004.

### 4. Keys from the definition path; matching by source location
Names are not unique (see Context), so two identifiers are kept apart:
- **The key** is readable and stable across releases:
  - `<family>.<rule>:<module short name>/<definition path>[/<constraint type>:<id or "-">#<ordinal>][/<member or value>]`.
  - The definition path is the chain of parent definitions, for example `oscal-profile/assembly:profile/assembly:merge/assembly:combine`.
  - The ordinal counts constraints of the same type and id on that definition, in document order. It separates the two `oscal-system-characteristics-prop-name-values` constraints.
  - A candidate about a datatype (F3, F4) uses `<family>.<rule>:datatype:<name>[/<schema>][/<direction or kind>]`, for example `F4.value-disagreement:datatype:Base64Datatype/xsd-rejects`.
  - A candidate about a whole model (the anchoring rule) uses `<family>.<rule>:model:<model name>`.
  - A test checks that keys are unique.
- **Subjects and sources are separate.** A candidate has:
  - **subjects:** the items it attaches to in tool results, each the `source-file` and `line` of a definition, constraint or XSD datatype, as the tools know them;
  - **sources:** the evidence it cites, each with its own file and line (or JSON pointer) and quote.

  For example, the `combine` finding has the `combine` definition (line 113) as its subject, and cites the `method` flag (line 116) and the JSON Schema object. A finding on a `flag ref`, which has no location of its own, has the referring definition as its subject. A JSON-only date finding has the XSD datatype of the same name as its subject. Subjects and sources are regenerated on every run. Keys contain no line numbers, so a line shift changes no key.

Alternatives: id plus type, or module plus name. Rejected because both are ambiguous on the bundled data. A key with line numbers was also rejected: every bump would orphan every review.

### 5. Classes, and what reaches tool results
The four classes are defined in the nist-source-findings spec. The tools report `defect`, `disagreement` and accepted `ambiguity`. `restriction` is kept in `findings.json` for #79's tier B notes. The spike's real / ambiguous / restriction classes map to defect or disagreement / ambiguity / restriction. A rule proposes a default class, and the review can change it.

### 6. A new author for the analysis
`tools/sources.py` gains `AUTHOR_SERVER_ANALYSIS = "mcp-server-for-oscal"`. A finding states the server's own analysis, so `nist` would be false. Each source within a finding is NIST material, cited at file and line or by pointer. This satisfies #79's rule that no result cites the server as the source of an OSCAL rule: only the comparison is labeled as the server's.

### 7. The ledger is a test oracle, with exact expectations
`docs/oscal-departures.json` is vendored at commit `6e294e79` into `tests/fixtures/oscal_departures/`, with a `SOURCE_COMMIT` file. It is not shipped. The oracle test does not join on locators. It holds a table that maps each covered entry (D-001 to D-007, D-009, D-012) to the exact candidate keys that must exist for it: for example D-003 and D-009 to the F1 `combine` `method` key, and D-012 to the leap-day keys of each date pattern. The test also checks that every ledger id in the table exists in the vendored copy. So disabling one rule fails exactly the entries that depend on it, and a ledger refresh that renames or removes an entry is caught.

Departure links in results wait until a contract release that `CONTRACT_VERSIONS` pins contains the ledger. Linking now would cite decisions that the installed oscal-bindings does not implement.

### 8. How each kind of source is cited
- **Metaschema, datatypes XSD.** The entry gives `source-file` and `line`, which `get_metaschema_source` reads. No quote is returned, to protect the budget. For a pattern, the line is that of the `xs:pattern`, not of the `xs:simpleType`.
- **JSON Schema.** The detectors read `oscal_complete_schema.json`. The entry names that file and gives one resolvable JSON pointer for each `anyOf` branch in which the member applies, for example `#/definitions/oscal-complete-oscal-profile:merge/anyOf/0/properties/combine`. No source tool reads a JSON pointer, and `get_oscal_schema("complete")` returns the whole file, so the entry also carries the quote. Whole objects can be large (`party` is about 4.5 KB), so the quote is a shallow projection of the value at the first pointer: its keys in file order, with scalar values kept and each nested object or array replaced by `{...}` or `[...]`. Only the members the finding names are kept in full. The file has no useful lines, so JSON sources have no `line`.
- **`findings.json`** stores a quote for every source, for #79. A test checks that each Metaschema or XSD quote occurs at its file and line, and that each JSON quote equals the projection of the value at its pointer.
- **Origin.** The tools add every file cited inside `nist-findings` to the files of the page `origin`, so each cited file has its path and SHA-256 there, as item-level files do.

### 9. Fixed oracles in the detectors
- **Dates.** `datetime.date` checks every year of 2 to 4 digits against every month and day. There are two kinds of result:
  - **`accepts-invalid`**: the pattern accepts a value that is not a valid date in any year format, such as `19-02-29`. This counts at any year, with default class `defect`.
  - **`rejects-valid`**: the pattern rejects a valid date. Inside the 4-digit year range that the pattern itself accepts, this is a `defect` (the leap days). Outside it, it is a `restriction` (years before 1900).
- **UTC offsets.** A committed table of offsets in use, each with the IANA zone and period that shows it (for example `-02:30`, America/St_Johns daylight time).

Alternative: `zoneinfo`. Rejected because it depends on the platform tz database (or the `tzdata` package on Windows), so results could differ by machine.

### 10. Matching items to findings at call time
`tools/nist_findings.py` loads `findings.json` once, into a dictionary keyed by subject `(source-file, line)`.
- **`get_definition`** looks up the location of each definition item, or the `xs:simpleType` line of each datatype item.
- **`get_constraints`** looks up the location of each constraint item.
- **`get_allowed_values`** items carry the enum's line, often in a shared `.ent` file, never the constraint's. So the tool looks up the location of the constraint behind each item (it has the constraint when it builds the item) and puts the findings on the page, once per constraint, not on the items.

### 11. The findings bundle is server analysis, verified against the NIST files it read
`oscal_findings/` is added to `BUNDLED_CONTENT_DIRS`, so its `hashes.json` is checked at startup. It is not added to `PROVENANCE_BUNDLES`, and it is not listed in `about`'s `nist-sources`: its `provenance.json` would have to name an upstream repository, tag and commit, and it has none. Instead, `findings.json` records what it was computed from:
- the OSCAL release;
- the SHA-256 of each bundled NIST file that the detectors read.

It does not record the server version or any date: the development version contains the commit and the build date, which would make the file differ on every run. A test regenerates `findings.json` from the committed candidates and `reviews.yaml` and compares bytes, so a review decision can never be committed without its published result.

At startup, those digests must equal the digests in the NIST bundles' `hashes.json`. A mismatch exits 2, so findings computed from other files can never ship.

`about` is unchanged. Each finding carries its author where it appears, and the page `origin` lists the NIST files it cites. How the server describes its own analysis as a whole is left to #79.

### 12. Order of the bump procedure
The detectors load the Metaschema through the manifest allowlist, so they must run after the NIST manifests are current:
1. `update-oscal-schemas`
2. `rehash` (NIST bundles)
3. `find-nist-defects`
4. review `reviews.yaml`
5. `find-nist-defects` (publish)
6. `rehash` (findings)

`update-oscal-schemas` does not call the detectors.

### 13. F4 compares accepted values, with each schema's own semantics
- **Scope.** Every datatype that both the datatypes XSD and the JSON Schema define: 14 at OSCAL 1.2.3. A datatype that only one defines is counted and reported in the generator log.
- **Sample values.** A committed file of fixed values: generic edge values (empty, white space at either end, line terminators, control characters, non-ASCII) and values for each datatype family (numbers, booleans, dates, UUIDs, URIs, Base64, tokens, durations, addresses). It is an oracle input like the UTC offset table. A value is added when a reviewer wants a case covered, never generated at random. Every code point in it is assigned in Unicode 15.1, the oldest Unicode version of a supported Python (3.13). Newer code points make `\p{L}` and similar classes answer differently on 3.13 and 3.14, and a test enforces the limit.
- **XSD side.** `xmlschema` checks the base types and the patterns. It becomes a `devtest` and `hatch-test` dependency; only `bin/` and the tests use it, never the server. Its pattern translation is not exact: it maps XSD `\s` and `\S` to Python's Unicode-wide classes, so it rejects `"\u00a0a"` for `StringDatatype`, which XSD accepts (XSD `\s` is only space, tab, line feed and carriage return). So F4 passes `xmlschema` an in-memory copy of the datatypes XSD in which `\s` and `\S` are written as `[ \t\n\r]` and `[^ \t\n\r]`. The bundled file is never changed. Tests pin each such case.
- **JSON side.** The server's JSON Schema validator class (Draft 7), with `format` as an annotation. For a datatype whose JSON `type` is not `string`, values are compared in value space:
  - A lexical value that the XSD accepts is converted to the JSON value a converter would produce (`01` becomes `1`, `true` stays `true`).
  - A lexical value that the XSD rejects is converted only when it parses as a JSON number or boolean. It is skipped when that JSON value equals the value of an accepted lexical value (`1e3` and `1.0` for `IntegerDatatype` equal accepted values, so they are skipped).
  - Otherwise the JSON value is checked; a JSON value that the JSON Schema accepts and no accepted lexical value produces is a disagreement.
- **ECMA-262 patterns.** JSON Schema patterns are read as ECMA-262 regular expressions with the `u` flag; without it, `\p{L}` does not work at all. A translation layer gives them that meaning before evaluation:
  - `^` and `$` mean the start and end of input;
  - `.` excludes all line terminators;
  - `\s` and `\S` use the ECMA-262 white-space set (which includes U+FEFF and excludes U+0085, unlike Python `regex`).

  It has its own unit tests on known ECMA results. The server's validator is not changed here (#80).
- **Findings.** One candidate per datatype and direction ("XSD rejects, JSON accepts" or the reverse). It lists every witness value, sorted, and all of them are in the content digest. The sample file is small, so the list stays short in `findings.json`; tool entries carry the summary, not the witnesses. Default class `disagreement`.

Alternative: generate values from each pattern (for example with Hypothesis `from_regex`). Rejected: the output depends on the library version and seed, so the committed candidates would not be reproducible.

## Risks / Trade-offs

- **[A false positive reaches a result]** Mitigation: only accepted findings are published. A review reason is required, digests force re-review of changed content, and the oracle test catches regressions on known entries.
- **[Review fatigue on a bump]** Mitigation: hygiene rules are not run. Keys have no line numbers, so a line shift changes no key, and only added or changed candidates need review.
- **[The regex dialect can't be settled from bundled sources]** Mitigation: default class `ambiguity`. The summary states both readings and names the Metaschema specification as the source that decides; #79 lists it as "not read".
- **[The path walker is a subset of Metapath]** Mitigation: rules record the counts they checked. An unparseable target is counted and reported in the generator log, never silently skipped. Unit tests cover union steps, `//` and predicates on the bundled targets that use them.
- **[Budget growth]** Mitigation: entries carry quotes for JSON sources only, `get_allowed_values` lists each finding once per page, and paging keeps the budget. The response-budget tests of the three tools run on subjects with findings.
- **[The F4 evaluators are not the reference engines]** Mitigation: both sides are corrected for the differences known to matter for the bundled patterns: `\s` and `\S` on the XSD side, and `^`, `$`, `.`, `\s` and `\S` on the JSON side. Tests pin each one. A pattern that uses a construct the layers do not handle is reported in the generator log. A new difference found later is fixed in the layer, with a test, not by editing values.
- **[The sample values miss a disagreement]** Mitigation: the review of each bump can add values. F4 claims only that the listed values disagree, never that the other values agree.
- **[The ledger moves on `main`]** Mitigation: it is pinned by commit, and refreshing it is a deliberate edit.

## Migration Plan

This adds a bundle and needs no data migration. The bump procedure of decision 12 is documented in DEVELOPING.md. Rollback is a revert: no stored data depends on the findings.

## Open Questions

- The wording of the summary each rule writes. It can be settled when the first `reviews.yaml` is written.
- Whether `get_requirement` should report findings once a prose-vs-constraint family exists (out of scope here).
