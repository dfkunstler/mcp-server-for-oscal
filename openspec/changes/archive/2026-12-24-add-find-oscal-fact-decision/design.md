# Design

## Context

See proposal.md, "Why" (#87).

1. `tools/find_oscal_fact.py` builds one `SubjectData` for each matched subject. It holds the
   entries, the covering findings, the verdict, and the tiers without evidence. `subject_item`
   writes the subject data of a page. `not_read` writes the page list of D3, E and F. The tier F
   URL searches only the OSCAL issues.
2. Listed findings have the classes `disagreement`, `defect` and `ambiguity`. Findings of class
   `restriction` are tier B notes. `standards.unbundled_source_for` gives the unbundled source
   that a finding needs. Today only the regex anchoring rule has one.
3. The bundled data decide what a decision can show:
   1. One matched subject can have findings of more than one class. `action` and
      `inventory-item` each have a `defect` and an `ambiguity`.
   2. 20 of the 28 `defect` findings quote one source. The other side is a standard or a rule
      that the result does not quote. Every `disagreement` finding quotes two sources.
   3. An `ambiguity` finding can show two readings of one rule. The `StringDatatype` finding
      quotes the XSD and the JSON Schema, which differ on the regex dialect.
   4. Each `restriction` finding covers a date datatype that also has `defect` findings. No
      bundled subject has only a `restriction` finding.
   5. 887 of about 955 matched subjects have no listed finding. The detectors have no oracle for
      some standards, so no finding does not mean that the sources agree.
   6. The summary of a one-source `defect` describes the defect. It does not name the standard
      or rule that the source contradicts. Only the review reason does, and the published
      findings do not carry it.
   7. The findings of a datatype do not cover a definition that uses it (#79). 85 definitions
      with no listed finding quote, in A.3, a datatype that has listed findings, for example
      `collected` with `DateTimeWithTimezoneDatatype`.
   8. The only tier D3 source of the page is the NIST profile resolver. Tier C, D1 and D2
      evidence exists only for profile resolution subjects.
   9. 140 subjects with no listed finding have a tier B standard. Most reach it through the A.3
      description of a datatype, not through a rule of the subject.
4. The "Find OSCAL facts" process is in `CONTRIBUTING.md` of cairn-proofs/oscal-bindings-specs.
   No release tag of that repository has the process yet. The newest commit on `main` that
   changes the file is `2c4a18ef90666e843c3212d9714be76dbce85062`. The process defines tier F as
   the OSCAL issues, the OSCAL discussions and the Metaschema issues.
5. v0.11.0 is the first release with the tool.
6. The page builder makes the page smaller until it fits the response budget. It counts the
   subject data of the page, so the `decision` block is in the count. The quote caps do not make
   the `decision` block smaller. The largest one-entry page today is about 8,400 characters of
   the 20,000 budget (`DateTimeWithTimezoneDatatype`, five findings).

## Goals / Non-Goals

**Goals:**

1. A caller can read from each subject which process steps the result did and which steps
   remain, without a second source.
2. The `decision` block is a function of the evidence entries, the covering findings and the
   subject text only.

**Non-Goals:**

1. The server does not decide a case and does not choose a source.
2. No finding, detector rule, review, or standards table changes.
3. The `remaining` list stops at the decision. It does not name the steps that follow a
   decision (4.3.3, 4.3.4, the ledger entry and the upstream report of 4.2).

## Decisions

### 1. The `decision` block

Each subject item gets this key:

```json
"decision": {
  "author": "mcp-server-for-oscal",
  "cases": [{"case": "sources-disagree", "step": "4.3", "finding": "<key>", "text": "..."}],
  "supplied": [
    {"step": "3.1", "tiers": ["A.1", "A.2", "A.3", "C"], "text": "..."},
    {"step": "4.3.1", "finding": "<key>", "text": "..."}
  ],
  "remaining": [
    {"step": "3.2", "tier": "D3", "urls": ["..."], "text": "..."},
    {"step": "3.3", "tier": "F", "urls": ["...", "...", "..."], "text": "..."},
    {"step": "4.3.2", "finding": "<key>", "ledger": ["D-003", "D-009"], "urls": ["..."],
     "text": "..."}
  ]
}
```

The block is the analysis of the server, so it carries `author` `mcp-server-for-oscal`, as a
finding does. Its items have no author of their own.

1. A step is a string, for example `"4.3.2"`, because a step can have three levels.
2. Each `text` is a fixed sentence for its item kind. A standard or a source name is the only
   variable part. The wording is in the result, so the tool description needs only one clause.
3. `cases` has one item for each listed finding, in the order of the finding keys of the subject.
   Each finding is a separate gap for the caller to decide. One case for each subject, chosen by
   class precedence, would hide the second case of `action` and `inventory-item`.
4. The `case` values:

   | Finding | `case` | `step` |
   |---|---|---|
   | none listed | `no-listed-finding` | `4.1` |
   | `disagreement` | `sources-disagree` | `4.3` |
   | `defect` | `source-defect` | `4.3` |
   | `ambiguity` with an unbundled source | `needs-unbundled-source` | `3.1` |
   | `ambiguity` | `source-ambiguity` | `4.2` |

   1. The name `no-listed-finding` states what the server knows (Context 3.5). A name such as
      `sources-agree` would be a ruling. The step 4.1 and a `remaining` list without the tiers
      of evidence of intent make the answer read as complete. A `remaining` item of step 3.1
      (a standard or a datatype with findings) can still apply, and its text says when.
   2. A `restriction` finding gives no case, because it is a tier B note and not a gap. A test
      builds a subject with only a `restriction` finding from a constructed finding (Context
      3.4).
5. Each case has a fixed `text`. The text of `no-listed-finding` says that no listed finding
   covers the subject, that the quotes of tiers A to C are the answer, and that the caller cites
   the first source in tier order. The case gives that tier as `cite`: the first of A.1, A.2,
   A.3 and C with an entry. Tier B is not a candidate, because the result does not quote it. A
   caller with no other context can then act on step 4.1 without the process page.

### 2. The `supplied` items

1. Step 3.1: the tiers A.1, A.2, A.3 and C that have an entry for the subject. The text says that
   the result quotes the rule sources of these tiers. Tier B is not in the list, because the
   result names a standard and does not quote it.
2. Step 3.2: the tiers D1 and D2 that have an entry. The text says that the result quotes the
   NIST tests of these tiers.
3. One item for each listed finding. The text says that the finding quotes its sources.
   1. Step 4.3.1 for a case of step 4.3 whose finding quotes two or more sources.
   2. Step 3.4 in all other cases. A one-source `defect` quotes only the side with the defect
      (Context 3.2), so step 4.3.1 is not done.

The builder omits an item that has no tier.

### 3. The `remaining` items, in this order

The order follows the process: read the sources (step 3), then decide (step 4).

Sources to read:

1. Step 3.1, one for each distinct standard of the tier B entries that have a `standard` key,
   with its URL: "Read <name> if the rule depends on it. The result names it but does not quote
   it." Restriction notes give no item. The server cannot tell whether a rule depends on the
   standard (Context 3.9), so the text states the condition and does not assert the need.
2. Step 3.1, one for each distinct unbundled source of the findings, with its URL and finding.
3. Step 3.1, one for each datatype of the A.3 entries that has listed findings, when those
   findings do not cover the subject (Context 3.7): "Call find_oscal_fact with <datatype>. It
   has listed findings that this subject does not show." This is the call that #79 points the
   caller to. The coverage rule does not change.
4. Step 4.3.1, one for each case of step 4.3 whose finding quotes one source, with the finding:
   "The finding quotes only the side with the defect. Find, name and quote the standard or rule
   that it contradicts. Start from the finding summary and the A.3 and B entries of this
   subject." The text does not claim that the result names that source (Context 3.6).

Evidence of intent:

5. The tiers that the cases need, once each, with the `urls` of the page entry:

   | Cases | Tiers | Step |
   |---|---|---|
   | any case from a finding | E, F | 3.2 for E, 3.3 for F |
   | any case from a finding, and the subject has tier C, D1 or D2 evidence | also D3 | 3.2 |
   | `no-listed-finding` | none | |

   1. Step 3.3 says to search F when the sources disagree, are silent, or a rule looks wrong.
      Each finding class is one of these.
   2. Step 3.2 reads D and E to see how NIST applies the rule. A subject with a finding needs
      that evidence for its decision. A subject with no listed finding has its answer in the A,
      B and C quotes (#87), so it gets no D3 or E item. The page still lists D3 and E as not
      read.
   3. The only D3 source is the profile resolver (Context 3.8). Tier C, D1 or D2 evidence marks
      a profile resolution subject. A D3 item for a datatype would send the caller to code that
      does not apply.

Decisions:

6. Step 4.3.2, one for each case of step 4.3, with the finding: "Decide by the intent of the
   standard. Use the tiers D, E and F as evidence of intent." Where the finding has `ledger` ids,
   the item gives them and `urls` with the ledger
   `https://github.com/cairn-proofs/oscal-bindings-specs/blob/main/openspec/oscal-departures.yaml`,
   and the text adds: "The ledger entries <ids> cover this finding. Read them before you
   decide." The ledger link uses `main`, not the process pin, because the ledger gets new
   entries more often than the process changes, and its ids are stable.
7. Step 4.2, one for each case `source-ambiguity`, with the finding: "Decide the reading. If the
   quoted sources differ, follow step 4.3. If NIST states no rule, follow step 4.2." The class
   alone does not tell which branch applies (Context 3.3).
8. Step 4, one for each case `needs-unbundled-source`, with the finding: "After you read the
   source, compare the sources (step 4)."

### 4. Page keys

1. `process`: `{"name": "Find OSCAL facts", "url": "<pinned URL>"}`. The URL is
   `https://github.com/cairn-proofs/oscal-bindings-specs/blob/2c4a18ef90666e843c3212d9714be76dbce85062/CONTRIBUTING.md#find-oscal-facts`.
   A commit pin keeps the step numbers stable. A link to `main` can show other numbers later. No
   tag has the process.
2. `evidence-of-intent-not-read` replaces `not-read`. Each entry gives `tier`, `source` and
   `urls`, a list. A list lets tier F give its three places:
   1. `https://github.com/usnistgov/OSCAL/issues?q=<subject>`
   2. `https://github.com/usnistgov/OSCAL/discussions?discussions_q=<subject>`
   3. `https://github.com/usnistgov/metaschema/issues?q=<subject>`
3. The rule sources that the server did not read depend on the subject, so they are `remaining`
   items and not a page list.
4. The page keeps `release`.

### 5. Breaking change

The keys `verdict`, `also-not-read` and `not-read` go away (proposal.md, What Changes, item 5).
The case `sources-disagree` carries the information of the verdict `disagree`. Keeping the old
keys for one release would keep the hedged `no-known-disagreement` in each result, which is the
problem of #87. The package is 0.x, so a minor release can break.

### 6. Description and Routing_Guide

1. The last sentence of the tool description becomes: "Each subject has a decision block: its
   cases in the Find OSCAL facts process, what the result supplied, and what remains for you."
2. The Routing_Guide line becomes: "Check one OSCAL fact against the NIST sources in tier order,
   with the process steps that remain: find_oscal_fact".

## Risks / Trade-offs

1. [The process numbering changes upstream] → The page URL pins a commit, so the numbers in a
   result match the page it names. A person updates the URL and the step constants together.
2. [A subject with no listed finding can still have a gap that no detector finds] → The case
   name says "no listed finding" and not "agree". The page lists D3, E and F as not read.
3. [The `decision` block makes the subject data larger, and the quote caps do not shrink it] → A
   one-source `defect` gives four items (a case, a `supplied` item, and `remaining` items of steps
   4.3.1 and 4.3.2). `DateTimeWithTimezoneDatatype` has five such findings, so its block is about
   6,000 to 8,000 characters. With its one-entry page of about 8,400 characters, the total is about
   16,500 of the 20,000 budget. A page with more entries splits into more pages, as intended. If one
   entry with its subject data does not fit, `page()` raises `RuntimeError`, so task 3.3 verifies
   the subjects with the most findings at limits 1 and 10.
4. [v0.11.0 callers that read the old keys break] → The proposal gives the migration for each
   key. The PR description repeats it under a "Breaking" heading for the release notes.
