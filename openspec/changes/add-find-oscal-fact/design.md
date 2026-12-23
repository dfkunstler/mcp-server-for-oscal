# Design

## Context

See proposal.md for the motivation (#79).

1. The server has one index for each source it holds. `metaschema_index` serves tier A.1.
   `datatype_index` serves tier A.3. `specification_index` serves tiers C and D. `nist_findings`
   serves the findings of #65. The JSON Schema (tier A.2) has no runtime index.
2. `paginate_with_origin` raises `RuntimeError` when one item cannot fit the response budget,
   even after it shortens the `truncatable` keys of that item. It also reserves one fixed size
   for page-level data. A fixed reserve fails when that data is large.
3. The `tools/list` response is 18,941 characters. The budget is 20,230.
4. `bin/` is not part of the wheel. The code that finds the JSON Schema object of a Metaschema
   definition lives in `bin/nist_findings/rules.py` (`JsonShapes`, `Names`, `json_child_name`).
   The function `project` that makes the shallow JSON quote lives in
   `bin/nist_findings/keys.py`.
5. `datatype_index` records one line for each datatype. It records no line for a pattern or for
   the description. `Markup` in `metaschema_index` records the line of its element in a private
   node.
6. The bundled data decide what a result can show:
   1. Only `req-uri-resolve` has a spec test (tier D1). `req-merge-flat` has one test binding
      and one expected output (tier D2).
   2. 75 of 112 NIST tests have no description.
   3. The findings of class `restriction` cover the year range and the time `24:00:00`. The
      findings about UTC offsets have class `defect`.
   4. A finding names a definition as its subject. A flag that the finding describes is one of
      its sources. The `combine` finding has the assembly (line 113) as subject and the `method`
      flag (line 116) as a source.
7. The verdict rules are the decision in the comments of #79.

## Goals / Non-Goals

**Goals:**

1. One call gives the evidence of tiers A.1 to D2, the unread tiers, and the comparison.
2. Each fact in a result cites a NIST source at the release. The server is never the source.

**Non-Goals:**

1. The tool does not decide a disagreement. It does not write a ledger entry. The contract does
   that (step 5 of the process).
2. The tool does not quote standards (tier B), NIST implementation code (D3), NIST content (E),
   or issues (F).
3. No detector rule, finding class, or review decision changes. Only the `ledger` field is new.
4. `SpecificationIndex.search`, `query_oscal_documentation`, and the `nist-findings` entries of
   the Metaschema tools keep their behavior.
5. The tool does not search free text.

## Decisions

1. **One read-only tool that composes the existing indexes.** The alternative is one tool for
   each tier. The goal of #79 is one call, so the tool composes the indexes. It adds no store
   and no write path.

2. **The page items are evidence entries, and the page builds its own subject data.** The
   alternative is one item for each subject. One subject can have more entries than the budget
   holds, and `paginate_with_origin` then fails. A fixed reserve for the data of all subjects
   also fails: the name `start` matches 5 definitions, and a name such as `uuid` matches 52. The
   result is:

   ```
   release, not-read: [{tier, source, url}],
   subjects: [{id, kind, name, scope?, no-evidence, verdict, finding-keys, also-not-read?}],
   findings: {<key>: entry},
   items: [{subject, tier, source-file, line | pointers, quote, author}],
   total, offset, limit, hasMore, origin
   ```

   1. `id` is the position of the subject in the full list of matches, so it stays the same on
      every page.
   2. A page lists only the subjects that have an entry on it. A subject with no entry goes on
      the first page.
   3. A finding appears once on a page, in `findings`. A subject refers to it by key.
   4. The tool adds entries to a page one at a time. It measures the serialized page with its
      subject data, its findings, and its `origin`. It stops before the page passes
      `RESPONSE_BUDGET`. A page holds at least one entry. One entry with the data of its
      subject is always small, because each quote is one line or one shallow projection.
   5. A text quote is `truncatable`. A JSON projection is never truncated, because it is
      shallow by construction.

3. **Subject resolution.** The tool tries four kinds and returns every match as a subject:
   1. A Metaschema definition by exact name, in the model scope or in all modules.
   2. A datatype by `datatype_key`, which matches the XSD name and the `as-type` name, as
      `get_definition` does. This match ignores case, so the spec states it as the one
      exception to exact matching.
   3. A constraint by exact id, searched in the definitions of the scope. An id that two
      definitions declare gives two subjects.
   4. A requirement by exact id.

   Datatypes and requirements are global, so a model does not limit them. Text that matches
   no subject raises `ValueError` with the nearest names. The message does not repeat the
   rejected text, as in `get_requirement` (#45).

4. **Locations and quotes.** Every quote from a Metaschema, XSD, or specification file is a
   verbatim source line. The caller can read more with `get_metaschema_source`. The tool reads
   the lines through the index, never from a file path.
   1. A.1: the entry is the description of the definition, the description of each flag, or a
      constraint. Its location is the first line of that element. `Markup` gets a public line,
      because the private node is not part of the interface. A description that spans several
      lines quotes its first line.
   2. A.3: `datatype_index` records the line of each pattern and of the description. The entry
      quotes that line. The line of the datatype stays the locator for findings.
   3. A.2 and findings: the quote is the shallow JSON projection, with the pointers.
   4. C: the quote is the source line of the requirement.
   5. D: the quote is the description of the test. When the test has none, the quote is the line
      of `resolution-testing.xml` that binds it. An expected output has no line of its own, so it
      quotes the binding line of the test that names it.

   The tool finds the datatypes that a subject uses from the `as-type` of the definition and of
   its flags.

5. **A runtime index of the JSON Schema (tier A.2).** `tools/json_schema_index.py` takes the
   mapping code of the detectors. `JsonShapes`, the name helper (`Names.short`),
   `json_child_name`, `pointer_token`, `resolve_pointer`, and `project` move from `bin/` into
   the package. The detectors import them, so one implementation serves both. The mapping handles
   `$ref`, `anyOf`, arrays of `items`, and `group-as` names, which a new version would have to
   rediscover. The candidate files stay byte-identical. The index loads
   `oscal_complete_schema.json` once. It keeps the member names of each object and the `format`
   keywords of the datatypes.

6. **A standards table (tier B).** A module `tools/standards.py` holds a constant table. Each
   entry has a name, a URL, and the standard that it reaches, if any. The tool matches names such
   as `RFC3986` in the text of an A source, and `format` values of the JSON Schema (`date-time`,
   `email`, `uri`, `uri-reference`). The same module maps a finding rule family (the key up to
   the first colon) to the source that the server does not bundle and the finding needs. The
   first entry is `F2.regex-anchoring-differs` and the Metaschema specification. A test scans
   the bundled sources and fails when an RFC name or a `format` value has no entry, so a NIST
   update cannot leave the table stale.

7. **A whole-word matcher (tier C).** `SpecificationIndex.mentions(term)` returns the
   requirements whose id or statement contains `term` as a whole word, ignoring case. A word ends
   at a character that is not a letter, a digit, or a hyphen. `search` stays unchanged, so
   `query_oscal_documentation` does not change.

8. **Tier D mapping.** The upstream process names `spec-tests.json` as D1 and the expected
   outputs in `requirement-tests/` as D2. The tool maps the kind `spec-test` to D1. It maps the
   kinds `implementation-test` and `expected-output` to D2, because `resolution-testing.xml`
   binds the D2 files. `get_requirement` and this tool share the code that builds the tests of a
   requirement, so `get_requirement` output does not change.

9. **Comparison.**
   1. A finding covers a subject when a subject or a Metaschema or XSD source of the finding has
      the same file and line as the definition, a flag, or a constraint of the subject, or as the
      datatype when the subject is a datatype. This covers the flag that a finding describes.
      The Metaschema tools match subjects only, so a flag lookup there shows no finding. This
      tool also matches sources, so that the verdict for a flag is true.
   2. The findings of a datatype that a definition uses do not cover the definition. A.3 still
      shows the datatype, and the caller can ask for it. The alternative gives `disagree` to
      every definition with a flag of a datatype that has a finding (28 of 498 definitions), and
      `get_definition` shows no finding for them.
   3. `FindingsIndex` gets a method that returns findings of every class. The existing method
      keeps its filter for the Metaschema tools.
   4. The verdict is `disagree` when a covering finding has class `disagreement`. Otherwise it is
      `no-known-disagreement`. The tool lists each covering `disagreement`, `defect` and
      `ambiguity` finding. It puts each covering `restriction` finding in tier B as a note.
   5. `Finding.entry()` gets an option that adds the quote of Metaschema and XSD sources. The
      default entry stays unchanged. A finding entry carries the `author` of the server
      analysis, the `upstream` URL where known, and the ledger ids.

10. **The `ledger` field.** A review record in `reviews.yaml` gets `ledger: [D-003, D-009]`.
    The authoritative map from ledger entry to candidate keys is `COVERED` in
    `tests/nist_findings/test_ledger_oracle.py`. The reasons are free text and name entries that
    do not cover the finding. So the lists come from `COVERED`, and a test checks that the list
    of each review equals the entries of `COVERED` that name its key. A second test checks that
    every listed id exists in the vendored ledger. `findings_document` copies the list into each
    published finding, empty when there is none. `Finding` reads it. The text of a reason does not
    change.

11. **Unread tiers.** The URLs use the bundled release tag `v<release>`: D3 is
    `resolver-pipeline`. E is the `oscal-content` repository. F is a search URL with the subject
    encoded. These three are the same for every subject, so a page lists them once. A source
    that a finding needs and the server does not bundle goes in `also-not-read` of the subject,
    with the URL from the standards table.

12. **Size.** The description is 500 characters or fewer, as for the other Metaschema tools. The
    tool uses the shared aliases `OptionalModelName`, `Offset` and `BudgetedLimit`, and one new
    alias for the subject. The description says that the verdict covers conflicts only and that
    the findings hold every defect and ambiguity. If the tool does not fit the 1,289 characters
    of headroom, shorten the text first. Do not raise `TOTAL_BUDGET` without the owner's
    decision.

13. **Authors.** The tool needs no new author value. Entries that quote NIST carry `nist`.
    Findings and the tier B notes carry the author of the server analysis.
    `tests/test_author_labels.py` lists the tool as content-bearing.

14. **The report spec names its tools.** The requirement "Reported classes" of
    `nist-source-finding-reports` says "the tools". A delta names `get_definition`,
    `get_constraints` and `get_allowed_values`, so that the requirement does not forbid this
    tool to report `restriction` findings.

## Risks / Trade-offs

1. [The tool builds its own pages] → The tool measures every page. Tests cover a name with many
   matches (`start`, `uuid`) and a subject with many tier C entries.
2. [The tool may not fit the `tools/list` budget] → Measure the tool in the first task. Shorten
   the description before any other action.
3. [A caller may read the verdict as "the sources agree"] → The name is `no-known-disagreement`.
   The description says that the verdict covers conflicts only.
4. [The standards table goes stale after a NIST update] → The coverage test fails until a person
   adds the entry.
5. [A description that spans several lines quotes only its first line] → The entry gives the
   location, and `get_metaschema_source` reads the rest.
6. [A definition that uses a datatype with a finding gets `no-known-disagreement`] → A.3 shows
   the datatype, and a call with the datatype as subject shows its findings.
7. [The bundled data limit what the issue examples can show] → The spec and the tasks use the
   examples that the data support: `req-uri-resolve` for tier D1, and the time `24:00:00` for a
   tier B note.

## Migration Plan

1. Add `ledger` to `reviews.yaml`. Run `hatch run find-nist-defects` and `hatch run rehash`.
2. The new tool and the new `ledger` key change no existing result. Rollback is a revert of the
   change.
