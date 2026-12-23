# nist-source-finding-reports Specification

## Purpose

Makes the Metaschema tools tell the caller when a definition, datatype or constraint in a result is the subject of an accepted finding about the NIST sources, so a result never shows one side of a known disagreement or defect without the other.

## Requirements

### Requirement: Items carry the accepted findings that touch them
When an item of a `get_definition` or `get_constraints` result has the same source file and line as a subject of a published finding, the item SHALL carry a `nist-findings` list with one entry per such finding. An item with no finding SHALL have no `nist-findings` key.

#### Scenario: Combine in the profile model
- **WHEN** a caller calls `get_definition` with name `combine` and model `profile`
- **THEN** the `combine` item has a `nist-findings` entry that says the JSON Schema has no `method` member for the `method` flag

#### Scenario: Definition without findings
- **WHEN** a caller calls `get_definition` with name `control` and model `catalog`
- **THEN** no item has a `nist-findings` key

#### Scenario: Constraint with a finding
- **WHEN** a `get_constraints` call with model `catalog` returns the constraint `oscal-metadata-action-type-values` or `oscal-metadata-action-system-values`
- **THEN** that item has a `nist-findings` entry of class `defect`

#### Scenario: Same name, other definition
- **GIVEN** a finding on one of the two constraints with id `oscal-component-inherited-uuid-value-datatype`
- **WHEN** a `get_constraints` call returns the other one
- **THEN** that item has no entry for the finding

### Requirement: Allowed-values pages carry findings once per constraint
A `get_allowed_values` page SHALL carry one `nist-findings` list with each finding whose subject is the constraint behind at least one item on that page, each finding listed once. The items SHALL NOT carry findings. A page with no finding SHALL have no `nist-findings` key.

#### Scenario: Closed list with a finding
- **GIVEN** a finding on the closed prop-name list `oscal-component-prop-name` of `defined-component`
- **WHEN** a `get_allowed_values` page returns 25 values of that list
- **THEN** the page lists the finding once, and no item carries it

### Requirement: Reported classes
The Metaschema tools `get_definition`, `get_constraints` and `get_allowed_values` SHALL report findings of class `disagreement` and `defect`, and accepted findings of class `ambiguity`. They SHALL NOT report findings of class `restriction`.

#### Scenario: Restriction not reported
- **GIVEN** an accepted `restriction` finding on `DateTimeWithTimezoneDatatype` (the year range)
- **WHEN** a caller calls `get_definition` with name `DateTimeWithTimezoneDatatype` and kind `datatype`
- **THEN** that finding is not among the item's `nist-findings`

### Requirement: Entry content
Each entry SHALL give the finding's key, class, one-sentence summary and author (the server's analysis, not `nist`), and an upstream URL when known. It SHALL name each Metaschema or XSD source by file and line, readable with `get_metaschema_source`, without a quote. It SHALL name each JSON Schema source by file and pointers, with its bounded quote.

#### Scenario: Two sources named
- **WHEN** an item reports the `combine` finding
- **THEN** the entry names the Metaschema file and line of the `method` flag, and the JSON Schema file, the pointers of the `combine` object and its quote

#### Scenario: Large JSON object
- **WHEN** an item reports a finding that cites the JSON Schema `party` object
- **THEN** the quote shows the object's members with nested objects and arrays elided, not the whole object

#### Scenario: Analysis is not attributed to NIST
- **WHEN** any item carries a `nist-findings` entry
- **THEN** the entry's `author` names the server's analysis, and the result's `origin` still names the NIST files the item came from

### Requirement: Cited files appear in the origin
Every file that a `nist-findings` entry cites SHALL appear among the files of the page `origin`, with its path and SHA-256, as item-level source files do.

#### Scenario: JSON Schema cited by a finding
- **WHEN** a `get_definition` page carries the `combine` finding
- **THEN** the page `origin` lists `oscal_complete_schema.json` with its SHA-256

### Requirement: Findings fit the response budget
Adding `nist-findings` SHALL keep every page within its existing response budget, by paging items as the tools already do. Findings SHALL never be truncated mid-entry.

#### Scenario: Page with many findings
- **GIVEN** a request whose items carry many findings
- **WHEN** the response would exceed the budget
- **THEN** the page holds fewer items and a cursor to the rest, and each returned entry is complete

### Requirement: No storage paths in findings
A `nist-findings` entry SHALL name sources by bundle-relative file names and schema pointers only, never by a filesystem path.

#### Scenario: Path leak check
- **WHEN** the path leak test calls the three tools on subjects with findings
- **THEN** no result contains a filesystem path
