"""
Tool for validating OSCAL content through a multi-level validation pipeline.
"""

import itertools
import json
import logging
from collections.abc import Callable
from typing import Annotated, Any

import oscal_bindings
import regex
import requests
from mcp.server.mcpserver import Context
from strands import tool

from mcp_server_for_oscal.config import config
from mcp_server_for_oscal.tools.descriptions import ParamDoc
from mcp_server_for_oscal.tools.utils import (
    MODEL_MAP,
    ROOT_KEY_TO_MODEL_TYPE,
    OSCALModelType,
    load_oscal_json_schema,
    local_source_path,
    try_notify_client_error,
)

logger = logging.getLogger(__name__)

MAX_ERRORS_PER_LEVEL = 20

FILE_URI_DOC = (
    "Path or URI of an OSCAL JSON file. "
    "Remote URIs are rejected unless the server operator enables remote URIs."
)
VALIDATE_MODEL_TYPE_DOC = (
    'OSCAL model name from list_oscal_models, e.g. "catalog". '
    "Omit to detect it from the document's root key."
)

# Levels that run after Level 1 (well-formedness); skipped together on early exit.
_POST_PARSE_LEVELS = ("json_schema", "model", "constraints")

# The oscal-bindings parser for each model type. It is used only for its OscalParseError
# entries: only the parse_* path runs the metaschema constraint manifest and rejects duplicate
# keys and lone surrogates. Model classes still come from MODEL_MAP.
_PARSERS: dict[OSCALModelType, Callable[[str], object]] = {
    OSCALModelType.CATALOG: oscal_bindings.parse_catalog,
    OSCALModelType.PROFILE: oscal_bindings.parse_profile,
    OSCALModelType.COMPONENT_DEFINITION: oscal_bindings.parse_component_definition,
    OSCALModelType.SYSTEM_SECURITY_PLAN: oscal_bindings.parse_system_security_plan,
    OSCALModelType.ASSESSMENT_PLAN: oscal_bindings.parse_assessment_plan,
    OSCALModelType.ASSESSMENT_RESULTS: oscal_bindings.parse_assessment_results,
    OSCALModelType.PLAN_OF_ACTION_AND_MILESTONES: oscal_bindings.parse_plan_of_action_and_milestones,
    OSCALModelType.MAPPING: oscal_bindings.parse_mapping_collection,
}

# OscalParseError entry types that are not schema faults. Levels 2 and 3 already report schema
# faults, so after a model-level failure only these entries are new.
_NON_SCHEMA_ENTRY_TYPES = frozenset(
    {"constraint_failure", "json_invalid", "string_unicode", "oscal_document_type"}
)


def _pattern_safe(validator: Any, patrn: str, instance: Any, schema: Any) -> Any:  # noqa: ARG001 - jsonschema keyword signature
    """Pattern keyword handler that uses the ``regex`` module for ECMA-262 compatibility.

    OSCAL JSON schemas use Unicode property escapes (e.g. ``\\p{L}``) which are
    valid in ECMA-262 / JSON Schema but unsupported by Python's stdlib ``re``.
    The third-party ``regex`` module handles these natively.
    """
    if not validator.is_type(instance, "string"):
        return
    try:
        if not regex.search(patrn, instance):
            from jsonschema import ValidationError

            yield ValidationError(f"{instance!r} does not match {patrn!r}")
    except regex.error:
        logger.debug("Skipping invalid JSON Schema pattern: %s", patrn)


def _build_safe_validator() -> Any:
    """Return a Draft7Validator subclass with a Python-safe ``pattern`` handler."""
    import jsonschema

    return jsonschema.validators.extend(
        jsonschema.Draft7Validator,
        {"pattern": _pattern_safe},
    )


def _make_level(
    level: str,
    *,
    valid: bool = True,
    errors: list[str] | None = None,
    warnings: list[str] | None = None,
    skipped: bool = False,
    skip_reason: str | None = None,
) -> dict[str, Any]:
    """Create a validation level result dict.

    A skipped level did not run, so its ``valid`` is ``None``, never a pass (#67).
    """
    return {
        "level": level,
        "valid": None if skipped else valid,
        "errors": errors or [],
        "warnings": warnings or [],
        "skipped": skipped,
        "skip_reason": skip_reason,
    }


def _detect_model_type(data: dict) -> OSCALModelType | None:
    """Detect the OSCAL model type from a parsed JSON document's root keys."""
    for key in data:
        if key == "$schema":
            continue
        if key in ROOT_KEY_TO_MODEL_TYPE:
            return ROOT_KEY_TO_MODEL_TYPE[key]
    return None


def _validate_well_formedness(content: str) -> tuple[dict, dict | None]:
    """Level 1: Check that content is valid JSON and a dict.

    Returns:
        (level_result, parsed_data_or_None)
    """
    try:
        data = json.loads(content)
    except (json.JSONDecodeError, TypeError) as exc:
        return _make_level("well_formedness", valid=False, errors=[str(exc)]), None
    except RecursionError:
        # The stdlib decoder recurses once per nesting level and overflows the stack on very
        # deep input; report it instead of failing the tool call.
        return _make_level(
            "well_formedness", valid=False, errors=["JSON nesting is too deep to parse"]
        ), None

    if not isinstance(data, dict):
        return _make_level(
            "well_formedness",
            valid=False,
            errors=[f"Expected a JSON object at root, got {type(data).__name__}"],
        ), None

    return _make_level("well_formedness"), data


def _validate_json_schema(data: dict, model_type: OSCALModelType) -> dict:
    """Level 2: Validate against the bundled NIST OSCAL JSON schema."""

    try:
        schema = load_oscal_json_schema(model_type)
    except Exception:
        # The exception text can name a package path; keep it in the log only.
        logger.exception("Failed to load the bundled JSON schema for %s", model_type)
        return _make_level(
            "json_schema",
            valid=False,
            errors=[f"Failed to load the bundled schema for {model_type}"],
        )

    validator = _build_safe_validator()(schema)
    raw_errors = list(itertools.islice(validator.iter_errors(data), MAX_ERRORS_PER_LEVEL + 1))

    if not raw_errors:
        return _make_level("json_schema")

    errors = [e.message for e in raw_errors[:MAX_ERRORS_PER_LEVEL]]
    warnings = []
    if len(raw_errors) > MAX_ERRORS_PER_LEVEL:
        warnings.append(f"Showing first {MAX_ERRORS_PER_LEVEL} errors; more may exist")

    return _make_level("json_schema", valid=False, errors=errors, warnings=warnings)


def _validate_model(data: dict, model_type: OSCALModelType) -> dict:
    """Level 3: Semantic validation using OSCAL Pydantic models."""
    try:
        model_cls = MODEL_MAP[model_type]
    except KeyError:
        logger.exception("Failed to load the OSCAL model class for %s", model_type)
        return _make_level(
            "model",
            valid=False,
            errors=[f"Failed to load the bundled schema for {model_type}"],
        )

    # The OSCAL doc has a root key wrapping the actual model data
    inner = data.get(model_type.value, data)

    try:
        model_cls.model_validate(inner)
    except Exception as exc:
        error_str = str(exc)
        # Pydantic ValidationError can be very long; truncate per-error lines
        error_lines = error_str.split("\n")
        errors = error_lines[:MAX_ERRORS_PER_LEVEL]
        warnings = []
        if len(error_lines) > MAX_ERRORS_PER_LEVEL:
            warnings.append(f"Showing {MAX_ERRORS_PER_LEVEL} of {len(error_lines)} error lines")
        return _make_level("model", valid=False, errors=errors, warnings=warnings)

    return _make_level("model")


def _is_non_schema_entry(entry: dict[str, Any]) -> bool:
    entry_type = str(entry.get("type", ""))
    return entry_type in _NON_SCHEMA_ENTRY_TYPES or entry_type.endswith("_limit")


def _format_parse_entry(entry: dict[str, Any]) -> str:
    """Return ``<location>: <msg>``; a constraint failure's ``msg`` names its rule ``id``."""
    text = f"{entry.get('location', '$')}: {entry.get('msg', '')}"
    rule_id = entry.get("id")
    if rule_id and rule_id not in text:
        text = f"{text} (constraint {rule_id})"
    return text


def _validate_constraints(content: str, model_type: OSCALModelType, *, model_valid: bool) -> dict:
    """Level 4: OSCAL metaschema constraints and strict JSON parsing via oscal-bindings.

    Reports constraint failures (rule ``id`` and RFC 9535 ``location``), duplicate keys, lone
    surrogates, and resource limits. When the model level failed, the schema-fault entries it
    already reported are dropped; if nothing else remains, the parser stopped at the schema
    faults and did not check the constraints, so the level is skipped.
    """
    try:
        _PARSERS[model_type](content)
    except oscal_bindings.OscalParseError as exc:
        entries: list[dict[str, Any]] = list(exc.errors)
        if not entries:
            # A duplicate key gives no entries; the message is the only detail.
            errors = [str(exc)]
        else:
            if not model_valid:
                entries = [e for e in entries if _is_non_schema_entry(e)]
                if not entries:
                    return _make_level(
                        "constraints",
                        skipped=True,
                        skip_reason="Skipped: constraints are checked only after the model "
                        "level passes",
                    )
            # The parser can report one rule at one location more than once.
            errors = list(dict.fromkeys(_format_parse_entry(e) for e in entries))
    except Exception:
        logger.exception("oscal-bindings constraint check failed for %s", model_type)
        return _make_level(
            "constraints",
            valid=False,
            errors=[f"The constraint check failed unexpectedly for {model_type.value}"],
        )
    else:
        return _make_level("constraints")

    warnings = []
    if len(errors) > MAX_ERRORS_PER_LEVEL:
        warnings.append(f"Showing {MAX_ERRORS_PER_LEVEL} of {len(errors)} errors")
    return _make_level(
        "constraints", valid=False, errors=errors[:MAX_ERRORS_PER_LEVEL], warnings=warnings
    )


@tool
def validate_oscal_file(
    file_uri: Annotated[str, ParamDoc(FILE_URI_DOC)],
    model_type: Annotated[str | None, ParamDoc(VALIDATE_MODEL_TYPE_DOC)] = None,
    ctx: Context | None = None,
) -> dict:
    """Validate an OSCAL JSON file and return per-level results for JSON syntax, JSON Schema,
    the OSCAL model, and OSCAL constraints (rule id and location per failure). Use when the
    document is in a file; for JSON text use validate_oscal_content."""
    lf = local_source_path(file_uri)

    if lf is not None:
        if lf.is_dir():
            raise ValueError("URI must point to a file")

        try:
            with open(lf, encoding="utf-8") as oftv:
                local_content = oftv.read()
        except OSError as e:
            # OSError text names the path; keep it in the log only (Requirement 4.6).
            logger.exception("Cannot read OSCAL file %s", lf)
            msg = "Cannot read the OSCAL file named by file_uri."
            try_notify_client_error(msg, ctx)
            raise ValueError(msg) from e
        return validate_oscal_content(local_content, model_type, ctx=ctx)

    # Remote URI
    if not config.allow_remote_uris:
        msg = "Remote URI loading is not enabled. Set OSCAL_ALLOW_REMOTE_URIS=true to enable."
        logger.error("%s Source: %s", msg, file_uri)
        try_notify_client_error(msg, ctx)
        raise ValueError(msg)

    try:
        response = requests.get(file_uri, timeout=config.request_timeout)
        response.raise_for_status()
    except requests.Timeout as e:
        msg = f"Request timeout while fetching remote URI (timeout={config.request_timeout}s)"
        logger.exception("%s: %s", msg, file_uri)
        try_notify_client_error(msg, ctx)
        raise ValueError(msg) from e
    except requests.RequestException as e:
        msg = "Failed to fetch remote OSCAL file"
        if e.response is not None:
            msg = f"{msg} (HTTP status {e.response.status_code})"
        logger.exception("%s: %s", msg, file_uri)
        try_notify_client_error(msg, ctx)
        raise ValueError(msg) from e
    return validate_oscal_content(response.text, model_type, ctx=ctx)


@tool
def validate_oscal_content(
    content: Annotated[str, ParamDoc("OSCAL JSON document as a string.")],
    model_type: Annotated[str | None, ParamDoc(VALIDATE_MODEL_TYPE_DOC)] = None,
    ctx: Context | None = None,
) -> dict:
    """Validate OSCAL JSON text and return per-level results for JSON syntax, JSON Schema, the
    OSCAL model, and OSCAL constraints (rule id and location per failure). Later levels are
    skipped when the JSON does not parse."""
    content_length = len(content) if isinstance(content, str) else None
    logger.debug(
        "validate_oscal_content(model_type=%s, content_length=%s)", model_type, content_length
    )

    levels: list[dict] = []

    # -- Level 1: Well-formedness --
    wf_result, parsed = _validate_well_formedness(content)
    levels.append(wf_result)

    if parsed is None:
        # JSON is not parseable; skip remaining levels
        for lvl in _POST_PARSE_LEVELS:
            levels.append(
                _make_level(lvl, skipped=True, skip_reason="Skipped due to well-formedness failure")
            )
        return {"valid": False, "model_type": model_type, "levels": levels}

    # -- Detect or validate model type --
    detected = _detect_model_type(parsed)

    if model_type is not None:
        # Validate provided model_type
        try:
            resolved_type = OSCALModelType(model_type)
        except ValueError:
            msg = f"Invalid model_type: '{model_type}'. Use list_oscal_models to see valid types."
            try_notify_client_error(msg, ctx)
            for lvl in _POST_PARSE_LEVELS:
                levels.append(
                    _make_level(
                        lvl,
                        skipped=True,
                        skip_reason=f"Skipped due to invalid model_type: '{model_type}'",
                    )
                )
            return {"valid": False, "model_type": model_type, "levels": levels, "error": msg}
    elif detected is not None:
        resolved_type = detected
    else:
        root_keys = [k for k in parsed if k != "$schema"]
        msg = f"Cannot detect OSCAL model type from root keys: {root_keys}"
        try_notify_client_error(msg, ctx)
        for lvl in _POST_PARSE_LEVELS:
            levels.append(
                _make_level(lvl, skipped=True, skip_reason="Skipped due to undetectable model type")
            )
        return {"valid": False, "model_type": None, "levels": levels, "error": msg}

    model_type_str = resolved_type.value

    # -- Level 2: JSON Schema --
    levels.append(_validate_json_schema(parsed, resolved_type))

    # -- Level 3: Model --
    model_result = _validate_model(parsed, resolved_type)
    levels.append(model_result)

    # -- Level 4: Constraints --
    levels.append(_validate_constraints(content, resolved_type, model_valid=model_result["valid"]))

    # -- Overall validity --
    overall_valid = all(lvl["valid"] for lvl in levels if not lvl["skipped"])

    return {"valid": overall_valid, "model_type": model_type_str, "levels": levels}
