"""Registry of named content sources: the ``author`` of each tool result (#64).

Every result, or every item of a page that can mix sources, names the party that wrote the
rule or the content in an ``author`` field. The value comes from this registry:

- ``nist``: the OSCAL schemas, the Metaschema modules, the datatypes XSD, the specification
  and its tests, and the OSCAL-Pages documentation.
- ``oscal-bindings``: rules that the oscal-bindings contract adds to the NIST rules.
- ``mcp-server-for-oscal``: this server's own analysis of the NIST sources, such as a finding
  that two of them disagree (#65). Each source a finding cites is still NIST material.
- ``user``: documents loaded from ``OSCAL_DOCUMENTS_DIR`` or from a file a caller names.
- one name for each other bundled source (``BUNDLED_SOURCES``).

A bundled document belongs to the first source whose ``match`` starts its Relative_Name.
The build (``bin/build_oscal_db.py``) records the repository and commit of each source in
the store's ``doc_sources`` table from the source's commit file.

This module imports nothing from the package, so the store and the tools can both use it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

AUTHOR_NIST: Final = "nist"
AUTHOR_OSCAL_BINDINGS: Final = "oscal-bindings"
# The server's own analysis of the NIST sources (#65). A finding states a comparison the server
# made, so `nist` would be false; each source inside a finding is NIST material.
AUTHOR_SERVER_ANALYSIS: Final = "mcp-server-for-oscal"
AUTHOR_USER: Final = "user"

# The departures ledger of oscal-bindings-specs, the project whose contract the oscal-bindings
# package implements. A finding of this server lists the ids of the ledger entries that cover it.
# The URL names `main`, not a commit: the ledger gets new entries more often than it changes form.
DEPARTURES_LEDGER_NAME: Final = "the departures ledger of oscal-bindings-specs"
DEPARTURES_LEDGER_URL: Final = (
    "https://github.com/cairn-proofs/oscal-bindings-specs/blob/main/openspec/oscal-departures.yaml"
)
AUTHOR_AWSLABS: Final = "awslabs"
AUTHOR_OSCAL_CLUB: Final = "oscal-club"
# Passages of the operator's Bedrock Knowledge Base. The server cannot tell who wrote them.
AUTHOR_KNOWLEDGE_BASE: Final = "knowledge-base"
# A bundled document that no registry entry matches. Tests keep the bundled content free of
# these; at runtime the label is reported instead of stopping the server.
AUTHOR_UNKNOWN: Final = "unknown"

OSCAL_REPOSITORY_URL: Final = "https://github.com/usnistgov/OSCAL"
OSCAL_PAGES_REPOSITORY_URL: Final = "https://github.com/usnistgov/OSCAL-Pages"
# Source of metaschema-datatypes.xsd, at the commit the OSCAL release pins (#66).
METASCHEMA_REPOSITORY_URL: Final = "https://github.com/usnistgov/metaschema"
AWS_CONTENT_REPOSITORY_URL: Final = "https://github.com/awslabs/oscal-content-for-aws-services"
AWESOME_OSCAL_REPOSITORY_URL: Final = "https://github.com/oscal-club/awesome-oscal"

# Relative_Name prefix of the bundled OSCAL-Pages docs (the archive's top-level folder) and
# the file, inside that folder, where bin/refresh-nist-docs.sh records the commit.
OSCAL_PAGES_NAME_PREFIX: Final = "OSCAL-Pages-main/"
SOURCE_COMMIT_NAME: Final = "SOURCE_COMMIT"


@dataclass(frozen=True)
class BundledSource:
    """One bundled content source.

    Attributes:
        author: The ``author`` value of the source's documents.
        repository: The upstream repository URL.
        match: Relative_Name prefix of the source's documents.
        data_dir: Folder under ``data/`` that holds the source.
        commit_file: File under ``data_dir`` that holds the upstream commit SHA. Its name has
            no ``.json``, ``.zip``, or ``.md`` suffix, so the store does not ingest it.
        upstream_file: The upstream path of a single-file source whose bundled name differs
            from its upstream name. Empty for a folder or an archive.
    """

    author: str
    repository: str
    match: str
    data_dir: str
    commit_file: str
    upstream_file: str = ""

    def upstream_path(self, relative_name: str, name_prefix: str) -> str:
        """Return the upstream path of the document with ``relative_name``.

        ``name_prefix`` is the prefix recorded in ``doc_sources``; the rest of the name is
        the path in the repository, or ``upstream_file`` when nothing is left.
        """
        return relative_name[len(name_prefix) :] or self.upstream_file

    def name_prefix(self, relative_name: str) -> str:
        """Return the ``doc_sources`` prefix to record for a document of this source.

        ``match`` itself for a folder (it ends with ``/``) or a single file; for an archive,
        the archive's name and ``/``, so the rest of a member's name is its upstream path.
        """
        if self.match.endswith("/") or relative_name == self.match:
            return self.match
        return relative_name.split("/", 1)[0] + "/"


BUNDLED_SOURCES: Final[tuple[BundledSource, ...]] = (
    BundledSource(
        author=AUTHOR_NIST,
        repository=OSCAL_PAGES_REPOSITORY_URL,
        match=OSCAL_PAGES_NAME_PREFIX,
        data_dir="oscal_docs",
        commit_file=OSCAL_PAGES_NAME_PREFIX + SOURCE_COMMIT_NAME,
    ),
    # bin/update-aws-cdefs.sh writes aws-oscal-content-v<version>.zip; its members keep their
    # upstream paths, so the recorded prefix is "<zip name>/".
    BundledSource(
        author=AUTHOR_AWSLABS,
        repository=AWS_CONTENT_REPOSITORY_URL,
        match="aws-oscal-content-v",
        data_dir="component_definitions",
        commit_file="aws-oscal-content.SOURCE_COMMIT",
    ),
    BundledSource(
        author=AUTHOR_OSCAL_CLUB,
        repository=AWESOME_OSCAL_REPOSITORY_URL,
        match="awesome-oscal.md",
        data_dir="oscal_docs",
        commit_file="awesome-oscal.SOURCE_COMMIT",
        upstream_file="README.md",
    ),
)

# Repositories whose content has the author ``nist``.
NIST_REPOSITORIES: Final = frozenset(
    {OSCAL_REPOSITORY_URL, OSCAL_PAGES_REPOSITORY_URL, METASCHEMA_REPOSITORY_URL}
)


def bundled_source(relative_name: str) -> BundledSource | None:
    """Return the registry entry whose ``match`` starts ``relative_name``, or None."""
    for source in BUNDLED_SOURCES:
        if relative_name.startswith(source.match):
            return source
    return None


def source_for_repository(repository: str) -> BundledSource | None:
    """Return the registry entry of ``repository``, or None."""
    return next((s for s in BUNDLED_SOURCES if s.repository == repository), None)


def content_author(origin: str, relative_name: str) -> str:
    """Return the ``author`` of a stored document from its Origin and Relative_Name.

    A ``user`` document has the author ``user``. A bundled document has the author of its
    registry entry, or ``unknown`` when no entry matches.
    """
    if origin == "user":  # the store's ORIGIN_USER
        return AUTHOR_USER
    source = bundled_source(relative_name or "")
    return source.author if source is not None else AUTHOR_UNKNOWN
