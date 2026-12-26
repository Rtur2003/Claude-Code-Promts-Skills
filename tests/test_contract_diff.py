"""Tests for plugins/apei-backend/skills/contract-diff. No network."""

import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_migration_check import inside, load  # noqa: E402
from test_scripts import TempCase, call_main, write  # noqa: E402

tool = load("contract-diff", "diff_contract")

SPEC = {
    "openapi": "3.0.3", "info": {"title": "Shop", "version": "1"}, "servers": [{"url": "https://api.shop.test/v1"}],
    "paths": {
        "/orders/{id}": {
            "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}],
            "get": {"operationId": "getOrder", "parameters": [{"name": "expand", "in": "query", "schema": {"type": "string", "enum": ["items", "customer"]}}],
                    "responses": {"200": {"description": "ok", "headers": {"X-Next": {"schema": {"type": "string"}}}, "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Order"}}}}}},
            "delete": {"deprecated": True, "responses": {"204": {"description": "gone"}}}},
        "/orders": {"post": {"requestBody": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/NewOrder"}}}}, "responses": {"201": {"description": "made"}}}},
    },
    "components": {"schemas": {
        "Order": {"type": "object", "required": ["id", "total"], "properties": {"id": {"type": "string"}, "total": {"type": "integer"}, "note": {"type": "string"},
                  "state": {"type": "string", "enum": ["open", "paid"]}, "parent": {"$ref": "#/components/schemas/Order"}}},
        "NewOrder": {"type": "object", "required": ["sku"], "properties": {"sku": {"type": "string", "maxLength": 40}, "state": {"type": "string", "enum": ["open", "paid"]}, "count": {"type": "integer"},
                     "note": {"type": "string", "nullable": True}}},
    }},
}


class Base(TempCase):
    def rules(self, output):
        return sorted((line.split()[0], line.split("[")[1].split("]")[0]) for line in output.splitlines() if line.startswith(("HIGH", "MEDIUM", "LOW")))

    def compare(self, old, new, suffix=".json", *args):
        dump = (lambda x: json.dumps(x)) if suffix == ".json" else str
        write(self.root, {f"old{suffix}": dump(old), f"new{suffix}": dump(new)})
        return call_main(tool, self.root / f"old{suffix}", self.root / f"new{suffix}", *args)

    def only(self, output, *expected):
        self.assertEqual(self.rules(output), sorted(expected), output)


class OpenApi(Base):
    def change(self, edit, *args):
        new = copy.deepcopy(SPEC)
        edit(new)
        return self.compare(SPEC, new, ".json", *args)

    def test_operations(self):
        code, output = self.change(lambda s: s["paths"]["/orders/{id}"].pop("get"))
        self.only(output, ("HIGH", "operation-removed"))
        self.assertEqual(code, 1)
        self.only(self.change(lambda s: s["paths"]["/orders/{id}"].pop("delete"))[1], ("MEDIUM", "operation-removed"))

        def rename_path_parameter(s):
            s["paths"]["/orders/{orderId}"] = s["paths"].pop("/orders/{id}")
            s["paths"]["/orders/{orderId}"]["parameters"][0]["name"] = "orderId"
            s["paths"]["/new"] = {"get": {"responses": {"200": {"description": "x"}}}}
        code, output = self.change(rename_path_parameter)
        self.assertEqual((code, self.rules(output)), (0, []), output)
        self.only(self.change(lambda s: s["paths"]["/orders/{id}"]["get"].update(operationId="readOrder"))[1], ("MEDIUM", "operation-id-changed"))

    def test_direction_decides(self):
        order = lambda s: s["components"]["schemas"]["Order"]["properties"]
        new_order = lambda s: s["components"]["schemas"]["NewOrder"]["properties"]
        self.only(self.change(lambda s: order(s)["state"]["enum"].append("void"))[1], ("MEDIUM", "enum-value-added"))
        self.only(self.change(lambda s: order(s)["state"]["enum"].remove("open"))[1])
        self.only(self.change(lambda s: new_order(s)["state"]["enum"].remove("open"))[1], ("HIGH", "enum-value-removed"))
        self.only(self.change(lambda s: new_order(s)["state"]["enum"].append("void"))[1])
        self.only(self.change(lambda s: order(s)["total"].update(nullable=True))[1], ("HIGH", "became-nullable"))
        self.only(self.change(lambda s: new_order(s)["count"].update(nullable=True))[1])
        self.only(self.change(lambda s: new_order(s)["note"].pop("nullable"))[1], ("HIGH", "null-refused"))
        self.only(self.change(lambda s: new_order(s)["count"].update(type="number"))[1])
        self.only(self.change(lambda s: order(s)["total"].update(type="number"))[1], ("MEDIUM", "type-changed"))
        self.only(self.change(lambda s: order(s)["total"].update(type="string"))[1], ("HIGH", "type-changed"))

    def test_fields_and_required(self):
        schemas = lambda s: s["components"]["schemas"]
        self.only(self.change(lambda s: (schemas(s)["Order"]["properties"].pop("total"), schemas(s)["Order"]["required"].remove("total")))[1], ("HIGH", "response-field-removed"))
        self.only(self.change(lambda s: schemas(s)["Order"]["properties"].pop("note"))[1], ("MEDIUM", "response-field-removed"))
        self.only(self.change(lambda s: schemas(s)["Order"]["required"].remove("total"))[1], ("HIGH", "became-optional"))
        self.only(self.change(lambda s: schemas(s)["Order"]["required"].append("note"))[1])
        self.only(self.change(lambda s: schemas(s)["NewOrder"]["required"].append("count"))[1], ("HIGH", "new-required-input"))
        self.only(self.change(lambda s: schemas(s)["NewOrder"]["required"].remove("sku"))[1])
        self.only(self.change(lambda s: (schemas(s)["NewOrder"]["properties"].update(x={"type": "string", "readOnly": True}), schemas(s)["NewOrder"]["required"].append("x")))[1])
        self.only(self.change(lambda s: schemas(s)["NewOrder"]["properties"]["sku"].update(maxLength=20))[1], ("HIGH", "limit-tightened"))
        self.only(self.change(lambda s: schemas(s)["NewOrder"]["properties"]["sku"].update(maxLength=80))[1])

    def test_parameters_responses_and_security(self):
        get = lambda s: s["paths"]["/orders/{id}"]["get"]
        self.only(self.change(lambda s: get(s)["parameters"].append({"name": "tenant", "in": "query", "required": True, "schema": {"type": "string"}}))[1], ("HIGH", "new-required-input"))
        self.only(self.change(lambda s: get(s)["parameters"].append({"name": "tenant", "in": "query", "schema": {"type": "string"}}))[1])
        self.only(self.change(lambda s: get(s).update(parameters=[]))[1], ("MEDIUM", "parameter-removed"))
        self.only(self.change(lambda s: get(s)["responses"].update({"206": get(s)["responses"].pop("200")}))[1], ("HIGH", "success-status-removed"))
        self.only(self.change(lambda s: get(s)["responses"]["200"].pop("headers"))[1], ("MEDIUM", "response-header-removed"))
        self.only(self.change(lambda s: get(s)["responses"]["200"].update(content={"text/csv": {}}))[1], ("HIGH", "media-type-removed"))
        self.only(self.change(lambda s: get(s).update(security=[{"key": []}]))[1], ("HIGH", "auth-added"))
        self.only(self.change(lambda s: s.update(servers=[{"url": "https://api.shop.test/v2"}]))[1], ("MEDIUM", "server-changed"))
        self.only(self.change(lambda s: s["paths"]["/orders"]["post"]["requestBody"].update(required=True))[1], ("HIGH", "new-required-input"))

    def test_choices_and_composition(self):
        schemas = lambda s: s["components"]["schemas"]
        old = copy.deepcopy(SPEC)
        old["components"]["schemas"]["NewOrder"]["properties"]["pay"] = {"oneOf": [{"title": "card", "type": "string"}, {"title": "cash", "type": "integer"}]}
        new = copy.deepcopy(old)
        new["components"]["schemas"]["NewOrder"]["properties"]["pay"]["oneOf"].pop()
        self.only(self.compare(old, new)[1], ("HIGH", "alternative-removed"))
        self.only(self.compare(new, old)[1])
        new = copy.deepcopy(old)
        new["components"]["schemas"]["NewOrder"]["properties"]["pay"]["oneOf"].append({"title": "iou", "type": "boolean"})
        self.only(self.compare(old, new)[1])

        inline = lambda kind, more: {"type": "object", "properties": {"type": {"type": "string", "enum": [kind]}, **more}}
        old = {"type": "array", "items": {"oneOf": [inline("a", {"x": {}}), inline("b", {"y": {}})]}}
        new = {"type": "array", "items": {"oneOf": [inline("b", {"y": {}, "z": {}}), inline("a", {"x": {}, "w": {}})]}}
        self.only(self.compare(old, new, ".json", "--direction", "input")[1])

        def all_of(s):  # the same fields, written through allOf and a 3.1 style null
            plain = schemas(s).pop("NewOrder")
            plain["properties"]["note"] = {"type": ["string", "null"]}
            schemas(s)["Base"] = {"type": "object", "properties": {"sku": plain["properties"].pop("sku")}, "required": plain.pop("required")}
            schemas(s)["NewOrder"] = {"allOf": [{"$ref": "#/components/schemas/Base"}, plain]}
        self.only(self.change(all_of)[1])

    def test_one_schema_is_reported_once_with_its_operations(self):
        old = copy.deepcopy(SPEC)
        old["paths"]["/orders"]["get"] = {"responses": {"200": {"description": "x", "content": {"application/json": {"schema": {"type": "array", "items": {"$ref": "#/components/schemas/Order"}}}}}}}
        new = copy.deepcopy(old)
        new["components"]["schemas"]["Order"]["properties"].pop("note")
        output = self.compare(old, new)[1]
        self.only(output, ("MEDIUM", "response-field-removed"))
        self.assertIn("Order.note", output)
        self.assertIn("used by GET /orders/{id}, GET /orders", output)

    def test_webhooks_run_the_other_way(self):
        old = {"openapi": "3.1.0", "info": {}, "paths": {}, "webhooks": {"paid": {"post": {"requestBody": {"content": {"application/json": {"schema": {"type": "object", "properties": {"a": {"type": "string"}}}}}}}}}}
        new = copy.deepcopy(old)
        schema = new["webhooks"]["paid"]["post"]["requestBody"]["content"]["application/json"]["schema"]
        schema["required"] = ["a"]
        self.only(self.compare(old, new)[1])
        schema["properties"] = {}
        self.assertIn(("MEDIUM", "response-field-removed"), self.rules(self.compare(old, new)[1]))

    def test_swagger_2_against_openapi_3(self):
        old = {"swagger": "2.0", "info": {}, "host": "x.test", "basePath": "/v1", "schemes": ["https"], "consumes": ["application/json"], "produces": ["application/json"],
               "paths": {"/a": {"post": {"parameters": [{"in": "body", "name": "b", "required": True, "schema": {"$ref": "#/definitions/A"}}, {"in": "query", "name": "q", "type": "integer"}],
                                         "responses": {"200": {"description": "ok", "schema": {"$ref": "#/definitions/A"}}}}}}, "definitions": {"A": {"type": "object", "properties": {"n": {"type": "string"}}}}}
        body = {"application/json": {"schema": {"$ref": "#/components/schemas/A"}}}
        new = {"openapi": "3.0.0", "info": {}, "servers": [{"url": "https://x.test/v1"}],
               "paths": {"/a": {"post": {"parameters": [{"in": "query", "name": "q", "schema": {"type": "integer"}}], "requestBody": {"required": True, "content": body}, "responses": {"200": {"description": "ok", "content": body}}}}},
               "components": {"schemas": {"A": {"type": "object", "properties": {"n": {"type": "string"}}}}}}
        code, output = self.compare(old, new)
        self.assertEqual((code, self.rules(output)), (0, []), output)
        new["paths"]["/a"]["post"]["parameters"][0]["schema"]["type"] = "boolean"
        self.only(self.compare(old, new)[1], ("HIGH", "type-changed"))

    def test_openapi_3_2(self):
        spec = {"openapi": "3.2.0", "$self": "https://api.example.com/o.yaml", "paths": {
            "/a": {"get": {"parameters": [{"name": "f", "in": "querystring", "content": {"application/x-www-form-urlencoded": {"schema": {"type": "object", "properties": {"size": {"type": "integer"}}}}}}],
                           "responses": {"200": {"content": {"text/event-stream": {"itemSchema": {"$ref": "https://api.example.com/o.yaml#/components/schemas/Event"}}}},
                                         "202": {"content": {"application/json": {"$ref": "#/components/mediaTypes/Pair"}}}}},
                   "query": {"responses": {"204": {}}}, "additionalOperations": {"COPY": {"responses": {"204": {}}}}}},
            "components": {"mediaTypes": {"Pair": {"schema": {"type": "array", "prefixItems": [{"type": "string"}]}}},
                           "schemas": {"Event": {"type": "object", "required": ["id"], "properties": {"id": {"type": "string"}, "data": {"type": "string", "contentSchema": {"type": "object", "properties": {"x": {"type": "string"}}}}}}}}}

        def change(edit):
            new = copy.deepcopy(spec)
            edit(new)
            return self.compare(spec, new)[1]
        event = lambda s: s["components"]["schemas"]["Event"]
        self.assertEqual(self.compare(spec, spec)[0], 0)
        self.only(change(lambda s: s["paths"]["/a"].pop("additionalOperations")), ("HIGH", "operation-removed"))
        self.only(change(lambda s: s["paths"]["/a"].pop("query")), ("HIGH", "operation-removed"))
        self.only(change(lambda s: event(s).pop("required")), ("HIGH", "became-optional"))
        self.only(change(lambda s: event(s)["properties"]["data"]["contentSchema"]["properties"]["x"].update(type="integer")), ("HIGH", "type-changed"))
        self.only(change(lambda s: s["components"]["mediaTypes"]["Pair"]["schema"]["prefixItems"][0].update(type="integer")), ("HIGH", "type-changed"))
        self.only(change(lambda s: s["paths"]["/a"]["get"]["parameters"][0]["content"]["application/x-www-form-urlencoded"]["schema"]["properties"]["size"].update(type="string")), ("HIGH", "type-changed"))
        self.only(change(lambda s: event(s).update(summary="x")))

    def test_json_schema_2020_keywords(self):
        spec = {"openapi": "3.1.0", "paths": {"/a": {"post": {"requestBody": {"content": {"application/json": {"schema": {"type": "object", "properties": {"a": {}, "b": {}}, "discriminator": {"propertyName": "kind", "mapping": {"x": "#/components/schemas/X"}}}}}}, "responses": {}}}}}

        def change(**keys):
            new = copy.deepcopy(spec)
            new["paths"]["/a"]["post"]["requestBody"]["content"]["application/json"]["schema"].update(keys)
            return self.compare(spec, new)
        big = {"properties": {"a": {"type": "integer", "maximum": 9223372036854776000}}}
        self.only(self.compare(big, {"properties": {"a": {"type": "integer", "maximum": 9223372036854775807}}}, ".json", "--direction", "input")[1])
        self.only(change(dependentRequired={"a": ["b"]})[1], ("MEDIUM", "limit-tightened"))
        self.only(change(unevaluatedProperties=False)[1], ("MEDIUM", "unknown-fields-refused"))
        self.only(change(discriminator={"propertyName": "type", "mapping": {"x": "X"}})[1], ("HIGH", "discriminator-changed"))
        self.only(change(discriminator={"propertyName": "kind", "mapping": {"x": "#/components/schemas/Y"}})[1], ("MEDIUM", "discriminator-changed"))
        self.only(change(discriminator={"propertyName": "kind", "mapping": {"x": "X", "y": "Y"}})[1])
        code, output = change(patternProperties={"^x-": {"type": "string"}})
        self.assertEqual(code, 2, output)
        self.assertIn("patternProperties of POST /a body changed", output)

    def test_yaml_has_line_numbers(self):
        text = "openapi: 3.0.0\ninfo: {}\npaths:\n  /a:\n    get:\n      responses:\n        '200':\n          description: ok\n          content:\n            application/json:\n              schema:\n                type: object\n                required: [n]\n                properties:\n                  n:\n                    type: string\n"
        output = self.compare(text, text.replace("type: string", "type: integer"), ".yaml")[1]
        self.assertIn("new.yaml:16  [type-changed]", output)
        shared = "openapi: 3.0.0\npaths:\n  /a:\n    get:\n      responses:\n        '200':\n          content:\n            application/json:\n              schema: {$ref: '#/components/schemas/A'}\ncomponents:\n  schemas:\n    A:\n      type: object\n      properties:\n        n: {type: string}\n"
        self.assertIn("new.yaml:15  [type-changed] A.n", self.compare(shared, shared.replace("string", "integer"), ".yaml")[1])

    def test_external_and_broken_references_are_not_a_pass(self):
        for target in ("other.json#/A", "#/components/schemas/Nope"):
            new = copy.deepcopy(SPEC)
            new["components"]["schemas"]["Order"]["properties"]["note"] = {"$ref": target}
            code, output = self.compare(SPEC, new)
            self.assertEqual(code, 2, output)
            self.assertIn("NOT CHECKED", output)


class JsonSchema(Base):
    OLD = {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object", "properties": {"a": {"type": "string"}, "b": {"$ref": "#/$defs/B"}}, "$defs": {"B": {"enum": ["x", "y"]}}}

    def test_direction_option(self):
        new = copy.deepcopy(self.OLD)
        new["$defs"]["B"]["enum"].remove("y")
        self.only(self.compare(self.OLD, new)[1], ("HIGH", "enum-value-removed"))
        self.only(self.compare(self.OLD, new, ".json", "--direction", "output")[1])
        new = {**copy.deepcopy(self.OLD), "required": ["a"]}
        self.only(self.compare(self.OLD, new)[1], ("HIGH", "new-required-input"))
        new = copy.deepcopy(self.OLD)
        new["properties"]["c"] = {"type": "string"}
        self.only(self.compare(self.OLD, new)[1])


class GraphQl(Base):
    OLD = '''
"""An order; with { braces }"""
type Order implements Node & Priced { id: ID! total(currency: String = "EUR"): Int! note: String old: Int @deprecated(reason: "use total") tags: [String!]! }
interface Node { id: ID! }
interface Priced { total(currency: String = "EUR"): Int! }
input NewOrder { sku: String! count: Int = 1 }
enum State { OPEN PAID }
union Item = Order | Gift
type Gift { id: ID! }
type Query { order(id: ID!): Order orders(state: State): [Order] }
directive @live on QUERY
directive @auth(role: String) on FIELD_DEFINITION
'''

    def edit(self, *pairs):
        new = self.OLD
        for before, after in pairs:
            self.assertIn(before, new)
            new = new.replace(before, after)
        return self.compare(self.OLD, new, ".graphql")[1]

    def test_output(self):
        self.only(self.edit(("note: String ", "")), ("HIGH", "field-removed"))
        self.only(self.edit((' old: Int @deprecated(reason: "use total")', "")), ("MEDIUM", "field-removed"))
        self.only(self.edit(("tags: [String!]!", "tags: [String]!")), ("HIGH", "field-type-changed"))
        self.only(self.edit(("note: String ", "note: String! ")))
        self.only(self.edit(("[Order]", "[Order!]!")))
        self.only(self.edit(("OPEN PAID", "OPEN")), ("HIGH", "enum-value-removed"))
        self.only(self.edit(("OPEN PAID", "OPEN PAID VOID")), ("MEDIUM", "enum-value-added"))
        self.only(self.edit(("Order | Gift", "Order")), ("HIGH", "union-member-removed"))
        self.only(self.edit(("implements Node & Priced", "implements Node")), ("HIGH", "interface-removed"))
        self.only(self.edit(("type Gift {", "interface Gift {")), ("HIGH", "type-changed"))

    def test_input(self):
        self.only(self.edit(("sku: String!", "sku: String")))
        self.only(self.edit(("count: Int = 1", "count: Int!")), ("HIGH", "input-type-changed"))
        self.only(self.edit(("count: Int = 1", "count: Int! = 1")), ("MEDIUM", "input-type-changed"))  # an explicit null is refused
        self.only(self.edit(("input NewOrder {", "input NewOrder @oneOf {")), ("HIGH", "input-type-changed"))
        self.only(self.edit(("input NewOrder {", "input NewOrder @tag(name: \"x\") {")))
        self.only(self.edit(("count: Int = 1", "count: Int = 2")), ("MEDIUM", "default-changed"))
        self.only(self.edit(("sku: String!", "sku: String! gift: Boolean!")), ("HIGH", "new-required-input"))
        self.only(self.edit(("sku: String!", "sku: String! gift: Boolean")))
        self.only(self.edit(("order(id: ID!)", "order(id: ID!, shop: ID!)")), ("HIGH", "new-required-input"))
        self.only(self.edit(("orders(state: State)", "orders")), ("HIGH", "argument-removed"))

    def test_directives_and_comments(self):
        self.only(self.edit(("directive @live on QUERY", "")), ("HIGH", "directive-removed"))
        self.only(self.edit(("directive @live on QUERY", "directive @live on FIELD")), ("HIGH", "directive-removed"))
        self.only(self.edit(("directive @live on QUERY", "directive @live on QUERY | FIELD")))
        self.only(self.edit(("directive @auth(role: String) on FIELD_DEFINITION", "# note: String removed")))

    def test_syntax_error(self):
        self.assertEqual(self.compare(self.OLD, "type Order { id: ", ".graphql")[0], 2)


class Protobuf(Base):
    OLD = '''syntax = "proto3";
package shop.v1;
// message Fake { string x = 1; }
message Order { string id = 1; int32 total = 2; repeated string tags = 3; State state = 4; map<string, int32> counts = 5; reserved 9; reserved "gone"; oneof pay { string card = 6; } string a = 7; string b = 8; }
enum State { STATE_UNSPECIFIED = 0; OPEN = 1; PAID = 2 [deprecated = true]; }
service Shop { rpc Get(Order) returns (Order); rpc Watch(Order) returns (stream Order) {} }
'''

    def edit(self, *pairs):
        new = self.OLD
        for before, after in pairs:
            self.assertIn(before, new)
            new = new.replace(before, after)
        return self.compare(self.OLD, new, ".proto")[1]

    def test_fields(self):
        self.only(self.edit(("int32 total = 2;", "")), ("HIGH", "removed-without-reserved"))
        self.only(self.edit(("int32 total = 2;", "reserved 2; reserved \"total\";")), ("LOW", "field-removed"))
        self.only(self.edit(("int32 total = 2;", "string label = 2;")), ("HIGH", "field-number-reused"))
        self.only(self.edit(("int32 total = 2;", "int32 total = 12;")), ("HIGH", "field-renumbered"))
        self.only(self.edit(("int32 total = 2;", "int32 sum = 2;")), ("MEDIUM", "field-renamed"))
        self.only(self.edit(("int32 total = 2;", "int64 total = 2;")), ("MEDIUM", "field-type-changed"))
        self.only(self.edit(("int32 total = 2;", "sint32 total = 2;")), ("HIGH", "field-type-changed"))
        self.only(self.edit(("map<string, int32>", "map<string, int64>")), ("MEDIUM", "field-type-changed"))  # an entry is a message with two fields
        self.only(self.edit(("map<string, int32>", "map<string, string>")), ("HIGH", "field-type-changed"))
        self.only(self.edit(("int32 total = 2;", "repeated int32 total = 2;")), ("HIGH", "field-label-changed"))
        self.only(self.edit(("string id = 1;", "repeated string id = 1;")), ("MEDIUM", "field-label-changed"))
        self.only(self.edit(("string id = 1;", "optional string id = 1;")), ("LOW", "field-label-changed"))
        self.only(self.edit(("string id = 1;", "string id = 1; string more = 10;")))
        self.only(self.edit(("string id = 1;", "string id = 1; string more = 9;"), ("reserved 9; ", "")), ("HIGH", "reserved-number-used"))

    def test_oneof(self):
        self.only(self.edit((" string a = 7;", ""), ("string card = 6;", "string card = 6; string a = 7;")), ("HIGH", "moved-into-oneof"))
        self.only(self.edit((" string a = 7;", " oneof x { string a = 7; }")))

    def test_editions(self):
        base = """edition = "2023";
package a;
import "x.proto";
message M { int32 n = 1; repeated int32 many = 2; N other = 3; string s = 4 [features.field_presence = LEGACY_REQUIRED]; }
message N { string x = 1; }
enum E { ZERO = 0; }
"""
        def edit(before, after):
            self.assertIn(before, base)
            return self.compare(base, base.replace(before, after), ".proto")[1]
        self.only(edit("N other = 3", "N other = 3 [features.message_encoding = DELIMITED]"), ("HIGH", "field-encoding-changed"))
        self.only(edit(" [features.field_presence = LEGACY_REQUIRED]", ""), ("HIGH", "field-label-changed"))
        self.only(edit("int32 n = 1", "int32 n = 1 [features.field_presence = IMPLICIT]"), ("LOW", "field-label-changed"))
        self.only(edit("enum E {", "enum E { option features.enum_type = CLOSED;"), ("MEDIUM", "enum-type-changed"))
        self.only(edit("package a;", "package a;\noption features.utf8_validation = NONE;\noption features.enum_type = CLOSED;"), ("MEDIUM", "enum-type-changed"))
        self.only(edit('"2023";', '"2024";'))
        self.only(edit("message N {", "local message N {"), ("MEDIUM", "type-now-local"))
        for harmless in (("many = 2", "many = 2 [features.repeated_field_encoding = EXPANDED]"), ('import "x.proto";', 'import option "x.proto";\noption features.(pb.go).api_level = API_OPAQUE;'), ("message N {", "export message N {")):
            self.only(edit(*harmless))

    def test_a_syntax_change_says_what_else_changes(self):
        fields = "package a;\nmessage M { {}string s = 1; {}int32 n = 2; {}N other = 3; repeated string t = 4; }\nmessage N { }\nenum E { ZERO = 0; }\n"
        proto = lambda head, label: head + "\n" + fields.replace("{}", label)
        two, three, edition = proto('syntax = "proto2";', "optional "), proto('syntax = "proto3";', ""), proto('edition = "2023";', "")
        self.only(self.compare(two, edition, ".proto")[1], ("MEDIUM", "utf8-now-checked"), ("LOW", "enum-type-changed"))
        self.only(self.compare(three, edition, ".proto")[1], ("LOW", "field-label-changed"), ("LOW", "field-label-changed"))
        self.only(self.compare(two, two.replace("optional int32 n", "repeated int32 n"), ".proto")[1], ("MEDIUM", "field-label-changed"))  # proto2 does not pack

    def test_enums_services_and_packages(self):
        self.only(self.edit(("PAID = 2 [deprecated = true];", "")), ("HIGH", "removed-without-reserved"))
        self.only(self.edit(("PAID = 2 [deprecated = true];", "reserved 2;")), ("LOW", "enum-value-removed"))
        self.only(self.edit(("OPEN = 1;", "OPEN = 3;")), ("HIGH", "field-renumbered"))
        self.only(self.edit(("OPEN = 1;", "ACTIVE = 1;")), ("MEDIUM", "enum-value-renamed"))
        self.only(self.edit(("rpc Get(Order) returns (Order);", "")), ("HIGH", "rpc-removed"))
        self.only(self.edit(("returns (stream Order)", "returns (Order)")), ("HIGH", "rpc-type-changed"))
        self.only(self.edit(("package shop.v1;", "package shop.v2;")), ("HIGH", "package-changed"))


class Git(Base):
    def setUp(self):
        super().setUp()
        self.git("init", "-q", "-b", "main")
        write(self.root, {"api dir/openäpi.json": json.dumps(SPEC), "proto/a.proto": 'syntax = "proto3";\nmessage A { string x = 1; }\n', "proto/b.proto": 'syntax = "proto3";\nmessage B { string y = 1; }\n',
                          "package.json": "{}"})
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.git("switch", "-qc", "feature")

    def run_base(self, *args):
        with inside(self.root):
            return call_main(tool, "--base", "main", *args)

    def test_finds_the_changed_contracts(self):
        code, output = self.run_base()
        self.assertEqual(code, 0, output)
        self.assertIn("No contract file", output)
        new = copy.deepcopy(SPEC)
        new["paths"].pop("/orders")
        write(self.root, {"api dir/openäpi.json": json.dumps(new), "package.json": '{"type": "module"}'})
        code, output = self.run_base()
        self.assertEqual(code, 1, output)
        self.assertIn("api dir/openäpi.json  [operation-removed]", output)
        self.assertEqual(self.run_base("api dir/openäpi.json")[0], 1)

    def test_a_message_may_move_to_another_file(self):
        write(self.root, {"proto/a.proto": 'syntax = "proto3";\n', "proto/b.proto": 'syntax = "proto3";\nmessage A { string x = 1; }\nmessage B { string y = 1; }\n'})
        code, output = self.run_base()
        self.assertEqual((code, self.rules(output)), (0, []), output)
        write(self.root, {"proto/b.proto": 'syntax = "proto3";\nmessage B { string y = 1; }\n'})
        self.assertIn(("MEDIUM", "type-removed"), self.rules(self.run_base()[1]))

    def test_new_file_and_unknown_base(self):
        write(self.root, {"new.json": json.dumps(SPEC)})
        self.assertEqual(self.run_base("new.json")[0], 2)
        with inside(self.root):
            self.assertEqual(call_main(tool, "--base", "nope")[0], 2)
    def test_a_json_schema_that_does_not_name_its_dialect(self):
        """Named on the command line, so "nothing concerns this check" would be wrong."""
        write(self.root, {"event.json": '{"type": "object", "properties": {"id": {"type": "string"}}}'})
        self.git("add", ".")
        self.git("commit", "-qm", "event")
        self.git("branch", "-f", "main")
        write(self.root, {"event.json": '{"type": "object", "properties": {"id": {"type": "integer"}}}'})
        code, output = self.run_base("event.json")
        self.assertEqual((code, self.rules(output)), (1, [("HIGH", "type-changed")]), output)



class Input(Base):
    def test_unreadable_input(self):
        write(self.root, {"a.json": "{", "b.json": json.dumps(SPEC), "c.json": '{"name": "x"}', "d.yaml": "a: [1"})
        for old, new in (("a.json", "b.json"), ("c.json", "c.json"), ("b.json", "missing.json"), ("d.yaml", "b.json"), ("b.json", "c.json")):
            self.assertEqual(call_main(tool, self.root / old, self.root / new)[0], 2, (old, new))
        self.assertEqual(call_main(tool, self.root / "b.json", self.root / "b.json")[0], 0)


if __name__ == "__main__":
    unittest.main()
