# Proposal

## Why

An agent used `find_oscal_fact` for the nine items of cairn-proofs/oscal-bindings-specs#313 and
called its answers inconclusive (#87). The result does not tell the caller its step in the "Find
OSCAL facts" process of oscal-bindings-specs, which steps the result did, and what the caller
must still do. Three parts of the result cause this:

1. The verdict `no-known-disagreement` reads as a hedge, also when the answer is complete
   (step 4.1).
2. The flat `not-read` list (D3, E, F) makes each answer look incomplete. The process uses D3, E
   and F as evidence of intent, not as sources of the rule. Tier F is necessary only when the
   sources disagree, are silent, or a rule looks wrong (step 3.3).
3. Tier B gives only the name and URL of a standard. The result does not tell the caller to read
   the standard.

## What Changes

1. Each subject gets a deterministic `decision` block. The server makes no ruling. The block has
   three lists:
   1. `cases`: one case for each listed finding that covers the subject, with the class, the
      process step, the finding key and a fixed text. A subject with no listed finding has one
      case, `no-listed-finding`, of step 4.1, which names the tier to cite.
   2. `supplied`: the work that the result did, for example "the result names and quotes both
      sources (4.3.1)".
   3. `remaining`: the work that only the caller can do, in process order: sources to read, then
      evidence of intent, then decisions. For example "read RFC 3339 if the rule depends on it",
      "search tier F at <urls>", "decide by the intent of the standard (4.3.2)".

   The block carries the author of the server analysis, as a finding does.
2. Each page names the process and its URL, so a step number has a reference.
3. The page lists D3, E and F as evidence of intent that the server did not read. Tier F gets
   the three places that the process names: OSCAL issues, OSCAL discussions and Metaschema
   issues. The `remaining` list of a subject names each of these tiers that its cases need.
   Rule sources that the server did not read (a tier B standard, an unbundled source) are
   `remaining` items of the subject.
4. The tool description gets one clause that points to the `decision` block.
5. **BREAKING** for callers of v0.11.0, the first release with the tool:
   1. The subject key `verdict` goes away. Read `decision.cases`: `sources-disagree` replaces
      `disagree`, and `no-listed-finding` replaces `no-known-disagreement` for a subject with no
      listed finding.
   2. The subject key `also-not-read` goes away. Read the `remaining` items of step 3.1.
   3. The page key `not-read` becomes `evidence-of-intent-not-read`. Each entry gives `urls`, a
      list, in place of `url`.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `oscal-fact-lookup`: the verdict becomes the `decision` block. The unread tiers split into
  evidence of intent (page) and `remaining` items (subject). Each page names the process.

## Impact

1. Changed code: `tools/find_oscal_fact.py`, `tools/descriptions.py` (the Routing_Guide line).
2. Changed tests: `tests/tools/test_find_oscal_fact.py`. The new description must stay within
   the `tools/list` budget that `tests/test_tool_budget.py` checks.
3. Changed docs: `tools/README.md`, `conf/powers/oscal/POWER.md`, the code map in `AGENTS.md`.
4. No change to the findings bundle, the detectors, or the other tools.
