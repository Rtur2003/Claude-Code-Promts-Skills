"""Which names a cell reads and which it sets, in the order in which Python would do it.

Standard library only, Python 3.10 or newer.
"""

import ast


def bound_in(nodes):
    """Names that a list of statements sets in its own scope, without looking into functions and classes."""
    names, queue = set(), list(nodes)
    while queue:
        node = queue.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
            continue
        if isinstance(node, ast.Lambda):
            continue
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            queue += [n for n in ast.walk(node) if isinstance(n, ast.NamedExpr)]
            continue
        names |= own_names(node)
        queue += ast.iter_child_nodes(node)
    return names


def own_names(node):
    if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
        return {node.id}
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return {(a.asname or a.name).split(".")[0] for a in node.names if a.name != "*"}
    if isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
        return {node.name}
    if isinstance(node, ast.MatchMapping) and node.rest:
        return {node.rest}
    return set()


def changed_in_place(tree):
    """{name: line} for `df["x"] = ...`, `df.loc[...] = ...`, `del df["x"]`, and calls with `inplace=True`, at the level of the cell."""
    found, queue = {}, list(tree.body)
    while queue:
        node = queue.pop(0)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        targets = node.targets if isinstance(node, (ast.Assign, ast.Delete)) else [node.target] if isinstance(node, ast.AugAssign) else []
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and any(k.arg == "inplace" and isinstance(k.value, ast.Constant) and k.value.value is True for k in node.keywords):
            targets = [node.func]
        for target in targets:
            inside = target
            while isinstance(inside, (ast.Subscript, ast.Attribute)):
                inside = inside.value
            if inside is not target and isinstance(inside, ast.Name):
                found.setdefault(inside.id, node.lineno)
        queue += ast.iter_child_nodes(node)
    return found


class Names(ast.NodeVisitor):
    """uses: {name: line} read while the cell runs, before the cell sets them.
    maybe: the names in `uses` that are read only on one branch, or when something fails.
    later: {name: line} read inside functions, so only when somebody calls them.
    binds: {name: text of the statement that sets it}."""

    def __init__(self, tree):
        self.uses, self.later, self.binds, self.star, self.guarded = {}, {}, {}, False, set()
        self.maybe, self.scopes, self.in_function, self.tries, self.branch, self.statement = set(), [], 0, 0, 0, None
        for node in tree.body:
            self.top(node)

    def top(self, node):
        self.statement = node
        self.visit(node)

    # ---- reading and setting

    def read(self, name, line):
        if self.tries or any(name in scope for scope in self.scopes):
            return
        if self.in_function:
            self.later.setdefault(name, line)
        elif name not in self.binds:
            if name not in self.uses and self.branch:
                self.maybe.add(name)
            elif not self.branch:
                self.maybe.discard(name)
            self.uses.setdefault(name, line)

    def set(self, name):
        if not self.in_function and not self.scopes:
            self.binds[name] = self.statement

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Load):
            self.read(node.id, node.lineno)
        elif isinstance(node.ctx, ast.Store):
            self.set(node.id)

    def generic_visit(self, node):
        for name in own_names(node):
            self.set(name)
        super().generic_visit(node)

    def visit_ImportFrom(self, node):
        self.star = self.star or any(a.name == "*" for a in node.names)
        self.generic_visit(node)

    # ---- order of evaluation

    def visit_Assign(self, node):
        self.visit(node.value)
        for target in node.targets:
            self.visit(target)

    def visit_AugAssign(self, node):
        if isinstance(node.target, ast.Name):
            self.read(node.target.id, node.lineno)
        self.visit(node.value)
        self.visit(node.target)

    def visit_AnnAssign(self, node):
        if node.value:
            self.visit(node.value)
            self.visit(node.target)

    def visit_NamedExpr(self, node):
        self.visit(node.value)
        self.visit(node.target)

    def loop(self, node, first):
        for part in first:
            self.visit(part)
        if not self.in_function and not self.scopes:
            for name in bound_in(node.body):  # the second round sees what the first one set
                self.set(name)
        self.branches([*node.body, *node.orelse])

    def visit_For(self, node):
        self.loop(node, [node.iter, node.target])

    visit_AsyncFor = visit_For

    def visit_While(self, node):
        self.loop(node, [node.test])

    def branches(self, parts):
        self.branch += 1
        for part in parts:
            self.visit(part)
        self.branch -= 1

    def visit_If(self, node):
        self.visit(node.test)
        self.branches([*node.body, *node.orelse])

    def visit_IfExp(self, node):
        self.visit(node.test)
        self.branches([node.body, node.orelse])

    def visit_BoolOp(self, node):
        self.visit(node.values[0])
        self.branches(node.values[1:])

    def visit_Try(self, node):
        caught = {getattr(t, "id", "") for h in node.handlers for t in (h.type.elts if isinstance(h.type, ast.Tuple) else [h.type]) if t is not None}
        guard = bool(caught & {"NameError", "Exception", "UnboundLocalError"}) or any(h.type is None for h in node.handlers)
        self.tries += guard
        for part in node.body:
            self.visit(part)
        self.tries -= guard
        self.branches([*node.handlers, *node.orelse])
        for part in node.finalbody:
            self.visit(part)

    visit_TryStar = visit_Try

    def visit_Delete(self, node):
        for target in node.targets:
            if not isinstance(target, ast.Name):
                self.visit(target)
            else:
                self.read(target.id, node.lineno)

    # ---- `if "df" in globals()` and exec

    def visit_Compare(self, node):
        if isinstance(node.left, ast.Constant) and isinstance(node.left.value, str) and any(
                isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id in ("globals", "locals", "dir", "vars") for c in node.comparators):
            self.guarded.add(node.left.value)
        self.generic_visit(node)

    def visit_Call(self, node):
        name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else ""
        owner = node.func.value if isinstance(node.func, ast.Attribute) else None
        if name in ("exec", "init_session") or name in ("run_cell", "run_line_magic", "run_cell_magic", "magic", "push", "ex") and isinstance(owner, (ast.Call, ast.Name)) and "ipython" in ast.dump(owner).lower() \
                or name in ("update", "setdefault", "__setitem__") and is_namespace(owner):
            self.star = True
        self.generic_visit(node)

    def visit_Subscript(self, node):
        if isinstance(node.ctx, ast.Store) and is_namespace(node.value):
            self.star = True
        self.generic_visit(node)

    # ---- scopes

    def visit_FunctionDef(self, node):
        args = node.args
        for part in [*node.decorator_list, *args.defaults, *(d for d in args.kw_defaults if d)]:
            self.visit(part)
        self.set(node.name)
        self.function(node, args, node.body, getattr(node, "type_params", ()))

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node):
        for part in [*node.args.defaults, *(d for d in node.args.kw_defaults if d)]:
            self.visit(part)
        self.function(node, node.args, [node.body])

    def function(self, node, args, body, type_params=()):
        names = {a.arg for a in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg] if a} | {p.name for p in type_params}
        shared = {name for part in body for n in ast.walk(part) if isinstance(n, ast.Global) for name in n.names}
        assigned = bound_in(body)
        for name in shared & assigned:
            self.binds.setdefault(name, node)
        self.scopes.append((names | assigned | {"__class__"}) - shared)
        self.in_function += 1
        for part in body:
            self.visit(part)
        self.in_function -= 1
        self.scopes.pop()

    def visit_ClassDef(self, node):
        for part in [*node.decorator_list, *node.bases, *(k.value for k in node.keywords)]:
            self.visit(part)
        self.scopes.append(bound_in(node.body) | {"__qualname__", "__module__", node.name} | {p.name for p in getattr(node, "type_params", ())})
        for part in node.body:
            self.visit(part)
        self.scopes.pop()
        self.set(node.name)

    def comprehension(self, node):
        self.visit(node.generators[0].iter)
        targets = {n.id for g in node.generators for n in ast.walk(g.target) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        for walrus in [n for n in ast.walk(node) if isinstance(n, ast.NamedExpr)]:
            self.set(walrus.target.id)
        self.scopes.append(targets)
        parts = [part for index, g in enumerate(node.generators) for part in ([g.iter] if index else []) + g.ifs]
        self.branches(parts + [getattr(node, part) for part in ("elt", "key", "value") if getattr(node, part, None) is not None])
        self.scopes.pop()

    visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = comprehension


def is_namespace(node):
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("globals", "locals", "vars")
