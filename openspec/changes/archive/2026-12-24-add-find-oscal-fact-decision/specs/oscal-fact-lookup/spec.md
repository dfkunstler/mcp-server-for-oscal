# Spec Delta

## ADDED Requirements

### Requirement: Each subject has decision cases
Each subject SHALL have a `decision` block, computed only from its evidence, findings and the
subject text. Its `cases` SHALL give, per listed finding, the key, case and step of the "Find
OSCAL facts" process:
1. `disagreement`: `sources-disagree`, step 4.3.
2. `defect`: `source-defect`, step 4.3.
3. `ambiguity`: `needs-unbundled-source`, step 3.1, if it needs an unbundled source, else
   `source-ambiguity`, step 4.2.
4. No listed finding: one case, `no-listed-finding`, step 4.1.

#### Scenario: Disagreement
- **WHEN** a caller gives the subject `combine` and the model `profile`
- **THEN** the subject has one case, `sources-disagree` with step 4.3 and the key of the
  `combine` finding

#### Scenario: No finding
- **WHEN** a caller gives the subject `req-merge-flat`
- **THEN** the subject has one case, `no-listed-finding` with step 4.1 and no finding key

#### Scenario: Two classes
- **GIVEN** a subject that a finding of class `defect` and a finding of class `ambiguity` cover
- **WHEN** a caller gives that subject
- **THEN** the subject has a case `source-defect` and a case `source-ambiguity`, each with the key
  of its finding

#### Scenario: Unbundled source
- **GIVEN** a finding that needs the Metaschema specification
- **WHEN** a caller gives a subject that the finding covers
- **THEN** the subject has the case `needs-unbundled-source` with step 3.1 for that finding

#### Scenario: Restriction only
- **GIVEN** a subject that only a finding of class `restriction` covers
- **WHEN** a caller gives that subject
- **THEN** the subject has one case, `no-listed-finding` with step 4.1

### Requirement: Each case explains itself
Each case SHALL carry a fixed text that says what the case means for the caller. The case
`no-listed-finding` SHALL also name the tier to cite: the first of A.1, A.2, A.3 and C that holds
evidence for the subject.

#### Scenario: Cite the specification
- **WHEN** a caller gives the subject `req-merge-flat`
- **THEN** its case `no-listed-finding` has a text and names the tier C to cite

#### Scenario: Cite the Metaschema
- **WHEN** a caller gives the subject `collected`
- **THEN** its case `no-listed-finding` names the tier A.1 to cite

### Requirement: The decision is server analysis
The `decision` block SHALL carry the author of the server analysis.

#### Scenario: Author
- **WHEN** a caller calls the tool with any subject that has a match
- **THEN** each `decision` block names the server analysis as its author

### Requirement: The decision lists what the result supplied
The `supplied` list of a decision SHALL name the work that the result did, each item with its
step:
1. The tiers A.1, A.2, A.3 and C that hold evidence, as quoted rule sources (step 3.1).
2. The tiers D1 and D2 that hold evidence, as quoted NIST tests (step 3.2).
3. For each listed finding, its key, as quoted sources: step 4.3.1 for a case of step 4.3 whose
   finding quotes two or more sources, else step 3.4.

#### Scenario: Combine
- **WHEN** a caller gives the subject `combine` and the model `profile`
- **THEN** `supplied` has an item of step 3.1 with the tiers A.1, A.2, A.3 and C, and an item of
  step 4.3.1 with the key of the `combine` finding

#### Scenario: Requirement with tests
- **WHEN** a caller gives the subject `req-merge-flat`
- **THEN** `supplied` has an item of step 3.1 with the tier C, and an item of step 3.2 with the
  tier D2

#### Scenario: Standard named
- **WHEN** a caller gives the subject `DateTimeWithTimezoneDatatype`
- **THEN** the item of step 3.1 in `supplied` does not list the tier B

#### Scenario: Defect with one source
- **GIVEN** a finding of class `defect` that quotes one source
- **WHEN** a caller gives a subject that the finding covers
- **THEN** `supplied` has an item of step 3.4 with the key of that finding, and no item of step
  4.3.1 for it

### Requirement: The decision lists the sources that remain to read
The `remaining` list SHALL begin with the sources that the caller must still read, each with its
step and any URLs:
1. Each standard that a tier B entry names, to read if the rule depends on it (step 3.1).
2. Each unbundled source that a finding needs (step 3.1).
3. Each A.3 datatype with listed findings that do not cover the subject (step 3.1).
4. Per case of step 4.3 whose finding quotes one source: find and quote what it contradicts
   (step 4.3.1), with the finding key.

#### Scenario: Named standard
- **WHEN** a caller gives the subject `DateTimeWithTimezoneDatatype`
- **THEN** `remaining` has an item of step 3.1 that names RFC 3339, with its URL

#### Scenario: Unbundled source
- **GIVEN** a finding that needs the Metaschema specification
- **WHEN** a caller gives a subject that the finding covers
- **THEN** `remaining` has an item of step 3.1 that names the Metaschema specification, with its
  URL

#### Scenario: Datatype with findings
- **WHEN** a caller gives the subject `collected`
- **THEN** its case is `no-listed-finding`, and `remaining` has an item of step 3.1 that names
  `DateTimeWithTimezoneDatatype`

#### Scenario: Defect with one source
- **GIVEN** a finding of class `defect` that quotes one source
- **WHEN** a caller gives a subject that the finding covers
- **THEN** `remaining` has an item of step 4.3.1 with the key of that finding

### Requirement: The cases set the tiers of evidence of intent
After the sources to read, the `remaining` list SHALL name each tier of evidence of intent that
the cases need, once, with the URLs that the page gives for it:
1. A case from a finding: E (step 3.2) and F (step 3.3).
2. A case from a finding, when the subject holds evidence in tier C, D1 or D2: also D3 (step
   3.2).
3. The case `no-listed-finding`: none.

#### Scenario: No finding
- **WHEN** a caller gives the subject `req-merge-flat`
- **THEN** `remaining` has no item for the tiers D3, E and F

#### Scenario: Profile resolution subject
- **WHEN** a caller gives the subject `combine` and the model `profile`
- **THEN** `remaining` has one item for each of the tiers D3, E and F, and the item of tier F
  gives the three search URLs for `combine`

#### Scenario: Datatype subject
- **WHEN** a caller gives the subject `DateDatatype`
- **THEN** `remaining` has one item for each of the tiers E and F, and no item for the tier D3

### Requirement: The decision lists the decisions that remain
The `remaining` list SHALL end with each decision that only the caller can make, with its step
and its finding key:
1. For each case of step 4.3: decide by the intent of the standard (step 4.3.2). Where the
   finding has ledger ids, the item gives them and the URL of the ledger.
2. For each case `source-ambiguity`: decide the reading, by step 4.3 if the quoted sources
   differ, else by step 4.2.
3. For each case `needs-unbundled-source`: compare the sources after the read (step 4).

#### Scenario: Disagreement
- **WHEN** a caller gives the subject `combine` and the model `profile`
- **THEN** the last item of `remaining` has step 4.3.2, the key of the `combine` finding, the
  ledger ids D-003 and D-009, and the URL of the ledger

#### Scenario: Unbundled source
- **GIVEN** a finding that needs the Metaschema specification
- **WHEN** a caller gives a subject that the finding covers
- **THEN** `remaining` has an item of step 4 with the key of that finding

## MODIFIED Requirements

### Requirement: Every page names the release and the unread tiers
Every page SHALL name the OSCAL release that the server bundles, and the "Find OSCAL facts"
process with its URL. Every page SHALL list tiers D3, E and F as evidence of intent that the
server did not read, each with its upstream URLs. For tier F the URLs SHALL be the searches for
the subject in the OSCAL issues, the OSCAL discussions and the Metaschema issues.

#### Scenario: Every result
- **WHEN** a caller calls the tool with any subject that has a match
- **THEN** each page names the release and the process with its URL, and lists D3, E and F as
  evidence of intent not read, each with its URLs

#### Scenario: Tier F
- **WHEN** a caller gives the subject `combine`
- **THEN** the tier F entry gives three URLs that search for `combine` in the OSCAL issues, the
  OSCAL discussions and the Metaschema issues

### Requirement: A page carries the data of its subjects
Every page SHALL carry, for each subject that has an entry on it, the tiers without evidence,
the decision, and the findings. A finding SHALL appear once on a page, and each subject SHALL
refer to its findings by key. A subject with no entry SHALL appear on the first page. The page
`origin` SHALL list each file that an entry or a finding cites, with its path in its bundle and
its SHA-256.

#### Scenario: Second page
- **WHEN** a caller asks for the second page of a result
- **THEN** that page carries the decision, findings and tiers without evidence of each subject
  that has an entry on it

#### Scenario: Findings shared by subjects
- **GIVEN** two matched subjects that a finding covers
- **WHEN** both appear on one page
- **THEN** the page lists the finding once, and each subject refers to it by key

#### Scenario: Combine
- **WHEN** a page for `combine` cites the profile Metaschema module and the complete JSON Schema
- **THEN** the `origin` lists both files, each with its SHA-256

### Requirement: The findings of a subject are listed
The findings of a subject SHALL list each accepted finding of class `disagreement`, `defect` or
`ambiguity` that covers it, whatever its cases. A finding SHALL give the class, the summary,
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

## REMOVED Requirements

### Requirement: The verdict reports conflicts only
**Reason**: The `decision` block gives the case of each finding, and the case
`sources-disagree` marks a conflict. The verdict `no-known-disagreement` read as a hedge also
when the answer was complete.
**Migration**: Read the `cases` of the `decision` block. A case `sources-disagree` replaces the
verdict `disagree`. The case `no-listed-finding` replaces the verdict `no-known-disagreement`
for a subject with no listed finding.

### Requirement: Findings that need an unbundled source
**Reason**: The requirement "The decision lists the sources that remain to read" covers this
behavior.
**Migration**: Read the `remaining` items of step 3.1 of the subject in place of the subject key
`also-not-read`.
