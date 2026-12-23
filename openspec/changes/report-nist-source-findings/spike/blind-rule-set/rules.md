# Blind detector rules (OSCAL 1.2.3 bundled sources)

Scripts: `common.py` (model loader over the repo's safe Metaschema loader, refs resolved per import closure),
`f1.py`, `metapath.py` (Metapath subset parser) + `f2.py`, `f3.py`, `merge.py`. Output: `findings.json` (119 findings).

## F1. Metaschema vs complete JSON Schema
Checked: 162 object shapes (global and inline), 900 members, 355 datatype refs, 49 embedded enums, 142 JSON definitions.

| Rule | One sentence | Found |
|---|---|---|
| property-missing-in-json | Every flag, child (group-as name when max>1) and field value key of a definition must be a property of its JSON object (all anyOf variants merged). | 1 |
| property-extra-in-json | Every JSON property must come from the Metaschema definition. | 0 |
| required-missing-in-json / required-extra-in-json | required=yes flags and min-occurs>=1 non-choice children must be required in every JSON variant, and nothing else. | 6 / 0 |
| array-shape-differs, min-items-differs, max-items-differs, child-ref-differs, datatype-mismatch, enum-*, choice-variants-differ, additional-properties-differs | JSON array/singleton form, minItems/maxItems, $ref target, datatype, own allowed-values enum and openness, choice variant count and closedness match the Metaschema. | 0 |
| definition-missing-in-json / json-definition-without-metaschema / root-missing-in-json / unresolved-ref / ref-not-in-import-closure | Referenced globals have JSON definitions and vice versa; refs resolve inside the import closure. | 0 |
| metaschema-definition-unused | A global non-root definition must be referenced by some definition. | 4 |

## F2. Constraint soundness (340 constraints incl. entity expansions)
Checked: 340 targets, 264 literal comparisons, 12 expect tests, 102 key fields, 20 index, 24 index-has-key, 909 enum/datatype checks.
Evaluation is structural: paths are walked over the model graph from every instance context of the declaring definition; predicates are checked but do not filter.

| Rule | One sentence | Found |
|---|---|---|
| target-selects-nothing | A target whose path cannot reach any node from any instance of the declaring definition. | 2 |
| predicate-path-selects-nothing | A path inside a target predicate that never exists on the step's node. | 1 |
| namespace-check-without-ns-flag | has-oscal-namespace() applied to a node with no ns flag. | 2 |
| literal-never-allowed | A predicate compares a flag to a literal that a closed allowed-values list always applying there excludes (union semantics, namespace aware). | 3 |
| literal-not-in-closed-lists | As above, but the excluding lists only possibly apply (e.g. no namespace check). | 2 |
| key-includes-fragment-marker | index-has-key target requires starts-with(@x,'#') but key-field @x has no pattern. | 1 |
| reference-key-without-fragment-pattern | uri/uri-reference key without pattern against a uuid/token index, while peer index-has-key on the same flag strip '#'. | 3 |
| key-field-multivalued | A key field selects a child that may repeat per target node. | 3 |
| index-duplicated-under-other-name | Two indexes with identical definition, target and keys but different names. | 2 |
| duplicate-constraint-id | A constraint id used by constraints at different source locations. | 13 |
| duplicate-constraint | Same type, target and body declared twice on one definition. | 2 |
| constraint-without-id | A constraint without an id. | 10 |
| id-token-misspelled | An id token that occurs nowhere in the sources' text and is one edit from a word that does (plurals excluded). | 3 |
| enum-duplicate / enum-whitespace / enum-invalid-for-datatype | Enum listed twice in one constraint / has surrounding whitespace / is invalid for the target datatype. | 3 / 1 / 1 |
| enum-defined-in-several-constraints | Same value listed by several always-applying constraints for one node. | 2 |
| uniqueness-trivial | is-unique/index target selects at most one node per context. | 1 |
| matches-datatype-redundant | matches datatype equals the target's declared datatype. | 4 |
| regex-ambiguous-hyphen | '-' directly after a range inside a character class. | 1 |
| regex-anchoring-inconsistent | Some matches regexes use ^...$, others not. | 7 |
| literal-case-variants | A literal sequence with values differing only by case. | 1 |
| missing-peer-uniqueness-constraint | A definition with a repeatable child lacks the is-unique (or index) that >=3 peers with that child declare. | 4 |
| constraint-on-unreachable-definition | Constraint on a definition no root reaches. | 1 |
| Also run, 0 found | unparseable-expression, target-not-a-path, target-alternative-selects-nothing, test-path-selects-nothing, expect-always-true, key-field-selects-nothing/assembly, key-pattern-*, index-not-defined, index-not-available-in-model, key-arity-mismatch, index-name-defined-twice, invalid-level/allow-other/extensible, matches-unknown-datatype, cardinality-* (min>max, impossible, redundant), value-constraint-on-assembly, matches-regex-invalid, similar-constraints-differ-in-level, namespace-check-inconsistent, values-outside-own-closed-list, prop-datatype-disagrees, namespace-uri-variant, literal-is-deprecated-value | 0 |

## F3. Date patterns vs oracle
Oracle: XSD 1.0 xs:date/xs:dateTime lexical and value rules (proleptic Gregorian leap years, year 0000 invalid, tz within +-14:00, 24:00:00 allowed) plus the type's timezone requirement; secondary oracle: UTC offsets used by IANA zones since 2000 (zoneinfo). XSD acceptance = all pattern levels of the derivation chain AND the built-in base type. Tested 2 distinct JSON and 4 distinct XSD pattern sets (identical across files), 3040-3075 values each, including Feb 29 for every year 1600-3200.

| Rule | Found |
|---|---|
| date-pattern-rejects-valid-leap-day (all 24 leap years 1904-1996) | 6 |
| date-pattern-rejects-valid-year-range (years <1900 or >2999) | 6 |
| date-pattern-rejects-valid-year-format (5-digit/negative years) | 6 |
| date-pattern-accepts-invalid-year-format (JSON only, e.g. 19-02-29; XSD base type blocks it) | 2 |
| date-pattern-rejects-valid-timezone-offset-in-use (+08:30 +09:45 +11:30 +13:45 -02:30 -04:30) | 6 |
| date-pattern-rejects-valid-timezone-offset-unused | 6 |
| date-pattern-rejects-valid-time-of-day (24:00:00, XSD-only validity) | 3 |

## Change log
1. common: json-key uses `flag-name`, not `flag-ref` (parser fix; all json-key uses are commented out, no effect).
2. F1: choice objects are `anyOf` variants without `type: object`; variant detection loosened. Removed ~80 false property-missing/required findings caused by the parser, not the sources.
3. F1: locators inside anyOf variants are written as `/properties/<x>` without `/anyOf/<i>` (simplification).
4. F2: target-selects-nothing is skipped when a definition has no instance context; that case is reported once as constraint-on-unreachable-definition (the old finding had an empty reason).
5. F2: dropped index-never-used (8): an unreferenced index still enforces unique keys, so it is not dead.
6. F2: replaced key-datatype-mismatch with reference-key-without-fragment-pattern: a string key (prop @value) can hold uuid text, so string-vs-uuid is not a defect (2 dropped); uri-reference keys are flagged only when peers strip '#'.
7. F2: id-token-misspelled now requires the token to occur nowhere in the sources' text (ids excluded) and not be a plural of the near word (18 false positives dropped: cvss2, scope, remediation, levels, ...).
8. F2: literal-is-deprecated-value limited to targets; an expect test may test for a deprecated value on purpose (1 dropped, 0 remain).
9. F2: missing-peer-uniqueness counts an index with the same target and keys as uniqueness (2 dropped).
10. F3: added a full Feb 29 sweep 1600-3200 and split XSD-valid offsets into in-use (IANA since 2000) and unused.
