"""Validate the LLM tool schemas that every model call sees.

A wrong schema here means the model gets bad tool definitions and makes
bad tool calls.  These tests are cheap and catch the class of bug where
a tool is added to the registry but its schema is malformed.
"""

import json
import unittest

from assistant.tool_schemas import LLM_TOOLS


class SchemaShapeTests(unittest.TestCase):
    """Every tool schema must be a valid OpenAI-style function definition."""

    def test_every_tool_has_the_required_fields(self):
        for tool in LLM_TOOLS:
            with self.subTest(tool=tool.get("function", {}).get("name", "?")):
                self.assertIn("function", tool)
                fn = tool["function"]
                self.assertIn("name", fn)
                self.assertIn("description", fn)
                self.assertIn("parameters", fn)

    def test_every_tool_name_is_a_valid_identifier(self):
        for tool in LLM_TOOLS:
            name = tool["function"]["name"]
            with self.subTest(tool=name):
                self.assertTrue(name.isidentifier(),
                                f"{name!r} is not a valid identifier")

    def test_every_tool_name_is_unique(self):
        names = [tool["function"]["name"] for tool in LLM_TOOLS]
        self.assertEqual(len(names), len(set(names)),
                         "duplicate tool names confuse the model")

    def test_every_description_is_substantive(self):
        for tool in LLM_TOOLS:
            desc = tool["function"]["description"]
            with self.subTest(tool=tool["function"]["name"]):
                self.assertGreater(len(desc), 10,
                                   "description too short to guide the model")

    def test_parameters_are_valid_json_schema(self):
        for tool in LLM_TOOLS:
            params = tool["function"]["parameters"]
            with self.subTest(tool=tool["function"]["name"]):
                self.assertEqual(params.get("type"), "object")
                self.assertIn("properties", params)
                # Must be serialisable (the wire format is JSON).
                json.dumps(params)

    def test_no_tool_uses_null_parameters(self):
        for tool in LLM_TOOLS:
            with self.subTest(tool=tool["function"]["name"]):
                self.assertIsNotNone(tool["function"]["parameters"])

    def test_required_parameters_are_declared_in_properties(self):
        for tool in LLM_TOOLS:
            params = tool["function"]["parameters"]
            required = set(params.get("required", []))
            properties = set(params.get("properties", {}))
            with self.subTest(tool=tool["function"]["name"]):
                missing = required - properties
                self.assertFalse(
                    missing,
                    f"required params {missing} not in properties")

    def test_tool_list_is_not_empty(self):
        self.assertGreater(len(LLM_TOOLS), 10,
                           "tool list shrank suspiciously small")


class SchemaContentTests(unittest.TestCase):
    """Spot-check the schemas that matter most for correctness."""

    def test_read_file_and_write_file_are_present(self):
        names = {tool["function"]["name"] for tool in LLM_TOOLS}
        self.assertIn("read_file", names)
        self.assertIn("write_file", names)

    def test_write_file_takes_content_parameter(self):
        for tool in LLM_TOOLS:
            if tool["function"]["name"] == "write_file":
                props = tool["function"]["parameters"]["properties"]
                self.assertIn("content", props)
                return
        self.fail("write_file schema not found")

    def test_no_schema_leaks_a_secret_placeholder(self):
        for tool in LLM_TOOLS:
            text = json.dumps(tool)
            with self.subTest(tool=tool["function"]["name"]):
                self.assertNotIn("sk-", text)
                self.assertNotIn("ghp_", text)
                self.assertNotIn("secret://", text)


class DomainSplitTests(unittest.TestCase):
    """The schemas live in domain modules; the split may not lose or double one."""

    @staticmethod
    def _domains():
        from assistant import tool_schemas
        return [getattr(tool_schemas, name) for name in tool_schemas.__all__
                if name.endswith("_TOOLS") and name != "LLM_TOOLS"]

    def test_every_domain_module_contributes(self):
        for tools in self._domains():
            self.assertTrue(tools)
            for tool in tools:
                self.assertEqual("function", tool["type"])

    def test_llm_tools_is_exactly_the_domains_joined(self):
        joined = [tool for tools in self._domains() for tool in tools]
        self.assertEqual(len(joined), len(LLM_TOOLS))
        self.assertEqual(
            sorted(tool["function"]["name"] for tool in joined),
            sorted(tool["function"]["name"] for tool in LLM_TOOLS))

    def test_no_tool_is_defined_twice(self):
        names = [tool["function"]["name"] for tool in LLM_TOOLS]
        self.assertEqual(len(names), len(set(names)))


if __name__ == "__main__":
    unittest.main()
