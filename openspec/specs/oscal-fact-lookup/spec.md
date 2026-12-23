# oscal-fact-lookup Specification

## Purpose

Gives an agent the evidence that the bundled NIST sources hold about one OSCAL subject, in tier
order, with the tiers that the server did not read and a comparison with the reviewed findings
about those sources.

## Requirements

### Requirement: The subject is an exact name or id
The tool `find_oscal_fact` SHALL take a subject and an optional model. A subject is a Metaschema
definition name, a datatype name, a constraint id, or a requirement id, 1 to 200 characters. A
definition name, a constraint id, and a requirement id match exactly and case-sensitively. A
model limits the Metaschema matches to that model. The tool SHALL reject text that matches no
subject and SHALL list the nearest subjects.

#### Scenario: Definition name with a model
- **WHEN** a caller gives the subject `combine` and the model `profile`
- **THEN** the result has one matched subject, the `combine` definition of the profile model

#### Scenario: Requirement id
- **WHEN** a caller gives the subject `req-merge-flat`
- **THEN** the result has one matched subject, that requirement

#### Scenario: Name shared by two definitions
- **GIVEN** a name that two Metaschema definitions share
- **WHEN** a caller gives that name and no model
- **THEN** the result has two matched subjects, and each evidence entry names its subject

#### Scenario: Constraint id on two definitions
- **GIVEN** the constraint id `oscal-component-inherited-uuid-value-datatype`, which two
  definitions declare
- **WHEN** a caller gives that id
- **THEN** the result has two matched subjects, one for each constraint

#### Scenario: Free text
- **WHEN** a caller gives the subject `how does a profile merge controls`
- **THEN** the tool rejects the call, lists the nearest subjects, and returns no evidence

### Requirement: A datatype matches by its XSD name or its as-type name
A subject SHALL match a datatype when it equals the XSD name or the `as-type` name of the
datatype, as the `get_definition` tool matches datatypes. A model SHALL NOT limit a datatype,
because a datatype is global.

#### Scenario: Both names
- **WHEN** a caller gives the subject `uri`, and then the subject `URIDatatype`
- **THEN** both results have the same matched datatype

#### Scenario: Datatype and flag with one name
- **WHEN** a caller gives the subject `uuid`
- **THEN** the matched subjects include the datatype and each definition named `uuid`

### Requirement: Evidence is paged
The result SHALL be a page of the evidence entries of all matched subjects, with an offset and a
limit as the other paged tools have. The tool SHALL keep each page within a response budget and
SHALL NOT cut an entry in the middle. Each entry SHALL name its subject.

#### Scenario: Page over budget
- **GIVEN** a subject with more evidence entries than the response budget holds
- **WHEN** a caller calls the tool
- **THEN** the page holds fewer entries, gives the offset of the rest, and each entry is complete

#### Scenario: Many subjects with findings
- **GIVEN** a name that five definitions share and that each carry findings with long quotes
- **WHEN** a caller gives that name and no model
- **THEN** every page stays within the response budget and no call fails

### Requirement: Every page names the release and the unread tiers
Every page SHALL name the OSCAL release that the server bundles. Every page SHALL list tiers D3,
E and F as not read, each with its upstream URL. For tier F the URL is a search URL.

#### Scenario: Every result
- **WHEN** a caller calls the tool with any subject that has a match
- **THEN** each page names the release and lists D3, E and F as not read, each with a URL

### Requirement: A page carries the data of its subjects
Every page SHALL carry, for each subject that has an entry on it, the tiers without evidence,
the verdict, and the findings. A finding SHALL appear once on a page, and each subject SHALL
refer to its findings by key. A subject with no entry SHALL appear on the first page. The page
`origin` SHALL list each file that an entry or a finding cites, with its path in its bundle and
its SHA-256.

#### Scenario: Second page
- **WHEN** a caller asks for the second page of a result
- **THEN** that page carries the verdict, findings and tiers without evidence of each subject
  that has an entry on it

#### Scenario: Findings shared by subjects
- **GIVEN** two matched subjects that a finding covers
- **WHEN** both appear on one page
- **THEN** the page lists the finding once, and each subject refers to it by key

#### Scenario: Combine
- **WHEN** a page for `combine` cites the profile Metaschema module and the complete JSON Schema
- **THEN** the `origin` lists both files, each with its SHA-256

### Requirement: Evidence is in tier order
Entries SHALL follow the order of the matched subjects, and then the order of the tiers: A.1,
A.2, A.3, B, C, D1, D2. An entry SHALL give its tier, its location, and a short quote. An entry
that quotes a NIST source SHALL give the author `nist`. A tier that the server read and has no
evidence for SHALL appear in the tiers without evidence of the subject.

#### Scenario: Order
- **WHEN** a subject has evidence in several tiers
- **THEN** its entries appear in the order A.1, A.2, A.3, B, C, D1, D2

#### Scenario: Tier without evidence
- **WHEN** the subject is a requirement id
- **THEN** tiers A.1, A.2 and A.3 appear in its tiers without evidence

### Requirement: Quotes are exact
A quote from a Metaschema module, the datatypes XSD, or a specification file SHALL be a source
line, verbatim, at the stated file and line. A quote from the JSON Schema SHALL be the shallow
projection of the value at the stated pointer. The tool SHALL mark a text quote that it shortens
as `truncated`.

#### Scenario: Metaschema line
- **WHEN** an entry quotes a Metaschema module
- **THEN** the quote equals the line at the stated file and line of the bundled module

#### Scenario: JSON Schema projection
- **WHEN** an entry quotes a JSON Schema object
- **THEN** the quote keeps the scalar members of the object and elides nested objects and arrays

### Requirement: Tier A reads the Metaschema, the JSON Schema and the datatypes
For a definition, tier A.1 SHALL give its description, the description of each flag, and its
constraints. Tier A.2 SHALL give the matching JSON Schema object with the names of its members,
or SHALL list A.2 as a tier without evidence. Tier A.3 SHALL give the patterns and the
description of each datatype that the subject uses.

#### Scenario: Combine
- **WHEN** a caller gives the subject `combine` and the model `profile`
- **THEN** A.1 gives the `method` flag, and A.2 gives the JSON Schema `combine` object, whose
  members include no `method`

#### Scenario: Definition that uses uri
- **GIVEN** a definition with a flag whose datatype is `uri`
- **WHEN** a caller gives that definition as the subject
- **THEN** A.3 gives the `URIDatatype` pattern and description, each at its own line

#### Scenario: Constraint id
- **WHEN** a caller gives a constraint id as the subject
- **THEN** A.1 gives that constraint and its definition

### Requirement: Tier B names the standards
For each standard that a tier A source names in description text or declares with a `format`
keyword, tier B SHALL give the name of the standard, its URL, and the quote that reaches it. The
tool SHALL NOT quote the standard.

#### Scenario: Named standard
- **WHEN** a caller gives the subject `URIDatatype`
- **THEN** tier B gives RFC 3986, its URL, and the quote of the XSD or JSON Schema text that
  names it

#### Scenario: Declared standard
- **WHEN** a caller gives the subject `DateTimeWithTimezoneDatatype`
- **THEN** tier B gives RFC 3339, reached through the JSON Schema `format` value `date-time`

### Requirement: Restriction findings are tier B notes
Tier B SHALL give each accepted finding of class `restriction` that covers the subject as a note.
The note SHALL give the summary, the quote of each source, and the author of the server analysis.
Findings of the other classes SHALL NOT appear as tier B notes.

#### Scenario: Date before 1900
- **WHEN** a caller gives the subject `DateDatatype`
- **THEN** tier B has a note that the patterns reject the date `1899-12-31`

#### Scenario: Time 24
- **WHEN** a caller gives the subject `DateTimeWithTimezoneDatatype`
- **THEN** tier B has a note that the patterns reject the time `24:00:00`

#### Scenario: Offset finding is not a note
- **WHEN** a caller gives the subject `DateDatatype`
- **THEN** the findings of the subject list the finding of class `defect` about rejected UTC
  offsets, and tier B has no note for it

### Requirement: Tier C finds requirements by whole word
Tier C SHALL give each requirement of the NIST profile resolution specification whose id or
statement contains the subject as a whole word. A word ends at a character that is not a letter,
a digit, or a hyphen. A requirement id as the subject gives that requirement.

#### Scenario: Whole word only
- **WHEN** a caller gives the subject `uri`
- **THEN** tier C gives no requirement that only contains `uri` inside another word, such as
  `security`

#### Scenario: Requirement id
- **WHEN** a caller gives the subject `req-merge-flat`
- **THEN** tier C gives that requirement with its id, level, statement, section and line

### Requirement: Tier D gives the NIST tests
For each tier C requirement, tier D1 SHALL give its spec tests and tier D2 SHALL give its test
bindings and expected outputs. Each test SHALL carry its kind and a quote: its description, or
the line of the test bindings file that binds it when it has no description.

#### Scenario: Merge flat
- **WHEN** a caller gives the subject `req-merge-flat`
- **THEN** D2 gives its test binding and expected output, each with its kind, and D1 appears in
  the tiers without evidence

#### Scenario: URI resolve
- **WHEN** a caller gives the subject `req-uri-resolve`
- **THEN** D1 gives its spec test, with the description of the test as the quote

### Requirement: Findings that need an unbundled source
When a covering finding needs a source that the server does not bundle, the subject SHALL list
that source as not read, with its URL.

#### Scenario: Regex dialect
- **GIVEN** a finding that needs the Metaschema specification to decide how `matches` reads a
  regular expression
- **WHEN** a caller gives a subject that the finding covers
- **THEN** the subject lists the Metaschema specification as not read, with its URL

### Requirement: A finding covers a subject through its own locations
A finding SHALL cover a subject when a subject or a Metaschema or XSD source of the finding has
the same file and line as the definition, a flag, or a constraint of the subject, or as the
datatype when the subject is a datatype. The findings of a datatype that a definition uses SHALL
NOT cover the definition.

#### Scenario: Flag named by a finding
- **WHEN** a caller gives the subject `method` and the matched subject is the `method` flag of
  `combine`
- **THEN** the finding about `combine` and its `method` flag covers the subject

#### Scenario: Datatype used by a definition
- **GIVEN** a definition with a flag of a datatype that a finding covers
- **WHEN** a caller gives that definition as the subject
- **THEN** that finding does not cover the definition, and A.3 still gives the datatype

### Requirement: The verdict reports conflicts only
For each matched subject, the verdict SHALL be `disagree` when an accepted finding of class
`disagreement` covers it. Otherwise the verdict SHALL be `no-known-disagreement`. The verdict
SHALL NOT depend on how many tiers hold evidence.

#### Scenario: Disagreement
- **WHEN** a caller gives the subject `combine` and the model `profile`
- **THEN** the verdict is `disagree`

#### Scenario: Subject without a finding
- **WHEN** a caller gives the subject `req-merge-flat`
- **THEN** the verdict is `no-known-disagreement`

#### Scenario: Defect only
- **GIVEN** a subject that only a finding of class `defect` covers
- **WHEN** a caller gives that subject
- **THEN** the verdict is `no-known-disagreement` and the findings of the subject list that
  finding

### Requirement: The findings of a subject are listed
The findings of a subject SHALL list each accepted finding of class `disagreement`, `defect` or
`ambiguity` that covers it, whatever the verdict. A finding SHALL give the class, the summary,
the quote of each source, the upstream URL where one exists, and the ledger entry ids where they
exist. Each finding SHALL carry the author of the server analysis.

#### Scenario: Combine finding
- **WHEN** a caller gives the subject `combine` and the model `profile`
- **THEN** the findings list the finding of class `disagreement`, the quotes of the Metaschema
  `method` flag and of the JSON Schema `combine` object, and the ledger ids D-003 and D-009

#### Scenario: Server is not the source
- **WHEN** any result carries a finding
- **THEN** the finding names the server analysis as its author, and each entry that quotes a NIST
  source names `nist`

### Requirement: No storage paths in results
A result SHALL name sources by file names inside the bundles and by JSON pointers. A result SHALL
NOT contain a filesystem path.

#### Scenario: Path leak check
- **WHEN** the path leak test calls the tool on subjects of each kind
- **THEN** no result and no error message contains a filesystem path
