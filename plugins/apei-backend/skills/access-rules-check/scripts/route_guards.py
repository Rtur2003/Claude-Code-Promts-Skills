"""Finds a route without the authentication guard that most routes in the same file have.

It never says that a route is protected or open. It compares siblings: when others in the file carry a
guard and one does not, somebody should look. Python is read with ast, JavaScript through a tokenizer.
"""

import ast
import re

from lexcode import LANGUAGES, closing, split, tokenize

SUFFIXES = {".py", ".js", ".ts", ".mjs", ".cjs", ".mts", ".cts", ".tsx", ".jsx"}
VERBS = ("get", "post", "put", "patch", "delete", "all")
GUARD = re.compile(r"(?:^|_)(?:login|auth|authed|authenticated?|authentication|authoriz\w*|authoris\w*|jwt|permissions?|admin|superuser|staff|token|session|signed_?in|protected?|protect|verify|"
                   r"verified|require[sd]?|ensure|guard|acl|rbac|scopes?|roles?|current_?(?:active_?)?user|principal|identity|api_?key|bearer|clerk|passport)(?:_|$)", re.I)
NOT_GUARD = re.compile(r"csrf|(?:db|database|read|write|sql|async|get|create|new|redis|http|aio)_?\w*session|require_(?:http_methods|get|post|safe|json|params|body|fields)|validat|parse|schema|rate|limit|upload|token_?(?:count|limit|usage)|optional", re.I)
OPEN = re.compile(r"log_?in|log_?out|sign_?(?:in|up|out)|regist|auth|oauth|callback|webhook|hook|health|status|ping|ready|live|metrics|public|forgot|reset|verify|confirm|password|csrf|token|refresh|"
                  r"robots|sitemap|favicon|well-known|docs|openapi|swagger|version|static|assets|error|not_?found|404|index|home|about|terms|privacy|invite|unsubscribe|embed|share|track|captcha|session", re.I)
BODY_GUARD = re.compile(r"\b(?:getServerSession|getSession|getUser|getAuth|currentUser|requireAuth|requireUser|requireAdmin|requireSession|verifySession|verifyToken|verifyJwt|validateRequest|withAuth|checkAuth|"
                        r"isAuthenticated|assertAuth\w*|authenticate|authorize|jwtVerify|auth|protect|CRON_SECRET|ensure[A-Z]\w*|require[A-Z]\w*(?:User|Auth|Session|Role|Permission|Admin|Member|Access))\b")


INSIDE = "check of who is calling"


def snake(name):
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()


def is_guard(name):
    word = snake(name)
    return bool(GUARD.search(word)) and not NOT_GUARD.search(word)


class Route:
    def __init__(self, label, line, writes, guard):
        self.label, self.line, self.writes, self.guard = label, line, writes, guard


def unguarded(name, text, report):
    """[(severity, line, message)] for routes that lack the guard most siblings have. For each bare route there must
    be two guarded ones when it writes. When it reads, five make it MEDIUM and three LOW, because a file often mixes
    open and closed reads. In a Next.js route file one guarded sibling is enough."""
    if name.endswith(".py"):
        if not re.search(r"\broute\b|\brouter\b|\bapp\.(?:get|post|put|patch|delete)|\brequest\b", text) or not re.search(r"login_required|permission|auth|Depends|current_user|token", text, re.I):
            return []
        try:
            routes = python_routes(ast.parse(text), name)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            return []
    else:
        if not re.search(r"\.\s*(?:get|post|put|patch|delete)\s*\(|export\s+(?:async\s+)?(?:function|const)\s+(?:GET|POST|PUT|PATCH|DELETE)\b", text) or len(text) > 1_000_000:
            return []
        routes = script_routes(tokenize(text, LANGUAGES["." + name.rsplit(".", 1)[-1]]), name)
    guarded = [r for r in routes if r.guard]
    bare = [r for r in routes if not r.guard and not OPEN.search(r.label)]
    nextjs = next_handlers(name)
    if not bare or len(guarded) < (1 if nextjs else 3):
        return []
    usual = max(sorted({r.guard for r in guarded}), key=[r.guard for r in guarded].count)
    result = []
    for route in bare:
        ratio = len(guarded) / len(bare)
        severity = "MEDIUM" if ratio >= (1 if nextjs else 2 if route.writes else 5) else "LOW" if ratio >= 3 else ""
        if severity and (route.writes or not nextjs):
            result.append((severity, route.line, f"{route.label} has no {usual}, which {len(guarded)} of {len(guarded) + len(bare)} comparable routes in this file have. "
                           "If it is meant to be open, say so with a comment; otherwise add the guard."))
    return result


def next_handlers(name):
    return bool(re.search(r"(?:^|/)route\.(?:ts|js|tsx|jsx)$", name))


# ---------------------------------------------------------------- Python

def dotted(node):
    parts = []
    node = node.func if isinstance(node, ast.Call) else node
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def guard_in(node):
    """The name of a guard inside Depends(...), a decorator, or a parameter annotation."""
    for item in ast.walk(node):
        if isinstance(item, ast.Call) and dotted(item).split(".")[-1] in ("Depends", "Security") and item.args:
            inner = dotted(item.args[0]).split(".")[-1]
            if is_guard(inner):
                return inner
    return ""


def python_routes(tree, name):
    routes, groups = [], {}
    for node in tree.body:  # router = APIRouter(dependencies=[Depends(auth)])
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and isinstance(node.targets[0], ast.Name):
            found = next((guard_in(k.value) for k in node.value.keywords if k.arg == "dependencies" and guard_in(k.value)), "")
            if found:
                groups[node.targets[0].id] = found
    if re.search(r"@\w+\.before_request", "") or any(isinstance(n, ast.FunctionDef) and any(dotted(d).endswith("before_request") for d in n.decorator_list) for n in tree.body):
        return []  # one hook covers all routes of the blueprint
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        route = guard = ""
        writes = False
        for decorator in node.decorator_list:
            label = dotted(decorator)
            owner, _, method = label.rpartition(".")
            if method in ("route", *VERBS) and owner and isinstance(decorator, ast.Call):
                path = decorator.args[0].value if decorator.args and isinstance(decorator.args[0], ast.Constant) else ""
                methods = next(([str(getattr(e, "value", "")).upper() for e in k.value.elts] for k in decorator.keywords if k.arg == "methods" and isinstance(k.value, (ast.List, ast.Tuple))), [])
                writes = writes or method in ("post", "put", "patch", "delete") or bool({"POST", "PUT", "PATCH", "DELETE"} & set(methods))
                route = f"{'/'.join(methods) or method.upper().replace('ROUTE', 'GET')} {path or node.name}"
                guard = guard or groups.get(owner, "") or next((guard_in(k.value) for k in decorator.keywords if k.arg == "dependencies" and guard_in(k.value)), "")
            elif label.split(".")[-1] == "api_view":
                route = route or f"view {node.name}"
                writes = writes or bool({"POST", "PUT", "PATCH", "DELETE"} & {getattr(e, "value", "") for e in ast.walk(decorator) if isinstance(e, ast.Constant)})
            elif is_guard(label.split(".")[-1]):
                guard = guard or label.split(".")[-1]
        if not route and name.endswith("views.py") and node.args.args and node.args.args[0].arg == "request" and not node.name.startswith("_"):
            route = f"view {node.name}"
            writes = any(isinstance(n, ast.Attribute) and n.attr == "POST" for n in ast.walk(node))
        if not route:
            continue
        for argument in [*node.args.args, *node.args.kwonlyargs]:
            kind = dotted(argument.annotation).split(".")[-1] if isinstance(argument.annotation, (ast.Name, ast.Attribute)) else ""
            if re.fullmatch(r"auth(?:_?\w+)?|(?:current|verified|admin)_\w*user|principal|identity", argument.arg):
                guard = guard or argument.arg
            guard = guard or (guard_in(argument.annotation) if argument.annotation else "") or (kind if re.search(r"Current\w*(?:User|Account|Member)|Auth|Admin|Principal", kind) else "")
        for default in [*node.args.defaults, *[d for d in node.args.kw_defaults if d]]:
            guard = guard or guard_in(default)
        if not guard:  # a check in the body counts as a guard
            for item in ast.walk(node):
                if isinstance(item, ast.Constant) and item.value in (401, 403) and not isinstance(item.value, bool) or isinstance(item, ast.Attribute) and re.match(r"HTTP_40[13]", item.attr):
                    guard = INSIDE
                    break
                if isinstance(item, ast.Attribute) and item.attr in ("is_authenticated", "is_staff", "is_superuser", "has_perm") or \
                   isinstance(item, ast.Call) and is_guard(dotted(item).split(".")[-1]) and not re.search(r"set|create|generate|refresh|delete", dotted(item).split(".")[-1]):
                    guard = INSIDE
                    break
        routes.append(Route(f"{route} ({node.name})" if node.name not in route else route, node.lineno, writes, guard))
    return routes


# ---------------------------------------------------------------- JavaScript

def script_routes(tokens, name):
    if next_handlers(name):
        return next_routes(tokens)
    routes, blanket = [], {}
    for index in range(len(tokens) - 3):
        owner, dot, method, opened = tokens[index:index + 4]
        if owner.kind != "id" or dot.text != "." or method.kind != "id" or opened.text != "(" or index and tokens[index - 1].text == ".":
            continue
        if not re.search(r"^(?:app|api|server|fastify|router|route|routes|r)$|[Rr]outer$|[Aa]pp$|Routes$", owner.text):
            continue
        end = closing(tokens, index + 3)
        args = split(tokens[index + 4:end])
        if method.text in ("use", "addHook", "onBeforeHandle", "guard") and args:
            scoped = len(args) > 1 and args[0] and args[0][0].kind == "str" and args[0][0].text not in ("*", "/", "/*")
            guard = "" if scoped else next((n for a in args for n in [name_of(a)] if n and is_guard(n)), "")
            if guard:
                blanket[owner.text] = guard
            continue
        if method.text not in VERBS or len(args) < 2 or not args[0] or args[0][0].kind != "str" or not args[0][0].text.startswith(("/", "*")):
            continue
        guard = blanket.get(owner.text, "")
        for argument in args[1:-1]:
            for part in split(argument[1:-1]) if argument and argument[0].text == "[" else [argument]:
                label = name_of(part)
                if label and is_guard(label):
                    guard = guard or label
                elif part and part[0].text == "{":  # Fastify options: preHandler, onRequest
                    guard = guard or next((t.text for t in part if t.kind == "id" and t.text not in ("preHandler", "schema", "config") and is_guard(t.text)), "")
        handler = args[-1]
        if not guard and len(handler) > 1:
            guard = next((f"{t.text}" for i, t in enumerate(handler) if t.kind == "id" and (BODY_GUARD.fullmatch(t.text) and i + 1 < len(handler) and handler[i + 1].text == "(")), "")
            if not guard and any(refuses(t) for t in handler):
                guard = INSIDE
            if not guard and any(t.text in ("user", "session", "userId", "auth") and i > 1 and handler[i - 2].text in ("req", "request", "c", "ctx") for i, t in enumerate(handler)):
                guard = INSIDE
            if not guard and len(args) == 2 and name_of(handler) and handler[-1].text == ")" and is_guard(handler[0].text):
                guard = handler[0].text  # router.get("/x", withAuth(handler))
        routes.append(Route(f"{method.text.upper()} {args[0][0].text}", owner.line, method.text in ("post", "put", "patch", "delete"), guard))
    return routes


def name_of(tokens):
    """The last name of `auth`, `mw.requireAuth`, `requireRole("admin")`, or `passport.authenticate(...)`."""
    label = ""
    for token in tokens:
        if token.kind == "id":
            label = token.text if token.text not in ("await", "async") else label
        elif token.text not in (".", "?."):
            break
    return "" if label in ("function",) else label


def refuses(token):
    """401, 403, unauthorized(), forbidden(): the handler decides about access itself."""
    return token.kind == "num" and token.text in ("401", "403") or token.kind == "id" and bool(re.search(r"unauthori[sz]ed|forbidden", token.text, re.I))


def body_guard(tokens, index):
    """Is this call a guard? getUser(id) reads a record; getUser() and supabase.auth.getUser(token) read the caller."""
    name = tokens[index].text
    if name in ("getUser", "getSession"):
        return tokens[index + 1:index + 3][-1].text == ")" or index > 1 and tokens[index - 2].text == "auth"
    return bool(BODY_GUARD.fullmatch(name) or re.match(r"with\w*(?:Auth|Session|User|Workspace|Admin)", name)
                or re.match(r"(?:require|verify|check|ensure|assert|validate|is)[A-Z_]", name) and is_guard(name))


def next_routes(tokens):
    routes = []
    for index, token in enumerate(tokens):
        if token.text != "export":
            continue
        words = [t.text for t in tokens[index + 1:index + 5]]
        method = next((w for w in words[1:3] if w in ("GET", "POST", "PUT", "PATCH", "DELETE")), "")
        if not method or words[0] not in ("async", "function", "const"):
            continue
        stop = next((n for n in range(index + 1, len(tokens)) if tokens[n].text == "export"), len(tokens))
        body = tokens[index:stop]
        guard = next((t.text for i, t in enumerate(body) if t.kind == "id" and i + 1 < len(body) and body[i + 1].text in ("(", "<") and body_guard(body, i)), "")
        if not guard and any(refuses(t) or t.text in ("CRON_SECRET", "authorization", "getUser") or t.kind == "str" and t.text.lower() == "authorization" for t in body):
            guard = INSIDE
        if method in {r.label for r in routes}:
            continue
        routes.append(Route(method, token.line, method != "GET", guard))
    return routes
