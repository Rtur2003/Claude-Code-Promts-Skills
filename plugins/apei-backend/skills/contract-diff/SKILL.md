---
name: contract-diff
description: Compares two versions of an API contract (OpenAPI, Swagger, JSON Schema, GraphQL, protobuf) and says which changes break existing clients. Use when an API spec, GraphQL schema, or .proto file changed, before publishing a new API version, or when someone asks whether a change is breaking or backwards compatible.
argument-hint: "[old.yaml new.yaml | --base main openapi.yaml]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/diff_contract.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/diff_contract.py" *)
---

# Contract diff

Whether a change breaks clients depends on the direction. A new enum value is harmless in a request and a surprise in a response; a field that becomes optional is the reverse. That is easy to invert by eye, and one shared schema can sit behind a hundred operations. This script follows the references and applies the right rule to each side.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/diff_contract.py" old.yaml new.yaml            # two files, or two folders of .proto or .graphql
python3 "${CLAUDE_SKILL_DIR}/scripts/diff_contract.py" --base main openapi.yaml     # this file against the point where the branch started
python3 "${CLAUDE_SKILL_DIR}/scripts/diff_contract.py" --base main                  # every contract file the branch changed; the mode for CI
python3 "${CLAUDE_SKILL_DIR}/scripts/diff_contract.py" --direction output a.json b.json    # a JSON Schema for data that others receive
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = compared, no HIGH finding, 1 = HIGH finding (or MEDIUM with `--strict`), 2 = part of the contract was not compared.

## How it classifies

| | In requests and arguments | In responses |
|---|---|---|
| **HIGH: breaks a correct client** | new required field, value or type no longer accepted, `null` refused, tighter limit | required field gone, field can now be missing or `null`, other type, status or media type gone |
| **MEDIUM: depends on the client** | field or parameter removed, new pattern, new limit on something that had none | new enum value, wider type, new alternative, optional field gone |
| **Counted as safe** | new optional field, more values, looser limit | new field, fewer values, now always present |

Also HIGH: an operation that was not deprecated is removed, credentials are needed where none were, `style` or `explode` changes how a list is written in the URL.

- **OpenAPI 3.2** is read too: `query`, `additionalOperations`, `itemSchema` of a stream, `in: querystring`, and references through `$self`.
- **GraphQL** follows the same directions: `String!` to `String` breaks an output field and is fine on an input field. An input that becomes `@oneOf` is HIGH.
- **Protobuf** HIGH: a field number is reused, changed, or removed without `reserved`; the wire type changes; a field moves into an existing `oneof`; a package, service, or method is renamed or removed. MEDIUM: renamed fields and wire-compatible types, because JSON and generated code still change.
- **Protobuf editions**: features are resolved from the edition, the file, and the field. `message_encoding` and `LEGACY_REQUIRED` are HIGH. A type that becomes `local`, a closed enum, and strings that are now checked for UTF-8 are MEDIUM.
- **JSON Schema** has no direction of its own. Say whether the data is sent or received with `--direction`; without it both rules apply.

Each finding names the schema once, with the operations that use it.

## Act on the findings

1. For each HIGH finding, first look for a compatible form: add a new field next to the old one, make the new input optional with a server default, add a second operation.
2. If the break is wanted, it needs a new version or an agreed end date. Mark the old part `deprecated: true` (`@deprecated` in GraphQL), tell the clients, watch the traffic of that part, and remove it when the traffic is at zero. For HTTP there are headers for this: `Deprecation` ([RFC 9745](https://www.rfc-editor.org/rfc/rfc9745.html)) and `Sunset` ([RFC 8594](https://www.rfc-editor.org/rfc/rfc8594.html)).
3. Decide who the clients are before you argue about MEDIUM. Your own web app that deploys with the server can take a change that a mobile app from last year or a partner cannot.
4. Sometimes only the document was wrong and the server always behaved like this. Then say that in the change, and check one real response first.
5. A wanted break stays in the file with its reason: `# apei-allow: v1 clients are gone since June, see #812` on the line of the finding or above it (not possible in JSON).

## Traps

- **Numeric to string is a break in both directions**, also when it "still works" in JavaScript.
- **`int32` to `int64` in a response** overflows typed clients, and JavaScript loses precision above 2^53. Send large ids as strings.
- **Removing a protobuf field is safe only with `reserved` for the number and the name.** Without it the next person reuses the number, and old stored messages decode as something else ([language guide](https://protobuf.dev/programming-guides/proto3/#updating), opened 23 December 2026).
- **`repeated` on a number is packed by default** in proto3 and in editions, so singular to repeated is not compatible for numbers there. In proto2, and for strings and messages, it is.
- **Moving a file from proto3 to edition 2023 keeps the bytes, not the code**: a plain field now has presence ([defaults](https://github.com/protocolbuffers/protobuf/blob/main/src/google/protobuf/descriptor.proto), read 24 December 2026). Set `option features.field_presence = IMPLICIT;` to keep the old behavior.
- **`null` and leaving a field out are two cases** in GraphQL. `Int = 1` to `Int! = 1` is fine for clients that leave it out and refuses those that send `null`.
- **OpenAPI 3.0 and 3.1 write null differently** (`nullable: true` and `type: [string, "null"]`). The script treats them as equal; many tools do not.
- **An error format is part of the contract too.** Clients parse error codes.

## Measured

23 December 2026, real releases, from the older to the newer file:

| Contract | Compared | HIGH | MEDIUM |
|---|---|---|---|
| Stripe OpenAPI v999 to v1200 | 532 operations | 3 | 26 |
| GitHub REST v2.0.0 to v2.1.0 | 856 operations | 8 | 2 |
| Kubernetes Swagger 1.33 to 1.34 | 1,041 operations | 31 | 0 |
| Saleor GraphQL 3.20 to 3.21 | 7,085 elements | 2 | 5 |
| etcd `rpc.proto` 3.5 to 3.6 | 354 elements | 0 | 0 |

On 24 December 2026, after 3.2, editions, and `@oneOf` were added, these five gave the same HIGH counts. The two OpenAPI documents of OpenAI (3.0 and 3.1, not neighbouring releases, 148 operations) gave 204 HIGH. I read about 40: that found options of a `oneOf` that had only been renamed and a rounded 64-bit limit, both fixed since.

Each of the HIGH findings in the table was checked against both files and describes a real difference. Most in Kubernetes are removed beta versions, which its own policy allows: a break in the file, planned for the clients.

## Limits

- It compares documents, not servers. A handler that changed while the document did not is invisible here.
- References to other files or URLs are listed as not checked. Bundle the document first. Callbacks, `patternProperties`, `if`/`then`/`else`, `not`, `contains`, `propertyNames`, and `$recursiveRef` are listed as not checked when they changed. Links are not compared; AsyncAPI, RAML, WSDL, and GraphQL introspection JSON are not read.
- With `--base` and no file name, or with two folders, a JSON Schema is found by its `$schema` line. Name the file if it has none.
- Changed descriptions and examples are not reported, although they can change the meaning of a field.
- In JSON files there are no line numbers; findings name the schema and field.
- For more OpenAPI rules use [oasdiff](https://github.com/oasdiff/oasdiff), for protobuf [buf](https://buf.build/docs/breaking/), for GraphQL usage data [GraphQL Inspector](https://github.com/graphql-hive/graphql-inspector).

## Remember

> Breaking is a question about clients, not about files. Name the clients, then decide.
