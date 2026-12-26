"""One rule for Unreal: a pointer to an engine object that the garbage collector does not know."""

import re

import apei_code

POINTEE = re.compile(r"^[UA][A-Z][a-z]\w+$")


class Unreal:
    def __init__(self, tree, report):
        self.tree, self.report = tree, report

    def run(self):
        roots = [n.rsplit("/", 1)[0] + "/" if "/" in n else "" for n in self.tree.names if n.endswith((".uproject", ".uplugin"))]
        if not roots:
            return
        for name in self.tree.names:
            if not name.endswith(".h") or not any(name.startswith(r) for r in roots) or "/ThirdParty/" in name or "/Intermediate/" in name:
                continue
            text = self.tree.text(name, 3_000_000)
            if text is None:
                self.report.skip(name, "binary, too large, or unreadable")
                continue
            self.report.checked += 1
            if re.search(r"\bGENERATED_(U?CLASS_|USTRUCT_)?BODY\b", text):
                self.header(name, text)

    def header(self, name, text):
        tokens = apei_code.tokenize(text, "cpp")
        lines, depth, inside, begin, marked = text.splitlines(), 0, [], 0, False
        words = [t.text for t in tokens]
        for i, word in enumerate(words):
            if word == "{":
                head = words[begin:i]
                inside.append(depth + 1 if marked and ("class" in head or "struct" in head) else None)
                marked = False
                depth, begin = depth + 1, i + 1
            elif word == "}":
                depth, begin = max(depth - 1, 0), i + 1
                if inside:
                    inside.pop()
            elif word == ":" and words[i - 1] in ("public", "private", "protected"):
                begin = i + 1
            elif word == ")" and self.macro(words, begin, i):
                marked = marked or words[begin] in ("UCLASS", "USTRUCT", "UINTERFACE")
                begin = i + 1 if words[begin] != "UPROPERTY" else begin
            elif word == ";":
                if inside and inside[-1] == depth:
                    self.member(name, tokens[begin:i], lines)
                begin = i + 1

    @staticmethod
    def macro(words, begin, i):
        return bool(re.match(r"^(GENERATED_\w*BODY|U[A-Z]+|DECLARE_\w+)$", words[begin] if begin < len(words) else "")) and words[begin + 1:begin + 2] == ["("] and words[begin:i + 1].count("(") == words[begin:i + 1].count(")")

    def member(self, name, tokens, lines):
        words = [t.text for t in tokens]
        stop = words.index("=") if "=" in words else len(words)
        head = [w for w in words[:stop] if w not in ("class", "mutable", "const", "struct")]
        if not head or head[0] in ("UPROPERTY", "static", "typedef", "using", "friend", "extern", "virtual", "UFUNCTION") or "(" in head or "UPROPERTY" in head:
            return
        if len(head) == 3 and head[1] == "*" and POINTEE.match(head[0]):
            self.report.add("MEDIUM", "pointer-not-tracked", name, tokens[0].line, f"`{head[0]}* {head[2]}` has no UPROPERTY, so the garbage collector does not know this reference. The object can be destroyed while the pointer keeps the old address. "
                            f"Write `UPROPERTY() TObjectPtr<{head[0]}> {head[2]};`, or use TWeakObjectPtr when something else owns it.", allow_in=lines)
