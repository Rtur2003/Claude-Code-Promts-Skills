"""What a translated text must keep: placeholders, ICU message structure, and tags. Standard library only."""

import re
from collections import Counter

DOUBLE = re.compile(r"\{\{-?\s*([\w.$-]+)[^{}]*\}\}")
RUBY = re.compile(r"%\{([\w.]+)\}")
PYTHON = re.compile(r"%\(([\w.]+)\)[#0\- +]*\d*(?:\.\d+)?[a-zA-Z]")
BRACE = re.compile(r"\{\s*([A-Za-z_$][\w.$-]*|\d+)?(?:[!:][^{}]*)?\s*(?:,[^{}]*)?\}")
PRINTF = re.compile(r"%(?:(\d+)\$)?[-+0,#]*\d*(?:\.\d+)?(?:hh|h|ll|l|q|z|t|j)?([@sdiuoxXfFeEgGcCSaAbB])")
COLON = re.compile(r"(?<![\w:]):([A-Za-z_]\w*)", re.A)  # Laravel: `:name`, `:Name`, `:NAME` are one value; `:nameは` works too
NESTED = re.compile(r"\$t\(\s*([^),{}]+?)\s*[,)]")  # i18next: another text inside this one
ICU_WORD = re.compile(r"\{\s*[\w.-]+\s*,\s*(?:plural|select|selectordinal)\s*,")
TAG = re.compile(r"<(/?)([A-Za-z][\w.:-]*|\d+)((?:\s[^<>]*)?)(/?)>")
STYLE_TAGS = {"b", "i", "em", "strong", "br", "wbr", "u", "small", "span", "p", "sup", "sub", "nobr", "font", "big", "tt", "div", "hr", "li", "ul", "ol", "bdi", "bdo", "mark", "q", "cite"}
VOID = {"br", "hr", "img", "wbr", "input"}


class IcuError(ValueError):
    pass


def icu(text):
    """(argument names with their type, [(argument, plural|select|selectordinal, {selector: text})]).
    Raises IcuError with the reason a formatter would refuse the message."""
    arguments, choices = {}, []

    def message(index, depth, in_plural):
        if depth > 20:
            raise IcuError("nested too deeply")
        while index < len(text):
            char = text[index]
            if char == "'":
                following = text[index + 1:index + 2]
                if following == "'":
                    index += 2
                    continue
                if following in ("{", "}") or (following == "#" and in_plural):
                    end = index + 1
                    while True:
                        end = text.find("'", end)
                        if end < 0:
                            return len(text)  # the quote runs to the end, as ICU reads it
                        if text[end + 1:end + 2] == "'":
                            end += 2
                            continue
                        break
                    index = end + 1
                    continue
            elif char == "{":
                index = argument(index + 1, depth)
                continue
            elif char == "}":
                if not depth:
                    raise IcuError("a closing brace has no opening one")
                return index
            index += 1
        if depth:
            raise IcuError("a brace is never closed")
        return index

    def argument(index, depth):
        head = re.compile(r"\s*([^\s,{}'#]+)\s*([,}])").match(text, index)
        if not head:
            raise IcuError("a brace does not hold a placeholder name")
        name = head.group(1)
        if head.group(2) == "}":
            arguments.setdefault(name, "")
            return head.end()
        kind = re.compile(r"\s*([a-zA-Z]+)\s*([,}])").match(text, head.end())
        if not kind:
            raise IcuError(f"the format of {{{name}}} cannot be read")
        word = kind.group(1)
        arguments[name] = arguments.get(name) or word
        if kind.group(2) == "}":
            return kind.end()
        index = kind.end()
        if word not in ("plural", "select", "selectordinal"):
            level = 1
            while index < len(text) and level:
                level += (text[index] == "{") - (text[index] == "}")
                index += 1
            if level:
                raise IcuError("a brace is never closed")
            return index
        offset = re.compile(r"\s*offset\s*:\s*\d+").match(text, index)
        index, found = offset.end() if offset else index, {}
        while True:
            index = re.compile(r"\s*").match(text, index).end()
            if text[index:index + 1] == "}":
                break
            selector = re.compile(r"(=\d+|[^\s{}'#,]+)\s*\{").match(text, index)
            if not selector:
                raise IcuError(f"the choices of {{{name}, {word}}} cannot be read" if index < len(text) else "a brace is never closed")
            end = message(selector.end(), depth + 1, word != "select")
            found[selector.group(1)] = text[selector.end():end]
            index = end + 1
        if "other" not in found:
            raise IcuError(f"{{{name}, {word}, ...}} has no `other` choice")
        choices.append((name, word, found))
        return index + 1

    message(0, 0, False)
    return arguments, choices


def named(text, families):
    """Names of placeholders such as {{name}}, %{name}, %(name)s, {name}."""
    names = set()
    if "double" in families:
        names |= {m.group(1) for m in DOUBLE.finditer(text)}
    if "double" in families or "{{" in text:
        text = re.sub(r"\{\{.*?\}\}", " ", text, flags=re.S)
    for family, pattern in (("ruby", RUBY), ("python", PYTHON)):
        if family in families:
            names |= {m.group(1) for m in pattern.finditer(text)}
    if "colon" in families:
        names |= {m.group(1).lower() for m in COLON.finditer(text)}
    text = RUBY.sub(" ", text)
    if "brace" in families:
        names |= {m.group(1) or "" for m in BRACE.finditer(text)}
    elif "number" in families:
        names |= {m.group(1) for m in BRACE.finditer(text) if (m.group(1) or "").isdigit()}
    return names


def printf(text, only=""):
    """{position: conversion class}; positions count from 1 when the text does not number them."""
    found, counter = {}, 0
    for match in PRINTF.finditer(text.replace("%%", "  ")):
        if only and match.group(2) not in only:
            continue
        kind = match.group(2)
        group = "text" if kind in "sS" else "object" if kind == "@" else "decimal" if kind in "fFeEgGaA" else "char" if kind in "cC" else "whole"
        if match.group(1):
            position = int(match.group(1))
        else:
            counter += 1
            position = counter
        found[position] = group
    return found


def tags(text):
    """(balanced, Counter of tag names)"""
    names, stack, balanced = Counter(), [], True
    for closing, name, _, alone in TAG.findall(text):
        if closing:
            if stack and stack[-1] == name:
                stack.pop()
            elif name in stack:
                balanced = False
                stack.remove(name)
            elif name not in VOID:
                balanced = False
        else:
            names[name] += 1
            if not alone and name.lower() not in VOID:
                stack.append(name)
    return balanced and not stack, names
