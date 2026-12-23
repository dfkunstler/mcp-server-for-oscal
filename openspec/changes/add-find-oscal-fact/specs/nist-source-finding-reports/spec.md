# Spec Delta

## MODIFIED Requirements

### Requirement: Reported classes
The Metaschema tools `get_definition`, `get_constraints` and `get_allowed_values` SHALL report findings of class `disagreement` and `defect`, and accepted findings of class `ambiguity`. They SHALL NOT report findings of class `restriction`.

#### Scenario: Restriction not reported
- **GIVEN** an accepted `restriction` finding on `DateTimeWithTimezoneDatatype` (the year range)
- **WHEN** a caller calls `get_definition` with name `DateTimeWithTimezoneDatatype` and kind `datatype`
- **THEN** that finding is not among the item's `nist-findings`
