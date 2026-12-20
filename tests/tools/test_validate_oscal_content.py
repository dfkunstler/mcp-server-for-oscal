"""
Tests for the validate_oscal_content tool.
"""

import json
import os
import uuid as uuid_mod
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import requests
from hypothesis import given, settings
from hypothesis import strategies as st

import mcp_server_for_oscal.tools.validate_oscal_content as vmod
from mcp_server_for_oscal.tools.utils import MODEL_MAP, OSCALModelType
from mcp_server_for_oscal.tools.validate_oscal_content import (
    _PARSERS,
    MAX_ERRORS_PER_LEVEL,
    _detect_model_type,
    _validate_bindings_model,
    _validate_constraints,
    _validate_json_schema,
    _validate_well_formedness,
    validate_oscal_content,
    validate_oscal_file,
)

from .test_oscal_store import _VALID_DOC_BUILDERS


@pytest.fixture
def mock_context():
    """Create a mock MCP context for testing."""
    context = AsyncMock()
    context.error = AsyncMock()
    context.session = AsyncMock()
    context.session.client_params = {}
    return context


@pytest.fixture
def valid_catalog_json():
    """Minimal valid OSCAL catalog JSON string."""
    return json.dumps(
        {
            "catalog": {
                "uuid": "12345678-1234-4123-8123-123456789abc",
                "metadata": {
                    "title": "Test Catalog",
                    "last-modified": "2024-01-01T00:00:00Z",
                    "version": "1.0",
                    "oscal-version": "1.1.2",
                },
            }
        }
    )


class TestDetectModelType:
    """Test auto-detection of OSCAL model type from root keys."""

    def test_detect_catalog(self):
        assert _detect_model_type({"catalog": {}}) == OSCALModelType.CATALOG

    def test_detect_profile(self):
        assert _detect_model_type({"profile": {}}) == OSCALModelType.PROFILE

    def test_detect_component_definition(self):
        assert (
            _detect_model_type({"component-definition": {}}) == OSCALModelType.COMPONENT_DEFINITION
        )

    def test_detect_ssp(self):
        assert (
            _detect_model_type({"system-security-plan": {}}) == OSCALModelType.SYSTEM_SECURITY_PLAN
        )

    def test_detect_assessment_plan(self):
        assert _detect_model_type({"assessment-plan": {}}) == OSCALModelType.ASSESSMENT_PLAN

    def test_detect_assessment_results(self):
        assert _detect_model_type({"assessment-results": {}}) == OSCALModelType.ASSESSMENT_RESULTS

    def test_detect_poam(self):
        assert (
            _detect_model_type({"plan-of-action-and-milestones": {}})
            == OSCALModelType.PLAN_OF_ACTION_AND_MILESTONES
        )

    def test_detect_mapping(self):
        assert _detect_model_type({"mapping-collection": {}}) == OSCALModelType.MAPPING

    def test_schema_key_ignored(self):
        """$schema key should be skipped during detection."""
        data = {"$schema": "http://example.com/schema.json", "catalog": {}}
        assert _detect_model_type(data) == OSCALModelType.CATALOG

    def test_unknown_root_key(self):
        assert _detect_model_type({"unknown": {}}) is None

    def test_empty_dict(self):
        assert _detect_model_type({}) is None

    def test_only_schema_key(self):
        assert _detect_model_type({"$schema": "http://example.com"}) is None


class TestValidateWellFormedness:
    """Test Level 1: well-formedness checks."""

    def test_valid_json_object(self):
        result, data = _validate_well_formedness('{"catalog": {}}')
        assert result["valid"] is True
        assert result["level"] == "well_formedness"
        assert result["errors"] == []
        assert data == {"catalog": {}}

    def test_excessive_nesting_is_reported_not_raised(self):
        """Nesting deep enough to overflow the stdlib decoder fails level 1 cleanly."""
        text = '{"catalog": ' + "[" * 200_000 + "]" * 200_000 + "}"
        result, data = _validate_well_formedness(text)
        assert data is None
        assert result["valid"] is False
        assert result["errors"] == ["JSON nesting is too deep to parse"]

    def test_invalid_json(self):
        result, data = _validate_well_formedness("{not valid json}")
        assert result["valid"] is False
        assert len(result["errors"]) == 1
        assert data is None

    def test_json_array(self):
        result, data = _validate_well_formedness("[1, 2, 3]")
        assert result["valid"] is False
        assert "list" in result["errors"][0]
        assert data is None

    def test_json_string(self):
        result, data = _validate_well_formedness('"just a string"')
        assert result["valid"] is False
        assert data is None

    def test_empty_string(self):
        result, data = _validate_well_formedness("")
        assert result["valid"] is False
        assert data is None

    def test_json_null(self):
        result, data = _validate_well_formedness("null")
        assert result["valid"] is False
        assert data is None

    def test_nested_valid_object(self):
        result, data = _validate_well_formedness('{"a": {"b": [1, 2]}}')
        assert result["valid"] is True
        assert data == {"a": {"b": [1, 2]}}


class TestValidateJsonSchema:
    """Test Level 2: JSON Schema validation."""

    @patch("mcp_server_for_oscal.tools.validate_oscal_content.load_oscal_json_schema")
    def test_valid_document_passes(self, mock_load_schema):
        """A document conforming to the schema passes validation."""
        mock_load_schema.return_value = {
            "$schema": "http://json-schema.org/draft-07/schema#",
            "type": "object",
            "properties": {"catalog": {"type": "object"}},
            "required": ["catalog"],
        }
        result = _validate_json_schema({"catalog": {}}, OSCALModelType.CATALOG)
        assert result["valid"] is True
        assert result["errors"] == []

    @patch("mcp_server_for_oscal.tools.validate_oscal_content.load_oscal_json_schema")
    def test_missing_required_field(self, mock_load_schema):
        """Missing required fields are caught."""
        mock_load_schema.return_value = {
            "$schema": "http://json-schema.org/draft-07/schema#",
            "type": "object",
            "required": ["catalog"],
        }
        result = _validate_json_schema({}, OSCALModelType.CATALOG)
        assert result["valid"] is False
        assert len(result["errors"]) >= 1

    @patch("mcp_server_for_oscal.tools.validate_oscal_content.load_oscal_json_schema")
    def test_error_cap(self, mock_load_schema):
        """Errors are capped at MAX_ERRORS_PER_LEVEL."""
        # Schema that requires many properties
        required = [f"field_{i}" for i in range(30)]
        mock_load_schema.return_value = {
            "$schema": "http://json-schema.org/draft-07/schema#",
            "type": "object",
            "required": required,
        }
        result = _validate_json_schema({}, OSCALModelType.CATALOG)
        assert result["valid"] is False
        assert len(result["errors"]) == MAX_ERRORS_PER_LEVEL
        assert len(result["warnings"]) >= 1
        assert "more may exist" in result["warnings"][0]

    @patch("mcp_server_for_oscal.tools.validate_oscal_content.load_oscal_json_schema")
    def test_schema_load_failure(self, mock_load_schema):
        """Graceful handling when schema cannot be loaded."""
        mock_load_schema.side_effect = FileNotFoundError("not found")
        result = _validate_json_schema({"catalog": {}}, OSCALModelType.CATALOG)
        assert result["valid"] is False
        assert result["errors"] == ["Failed to load the bundled schema for catalog"]

    @patch("mcp_server_for_oscal.tools.validate_oscal_content.load_oscal_json_schema")
    def test_pattern_violation_is_a_warning(self, mock_load_schema):
        """#64, decision 10: a pattern violation warns; other violations are errors."""
        mock_load_schema.return_value = {
            "type": "object",
            "properties": {
                "catalog": {
                    "type": "object",
                    "properties": {
                        "code": {"type": "string", "pattern": "^[a-z]+$"},
                        "count": {"type": "integer"},
                    },
                }
            },
        }
        only_pattern = _validate_json_schema({"catalog": {"code": "X1"}}, OSCALModelType.CATALOG)
        assert only_pattern["valid"] is True
        assert only_pattern["errors"] == []
        assert only_pattern["warnings"] == ["Pattern warning: code: 'X1' does not match '^[a-z]+$'"]

        both = _validate_json_schema(
            {"catalog": {"code": "X1", "count": "many"}}, OSCALModelType.CATALOG
        )
        assert both["valid"] is False
        assert both["errors"] == ["count: 'many' is not of type 'integer'"]
        assert len(both["warnings"]) == 1

    @patch("mcp_server_for_oscal.tools.validate_oscal_content.load_oscal_json_schema")
    def test_pattern_only_alternatives_are_a_warning(self, mock_load_schema):
        mock_load_schema.return_value = {
            "properties": {
                "catalog": {
                    "properties": {
                        "v": {"anyOf": [{"pattern": "^a$"}, {"pattern": "^b$"}]},
                        "w": {"anyOf": [{"pattern": "^a$"}, {"type": "integer"}]},
                    }
                }
            }
        }
        result = _validate_json_schema({"catalog": {"v": "c"}}, OSCALModelType.CATALOG)
        assert (result["valid"], len(result["warnings"])) == (True, 1)
        result = _validate_json_schema({"catalog": {"w": "c"}}, OSCALModelType.CATALOG)
        assert result["valid"] is False

    @patch("mcp_server_for_oscal.tools.validate_oscal_content.load_oscal_json_schema")
    def test_errors_name_the_location(self, mock_load_schema):
        """#64, decision 1: the location below the root key, as the bindings_model level
        writes it; ``$`` for the document root."""
        mock_load_schema.return_value = {
            "type": "object",
            "required": ["catalog"],
            "properties": {
                "catalog": {
                    "properties": {
                        "parties": {"type": "array", "items": {"type": "object"}},
                    }
                }
            },
        }
        result = _validate_json_schema({"catalog": {"parties": [{}, 3]}}, OSCALModelType.CATALOG)
        assert result["errors"] == ["parties.1: 3 is not of type 'object'"]
        result = _validate_json_schema({}, OSCALModelType.CATALOG)
        assert result["errors"] == ["$: 'catalog' is a required property"]

    def test_level_names_nist_as_author(self):
        result = _validate_json_schema({"catalog": {}}, OSCALModelType.CATALOG)
        assert result["author"] == "nist"


class TestAuthorLabels:
    """#64: each level names whose rules it checks; the result names the binding versions."""

    def test_issue_example_two_digit_year(self, mock_context):
        """``19-02-29T00:00:00Z`` passes the NIST pattern (an alternation defect) and fails
        the oscal-bindings model: the two levels name different authors."""
        doc = json.loads(_catalog_text())
        doc["catalog"]["metadata"]["last-modified"] = "19-02-29T00:00:00Z"
        result = validate_oscal_content(json.dumps(doc), ctx=mock_context)
        levels = {lvl["level"]: lvl for lvl in result["levels"]}
        assert result["valid"] is False
        assert levels["json_schema"]["valid"] is True
        assert levels["json_schema"]["author"] == "nist"
        model = levels["bindings_model"]
        assert model["valid"] is False
        assert model["author"] == "oscal-bindings"
        assert model["rules"] == vmod.BINDINGS_MODEL_RULES
        assert "metadata.last-modified" in model["errors"]

    def test_pattern_warning_with_model_rejection_is_invalid(self, mock_context):
        doc = json.loads(_catalog_text())
        doc["catalog"]["uuid"] = "not-a-uuid"
        result = validate_oscal_content(json.dumps(doc), ctx=mock_context)
        levels = {lvl["level"]: lvl for lvl in result["levels"]}
        assert levels["json_schema"]["valid"] is True
        assert any(
            w.startswith("Pattern warning: uuid: ") for w in levels["json_schema"]["warnings"]
        )
        assert levels["bindings_model"]["valid"] is False
        assert result["valid"] is False

    def test_well_formedness_and_constraints_levels_have_no_level_author(self, valid_catalog_json):
        levels = {lvl["level"]: lvl for lvl in validate_oscal_content(valid_catalog_json)["levels"]}
        assert "author" not in levels["well_formedness"]
        assert "author" not in levels["constraints"]
        assert "rules" not in levels["json_schema"]

    @pytest.mark.parametrize(
        "content", ["{not json", json.dumps({"zzz": {}}), '{"catalog": {}}'], ids=str
    )
    def test_every_result_has_the_validation_origin(self, content):
        from mcp_server_for_oscal.tools.provenance import validation_origin

        for model_type in (None, "not-a-model"):
            result = validate_oscal_content(content, model_type)
            assert result["origin"] == validation_origin()
        assert result["origin"]["contract-version"]


class TestValidateModel:
    """Test Level 3: OSCAL Pydantic model validation."""

    def test_valid_model_passes(self):
        """A successful model_validate call yields a valid 'model' level."""
        mock_cls = MagicMock()
        with patch.dict(MODEL_MAP, {OSCALModelType.CATALOG: mock_cls}):
            result = _validate_bindings_model({"catalog": {"uuid": "test"}}, OSCALModelType.CATALOG)
        assert result["valid"] is True
        assert result["level"] == "bindings_model"
        # The root key is unwrapped before validation
        mock_cls.model_validate.assert_called_once_with({"uuid": "test"})

    def test_mapping_collection_validated(self):
        """mapping-collection should be validated via the model class (not skipped)."""
        result = _validate_bindings_model({"mapping-collection": {}}, OSCALModelType.MAPPING)
        # Empty mapping-collection fails model validation (missing required fields)
        assert result["skipped"] is False
        assert result["valid"] is False

    def test_parse_error(self):
        """A model_validate exception is captured and split into error lines."""
        mock_cls = MagicMock()
        mock_cls.model_validate.side_effect = Exception("a\nb\nc")
        with patch.dict(MODEL_MAP, {OSCALModelType.CATALOG: mock_cls}):
            result = _validate_bindings_model({"catalog": {"bad": "data"}}, OSCALModelType.CATALOG)
        assert result["valid"] is False
        assert result["level"] == "bindings_model"
        assert result["errors"] == ["a", "b", "c"]

    def test_load_failure(self):
        """A model type missing from MODEL_MAP is reported as a load failure."""
        with patch.dict(MODEL_MAP, {}, clear=True):
            result = _validate_bindings_model({"catalog": {}}, OSCALModelType.CATALOG)
        assert result["valid"] is False
        assert result["level"] == "bindings_model"
        assert result["errors"] == ["Failed to load the bundled schema for catalog"]


def _catalog_text(**metadata_extra) -> str:
    """A minimal catalog that passes levels 1-3, with extra metadata members."""
    metadata = {
        "title": "Test Catalog",
        "last-modified": "2024-01-01T00:00:00Z",
        "version": "1.0",
        "oscal-version": "1.1.2",
        **metadata_extra,
    }
    return json.dumps(
        {"catalog": {"uuid": "12345678-1234-4123-8123-123456789abc", "metadata": metadata}}
    )


class TestValidateConstraints:
    """Test Level 4: oscal-bindings constraint checks (#60)."""

    def test_every_model_type_has_a_parser(self):
        assert set(_PARSERS) == set(OSCALModelType)

    @pytest.mark.parametrize("root_key", sorted(_VALID_DOC_BUILDERS))
    def test_valid_document_passes(self, root_key):
        doc = _VALID_DOC_BUILDERS[root_key](str(uuid_mod.uuid4()), "Title")
        result = _validate_constraints(json.dumps(doc), OSCALModelType(root_key), model_valid=True)
        assert result == vmod._make_level("constraints")

    def test_constraint_failure_reports_rule_id_and_location(self):
        text = _catalog_text(props=[{"name": "not-an-oscal-prop", "value": "x"}])
        result = _validate_constraints(text, OSCALModelType.CATALOG, model_valid=True)
        assert result["level"] == "constraints"
        assert result["valid"] is False
        assert result["skipped"] is False
        location = "$['catalog']['metadata']['props'][0]['name']"
        # A Metaschema constraint is a NIST rule (#64, decision 6).
        assert {
            "message": f"{location}: Value is not allowed "
            "(constraint oscal-catalog-metadata-prop-name)",
            "type": "constraint_failure",
            "author": "nist",
        } in result["errors"]
        # The parser can repeat a rule at one location; each error is shown once.
        messages = [e["message"] for e in result["errors"]]
        assert len(messages) == len(set(messages))

    def test_duplicate_key_is_reported(self):
        text = _catalog_text().replace('"version": "1.0"', '"version": "1.0", "version": "2.0"')
        result = _validate_constraints(text, OSCALModelType.CATALOG, model_valid=True)
        assert result["valid"] is False
        # A duplicate key is a rule the oscal-bindings contract adds (#64, decision 6).
        assert result["errors"] == [
            {
                "message": "Invalid JSON: an object has two members with the same key",
                "type": "duplicate_key",
                "author": "oscal-bindings",
            }
        ]

    def test_lone_surrogate_escape_is_reported(self):
        text = _catalog_text().replace('"1.0"', '"\\ud800"')
        result = _validate_constraints(text, OSCALModelType.CATALOG, model_valid=False)
        assert result["valid"] is False
        assert result["errors"][0]["message"].startswith("$: Invalid JSON")
        assert result["errors"][0]["type"] == "json_invalid"
        assert result["errors"][0]["author"] == "oscal-bindings"

    def test_depth_limit_is_reported(self):
        text = '{"catalog": ' + "[" * 300 + "]" * 300 + "}"
        result = _validate_constraints(text, OSCALModelType.CATALOG, model_valid=False)
        assert result["valid"] is False
        assert "depth limit" in result["errors"][0]["message"]
        assert result["errors"][0]["type"].endswith("_limit")
        assert result["errors"][0]["author"] == "oscal-bindings"

    def test_schema_faults_after_model_failure_skip_the_level(self):
        text = json.dumps({"catalog": {"uuid": "12345678-1234-4123-8123-123456789abc"}})
        result = _validate_constraints(text, OSCALModelType.CATALOG, model_valid=False)
        assert result["skipped"] is True
        assert result["valid"] is None
        assert "model level" in result["skip_reason"]

    def test_schema_faults_are_reported_when_the_model_level_passed(self):
        """A fault that only the parser sees (e.g. on the wrapper) is not dropped."""
        text = json.dumps({"catalog": {"uuid": "12345678-1234-4123-8123-123456789abc"}})
        result = _validate_constraints(text, OSCALModelType.CATALOG, model_valid=True)
        assert result["valid"] is False
        assert result["errors"]

    def test_error_cap(self):
        props = [{"name": f"bad-{i}", "value": "x"} for i in range(MAX_ERRORS_PER_LEVEL * 2)]
        result = _validate_constraints(
            _catalog_text(props=props), OSCALModelType.CATALOG, model_valid=True
        )
        assert len(result["errors"]) == MAX_ERRORS_PER_LEVEL
        assert len(result["warnings"]) == 1
        assert result["warnings"][0].startswith(f"Showing {MAX_ERRORS_PER_LEVEL} of ")

    def test_unexpected_error_is_logged_not_shown(self):
        parser = MagicMock(side_effect=RuntimeError("/secret/path"))
        with patch.dict(_PARSERS, {OSCALModelType.CATALOG: parser}):
            result = _validate_constraints("{}", OSCALModelType.CATALOG, model_valid=True)
        assert result["valid"] is False
        assert [e["message"] for e in result["errors"]] == [
            "The constraint check failed unexpectedly for catalog"
        ]
        assert "/secret/path" not in json.dumps(result)

    def test_end_to_end_constraint_failure(self, mock_context):
        text = _catalog_text(props=[{"name": "not-an-oscal-prop", "value": "x"}])
        result = validate_oscal_content(text, ctx=mock_context)
        levels = {lvl["level"]: lvl for lvl in result["levels"]}
        assert levels["json_schema"]["valid"] is True
        assert levels["bindings_model"]["valid"] is True
        assert levels["constraints"]["valid"] is False
        assert result["valid"] is False


class TestValidateOscalContentEndToEnd:
    """End-to-end tests for the full validation pipeline."""

    @patch("mcp_server_for_oscal.tools.validate_oscal_content._validate_constraints")
    @patch("mcp_server_for_oscal.tools.validate_oscal_content._validate_bindings_model")
    @patch("mcp_server_for_oscal.tools.validate_oscal_content._validate_json_schema")
    def test_valid_catalog_auto_detect(
        self, mock_schema, mock_model, mock_constraints, mock_context, valid_catalog_json
    ):
        """Full pipeline with auto-detected model type."""
        mock_schema.return_value = {
            "level": "json_schema",
            "valid": True,
            "errors": [],
            "warnings": [],
            "skipped": False,
            "skip_reason": None,
        }
        mock_model.return_value = {
            "level": "bindings_model",
            "valid": True,
            "errors": [],
            "warnings": [],
            "skipped": False,
            "skip_reason": None,
        }
        mock_constraints.return_value = {
            "level": "constraints",
            "valid": True,
            "errors": [],
            "warnings": [],
            "skipped": False,
            "skip_reason": None,
        }

        result = validate_oscal_content(valid_catalog_json, ctx=mock_context)

        assert result["valid"] is True
        assert result["model_type"] == "catalog"
        assert len(result["levels"]) == 4

    @patch("mcp_server_for_oscal.tools.validate_oscal_content._validate_constraints")
    @patch("mcp_server_for_oscal.tools.validate_oscal_content._validate_bindings_model")
    @patch("mcp_server_for_oscal.tools.validate_oscal_content._validate_json_schema")
    def test_model_type_override(
        self, mock_schema, mock_model, mock_constraints, mock_context, valid_catalog_json
    ):
        """Explicit model_type overrides auto-detection."""
        mock_schema.return_value = {
            "level": "json_schema",
            "valid": True,
            "errors": [],
            "warnings": [],
            "skipped": False,
            "skip_reason": None,
        }
        mock_model.return_value = {
            "level": "bindings_model",
            "valid": True,
            "errors": [],
            "warnings": [],
            "skipped": False,
            "skip_reason": None,
        }
        mock_constraints.return_value = {
            "level": "constraints",
            "valid": True,
            "errors": [],
            "warnings": [],
            "skipped": False,
            "skip_reason": None,
        }

        result = validate_oscal_content(valid_catalog_json, model_type="profile", ctx=mock_context)

        assert result["model_type"] == "profile"
        # Schema validation called with profile type, not catalog
        mock_schema.assert_called_once()
        call_args = mock_schema.call_args[0]
        assert call_args[1] == OSCALModelType.PROFILE

    def test_invalid_json_skips_later_levels(self, mock_context):
        """If JSON is invalid, levels 2-4 are skipped."""
        result = validate_oscal_content("{invalid json}", ctx=mock_context)

        assert result["valid"] is False
        assert result["levels"][0]["level"] == "well_formedness"
        assert result["levels"][0]["valid"] is False

        for lvl in result["levels"][1:]:
            assert lvl["skipped"] is True
            assert lvl["valid"] is None
            assert "well-formedness" in lvl["skip_reason"]

    def test_invalid_model_type(self, mock_context):
        """Invalid model_type parameter returns error with 4 levels."""
        result = validate_oscal_content(
            '{"catalog": {}}', model_type="not-a-model", ctx=mock_context
        )
        assert result["valid"] is False
        assert "error" in result
        assert len(result["levels"]) == 4
        for lvl in result["levels"][1:]:
            assert lvl["skipped"] is True
            assert "invalid model_type" in lvl["skip_reason"]

    def test_undetectable_model_type(self, mock_context):
        """Unknown root key fails model type detection with 4 levels."""
        result = validate_oscal_content('{"unknown": {}}', ctx=mock_context)
        assert result["valid"] is False
        assert "error" in result
        assert len(result["levels"]) == 4
        for lvl in result["levels"][1:]:
            assert lvl["skipped"] is True
            assert "undetectable model type" in lvl["skip_reason"]

    @patch("mcp_server_for_oscal.tools.validate_oscal_content._validate_constraints")
    @patch("mcp_server_for_oscal.tools.validate_oscal_content._validate_bindings_model")
    @patch("mcp_server_for_oscal.tools.validate_oscal_content._validate_json_schema")
    def test_overall_validity_false_when_any_level_fails(
        self, mock_schema, mock_model, mock_constraints, mock_context, valid_catalog_json
    ):
        """Overall valid is False if any non-skipped level fails."""
        mock_schema.return_value = {
            "level": "json_schema",
            "valid": False,
            "errors": ["bad"],
            "warnings": [],
            "skipped": False,
            "skip_reason": None,
        }
        mock_model.return_value = {
            "level": "bindings_model",
            "valid": True,
            "errors": [],
            "warnings": [],
            "skipped": False,
            "skip_reason": None,
        }
        mock_constraints.return_value = {
            "level": "constraints",
            "valid": None,
            "errors": [],
            "warnings": [],
            "skipped": True,
            "skip_reason": "not checked",
        }

        result = validate_oscal_content(valid_catalog_json, ctx=mock_context)
        assert result["valid"] is False

    @patch("mcp_server_for_oscal.tools.validate_oscal_content._validate_constraints")
    @patch("mcp_server_for_oscal.tools.validate_oscal_content._validate_bindings_model")
    @patch("mcp_server_for_oscal.tools.validate_oscal_content._validate_json_schema")
    def test_skipped_levels_dont_affect_validity(
        self, mock_schema, mock_model, mock_constraints, mock_context, valid_catalog_json
    ):
        """Skipped levels don't make the overall result invalid."""
        mock_schema.return_value = {
            "level": "json_schema",
            "valid": True,
            "errors": [],
            "warnings": [],
            "skipped": False,
            "skip_reason": None,
        }
        mock_model.return_value = {
            "level": "bindings_model",
            "valid": None,
            "errors": [],
            "warnings": [],
            "skipped": True,
            "skip_reason": "no model",
        }
        mock_constraints.return_value = {
            "level": "constraints",
            "valid": None,
            "errors": [],
            "warnings": [],
            "skipped": True,
            "skip_reason": "not checked",
        }

        result = validate_oscal_content(valid_catalog_json, ctx=mock_context)
        assert result["valid"] is True

    def test_empty_content(self, mock_context):
        """Empty string fails well-formedness."""
        result = validate_oscal_content("", ctx=mock_context)
        assert result["valid"] is False
        assert result["levels"][0]["valid"] is False

    def test_none_content(self, mock_context):
        """None content produces well-formedness failure, not a crash."""
        result = validate_oscal_content(None, ctx=mock_context)
        assert result["valid"] is False
        assert result["levels"][0]["level"] == "well_formedness"
        assert result["levels"][0]["valid"] is False
        assert len(result["levels"]) == 4


# Feature: oscal-bindings migration (#26), Property 4: Level names are stable
_EXPECTED_LEVEL_NAMES = ["well_formedness", "json_schema", "bindings_model", "constraints"]

_titles = st.text(
    alphabet=st.characters(categories=("L", "N", "Zs")), min_size=1, max_size=40
).filter(lambda s: s.strip())


def _apply_mutation(doc: dict, mutation: str) -> dict:
    """Apply one structural mutation to a valid OSCAL document."""
    root_key = next(iter(doc))
    body = doc[root_key]
    if mutation == "unknown-root-key":
        body["unexpected-field"] = "x"
    elif mutation == "unknown-metadata-key":
        body["metadata"]["unexpected-field"] = "x"
    elif mutation == "drop-uuid":
        body.pop("uuid", None)
    elif mutation == "drop-metadata":
        body.pop("metadata", None)
    return doc


@st.composite
def _oscal_json_docs(draw: st.DrawFn) -> str:
    """Valid OSCAL JSON, optionally with one mutation applied."""
    root_key = draw(st.sampled_from(sorted(_VALID_DOC_BUILDERS)))
    doc = _VALID_DOC_BUILDERS[root_key](str(uuid_mod.uuid4()), draw(_titles))
    mutation = draw(
        st.sampled_from(
            ["none", "unknown-root-key", "unknown-metadata-key", "drop-uuid", "drop-metadata"]
        )
    )
    return json.dumps(_apply_mutation(doc, mutation))


_json_scalars = st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text()

_validation_inputs = st.one_of(
    _oscal_json_docs(),
    # JSON objects with arbitrary root keys (mostly undetectable model types)
    st.dictionaries(st.text(max_size=20), _json_scalars, max_size=4).map(json.dumps),
    # Non-object JSON
    st.one_of(_json_scalars, st.lists(_json_scalars, max_size=4)).map(json.dumps),
    # Arbitrary text, usually not JSON
    st.text(max_size=200),
)


class TestPropertyLevelNamesStable:
    """Property 4: Level names are stable.

    **Validates: Requirements 4.1, 4.2, 10.2**
    """

    @settings(max_examples=100, deadline=None)
    @given(content=_validation_inputs)
    def test_level_names_are_stable(self, content):
        """Every input yields the four levels, in order, whether or not later levels run."""
        result = validate_oscal_content(content, ctx=None)

        assert [lvl["level"] for lvl in result["levels"]] == _EXPECTED_LEVEL_NAMES
        # A skipped level did not run, so it is never reported as a pass (#67).
        for lvl in result["levels"]:
            if lvl["skipped"]:
                assert lvl["valid"] is None, lvl
            else:
                assert isinstance(lvl["valid"], bool), lvl


class TestValidateOscalFileMessages:
    """search-fetch-pairs Requirements 4.1, 4.6: ``validate_oscal_file`` failures name no
    path or URI in the raised message or the client notification. No network is used."""

    CANNOT_READ = "Cannot read the OSCAL file named by file_uri."
    URI = "https://internal.example/secret/bucket-name/ssp.json"

    @staticmethod
    def _sent(ctx) -> list[str]:
        return [c.args[0] for c in ctx.error.call_args_list]

    @pytest.mark.parametrize(
        "as_uri",
        [
            pytest.param(
                False,
                marks=pytest.mark.skipif(os.name == "nt", reason="drive letter parses as scheme"),
            ),
            True,
        ],
    )
    def test_missing_local_file(self, tmp_path, mock_context, as_uri):
        missing = tmp_path / "nope" / "missing.json"
        file_uri = missing.as_uri() if as_uri else str(missing)
        with pytest.raises(ValueError) as exc_info:
            validate_oscal_file(file_uri, ctx=mock_context)
        assert str(exc_info.value) == self.CANNOT_READ
        assert self._sent(mock_context) == [self.CANNOT_READ]
        for text in (str(exc_info.value), *self._sent(mock_context)):
            assert str(tmp_path) not in text
            assert tmp_path.as_posix() not in text
            assert "missing.json" not in text

    def test_directory_path(self, tmp_path, mock_context):
        with pytest.raises(ValueError) as exc_info:
            validate_oscal_file(tmp_path.as_uri(), ctx=mock_context)
        assert str(exc_info.value) == "URI must point to a file"
        assert tmp_path.as_posix() not in str(exc_info.value)
        assert all(tmp_path.as_posix() not in m for m in self._sent(mock_context))

    def test_remote_disabled(self, mock_context):
        with (
            patch.object(vmod.config, "allow_remote_uris", False),
            patch.object(vmod.requests, "get") as get,
            pytest.raises(ValueError) as exc_info,
        ):
            validate_oscal_file(self.URI, ctx=mock_context)
        get.assert_not_called()
        assert "not enabled" in str(exc_info.value)
        self._assert_no_uri(exc_info.value, mock_context)

    def test_timeout(self, mock_context):
        with (
            patch.object(vmod.config, "allow_remote_uris", True),
            patch.object(vmod.requests, "get", side_effect=requests.Timeout(self.URI)),
            pytest.raises(ValueError) as exc_info,
        ):
            validate_oscal_file(self.URI, ctx=mock_context)
        assert "timeout" in str(exc_info.value).lower()
        self._assert_no_uri(exc_info.value, mock_context)

    def test_http_error_includes_status(self, mock_context):
        response = MagicMock(status_code=403, url=self.URI)
        response.raise_for_status.side_effect = requests.HTTPError(
            f"403 Client Error: Forbidden for url: {self.URI}", response=response
        )
        with (
            patch.object(vmod.config, "allow_remote_uris", True),
            patch.object(vmod.requests, "get", return_value=response),
            pytest.raises(ValueError) as exc_info,
        ):
            validate_oscal_file(self.URI, ctx=mock_context)
        assert str(exc_info.value) == "Failed to fetch remote OSCAL file (HTTP status 403)"
        self._assert_no_uri(exc_info.value, mock_context)

    def _assert_no_uri(self, exc: Exception, ctx) -> None:
        sent = self._sent(ctx)
        assert sent == [str(exc)]
        for text in (str(exc), *sent):
            assert "internal.example" not in text
            assert "secret" not in text
            assert "https://" not in text
