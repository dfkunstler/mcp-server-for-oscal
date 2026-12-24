# Tasks

Run every command through `hatch`. Do not prefix a command with `cd`.

## 1. Branch and budget

- [x] 1.1 Create a feature branch for #87 from `main`, as `.kiro/steering/git-strategy.md`
      requires. Verify that `git branch --show-current` names the branch and that `git status`
      shows no staged file of another change.
- [x] 1.2 Write the new last sentence of the `find_oscal_fact` description and the new
      Routing_Guide line (design.md, decision 6). Verify with
      `hatch test -- tests/test_tool_budget.py` that the description, the Routing_Guide and
      `tools/list` stay within their caps.

## 2. The decision block

- [x] 2.1 In `tools/find_oscal_fact.py`, add the case constants and a `cases` method on
      `SubjectData` (design.md, decision 1). Remove `verdict`, `VERDICT_DISAGREE` and
      `VERDICT_NONE`. Verify with tests for `combine` (profile), `req-merge-flat`, `action` (a
      `defect` and an `ambiguity`), `country` (regex anchoring), and the spec scenarios of "Each
      subject has decision cases". For "Restriction only", build `SubjectData` from a constructed
      `Finding` of class `restriction`, because no bundled subject has only that class.
- [x] 2.2 Give each case its fixed `text`, give `no-listed-finding` its `cite` tier, and give the
      block `author` (design.md, decision 1, items 5 and the note on the author). Verify with
      tests that `req-merge-flat` cites C, `collected` cites A.1, and every `decision` block of
      `combine` and `req-merge-flat` has the author `mcp-server-for-oscal`.
- [x] 2.3 Add the `supplied` items (design.md, decision 2). Verify with tests for `combine`
      (profile, step 4.3.1), `req-merge-flat` (C and D2), `DateTimeWithTimezoneDatatype` (no
      tier B in the 3.1 item), and a subject covered by a one-source `defect`, for example
      `DateDatatype` (step 3.4 and no 4.3.1 item for that finding).
- [x] 2.4 Add the `remaining` items in the order of design.md, decision 3 (sources, evidence of
      intent, decisions), and remove the subject key `also-not-read`. Verify with tests for:
      1. `DateTimeWithTimezoneDatatype`: RFC 3339 with its URL and a conditional text, and no
         item for a restriction note.
      2. `combine` (profile): D3, E and F once each, with the three tier F search URLs for
         `combine`, and then, as the last item, a 4.3.2 item with the ledger ids D-003 and D-009
         and the ledger URL.
      3. `req-merge-flat`: no item for D3, E or F.
      4. `DateDatatype`: a 4.3.1 item for each one-source `defect`, E and F, and no D3 item.
      5. `StringDatatype`: a `source-ambiguity` item whose text names steps 4.3 and 4.2, and E
         and F.
      6. `country`: the Metaschema specification with its URL, and a step 4 item.
      7. `collected`: the case `no-listed-finding` and a step 3.1 item that names
         `DateTimeWithTimezoneDatatype`.
- [x] 2.5 Write `decision` in `subject_item`. Verify with a test that every subject on the second
      page of a long result has `decision`, `finding-keys` and `no-evidence`.

## 3. Page keys

- [x] 3.1 Add the page key `process` with the pinned URL. Rename `not-read` to
      `evidence-of-intent-not-read`, give each entry `urls`, and add the OSCAL discussions and
      Metaschema issues searches to tier F (design.md, decision 4). Verify with a test that every
      page of `req-merge-flat` names the release and the process URL, and lists D3, E and F with
      URLs, and that the tier F URLs of `combine` search for `combine` in the three places.
- [x] 3.2 Update the module docstring of `tools/find_oscal_fact.py` for the decision block and
      the page keys.
- [x] 3.3 Replace the verdict, `also-not-read` and `not-read` tests in
      `tests/tools/test_find_oscal_fact.py`. Verify that `hatch test --
      tests/tools/test_find_oscal_fact.py tests/test_path_leak.py tests/test_author_labels.py`
      passes, including the scenario "Many subjects with findings". Add a test that calls
      `DateTimeWithTimezoneDatatype` and `DateDatatype` at limits 1 and 10. Verify that every
      page fits `RESPONSE_BUDGET` (design.md, Risks, item 3).

## 4. Docs

- [x] 4.1 Update the `find_oscal_fact` rows of `tools/README.md` and `conf/powers/oscal/POWER.md`
      and the `find_oscal_fact.py` row of the code map in `AGENTS.md`: replace the verdict with
      the decision block. Verify with `grep -rn "no-known-disagreement\|verdict\|not-read"` over
      `src`, `conf`, `tests` and `AGENTS.md` that no stale mention of the old keys of
      `find_oscal_fact` is left.

## 5. Verification

- [x] 5.1 Replay (acceptance 4 of #87). Call `find_oscal_fact` for the subjects of the nine items
      of cairn-proofs/oscal-bindings-specs#313. Give the results and the task of #313 to a fresh
      agent that has no other context. Verify that the agent does not call an answer
      inconclusive, and that its decision text cites the case and the `remaining` steps. Record
      the subjects and the outcome in the PR description.
- [x] 5.2 Run `hatch run tests`. Verify that mypy, the tests on Python 3.13 and 3.14, and bandit
      pass.
- [x] 5.3 Write the migration of proposal.md, What Changes, item 5, under a "Breaking" heading in
      the PR description.
