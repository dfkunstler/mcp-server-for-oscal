"""
Integration tests for the OSCAL MCP Server.
"""

import json
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import pytest
from mcp.server.mcpserver import MCPServer

import mcp_server_for_oscal.tools.get_schema as get_schema_module
from mcp_server_for_oscal.main import _setup_tools, mcp
from mcp_server_for_oscal.tools.get_schema import get_oscal_schema, open_schema_file
from mcp_server_for_oscal.tools.list_models import list_oscal_models
from mcp_server_for_oscal.tools.provenance import VERSION_NONE
from mcp_server_for_oscal.tools.query_documentation import query_oscal_documentation
from mcp_server_for_oscal.tools.utils import OSCALModelType, schema_names

SCHEMA_DIR = Path(get_schema_module.__file__).parent.parent / "oscal_schemas"


class TestMCPServerIsolation:
    """Tests that main.py does not import session/conversation manager classes (Req 8.1, 8.2)."""

    FORBIDDEN_STRINGS = [
        "SessionManager",
        "ConversationManager",
        "FileSessionManager",
        "S3SessionManager",
        "SlidingWindowConversationManager",
        "SummarizingConversationManager",
        "NullConversationManager",
        "session_manager",
        "conversation_manager",
    ]

    def test_main_py_has_no_session_or_conversation_manager_references(self):
        """main.py source must not contain any session or conversation manager references."""
        main_path = Path(__file__).parent.parent / "src" / "mcp_server_for_oscal" / "main.py"
        source = main_path.read_text()

        for forbidden in self.FORBIDDEN_STRINGS:
            assert forbidden not in source, (
                f"main.py must not reference '{forbidden}' — "
                "session/conversation management belongs in oscal_agent.py only"
            )


class TestIntegration:
    """Integration test cases for the OSCAL MCP Server."""

    def test_mcp_server_initialization(self):
        """Test that the MCP server is properly initialized."""
        # Verify MCP server is an MCPServer instance
        assert isinstance(mcp, MCPServer)

        # Verify server has the expected name
        assert mcp.name == "OSCAL"  # Default from config

        # Verify server has instructions
        assert mcp.instructions is not None
        assert "OSCAL" in mcp.instructions

    def test_mcp_server_tools_registration(self):
        """Test that all expected tools are registered with the MCP server."""

        _setup_tools()

        # Get the registered tools
        tools = mcp._tool_manager._tools

        # Verify expected number of tools
        assert len(tools) >= 3, "Expected at least 3 tools to be registered"

        # Verify specific tools are registered by checking their names
        tool_names = [tool.name for tool in tools.values()]

        expected_tools = [
            "list_oscal_resources",
            "list_oscal_models",
            "get_oscal_schema",
        ]

        for expected_tool in expected_tools:
            assert expected_tool in tool_names, (
                f"Tool {expected_tool} not found in registered tools"
            )

    def test_mcp_server_tool_schemas(self):
        """Test that registered tools have proper schemas."""
        tools = mcp._tool_manager._tools

        for tool_name, tool in tools.items():
            # Verify tool has a schema
            assert hasattr(tool, "schema"), f"Tool {tool_name} missing schema"

    @pytest.mark.usefixtures("no_requirement_hits")  # KB hits only (#66)
    @patch("mcp_server_for_oscal.tools.query_documentation.Session")
    @patch("mcp_server_for_oscal.tools.query_documentation.config")
    def test_query_documentation_tool_integration(self, mock_config, mock_session_class):
        """Test integration of query_documentation tool."""
        # Setup mocks
        mock_config.aws_profile = None
        mock_config.knowledge_base_id = "test-kb-id"
        mock_config.log_level = "INFO"

        mock_session = Mock()
        mock_client = Mock()
        mock_response = {
            "retrievalResults": [{"content": {"text": "Test OSCAL content"}, "score": 0.9}]
        }
        mock_client.retrieve.return_value = mock_response
        mock_session.client.return_value = mock_client
        mock_session_class.return_value = mock_session

        mock_context = Mock()

        # Execute tool (no store installed: KB_Hits only)
        with patch("mcp_server_for_oscal.tools.query_documentation._store", None):
            result = query_oscal_documentation("What is OSCAL?", ctx=mock_context)

        # KB_Hits are normalized into a Page_Response of Doc_Result_Items
        assert result["items"] == [
            {
                "title": "",
                "snippet": "Test OSCAL content",
                "author": "knowledge-base",
                "version": VERSION_NONE,
            }
        ]
        assert result["total"] == 1
        assert result["hasMore"] is False

    @staticmethod
    def _schema_context() -> AsyncMock:
        """MCP context double: ``error`` must be awaitable for try_notify_client_error."""
        ctx = AsyncMock()
        ctx.session = Mock()
        ctx.session.client_params = {}
        return ctx

    def test_get_schema_tool_integration(self):
        """get_oscal_schema returns the real bundled catalog JSON schema."""
        mock_context = self._schema_context()

        result = get_oscal_schema(ctx=mock_context, model_name="catalog", schema_type="json")

        parsed_result = json.loads(result)
        bundled = json.loads((SCHEMA_DIR / "oscal_catalog_schema.json").read_bytes())
        assert parsed_result["schema"] == bundled
        assert "$schema" in parsed_result["schema"]
        assert parsed_result["origin"]["path"] == "json/schema/oscal_catalog_schema.json"
        mock_context.error.assert_not_called()

    def test_get_schema_tool_integration_xsd(self):
        """get_oscal_schema returns the real bundled catalog XSD text unchanged (#13)."""
        mock_context = self._schema_context()

        result = get_oscal_schema(ctx=mock_context, model_name="catalog", schema_type="xsd")

        expected = (SCHEMA_DIR / "oscal_catalog_schema.xsd").read_bytes().decode("utf-8")
        parsed_result = json.loads(result)
        assert parsed_result["schema"] == expected
        assert parsed_result["schema"].lstrip().startswith("<xs:schema")
        assert parsed_result["origin"]["path"] == "xml/schema/oscal_catalog_schema.xsd"
        mock_context.error.assert_not_called()

    def test_list_models_tool_integration(self):
        """Test integration of list_models tool."""
        # Execute tool
        result = list_oscal_models()

        # Verify result structure
        assert isinstance(result, dict)
        assert len(result) > 0

        # Verify each model has expected structure
        for model_info in result.values():
            assert isinstance(model_info, dict)
            assert "description" in model_info
            assert "layer" in model_info
            assert "status" in model_info

            # Verify values are not empty
            assert model_info["description"].strip()
            assert model_info["layer"].strip()
            assert model_info["status"].strip()

    def test_mcp_server_instructions_content(self):
        """Test that MCP server instructions contain expected content."""
        instructions = mcp.instructions

        # Verify key content is present
        expected_content = [
            "OSCAL MCP server",
            "OSCAL",
            "Open Security Controls Assessment Language",
            "NIST",
            "security",
            "controls",
        ]

        for content in expected_content:
            assert content in instructions, (
                f"Expected content '{content}' not found in instructions"
            )

    @patch("mcp_server_for_oscal.main.config")
    def test_mcp_server_configuration_integration(self, mock_config):
        """Test that MCP server uses configuration properly."""
        # Test with custom server name
        mock_config.server_name = "Custom OSCAL Server"

        # Create new MCP instance with custom config
        from mcp_server_for_oscal.main import MCPServer

        custom_mcp = MCPServer(mock_config.server_name, instructions="Test instructions")

        # Verify custom name is used
        assert custom_mcp.name == "Custom OSCAL Server"

    def test_tool_function_signatures(self):
        """Test that tool functions have expected signatures."""
        import inspect

        # Test query_documentation signature
        sig = inspect.signature(query_oscal_documentation)
        params = list(sig.parameters.keys())
        assert "query" in params
        assert "ctx" in params

        # Test get_schema signature
        sig = inspect.signature(get_oscal_schema)
        params = list(sig.parameters.keys())
        assert "ctx" in params
        assert "model_name" in params
        assert "schema_type" in params

        # Test list_models signature
        sig = inspect.signature(list_oscal_models)
        # list_models takes no parameters
        assert len(sig.parameters) == 0

    def test_tool_decorators(self):
        """Test that tools have proper decorators."""

        # Check query_documentation has @tool decorator
        # This is indicated by the presence of certain attributes added by the decorator
        assert hasattr(query_oscal_documentation, "__wrapped__") or hasattr(
            query_oscal_documentation, "_tool_metadata"
        )

        # Check get_schema has @tool decorator
        assert hasattr(get_oscal_schema, "__wrapped__") or hasattr(
            get_oscal_schema, "_tool_metadata"
        )

        # Check list_models has @tool decorator
        assert hasattr(list_oscal_models, "__wrapped__") or hasattr(
            list_oscal_models, "_tool_metadata"
        )

    @patch("mcp_server_for_oscal.tools.query_documentation.Session")
    @patch("mcp_server_for_oscal.tools.query_documentation.config")
    def test_error_handling_integration(self, mock_config, mock_session_class):
        """Test error handling across integrated components."""
        # Setup mocks to simulate AWS error
        mock_config.aws_profile = None
        mock_config.knowledge_base_id = "invalid-kb-id"
        mock_config.log_level = "INFO"

        from botocore.exceptions import ClientError

        error_response = {
            "Error": {
                "Code": "ResourceNotFoundException",
                "Message": "Knowledge base not found",
            }
        }

        mock_session = Mock()
        mock_client = Mock()
        mock_client.retrieve.side_effect = ClientError(error_response, "Retrieve")
        mock_session.client.return_value = mock_client
        mock_session_class.return_value = mock_session

        mock_context = AsyncMock()

        # KB failure falls back to local search instead of raising
        result = query_oscal_documentation("test query", ctx=mock_context)

        # The client gets a fixed warning with no KB details, not an error
        mock_context.warning.assert_called_once_with(
            "Knowledge Base search failed; showing local documentation results."
        )
        mock_context.error.assert_not_called()

        # Verify fallback produced a result (either local search or error dict)
        assert result is not None

    def test_mcp_server_transport_compatibility(self):
        """Test that MCP server is compatible with expected transports."""
        # Verify server can be configured for streamable-http transport
        # This is tested by checking that the server has the necessary methods
        assert hasattr(mcp, "run"), "MCP server missing run method"

        # The actual transport compatibility is tested in the main function tests
        # Here we just verify the server structure supports it

    @patch("mcp_server_for_oscal.tools.get_schema.open_schema_file", side_effect=open_schema_file)
    def test_schema_file_integration(self, mock_open_schema_file):
        """Every model resolves to its bundled schema file, for both JSON and XSD."""
        mock_context = self._schema_context()

        for schema_type in ("json", "xsd"):
            for model in OSCALModelType:
                mock_open_schema_file.reset_mock()

                # Pass-through wrapper: the real bundled file is read.
                get_oscal_schema(ctx=mock_context, model_name=model, schema_type=schema_type)

                expected_filename = f"{schema_names.get(model)}.{schema_type}"
                mock_open_schema_file.assert_called_with(expected_filename)

        mock_context.error.assert_not_called()

    def test_logging_integration(self):
        """Test that logging is properly integrated across components."""
        import logging

        # Verify loggers exist for key components
        config_logger = logging.getLogger("mcp_server_for_oscal.config")
        main_logger = logging.getLogger("mcp_server_for_oscal.main")
        tools_logger = logging.getLogger("mcp_server_for_oscal.tools.query_documentation")

        # Verify loggers are properly configured (they should exist)
        assert config_logger is not None
        assert main_logger is not None
        assert tools_logger is not None

    def test_module_imports(self):
        """Test that all modules can be imported without errors."""
        # Test main module imports
        from mcp_server_for_oscal import config, main

        # Test tool imports
        from mcp_server_for_oscal.tools import (
            get_schema,
            list_models,
            query_documentation,
            utils,
        )

        # Verify key components exist
        assert hasattr(main, "main")
        assert hasattr(main, "mcp")
        assert hasattr(config, "config")
        assert hasattr(query_documentation, "query_oscal_documentation")
        assert hasattr(get_schema, "get_oscal_schema")
        assert hasattr(list_models, "list_oscal_models")
        assert hasattr(utils, "OSCALModelType")
