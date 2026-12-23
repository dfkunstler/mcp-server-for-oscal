# Spec Delta

## MODIFIED Requirements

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
