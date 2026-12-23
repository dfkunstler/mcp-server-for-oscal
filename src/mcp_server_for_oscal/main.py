#!/usr/bin/env python3
"""
Simple OSCAL MCP server using MCPServer.

"""

# Import configuration
import argparse
import functools
import logging
import os
from collections.abc import Callable
from importlib.metadata import metadata
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pydantic_core
from mcp.server.mcpserver import MCPServer

from mcp_server_for_oscal.config import config
from mcp_server_for_oscal.tools.descriptions import ABOUT_DESCRIPTION, SERVER_INSTRUCTIONS
from mcp_server_for_oscal.tools.nist_findings import verify_findings_digests
from mcp_server_for_oscal.tools.provenance import (
    nist_sources,
    other_sources,
    verify_bundle_provenance,
)
from mcp_server_for_oscal.tools.utils import (
    INTEGRITY_ERRORS,
    get_bundled_oscal_version,
    verify_bundled_content,
)

if TYPE_CHECKING:
    from mcp_server_for_oscal.tools.oscal_store import OscalStore

# Package directory holding the bundled content; module constant so tests can patch it
PACKAGE_DIR = Path(__file__).parent

# Configure logging
try:
    logging.basicConfig(level=config.log_level)
    logging.getLogger("strands").setLevel(config.log_level)
    logging.getLogger("mcp").setLevel(config.log_level)
    logging.getLogger(__package__).setLevel(config.log_level)
    logging.getLogger(__name__).setLevel(config.log_level)
    logger = logging.getLogger(__name__)
except ValueError:
    logger.warning("Failed to set log level to: %s", config.log_level)

meta = metadata(__package__)


def build_server() -> MCPServer:
    """Create the MCPServer with the server metadata and Routing_Guide instructions."""
    return MCPServer(
        config.server_name,
        version=meta.get("version") or "",
        website_url="https://github.com/dfkunstler/mcp-server-for-oscal",
        instructions=SERVER_INSTRUCTIONS,
    )


# Create MCP server using configuration
mcp = build_server()

_DEPRECATED_CDEF_DIR_ENV = "OSCAL_COMPONENT_DEFINITIONS_DIR"

# Documents in the store that came from OSCAL_DOCUMENTS_DIR; set by _init_oscal_store,
# reported by `about`. Stays 0 when the setting is unset, the dir is missing, or init fails.
_user_documents_loaded = 0


def _warn_deprecated_settings() -> None:
    """Log a warning for each deprecated setting present in the environment.

    Reads os.environ (which includes .env values loaded by Config) rather than
    Config attributes, so default values never trigger a warning.
    """
    if _DEPRECATED_CDEF_DIR_ENV in os.environ:
        logger.warning(
            "%s is deprecated, has no effect, and will be removed in a future "
            "release. Use OSCAL_DOCUMENTS_DIR to load your own OSCAL documents.",
            _DEPRECATED_CDEF_DIR_ENV,
        )


def _install_store(store: "OscalStore") -> None:
    """Set ``store`` as the singleton on every tool module that reads the store.

    Shared by ``_init_oscal_store`` and tests, so the set of modules cannot drift.
    """
    from mcp_server_for_oscal.tools import (
        list_oscal_resources,
        query_component_definition,
        query_documentation,
        query_oscal_models,
    )

    list_oscal_resources.init_store(store)
    query_component_definition.init_store(store)
    query_documentation.init_store(store)
    query_oscal_models.init_store(store)


def _init_oscal_store() -> None:
    """Initialize the OscalStore singleton from the bundled DB.

    Creates an OscalStore with config values, optionally scans the
    user-configured oscal_documents_dir (if set) with Origin ``user``, then
    installs the store on every tool module via ``_install_store``.

    If initialization fails, logs a warning and the server still starts,
    but the Component Definition tools raise ``RuntimeError`` until a
    store is initialised.
    """
    global _user_documents_loaded  # noqa: PLW0603 - startup state read by `about`
    _user_documents_loaded = 0
    try:
        from mcp_server_for_oscal.tools.oscal_store import ORIGIN_USER, OscalStore

        store = OscalStore(
            db_path=config.oscal_store_db_path or None,
            cache_size=config.oscal_store_cache_size,
        )

        # Scan user-configured OSCAL documents directory (if configured)
        if config.oscal_documents_dir:
            my_dir = Path(__file__).parent
            oscal_docs_dir = Path(config.oscal_documents_dir)
            if not oscal_docs_dir.is_absolute():
                oscal_docs_dir = my_dir / config.oscal_documents_dir
            if oscal_docs_dir.exists():
                store.scan_directory(oscal_docs_dir, origin=ORIGIN_USER)
                # Counts by recorded Origin, so unchanged rows from earlier scans count too
                _user_documents_loaded = store.count_documents(origin=ORIGIN_USER)
                logger.info("%d document(s) loaded from %s", _user_documents_loaded, oscal_docs_dir)
            else:
                logger.warning(
                    "Configured oscal_documents_dir does not exist: %s",
                    oscal_docs_dir,
                )

        _install_store(store)

        logger.info("OscalStore initialized successfully")
    except Exception:
        logger.warning(
            "Failed to initialize OscalStore; Component Definition tools "
            "will raise until a store is initialised",
            exc_info=True,
        )


def _warm_metaschema_index() -> None:
    """Load the process-wide Metaschema index once at startup (Req 2.3, 4.8).

    Called right after integrity verification so the bundle is parsed while it is known
    to be intact. Never exits: a bundle-level failure is logged with its traceback and
    ``get_index()`` retries on the next tool call, and per-module load errors are logged
    once each here and reported to clients per call by the affected tools.
    """
    try:
        from mcp_server_for_oscal.tools.metaschema_index import get_index

        index = get_index()
    except Exception:
        logger.warning(
            "Failed to load the bundled Metaschema index; Metaschema tools "
            "will report the error per call",
            exc_info=True,
        )
        return
    for module, errors in index.load_errors.items():
        logger.warning(
            "Metaschema module %s failed to load; models that use it will report "
            "the error per call: %s",
            module,
            "; ".join(f"{e.subject}: {e.reason}" for e in errors),
        )


def _setup_tools(server: MCPServer | None = None) -> None:
    """Register every tool from get_tool_list() plus `about` on `server` (default: `mcp`)."""
    from mcp_server_for_oscal.tools import get_tool_list, query_documentation

    server = server or mcp
    for tool_fn in get_tool_list():
        server.add_tool(_text_result(tool_fn), structured_output=False)

    def about() -> dict:
        # The documentation tools' store is the one _install_store set (#63)
        store = query_documentation._store
        return {
            "version": meta.get("version"),
            "keywords": meta.get("keywords"),
            "oscal-version": get_bundled_oscal_version(),
            "user-documents-loaded": _user_documents_loaded,
            "nist-sources": nist_sources(store),
            # Bundled content of other authors: AWS component definitions, awesome-oscal (#64)
            "other-sources": other_sources(store),
        }

    server.add_tool(
        _text_result(about), name="about", description=ABOUT_DESCRIPTION, structured_output=False
    )


def _to_text(result: Any) -> str:
    """Return *result* as the text of one MCP text content block.

    A string is returned unchanged. Anything else becomes compact JSON (no indent, no spaces
    between tokens, non-ASCII kept), so ``None`` becomes ``null``. The MCP SDK would indent it
    by 2, which only adds tokens (#69).
    """
    if isinstance(result, str):
        return result
    return pydantic_core.to_json(result, fallback=str).decode()


def _text_result(fn: Callable[..., Any]) -> Callable[..., str]:
    """Wrap a sync tool function so that the MCP server sends its result as compact JSON text.

    Register the wrapper with ``structured_output=False``: the tool then has no outputSchema,
    and each result is one text content block without a ``structuredContent`` copy (#69).
    ``functools.wraps`` keeps the name, docstring, and signature, so the tool's
    ``inputSchema`` and its ``ctx`` injection do not change. The Strands Agent calls the tool
    functions directly (``oscal_agent.agent_tools()``), not this wrapper.
    """

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> str:
        return _to_text(fn(*args, **kwargs))

    return wrapper


def main():
    """Main function to run the OSCAL agent."""
    # Parse command line arguments
    parser = argparse.ArgumentParser(description="OSCAL MCP Server")
    parser.add_argument(
        "--aws-profile",
        type=str,
        default=config.aws_profile,
        help="AWS profile name to use for authentication (defaults to default profile or environment credentials)",
    )
    parser.add_argument(
        "--log-level",
        type=str,
        default=config.log_level,
        help="Log level for the application (defaults to INFO)",
    )
    parser.add_argument(
        "--bedrock-model-id",
        type=str,
        help="Bedrock model ID to use (overrides BEDROCK_MODEL_ID environment variable)",
    )
    parser.add_argument(
        "--knowledge-base-id",
        type=str,
        help="Knowledge base ID to use (overrides OSCAL_KB_ID environment variable)",
    )
    parser.add_argument(
        "--transport",
        type=str,
        default=config.transport,
        help="Transport protocol to use: 'stdio' or 'streamable-http' (defaults to stdio)",
    )
    args = parser.parse_args()

    # Update configuration with command line arguments
    config.update_from_args(
        bedrock_model_id=args.bedrock_model_id,
        knowledge_base_id=args.knowledge_base_id,
        log_level=args.log_level,
        transport=args.transport,
    )

    # reConfigure logging
    if args.log_level:
        try:
            logging.basicConfig(level=config.log_level)
            logging.getLogger("strands").setLevel(config.log_level)
            logging.getLogger("mcp").setLevel(config.log_level)
            logging.getLogger(__package__).setLevel(config.log_level)
            logging.getLogger(__name__).setLevel(config.log_level)
        except ValueError:
            logger.warning("Failed to set log level to: %s", args.log_level)

    # Warn about deprecated settings once per start, after logging is configured
    # and before the transport branch so stdio and streamable-http share it
    _warn_deprecated_settings()

    # Validate transport configuration before starting the server
    try:
        config.validate_transport()
    except ValueError as e:
        logger.exception("Transport configuration error: %s")
        raise SystemExit(1) from e

    # Log the selected transport method during startup
    logger.info(
        "Starting MCP Server `%s` v%s with transport: %s",
        config.server_name,
        meta.get("version"),
        config.transport,
    )

    # Verify integrity of every bundled content directory before anything reads it, and
    # require the provenance.json of the schemas and the Metaschema (#64, decision 3)
    try:
        verify_bundled_content(PACKAGE_DIR)
        verify_bundle_provenance(PACKAGE_DIR)
        verify_findings_digests(PACKAGE_DIR)
    except INTEGRITY_ERRORS as err:
        logger.exception(
            "Bundled content in %s failed integrity verification (%s); exiting.",
            PACKAGE_DIR,
            err,  # noqa: TRY401 - failing dir/file on the summary line, not only the traceback
        )
        raise SystemExit(2) from err

    # Parse the verified Metaschema bundle now; failures are logged, never fatal
    _warm_metaschema_index()

    # Initialize OscalStore singleton before setting up tools
    _init_oscal_store()

    _setup_tools()
    # Run the MCP server with the configured transport
    try:
        if config.transport == "streamable-http":
            mcp.run(
                transport="streamable-http",
                host=config.host,
                stateless_http=config.stateless_http,
            )
        else:
            mcp.run(transport="stdio")
    except KeyboardInterrupt:
        logger.info("Shutdown due to keyboard interrupt")
    except Exception:
        logger.exception("Error running MCP server with transport '%s':", config.transport)
        raise


if __name__ == "__main__":
    main()
