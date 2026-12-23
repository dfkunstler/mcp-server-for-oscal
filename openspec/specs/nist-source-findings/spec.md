# nist-source-findings Specification

## Purpose

Detects, reviews, classifies and publishes findings about the bundled NIST OSCAL sources: places where two sources disagree, where one source contradicts itself, where a source is stricter than a standard it names, or where it is silent on a point that changes results.

## Requirements

### Requirement: Detectors read only the bundled NIST files
The detectors SHALL derive every candidate finding from the bundled Metaschema modules, JSON Schemas and datatypes XSD of the release the server ships, with fixed, committed oracles (a calendar, the set of UTC offsets, the sample values) as the only other input. They SHALL NOT read the departures ledger or any network resource.

#### Scenario: Detection runs offline
- **GIVEN** a checkout with no network access
- **WHEN** a maintainer regenerates the candidates
- **THEN** the run completes and writes the same candidates as with network access

#### Scenario: Ledger has no influence on detection
- **WHEN** the vendored ledger copy is removed or changed
- **THEN** the regenerated candidates are unchanged

### Requirement: Detectors apply generic rules
Each detector rule SHALL apply to every definition, constraint or datatype in its scope. It SHALL NOT name a particular definition, constraint id or value, except a value that a NIST source itself contains or that a committed oracle file lists.

#### Scenario: A rule covers the whole model
- **WHEN** the constraint rules run
- **THEN** each rule reports how many constraints it checked, and that count equals the number of constraints in the bundled modules

### Requirement: Candidates are deterministic and current
Regenerating the candidates from the bundled files SHALL produce byte-identical output to the committed candidates file.

#### Scenario: Committed candidates are stale
- **GIVEN** a bundled NIST file changed after the candidates were committed
- **WHEN** the test suite runs
- **THEN** a test fails and names the candidates that were added or removed

### Requirement: Each candidate has a unique stable key
Each candidate SHALL have a key that is unique among the candidates and stable across regenerations and across line shifts in the bundled files. For a definition or constraint it SHALL be built from the module, the chain of parent definitions, and for a constraint its type, id and ordinal among constraints of the same type and id on that definition. For a datatype it SHALL be built from the datatype name, and for a model-wide finding from the model name.

#### Scenario: Same id and type twice on one definition
- **GIVEN** the two `allowed-values` constraints with id `oscal-system-characteristics-prop-name-values` on one definition
- **WHEN** candidates involve both
- **THEN** their keys differ

#### Scenario: Line shift
- **GIVEN** a bundled module where lines are inserted above a finding's subject and nothing else changes
- **WHEN** the candidates are regenerated
- **THEN** the candidate's key and content digest are unchanged, and its review still matches

### Requirement: Each candidate names its subjects and sources
Each candidate SHALL name its subjects, the items it attaches to (a definition, constraint or XSD datatype by bundle-relative file and line), separately from its sources, the evidence it cites. A source SHALL be located by file and line (Metaschema, XSD), or by file and JSON pointers that resolve in that file, one per `anyOf` branch in which the subject applies.

#### Scenario: Combine subject and sources
- **WHEN** the detectors report the `combine` `method` candidate
- **THEN** its subject is the `combine` definition, and its sources are the `method` flag and the JSON Schema `combine` object

#### Scenario: Combine in the JSON Schema
- **WHEN** a candidate cites the JSON Schema `combine` object of the profile `merge`
- **THEN** each of its pointers resolves in `oscal_complete_schema.json` and includes the `anyOf` index

#### Scenario: JSON-only date finding
- **WHEN** a candidate reports that the JSON `DateTimeWithTimezoneDatatype` pattern accepts `19-02-29T00:00:00Z`
- **THEN** its subject is the XSD datatype `DateTimeWithTimezoneDatatype`

### Requirement: Every candidate is reviewed
Every candidate SHALL have a review record that names its key and the digest of its content (its key, rule output and quotes, without file names or lines), says whether it is accepted or rejected, and gives the reviewer's reason. An accepted candidate SHALL have one class: `disagreement`, `defect`, `restriction` or `ambiguity`. An accepted candidate SHALL also have a list of the departures ledger entry ids that it covers, empty when no entry applies.

#### Scenario: New candidate after an OSCAL bump
- **GIVEN** a regenerated candidate with no review record
- **WHEN** the test suite runs
- **THEN** a test fails and names the candidate key

#### Scenario: Content changed under a stable key
- **GIVEN** a reviewed candidate whose content changes after a schema bump while its key stays the same
- **WHEN** the test suite runs
- **THEN** a test fails and names the candidate key, until a person reviews it again

#### Scenario: Accepted candidate without a class
- **WHEN** a review record accepts a candidate and gives no class
- **THEN** a test fails

#### Scenario: Covered entry missing from the review
- **GIVEN** the ledger oracle lists the candidate key K for the entry D-004
- **WHEN** the review record of K does not list D-004
- **THEN** a test fails and names the review key and the id

#### Scenario: Entry listed that does not cover the candidate
- **GIVEN** a review record that lists the entry D-005 for a candidate key that the ledger oracle does not map to D-005
- **WHEN** the test suite runs
- **THEN** a test fails and names the review key and the id

#### Scenario: Ledger id not in the vendored ledger
- **GIVEN** a review record that lists the ledger entry id `D-999`, which the vendored ledger does not contain
- **WHEN** the test suite runs
- **THEN** a test fails and names the review key and the id

### Requirement: A fix upstream retires the finding
A review record that names no current candidate SHALL fail the tests, so a defect that NIST fixes in a bundled release does not stay published.

#### Scenario: NIST fixes a defect
- **GIVEN** an accepted finding whose candidate disappears after a schema bump
- **WHEN** the test suite runs
- **THEN** a test fails and names the review record to remove

### Requirement: Published findings ship as a verified bundle
The published findings SHALL contain only accepted candidates, each with its class, summary, subjects, located sources, an exact quote per source, the ids of the ledger entries it covers (empty when none), and an upstream URL where known. The bundle SHALL carry a hash manifest, and SHALL record the OSCAL release and the SHA-256 of each NIST file it was computed from. At startup the server SHALL verify the manifest, and that those digests equal the bundled NIST files' digests.

#### Scenario: Rejected candidate
- **WHEN** a candidate is rejected in review
- **THEN** it does not appear in the published findings

#### Scenario: Tampered bundle
- **GIVEN** a published findings file whose hash does not match its manifest
- **WHEN** the server starts
- **THEN** it exits with the integrity error status, as for the other bundles

#### Scenario: Published file out of date
- **GIVEN** a review decision changed in `reviews.yaml` without regenerating the published findings
- **WHEN** the test suite runs
- **THEN** a test fails, because the regenerated published file differs from the committed one

#### Scenario: Findings computed from other NIST files
- **GIVEN** a published findings file whose recorded digest of a NIST file differs from that file's digest in its bundle manifest
- **WHEN** the server starts
- **THEN** it exits with the integrity error status

#### Scenario: Quote is exact
- **WHEN** a published finding quotes a Metaschema or XSD source
- **THEN** the quote occurs verbatim at the stated file and line of the bundled source

#### Scenario: JSON quote is exact
- **WHEN** a published finding quotes a JSON Schema source
- **THEN** the quote equals the shallow projection of the value at its first pointer: scalar members kept, nested objects and arrays elided, and the members the finding names kept in full

#### Scenario: Ledger ids published
- **WHEN** the review record of the `combine` `method` finding lists the ledger entries D-003 and D-009
- **THEN** the published finding lists the ids D-003 and D-009

### Requirement: Detectors find the ledger entries they cover
For each covered entry of a vendored copy of the oscal-bindings-specs departures ledger, pinned by commit, the candidates SHALL contain the exact candidate keys that the test lists for that entry. The covered entries are D-001 to D-007, D-009 and D-012. Each listed entry SHALL exist in the vendored copy.

#### Scenario: Covered entry is missed
- **GIVEN** a detector change that stops finding D-004
- **WHEN** the test suite runs
- **THEN** the ledger-oracle test fails and names D-004

#### Scenario: Disabled leap-day rule
- **GIVEN** the leap-day rule is disabled and the other date rules still report on `DateTimeWithTimezoneDatatype`
- **WHEN** the test suite runs
- **THEN** the ledger-oracle test fails and names D-012

#### Scenario: Entry missing from the vendored ledger
- **GIVEN** the test lists an entry id that the vendored copy does not contain
- **WHEN** the test suite runs
- **THEN** the test fails and names the id

#### Scenario: Candidate outside the ledger
- **WHEN** a candidate matches no ledger entry
- **THEN** the ledger-oracle test does not fail; the review record decides it

### Requirement: Structural findings between the Metaschema and the JSON Schema
The detectors SHALL find Metaschema members missing from the JSON Schema and the reverse, and members that the Metaschema requires and the JSON Schema does not.

#### Scenario: Combine method
- **WHEN** the detectors run on OSCAL 1.2.3
- **THEN** a candidate reports that the Metaschema `combine` assembly of the profile model has a `method` flag and the JSON Schema `combine` object has no `method` member

#### Scenario: Required member lost in JSON
- **WHEN** the detectors run on OSCAL 1.2.3
- **THEN** a candidate reports that the Metaschema requires the `uuid` flag of `party` and the JSON Schema `party` object does not require it

### Requirement: Constraint findings against the model
The detectors SHALL find constraints that select nothing, that test a flag or a namespace a node cannot have, that report false errors through a self-filter, whose reference key cannot equal the index key, that use a prop name every closed list on the node excludes, or whose regexes disagree on anchoring (class `ambiguity` by default).

#### Scenario: Target names a flag as a child
- **WHEN** the detectors run on OSCAL 1.2.3
- **THEN** a candidate reports that `oscal-metadata-action-type-values` selects nothing, because `type` is a flag of `action`

#### Scenario: Excluded prop name
- **WHEN** the detectors run on OSCAL 1.2.3
- **THEN** a candidate reports that the closed prop-name list of `defined-component` excludes `implementation-point`, which `oscal-component-implementation-point-value` tests

### Requirement: Pattern findings against fixed oracles
The detectors SHALL find date and date-time patterns that accept a value that is not a valid date in any year format, or that reject a valid date, and patterns that reject UTC offsets in use. A rejected valid date outside the 4-digit year range the pattern accepts SHALL default to class `restriction`; the others SHALL default to `defect`.

#### Scenario: Leap days
- **WHEN** the detectors run on OSCAL 1.2.3
- **THEN** a candidate of default class `defect` reports that the `DateTimeWithTimezoneDatatype` patterns reject `1996-02-29T00:00:00Z`, and another of default class `defect` reports that the JSON Schema pattern accepts `19-02-29T00:00:00Z`

#### Scenario: Years before 1900
- **WHEN** the detectors run on OSCAL 1.2.3
- **THEN** the candidate that reports the rejection of `1899-12-31` has default class `restriction`

#### Scenario: Offset in use
- **WHEN** the detectors run on OSCAL 1.2.3
- **THEN** a candidate reports that the `DateTimeWithTimezoneDatatype` patterns reject the offset `-02:30`

### Requirement: Value findings between the XSD and the JSON Schema
For each datatype defined in both the datatypes XSD and the JSON Schema, the detectors SHALL run a committed set of sample values through both and report the values that one accepts and the other rejects, one candidate per datatype and direction. Non-string JSON datatypes SHALL be compared in value space.

#### Scenario: Empty URI reference
- **WHEN** the detectors run on OSCAL 1.2.3
- **THEN** a candidate of default class `disagreement` reports that the XSD `URIReferenceDatatype` rejects the empty string and the JSON Schema accepts it

#### Scenario: Base64 length
- **WHEN** the detectors run on OSCAL 1.2.3
- **THEN** a candidate reports that the XSD `Base64Datatype` rejects `QQ=` and the JSON Schema accepts it

#### Scenario: Typed JSON datatype
- **GIVEN** the XSD lexical value `01` of `IntegerDatatype`, which the JSON Schema types as `integer`
- **WHEN** the detectors compare it
- **THEN** they compare the JSON number `1`, and report no candidate for it

### Requirement: Each schema is evaluated with its own semantics
When the detectors compare values, JSON patterns SHALL be read as ECMA-262 with the `u` flag and `format` as an annotation, and XSD `\s` and `\S` SHALL mean only space, tab, line feed and carriage return. Every sample code point SHALL be assigned in Unicode 15.1.

#### Scenario: XSD white space
- **GIVEN** the value U+00A0 followed by `a`, and the XSD pattern `\S(.*\S)?` of `StringDatatype`
- **WHEN** the detectors evaluate it
- **THEN** the XSD side accepts it, as XSD defines `\S`

#### Scenario: Same result on every supported Python
- **WHEN** the candidates are regenerated on Python 3.13 and on Python 3.14
- **THEN** the two candidate files are byte-identical

#### Scenario: ECMA end of input
- **GIVEN** the value `a` followed by a line feed, and the JSON pattern `^\S(.*\S)?$` of `StringDatatype`
- **WHEN** the detectors evaluate it
- **THEN** the JSON Schema rejects it, as an ECMA-262 engine does, and no candidate reports a disagreement for it
