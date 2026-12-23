# Triage of the blind rule set

Per-finding verdicts for `blind-rule-set/findings.json` (119 findings). Matches to the ledger were checked by hand: `score.txt` uses a loose locator join, so its "76 extra" counts some findings as matched only because they share a constraint id (for example `id-token-misspelled` on D-004's constraint). By hand: 17 findings belong to ledger entries, and 2 more (`date-pattern-accepts-invalid-year-format`) extend D-012, which names `19-02-29` only for `DateDatatype`, and are counted under T1; 100 findings are outside the ledger's text. The bundled files have 11 constraints without an id; the blind rule reports 10 (not investigated).

| Class | Findings | Distinct problems |
|---|---|---|
| ledger | 17 | D-001, D-002, D-003/D-009, D-005, D-006, D-007, D-012 |
| T1 | 25 | 4: `required` lost through choice/anyOf (6 members); closed prop-name lists (4 names); regex anchoring (1 inconsistency, 7 constraints; class `ambiguity` until the Metaschema specification settles the dialect); UTC offsets in use (1 defect, 6 patterns); plus the 2-digit year that D-012 under-describes |
| T2 | 15 | 6 |
| T3 | 21 | 4 (year range, year format, unused offsets, 24:00) |
| T4 | 41 | 10 kinds |

## ledger

| Rule | Locator | Verdict |
|---|---|---|
| property-missing-in-json | `#/definitions/oscal-complete-oscal-profile:merge/properties/combine/properties/method` | D-003, D-009 |
| predicate-path-selects-nothing | `oscal-inventory-item-hardware-service-software-prop-name-values` | D-002 |
| namespace-check-without-ns-flag | `{"module": "oscal-mapping-common", "definition": "field:relationship", "kind": "allowed-values"}` | D-006 |
| namespace-check-without-ns-flag | `{"module": "oscal-mapping-common", "definition": "field:category", "kind": "allowed-values"}` | D-006 |
| target-selects-nothing | `oscal-metadata-action-system-values` | D-001 |
| target-selects-nothing | `oscal-metadata-action-type-values` | D-001 |
| literal-never-allowed | `oscal-assessment-method-id-cardinality` | D-005 |
| reference-key-without-fragment-pattern | `oscal-system-implementation-component-depends-on-link-index` | D-007 |
| reference-key-without-fragment-pattern | `oscal-system-implementation-validation-index` | D-007 |
| key-includes-fragment-marker | `oscal-system-implementation-validation-index` | D-007 |
| reference-key-without-fragment-pattern | `oscal-index-system-implementation-component-uuid-service` | D-007 |
| date-pattern-rejects-valid-leap-day | `#/definitions/DateTimeWithTimezoneDatatype` | D-012 |
| date-pattern-rejects-valid-leap-day | `#/definitions/DateDatatype` | D-012 |
| date-pattern-rejects-valid-leap-day | `DateTimeDatatype` | D-012 |
| date-pattern-rejects-valid-leap-day | `DateTimeWithTimezoneDatatype` | D-012 |
| date-pattern-rejects-valid-leap-day | `DateDatatype` | D-012 |
| date-pattern-rejects-valid-leap-day | `DateWithTimezoneDatatype` | D-012 |

## T1

| Rule | Locator | Verdict |
|---|---|---|
| required-missing-in-json | `#/definitions/oscal-complete-oscal-assessment-common:assessment-subject/properties/type` | disagreement: Metaschema requires the member; the JSON Schema anyOf variants of a choice drop `required` (one root cause) |
| required-missing-in-json | `#/definitions/oscal-complete-oscal-control-common:parameter/properties/id` | disagreement: Metaschema requires the member; the JSON Schema anyOf variants of a choice drop `required` (one root cause) |
| required-missing-in-json | `#/definitions/oscal-complete-oscal-metadata:metadata/properties/parties/items/properties/type` | disagreement: Metaschema requires the member; the JSON Schema anyOf variants of a choice drop `required` (one root cause) |
| required-missing-in-json | `#/definitions/oscal-complete-oscal-metadata:metadata/properties/parties/items/properties/uuid` | disagreement: Metaschema requires the member; the JSON Schema anyOf variants of a choice drop `required` (one root cause) |
| required-missing-in-json | `#/definitions/oscal-complete-oscal-profile:import/properties/href` | disagreement: Metaschema requires the member; the JSON Schema anyOf variants of a choice drop `required` (one root cause) |
| required-missing-in-json | `#/definitions/oscal-complete-oscal-profile:modify/properties/set-parameters/items/properties/param-id` | disagreement: Metaschema requires the member; the JSON Schema anyOf variants of a choice drop `required` (one root cause) |
| literal-never-allowed | `oscal-component-implementation-point-value` | defect: a closed prop-name list excludes a name that a constraint of the same definition uses (blind explanation names the wrong list; verified against oscal-component-prop-name) |
| literal-not-in-closed-lists | `oscal-index-metadata-location-uuid` | defect: a closed prop-name list excludes a name that a constraint of the same definition uses |
| literal-never-allowed | `oscal-component-inherited-uuid-value-datatype` | defect: a closed prop-name list excludes a name that a constraint of the same definition uses (blind explanation names the wrong list; verified against oscal-component-prop-name) |
| literal-not-in-closed-lists | `oscal-component-prop-physical-location` | defect: a closed prop-name list excludes a name that a constraint of the same definition uses |
| regex-anchoring-inconsistent | `oscal-metadata-link-resource-fragment-datatype` | defect or ambiguity: `matches` regexes disagree on anchoring; wrong under any single dialect (one inconsistency) |
| regex-anchoring-inconsistent | `oscal-check-hash-length-SHA2-3-224` | defect or ambiguity: `matches` regexes disagree on anchoring; wrong under any single dialect (one inconsistency) |
| regex-anchoring-inconsistent | `oscal-check-hash-length-SHA2-3-256` | defect or ambiguity: `matches` regexes disagree on anchoring; wrong under any single dialect (one inconsistency) |
| regex-anchoring-inconsistent | `oscal-check-hash-length-SHA2-3-384` | defect or ambiguity: `matches` regexes disagree on anchoring; wrong under any single dialect (one inconsistency) |
| regex-anchoring-inconsistent | `oscal-check-hash-length-SHA2-3-512` | defect or ambiguity: `matches` regexes disagree on anchoring; wrong under any single dialect (one inconsistency) |
| regex-anchoring-inconsistent | `oscal-metadata-telephone-number-regex` | defect or ambiguity: `matches` regexes disagree on anchoring; wrong under any single dialect (one inconsistency) |
| regex-anchoring-inconsistent | `oscal-metadata-location-address-country-regex` | defect or ambiguity: `matches` regexes disagree on anchoring; wrong under any single dialect (one inconsistency) |
| date-pattern-accepts-invalid-year-format | `#/definitions/DateTimeWithTimezoneDatatype` | defect: the JSON pattern accepts a 2-digit year (`19`); the XSD base type blocks it. D-012 names it only for DateDatatype |
| date-pattern-rejects-valid-timezone-offset-in-use | `#/definitions/DateTimeWithTimezoneDatatype` | restriction vs RFC 3339 with real-world impact: offsets in use are rejected (one defect across patterns) |
| date-pattern-accepts-invalid-year-format | `#/definitions/DateDatatype` | defect: the JSON pattern accepts a 2-digit year (`19`); the XSD base type blocks it. D-012 names it only for DateDatatype |
| date-pattern-rejects-valid-timezone-offset-in-use | `#/definitions/DateDatatype` | restriction vs RFC 3339 with real-world impact: offsets in use are rejected (one defect across patterns) |
| date-pattern-rejects-valid-timezone-offset-in-use | `DateTimeDatatype` | restriction vs RFC 3339 with real-world impact: offsets in use are rejected (one defect across patterns) |
| date-pattern-rejects-valid-timezone-offset-in-use | `DateTimeWithTimezoneDatatype` | restriction vs RFC 3339 with real-world impact: offsets in use are rejected (one defect across patterns) |
| date-pattern-rejects-valid-timezone-offset-in-use | `DateDatatype` | restriction vs RFC 3339 with real-world impact: offsets in use are rejected (one defect across patterns) |
| date-pattern-rejects-valid-timezone-offset-in-use | `DateWithTimezoneDatatype` | restriction vs RFC 3339 with real-world impact: offsets in use are rejected (one defect across patterns) |

## T2

| Rule | Locator | Verdict |
|---|---|---|
| metaschema-definition-unused | `#/definitions/oscal-complete-oscal-assessment-common:assessment-method` | ambiguity: definition never referenced |
| metaschema-definition-unused | `#/definitions/oscal-complete-oscal-assessment-common:assessment-subject-placeholder` | ambiguity: definition never referenced |
| metaschema-definition-unused | `{"module": "oscal-mapping-common", "definition": "flag:match-pattern"}` | ambiguity: definition never referenced |
| metaschema-definition-unused | `{"module": "oscal-mapping-common", "definition": "flag:match-with-child-controls"}` | ambiguity: definition never referenced |
| key-field-multivalued | `oscal-index-inventory-item-responsible-party-party-uuid` | ambiguity: a repeating field used as one key; NIST does not say what it means |
| key-field-multivalued | `oscal-metadata-action-name-index-metadata-party-uuid` | ambiguity: a repeating field used as one key; NIST does not say what it means |
| key-field-multivalued | `oscal-implemented-requirement-index-metadata-party-uuid` | ambiguity: a repeating field used as one key; NIST does not say what it means |
| enum-whitespace | `oscal-metadata-location-prop-type-values` | same constraint as enum-invalid-for-datatype |
| enum-invalid-for-datatype | `oscal-metadata-location-prop-type-values` | defect, no practical effect: enum value is a single space |
| regex-ambiguous-hyphen | `oscal-metadata-link-resource-fragment-datatype` | defect for strict XSD/XPath regex engines |
| constraint-on-unreachable-definition | `{"module": "oscal-mapping-common", "definition": "flag:match-with-child-controls", "kind": "allowed-values"}` | ambiguity: constraint on a definition no root reaches |
| missing-peer-uniqueness-constraint | `{"module": "oscal-assessment-common", "definition": "assembly:task"}` | ambiguity: uniqueness check that peers declare is absent |
| missing-peer-uniqueness-constraint | `{"module": "oscal-ssp", "definition": "assembly:by-component"}` | ambiguity: uniqueness check that peers declare is absent |
| missing-peer-uniqueness-constraint | `{"module": "oscal-mapping-common", "definition": "assembly:mapping-provenance"}` | ambiguity: uniqueness check that peers declare is absent |
| missing-peer-uniqueness-constraint | `{"module": "oscal-metadata", "definition": "assembly:action"}` | ambiguity: uniqueness check that peers declare is absent |

## T3

| Rule | Locator | Verdict |
|---|---|---|
| date-pattern-rejects-valid-time-of-day | `#/definitions/DateTimeWithTimezoneDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |
| date-pattern-rejects-valid-timezone-offset-unused | `#/definitions/DateTimeWithTimezoneDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |
| date-pattern-rejects-valid-year-format | `#/definitions/DateTimeWithTimezoneDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |
| date-pattern-rejects-valid-year-range | `#/definitions/DateTimeWithTimezoneDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |
| date-pattern-rejects-valid-timezone-offset-unused | `#/definitions/DateDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |
| date-pattern-rejects-valid-year-format | `#/definitions/DateDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |
| date-pattern-rejects-valid-year-range | `#/definitions/DateDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |
| date-pattern-rejects-valid-time-of-day | `DateTimeDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |
| date-pattern-rejects-valid-timezone-offset-unused | `DateTimeDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |
| date-pattern-rejects-valid-year-format | `DateTimeDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |
| date-pattern-rejects-valid-year-range | `DateTimeDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |
| date-pattern-rejects-valid-time-of-day | `DateTimeWithTimezoneDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |
| date-pattern-rejects-valid-timezone-offset-unused | `DateTimeWithTimezoneDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |
| date-pattern-rejects-valid-year-format | `DateTimeWithTimezoneDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |
| date-pattern-rejects-valid-year-range | `DateTimeWithTimezoneDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |
| date-pattern-rejects-valid-timezone-offset-unused | `DateDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |
| date-pattern-rejects-valid-year-format | `DateDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |
| date-pattern-rejects-valid-year-range | `DateDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |
| date-pattern-rejects-valid-timezone-offset-unused | `DateWithTimezoneDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |
| date-pattern-rejects-valid-year-format | `DateWithTimezoneDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |
| date-pattern-rejects-valid-year-range | `DateWithTimezoneDatatype` | restriction: all NIST sources agree; stricter than RFC 3339 or XSD 1.0 |

## T4

| Rule | Locator | Verdict |
|---|---|---|
| index-duplicated-under-other-name | `oscal-index-metadata-roles` | hygiene: no effect on validity |
| index-duplicated-under-other-name | `oscal-index-metadata-role-id` | hygiene: no effect on validity |
| duplicate-constraint-id | `oscal-risk-prop-name-values` | hygiene: no effect on validity |
| duplicate-constraint-id | `oscal-catalog-groups-controls-parts` | hygiene: no effect on validity |
| duplicate-constraint-id | `oscal-index-metadata-location-uuid` | hygiene: no effect on validity |
| duplicate-constraint-id | `oscal-component-inherited-uuid-value-datatype` | hygiene: no effect on validity |
| duplicate-constraint-id | `oscal-component-release-date-value-datatype` | hygiene: no effect on validity |
| duplicate-constraint-id | `oscal-index-metadata-role-id` | hygiene: no effect on validity |
| duplicate-constraint-id | `oscal-index-metadata-party-uuid` | hygiene: no effect on validity |
| duplicate-constraint-id | `oscal-index-metadata-party-organizations-uuid` | hygiene: no effect on validity |
| duplicate-constraint-id | `oscal-metadata-prop-name-values` | hygiene: no effect on validity |
| duplicate-constraint-id | `oscal-metadata-link-rel-values` | hygiene: no effect on validity |
| duplicate-constraint-id | `oscal-system-characteristics-prop-name-values` | hygiene: no effect on validity |
| duplicate-constraint-id | `oscal-index-system-implementation-component-uuid-service` | hygiene: no effect on validity |
| duplicate-constraint-id | `oscal-by-component-export-provided-uuid-index` | hygiene: no effect on validity |
| constraint-without-id | `{"module": "oscal-mapping-common", "definition": "field:relationship", "kind": "allowed-values"}` | hygiene: no effect on validity |
| constraint-without-id | `{"module": "oscal-mapping-common", "definition": "flag:type", "kind": "allowed-values"}` | hygiene: no effect on validity |
| constraint-without-id | `{"module": "oscal-mapping-common", "definition": "flag:subject", "kind": "allowed-values"}` | hygiene: no effect on validity |
| constraint-without-id | `{"module": "oscal-mapping-common", "definition": "flag:predicate", "kind": "allowed-values"}` | hygiene: no effect on validity |
| constraint-without-id | `{"module": "oscal-mapping-common", "definition": "flag:category", "kind": "allowed-values"}` | hygiene: no effect on validity |
| constraint-without-id | `{"module": "oscal-mapping-common", "definition": "field:category", "kind": "allowed-values"}` | hygiene: no effect on validity |
| constraint-without-id | `{"module": "oscal-mapping-common", "definition": "flag:matching-rationale", "kind": "allowed-values"}` | hygiene: no effect on validity |
| constraint-without-id | `{"module": "oscal-mapping-common", "definition": "flag:status", "kind": "allowed-values"}` | hygiene: no effect on validity |
| constraint-without-id | `{"module": "oscal-mapping-common", "definition": "flag:method", "kind": "allowed-values"}` | hygiene: no effect on validity |
| constraint-without-id | `{"module": "oscal-mapping-common", "definition": "flag:match-with-child-controls", "kind": "allowed-values"}` | hygiene: no effect on validity |
| id-token-misspelled | `oscal-assesment-part-objective-name` | hygiene: no effect on validity |
| id-token-misspelled | `oscal-assesment-part-objective-cardinality` | hygiene: no effect on validity |
| id-token-misspelled | `oscal-assesment-part-objective-method-value` | hygiene: no effect on validity |
| enum-duplicate | `oscal-component-prop-name` | hygiene: no effect on validity |
| enum-duplicate | `oscal-component-prop-name-values` | hygiene: no effect on validity |
| enum-duplicate | `oscal-implemented-component-prop-name-values` | hygiene: no effect on validity |
| uniqueness-trivial | `oscal-unique-resource-base64-filename` | hygiene: no effect on validity |
| matches-datatype-redundant | `oscal-metadata-link-reference-href-datatype-uri-reference` | hygiene: no effect on validity |
| matches-datatype-redundant | `oscal-system-information-pia-datatype-uri-reference` | hygiene: no effect on validity |
| matches-datatype-redundant | `oscal-diagram-datatype-uri-reference` | hygiene: no effect on validity |
| matches-datatype-redundant | `oscal-leveraged-authorization-link-rel-ssp-datatype-uri-reference` | hygiene: no effect on validity |
| duplicate-constraint | `oscal-unique-metadata-doc-id` | hygiene: no effect on validity |
| duplicate-constraint | `oscal-metadata-unique-document-id` | hygiene: no effect on validity |
| enum-defined-in-several-constraints | `oscal-control-link-rel-type` | hygiene: no effect on validity |
| enum-defined-in-several-constraints | `oscal-metadata-link-rel-values` | hygiene: no effect on validity |
| literal-case-variants | `oscal-catalog-control-require-statement-when-appropriate` | hygiene: no effect on validity |
