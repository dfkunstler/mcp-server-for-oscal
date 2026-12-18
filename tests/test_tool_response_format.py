"""Tool responses over MCP carry no avoidable tokens (#69).

Every successful call in the Path_Leak_Test ``CALLS`` table (each registered tool, its
representative arguments, against the Fixture_Store) runs through the production
registration and an in-memory MCP ``Client``. Each result must be one text content block of
compact JSON, with no ``structuredContent`` copy, and no tool may advertise an
``outputSchema``. The failure message gives the wire size of the result and the size it
would have with indented JSON.
"""

import asyncio
import json
from typing import Any

import pytest
from mcp.client import Client
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent

from mcp_server_for_oscal import main
from mcp_server_for_oscal.tools import get_tool_list

# The shared fixtures are imported so that pytest finds them in this module.
from .fixture_store import LeakFixture
from .test_path_leak import (  # noqa: F401 - pytest fixtures
    CASES,
    Call,
    _label,
    _run,
    installed,
    leak,
    server,
)


def _wire_size(result: CallToolResult) -> int:
    """Characters of the ``tools/call`` result as the client receives it."""
    return len(result.model_dump_json(by_alias=True, exclude_none=True))


def _compact(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


@pytest.mark.parametrize(("tool", "index", "call"), CASES)
def test_result_is_compact_text_only(
    tool: str,
    index: int,
    call: Call,
    installed: LeakFixture,  # noqa: F811 - pytest fixture
    server: MCPServer,  # noqa: F811 - pytest fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    label = _label(tool, index, call)
    result, _stub = _run(tool, call, installed, server, monkeypatch)
    if result.is_error:
        return  # error texts are plain messages, not tool results

    size = _wire_size(result)
    assert result.structured_content is None, (
        f"{label}: structuredContent duplicates the text ({size} characters on the wire)"
    )
    assert len(result.content) == 1, f"{label}: {len(result.content)} content blocks"
    block = result.content[0]
    assert isinstance(block, TextContent), f"{label}: {type(block).__name__} content"

    value = json.loads(block.text)
    # Approximate: the JSON escaping of the text on the wire is not counted.
    indented = size - len(block.text) + len(json.dumps(value, indent=2, ensure_ascii=False))
    assert block.text == _compact(value), (
        f"{label}: text is not compact JSON ({size} characters on the wire, {indented} if indented)"
    )


def test_no_tool_has_an_output_schema(server: MCPServer) -> None:  # noqa: F811 - fixture
    async def list_tools() -> dict[str, Any]:
        async with Client(server) as client:
            result = await client.list_tools()
        return {t.name: t.output_schema for t in result.tools}

    with_schema = sorted(name for name, schema in asyncio.run(list_tools()).items() if schema)
    assert not with_schema, f"tools with an outputSchema: {', '.join(with_schema)}"


class TestToText:
    def test_string_unchanged(self) -> None:
        assert main._to_text('{"a": 1}') == '{"a": 1}'

    def test_dict_is_compact_and_keeps_non_ascii(self) -> None:
        assert main._to_text({"a": [1, None], "b": "é"}) == '{"a":[1,null],"b":"é"}'

    def test_none_is_null(self) -> None:
        assert main._to_text(None) == "null"


def test_agent_tools_keep_their_return_values() -> None:
    """The Strands Agent calls the tool functions, which still return dicts (#69)."""
    tool = next(t for t in get_tool_list() if t.__name__ == "list_oscal_models")
    assert isinstance(tool(), dict)
