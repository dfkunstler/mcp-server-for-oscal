"""The runtime index of the complete JSON Schema (#79, tier A.2)."""

from __future__ import annotations

import pytest

from mcp_server_for_oscal.tools.json_schema_index import (
    JsonSchemaIndex,
    get_json_schema_index,
    module_short_name,
    pointer_token,
    project,
    resolve_pointer,
)
from mcp_server_for_oscal.tools.metaschema_index import Definition, get_index
from mcp_server_for_oscal.tools.model_graph import Graph


@pytest.fixture(scope="module")
def index() -> JsonSchemaIndex:
    return get_json_schema_index()


@pytest.fixture(scope="module")
def graph() -> Graph:
    return Graph(get_index().all_modules())


def _definition(graph: Graph, kind: str, name: str, module_part: str = "") -> Definition:
    found = [
        d
        for d in graph.definitions()
        if (d.key.kind, d.key.name) == (kind, name) and module_part in d.key.module
    ]
    assert len(found) == 1, (kind, name, [d.key.module for d in found])
    return found[0]


class TestObjectsOfADefinition:
    def test_combine_has_an_object_with_no_members(self, index: JsonSchemaIndex, graph: Graph) -> None:
        combine = _definition(graph, "assembly", "combine", "profile")
        objects = index.objects_for(combine)
        assert len(objects) == 1
        assert objects[0].members == ()
        assert "method" not in objects[0].members
        assert objects[0].quote["type"] == "object"

    def test_combine_is_the_same_shape_in_each_branch_of_merge(
        self, index: JsonSchemaIndex, graph: Graph
    ) -> None:
        (combine,) = index.objects_for(_definition(graph, "assembly", "combine", "profile"))
        assert len(combine.pointers) >= 2
        assert all(p.endswith("/properties/combine") for p in combine.pointers)

    def test_party_is_an_array_item_under_parties(self, index: JsonSchemaIndex, graph: Graph) -> None:
        party = _definition(graph, "assembly", "party", "metadata")
        objects = index.objects_for(party)
        assert objects
        assert all("/properties/parties/items" in p for o in objects for p in o.pointers)
        assert any("uuid" in o.members and "email-addresses" in o.members for o in objects)

    def test_a_global_assembly_is_found_by_its_module_short_name(
        self, index: JsonSchemaIndex, graph: Graph
    ) -> None:
        catalog = _definition(graph, "assembly", "catalog", "catalog")
        (shape,) = index.objects_for(catalog)
        assert shape.pointers == ("#/definitions/oscal-complete-oscal-catalog:catalog",)
        assert "metadata" in shape.members

    def test_a_flag_has_no_json_object(self, index: JsonSchemaIndex, graph: Graph) -> None:
        flag = next(d for d in graph.definitions() if d.key.kind == "flag")
        assert index.objects_for(flag) == []

    def test_a_quote_equals_the_projection_at_the_first_pointer(
        self, index: JsonSchemaIndex, graph: Graph
    ) -> None:
        for name, module in (("combine", "profile"), ("party", "metadata")):
            for shape in index.objects_for(_definition(graph, "assembly", name, module)):
                node = resolve_pointer(index.schema, shape.pointers[0])
                assert shape.quote == project(node)
                assert shape.members == tuple(node.get("properties", {}))


class TestDatatypes:
    def test_uri_datatype_declares_the_uri_format(self, index: JsonSchemaIndex) -> None:
        datatype = index.datatype("URIDatatype")
        assert datatype is not None
        assert datatype.pointer == "#/definitions/URIDatatype"
        assert datatype.formats == (("#/definitions/URIDatatype", "uri"),)
        assert datatype.quote["format"] == "uri"

    def test_a_nested_format_keeps_its_own_pointer(self, index: JsonSchemaIndex) -> None:
        datatype = index.datatype("EmailAddressDatatype")
        assert datatype is not None
        assert datatype.formats == (("#/definitions/EmailAddressDatatype/allOf/1", "email"),)
        assert index.quote_at(datatype.formats[0][0])["format"] == "email"

    def test_a_datatype_without_a_format_has_none(self, index: JsonSchemaIndex) -> None:
        datatype = index.datatype("DateDatatype")
        assert datatype is not None
        assert datatype.formats == ()

    def test_a_definition_of_a_model_object_is_not_a_datatype(self, index: JsonSchemaIndex) -> None:
        assert index.datatype("oscal-complete-oscal-catalog:catalog") is None
        assert index.datatype("NoSuchDatatype") is None

    def test_every_format_value_of_the_schema(self, index: JsonSchemaIndex) -> None:
        assert set(index.formats()) == {"date-time", "email", "uri", "uri-reference"}
        assert index.formats()["date-time"] == ("#/definitions/DateTimeWithTimezoneDatatype",)


class TestHelpers:
    def test_pointer_token_escapes_tilde_and_slash(self) -> None:
        assert pointer_token("a/b~c") == "a~1b~0c"

    def test_module_short_name_reads_the_declared_name(self) -> None:
        text = ["<METASCHEMA>\n", "  <short-name>oscal-x</short-name>\n"]
        assert module_short_name("oscal_x_metaschema.xml", text) == "oscal-x"

    def test_module_short_name_falls_back_to_the_file_name(self) -> None:
        assert module_short_name("oscal_x_metaschema.xml", ["<METASCHEMA/>"]) == "oscal_x"

    def test_the_singleton_is_shared(self) -> None:
        assert get_json_schema_index() is get_json_schema_index()
