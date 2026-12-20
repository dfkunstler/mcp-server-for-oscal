"""
Pytest configuration and shared fixtures for OSCAL MCP Server tests.
"""

import os
from typing import NamedTuple
from unittest.mock import Mock, patch

import pytest

from mcp_server_for_oscal.tools import metaschema_index as _msi_module
from mcp_server_for_oscal.tools import query_component_definition as _qcd_module
from mcp_server_for_oscal.tools import query_oscal_models as _qom_module
from mcp_server_for_oscal.tools.oscal_store import OscalStore

from . import leak_guard
from .fixture_store import (
    build_fixture_store,
    load_valid_fixture_cdefs,
    make_many_capabilities_cdef,
)


@pytest.fixture(autouse=True)
def no_mock_path_leak(request):
    """Fail a test that creates or modifies ``./MagicMock/`` under the invocation directory.

    A mock object used as a filesystem path expands to ``MagicMock/<name>/<id>`` relative
    to the working directory (issue #17). The root is read once, so a test that changes
    directory cannot change what is measured. The comparison is per test, so a stale
    ``./MagicMock/`` that no test touches does not fail the run. The guard never deletes.
    """
    root = request.config.invocation_params.dir
    before = leak_guard.fingerprint(root)
    yield
    leak_guard.fail_on_change(before, leak_guard.fingerprint(root))


@pytest.fixture(autouse=True)
def reset_oscal_store():
    """Isolate the store singletons of the cdef and model tool modules per test.

    Sets ``query_component_definition._oscal_store`` and
    ``query_oscal_models._store`` to ``None`` before each test and restores
    the prior values afterward, so a store installed via ``init_store`` (by a
    test or a fixture such as ``fixture_store``) never leaks into another
    test. Tests that exercise the unset-store path rely on the singletons
    being ``None`` when they start.
    """
    saved = _qcd_module._oscal_store
    saved_models = _qom_module._store
    _qcd_module._oscal_store = None
    _qom_module._store = None
    yield
    _qcd_module._oscal_store = saved
    _qom_module._store = saved_models


@pytest.fixture
def no_requirement_hits():
    """Turn off the specification requirement hits of query_oscal_documentation (#66), for
    tests whose expected pages hold documentation hits only."""
    from mcp_server_for_oscal.tools import query_documentation

    with patch.object(query_documentation, "requirement_items", return_value=[]):
        yield


@pytest.fixture
def reset_metaschema_index():
    """Isolate the ``metaschema_index._index`` singleton for a test that touches it.

    Sets ``_index`` to ``None`` before the test, so the next ``get_index()`` loads afresh,
    and restores the prior value afterward, so an index built from a patched bundle never
    leaks into another test.
    """
    saved = _msi_module._index
    _msi_module._index = None
    yield
    _msi_module._index = saved


@pytest.fixture
def fixture_store(tmp_path):
    """Real ``OscalStore`` built from the three valid cdef fixtures.

    Installs the store with ``init_store`` so the MCP tool wrappers use it.
    ``reset_oscal_store`` restores the singleton after the test.
    """
    store = build_fixture_store(tmp_path, load_valid_fixture_cdefs())
    _qcd_module.init_store(store)
    _qom_module.init_store(store)
    yield store
    store.close()


class ManyCapabilitiesStore(NamedTuple):
    """Value of the ``many_capabilities_store`` fixture."""

    store: OscalStore
    target: dict  # capability dict (uuid, name, description) at index n - 1


@pytest.fixture
def many_capabilities_store(tmp_path):
    """Real ``OscalStore`` holding one cdef with 120 capabilities.

    Yields ``ManyCapabilitiesStore(store, target)``; ``target`` is the last
    capability, beyond position 100. The store is installed with
    ``init_store``.
    """
    cdef, target = make_many_capabilities_cdef()
    store = build_fixture_store(tmp_path, [cdef])
    _qcd_module.init_store(store)
    _qom_module.init_store(store)
    yield ManyCapabilitiesStore(store=store, target=target)
    store.close()


@pytest.fixture
def mock_context():
    """Create a mock MCP context for testing tools."""
    context = Mock()
    context.error = Mock()
    context.session = Mock()
    context.session.client_params = {}
    return context


@pytest.fixture
def mock_config():
    """Create a mock configuration object with default values."""
    config = Mock()
    config.bedrock_model_id = "us.anthropic.claude-sonnet-4-20250514-v1:0"
    config.knowledge_base_id = ""
    config.aws_profile = None
    config.aws_region = None
    config.log_level = "INFO"
    config.server_name = "OSCAL MCP Server"
    config.update_from_args = Mock()
    return config


@pytest.fixture
def sample_bedrock_response():
    """Create a sample Bedrock knowledge base response."""
    return {
        "retrievalResults": [
            {
                "content": {
                    "text": "OSCAL (Open Security Controls Assessment Language) is a set of formats that provide machine-readable representations of control catalogs, control baselines, system security plans, and assessment plans and results."
                },
                "location": {
                    "s3Location": {"uri": "s3://oscal-kb-bucket/nist-oscal-docs/oscal-overview.pdf"}
                },
                "score": 0.95,
                "metadata": {
                    "source": "NIST OSCAL Documentation",
                    "title": "OSCAL Overview",
                    "x-amz-bedrock-kb-source-uri": "s3://oscal-kb-bucket/nist-oscal-docs/oscal-overview.pdf",
                },
            },
            {
                "content": {
                    "text": "OSCAL enables organizations to automate control implementation and assessment activities."
                },
                "location": {
                    "s3Location": {
                        "uri": "s3://oscal-kb-bucket/nist-oscal-docs/oscal-implementation.pdf"
                    }
                },
                "score": 0.87,
                "metadata": {
                    "source": "NIST OSCAL Implementation Guide",
                    "title": "OSCAL Implementation",
                    "x-amz-bedrock-kb-source-uri": "s3://oscal-kb-bucket/nist-oscal-docs/oscal-implementation.pdf",
                },
            },
        ],
        "nextToken": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
    }


@pytest.fixture
def sample_json_schema():
    """Create a sample OSCAL JSON schema."""
    return {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "$id": "https://raw.githubusercontent.com/usnistgov/OSCAL/v1.1.2/json/schema/oscal_catalog_schema.json",
        "title": "OSCAL Control Catalog Model: JSON Schema",
        "description": "OSCAL Control Catalog Model: JSON Schema",
        "$comment": "OSCAL catalog model: JSON Schema",
        "type": "object",
        "definitions": {
            "catalog": {
                "title": "Catalog",
                "description": "A structured, organized collection of control information.",
                "type": "object",
                "properties": {
                    "uuid": {
                        "title": "Catalog Universally Unique Identifier",
                        "description": "Provides a globally unique means to identify a given catalog instance.",
                        "type": "string",
                        "pattern": "^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[45][0-9A-Fa-f]{3}-[89ABab][0-9A-Fa-f]{3}-[0-9A-Fa-f]{12}$",
                    },
                    "metadata": {"$ref": "#/definitions/metadata"},
                    "params": {
                        "type": "array",
                        "minItems": 1,
                        "items": {"$ref": "#/definitions/parameter"},
                    },
                    "controls": {
                        "type": "array",
                        "minItems": 1,
                        "items": {"$ref": "#/definitions/control"},
                    },
                    "groups": {
                        "type": "array",
                        "minItems": 1,
                        "items": {"$ref": "#/definitions/group"},
                    },
                    "back-matter": {"$ref": "#/definitions/back-matter"},
                },
                "required": ["uuid", "metadata"],
                "additionalProperties": False,
            },
            "metadata": {
                "title": "Publication metadata",
                "description": "Provides information about the containing document, and defines a set of document-level metadata.",
                "type": "object",
                "properties": {
                    "title": {
                        "title": "Document Title",
                        "description": "A name given to the document, which may be used by a tool for display and navigation.",
                        "type": "string",
                    },
                    "published": {
                        "title": "Publication Timestamp",
                        "description": "The date and time the document was published.",
                        "type": "string",
                        "format": "date-time",
                        "pattern": "^((2000|2400|2800|(19|2[0-9](0[48]|[2468][048]|[13579][26])))-02-29)|(((19|2[0-9])[0-9]{2})-02-(0[1-9]|1[0-9]|2[0-8]))|(((19|2[0-9])[0-9]{2})-(0[13578]|10|12)-(0[1-9]|[12][0-9]|3[01]))|(((19|2[0-9])[0-9]{2})-(0[469]|11)-(0[1-9]|[12][0-9]|30))T(2[0-3]|[01][0-9]):([0-5][0-9]):([0-5][0-9])(\\.[0-9]+)?(Z|[+-][0-9]{2}:[0-9]{2})$",
                    },
                    "last-modified": {
                        "title": "Last Modified Timestamp",
                        "description": "The date and time the document was last modified.",
                        "type": "string",
                        "format": "date-time",
                        "pattern": "^((2000|2400|2800|(19|2[0-9](0[48]|[2468][048]|[13579][26])))-02-29)|(((19|2[0-9])[0-9]{2})-02-(0[1-9]|1[0-9]|2[0-8]))|(((19|2[0-9])[0-9]{2})-(0[13578]|10|12)-(0[1-9]|[12][0-9]|3[01]))|(((19|2[0-9])[0-9]{2})-(0[469]|11)-(0[1-9]|[12][0-9]|30))T(2[0-3]|[01][0-9]):([0-5][0-9]):([0-5][0-9])(\\.[0-9]+)?(Z|[+-][0-9]{2}:[0-9]{2})$",
                    },
                    "version": {
                        "title": "Document Version",
                        "description": "A string used to distinguish the current version of the document from other previous (and future) versions.",
                        "type": "string",
                    },
                    "oscal-version": {
                        "title": "OSCAL version",
                        "description": "The OSCAL model version the document was authored against.",
                        "type": "string",
                    },
                },
                "required": ["title", "last-modified", "version", "oscal-version"],
                "additionalProperties": False,
            },
        },
        "properties": {"catalog": {"$ref": "#/definitions/catalog"}},
        "required": ["catalog"],
        "additionalProperties": False,
    }


@pytest.fixture
def sample_xsd_schema():
    """Create a sample OSCAL XSD schema content."""
    return """<?xml version="1.0" encoding="UTF-8"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"
           xmlns:oscal="http://csrc.nist.gov/ns/oscal/1.0"
           targetNamespace="http://csrc.nist.gov/ns/oscal/1.0"
           elementFormDefault="qualified"
           version="1.1.2">

  <xs:annotation>
    <xs:documentation>
      <h1>OSCAL Control Catalog Model: XML Schema</h1>
      <p>The OSCAL Control Catalog format can be used to describe a collection of security controls and related control enhancements, along with contextualizing documentation and metadata.</p>
    </xs:documentation>
  </xs:annotation>

  <xs:element name="catalog" type="oscal:CatalogType"/>

  <xs:complexType name="CatalogType">
    <xs:annotation>
      <xs:documentation>
        <b>Catalog</b>: A structured, organized collection of control information.
      </xs:documentation>
    </xs:annotation>
    <xs:sequence>
      <xs:element name="metadata" type="oscal:MetadataType"/>
      <xs:element name="param" type="oscal:ParameterType" minOccurs="0" maxOccurs="unbounded"/>
      <xs:element name="control" type="oscal:ControlType" minOccurs="0" maxOccurs="unbounded"/>
      <xs:element name="group" type="oscal:GroupType" minOccurs="0" maxOccurs="unbounded"/>
      <xs:element name="back-matter" type="oscal:BackMatterType" minOccurs="0"/>
    </xs:sequence>
    <xs:attribute name="uuid" type="oscal:UUIDDatatype" use="required"/>
  </xs:complexType>

  <xs:complexType name="MetadataType">
    <xs:annotation>
      <xs:documentation>
        <b>Publication metadata</b>: Provides information about the containing document, and defines a set of document-level metadata.
      </xs:documentation>
    </xs:annotation>
    <xs:sequence>
      <xs:element name="title" type="xs:string"/>
      <xs:element name="published" type="xs:dateTime" minOccurs="0"/>
      <xs:element name="last-modified" type="xs:dateTime"/>
      <xs:element name="version" type="xs:string"/>
      <xs:element name="oscal-version" type="xs:string"/>
    </xs:sequence>
  </xs:complexType>

  <xs:simpleType name="UUIDDatatype">
    <xs:restriction base="xs:string">
      <xs:pattern value="[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[45][0-9A-Fa-f]{3}-[89ABab][0-9A-Fa-f]{3}-[0-9A-Fa-f]{12}"/>
    </xs:restriction>
  </xs:simpleType>

</xs:schema>"""


@pytest.fixture
def mock_aws_session():
    """Create a mock AWS session with Bedrock client."""
    session = Mock()
    client = Mock()
    session.client.return_value = client
    return session, client


@pytest.fixture
def clean_environment():
    """Provide a clean environment for testing configuration."""
    # Store original environment
    original_env = dict(os.environ)

    # Clear relevant environment variables
    env_vars_to_clear = [
        "BEDROCK_MODEL_ID",
        "OSCAL_KB_ID",
        "AWS_PROFILE",
        "AWS_REGION",
        "LOG_LEVEL",
        "OSCAL_MCP_SERVER_NAME",
    ]

    for var in env_vars_to_clear:
        if var in os.environ:
            del os.environ[var]

    yield

    # Restore original environment
    os.environ.clear()
    os.environ.update(original_env)


@pytest.fixture
def mock_schema_file():
    """Create a mock schema file handle."""
    file_mock = Mock()
    file_mock.read.return_value = '{"test": "schema"}'
    return file_mock


@pytest.fixture
def all_oscal_model_types():
    """Provide all OSCAL model types for testing."""
    from mcp_server_for_oscal.tools.utils import OSCALModelType

    return list(OSCALModelType)


@pytest.fixture
def sample_model_list():
    """Create a sample model list response."""
    return {
        "catalog": {
            "description": "A structured set of controls and control enhancements",
            "layer": "Control",
            "status": "GA",
        },
        "profile": {
            "description": "A baseline or overlay that selects and customizes controls from catalogs",
            "layer": "Control",
            "status": "Prototype",
        },
        "component-definition": {
            "description": "Describes how components implement controls",
            "layer": "Implementation",
            "status": "GA",
        },
        "system-security-plan": {
            "description": "Documents how a system implements required controls",
            "layer": "Implementation",
            "status": "GA",
        },
        "assessment-plan": {
            "description": "Defines how controls will be assessed",
            "layer": "Assessment",
            "status": "GA",
        },
        "assessment-results": {
            "description": "Documents the results of control assessments",
            "layer": "Assessment",
            "status": "GA",
        },
        "plan-of-action-and-milestones": {
            "description": "Documents remediation plans for identified issues",
            "layer": "Assessment",
            "status": "GA",
        },
        "mapping-collection": {
            "description": "Describes how a collection of security controls relates to another collection of controls",
            "layer": "Control",
            "status": "GA",
        },
    }


# Pytest configuration
def pytest_configure(config):
    """Configure pytest with custom markers."""
    config.addinivalue_line("markers", "integration: mark test as an integration test")
    config.addinivalue_line("markers", "unit: mark test as a unit test")
    config.addinivalue_line("markers", "slow: mark test as slow running")


def pytest_collection_modifyitems(config, items):
    """Automatically mark tests based on their location."""
    import inspect

    for item in items:
        # Mark integration tests
        if "test_integration" in item.nodeid:
            item.add_marker(pytest.mark.integration)
        else:
            item.add_marker(pytest.mark.unit)

        # Mark async tests
        if hasattr(item.function, "__code__") and inspect.iscoroutinefunction(item.function):
            item.add_marker(pytest.mark.asyncio)

    cap = hypothesis_example_cap()
    if cap is not None:
        for item in items:
            cap_hypothesis_examples(getattr(item, "function", None), cap)


# Env var that caps Hypothesis examples per test. CI sets it only on the Windows cells,
# where every generated example pays for temp-dir, file, and SQLite creation (an order of
# magnitude slower than on Linux/macOS). Linux and macOS keep the full example counts.
MAX_EXAMPLES_ENV = "OSCAL_TEST_MAX_EXAMPLES"


def hypothesis_example_cap() -> int | None:
    """Return the example cap from ``OSCAL_TEST_MAX_EXAMPLES``, or None when unset/empty."""
    raw = os.environ.get(MAX_EXAMPLES_ENV, "").strip()
    if not raw:
        return None
    try:
        cap = int(raw)
    except ValueError:
        raise pytest.UsageError(
            f"{MAX_EXAMPLES_ENV} must be a positive integer, got {raw!r}"
        ) from None
    if cap < 1:
        raise pytest.UsageError(f"{MAX_EXAMPLES_ENV} must be a positive integer, got {raw!r}")
    return cap


def cap_hypothesis_examples(fn, cap: int) -> bool:
    """Lower a Hypothesis test's ``max_examples`` to ``cap``; return True if it changed.

    A settings profile can't do this: explicit ``@settings(max_examples=...)`` on the test
    overrides any profile. Hypothesis keeps the decorator's settings on the wrapped test as
    ``_hypothesis_internal_use_settings`` (private, present in 6.x). If a future release
    renames it, this becomes a no-op and the full example counts run; the guard test in
    ``tests/test_conftest_hypothesis_cap.py`` fails so the drift is noticed.
    """
    from hypothesis import settings

    current = getattr(fn, "_hypothesis_internal_use_settings", None)
    if not isinstance(current, settings) or current.max_examples <= cap:
        return False
    fn._hypothesis_internal_use_settings = settings(current, max_examples=cap)
    return True
