# What the script breaks

One edit at a time, only on changed lines. Test files, generated files, imports, log calls, docstrings, type annotations, and `__main__` blocks are left alone.

| Kind | Edit | Languages |
|---|---|---|
| Boundary | `<` to `<=`, `>` to `>=`, and back | All |
| Condition | `==` to `!=`, `&&` to `\|\|`, `and` to `or`, `not x` to `x`, `in` to `not in` | All |
| Condition | `if x` to `if not x` | Python |
| Arithmetic | `+` to `-`, `*` to `/`, `+=` to `-=`, and back. Not next to text | All |
| Constant | `true` to `false`, a whole number plus one. Not next to `<` or `>`, where the boundary edit says the same | All |
| Returned value | `return x` to `return` nothing | Python, JavaScript, TypeScript, Java, C#, PHP, Ruby, Dart. In typed languages only for plain expressions |
| Error | `raise`, `throw`, `revert`, and `require(...)` removed | Python, JavaScript, TypeScript, Java, Kotlin, C#, PHP, Ruby, Swift, Dart, Solidity |
| Error | `return x, err` to `return x, nil` | Go |
| Removed call | A statement that is only a call, including `await f()` and Solidity's `emit` | All |

## Not covered

- Text constants, regular expressions, and SQL.
- Values returned without `return`: arrow functions, the last expression in Rust, Ruby, Kotlin, and Scala.
- Calls whose result is used, and calls inside another expression.
- Go calls behind `defer` and `go`, Rust macros, and `<` or `>` without a space on both sides, which could be a type parameter.
- Text and attribute names in JSX, and code inside template strings.
- Settings of tools, such as `vitest.config.ts` or `.eslintrc.js`, because no test can notice them, and changed links to other files. The script names what it left out; `--files` takes them anyway.

## Order and limit

Each line gets one edit before any line gets a second one, and conditions, errors, returned values, and calls come before arithmetic and constants. If there are more lines than `--max`, the script takes lines at even distances. The choice is the same every time.
