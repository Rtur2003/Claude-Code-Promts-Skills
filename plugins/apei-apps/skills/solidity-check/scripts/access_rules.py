"""Who may call a function? Looks for a check of the caller in the body, in modifiers, and in helpers of the whole project.

`msg.sender` alone is no check: `owner = msg.sender` and `payable(msg.sender).transfer(...)` name the caller and let everybody in.
What counts is a comparison, a lookup in a condition, or a call such as `_checkRole(role, msg.sender)`.
"""

import re

# Modifiers of well-known packages and of habit that say nothing about the caller
NO_ACCESS = re.compile(r"(?i)^(non_?reentrant\w*|when(not)?paused|not_?paused|un?locked?|lock|locks|no_?reentran\w*|(re)?initializer|onlyInitializing|onlyProxy|onlyDelegated|notDelegated|update\w*|accrue\w*|valid\w*|nonZero\w*|notZero\w*|not_?null|deadline|ensure|payable)$")
# OpenZeppelin (onlyOwner, onlyRole, restricted), Solady (onlyRoles, onlyOwnerOrRoles), Solmate (requiresAuth), and the usual names
ASKS = re.compile(r"(?i)^_?(check(role|owner|can|auth|caller|admin|sender|govern|access|only|permission)\w*|require(auth|owner|role|admin|sender|caller|only|from)\w*|only[a-z]\w*|has(role|any|all|perm|access|auth)\w*|is(auth|owner|admin|allowed|approved|operator|minter|keeper|valid(signature|caller|sender|proof)|manager|governor|trusted|whitelisted)\w*"
                  r"|can[A-Z]?(call|do|perform|set|manage|execute|act)\w*|enforce\w*|authori[sz]e\w*|assert(owner|admin|role|auth|only|caller|sender|permission)\w*|ensure(owner|admin|role|auth|caller)\w*|auth|restricted|requiresAuth|(process|verify)(calldata)?|verifyproof\w*|verify\w*(sig|proof|auth|caller|sender)\w*|validate\w*(sig|proof|auth|caller|sender|owner)\w*)$")
ASKED = re.compile(r"(?i)^_*(check|only|require|ensure|enforce|assert|validate|verify|spend\w*allowance|use\w*allowance|consume)\w*")  # with the caller as an argument
SIGNED = {"ecrecover", "recover", "tryRecover", "isValidSignature", "isValidSignatureNow", "isValidERC1271SignatureNow", "checkSignatures", "checkNSignatures"}
MONEY = {"transferFrom", "safeTransferFrom", "transfer", "safeTransfer", "balanceOf", "allowance", "isContract"}
CONDITIONS = {"require", "assert", "if", "while", "_require"}
HARMLESS = {"address", "payable", "type", "max", "length", "this", "bytes32", "bytes", "bytes4", "string", "uint256", "uint", "msg", "value", "require", "revert", "true", "false", "code", "abi", "keccak256", "encodePacked", "encode"}


class Access:
    def __init__(self, project):
        self.project, self._family, self._checked, self._gated = project, {}, {}, {}

    def family(self, contract):
        """The contract and every base whose source is here, nearest first."""
        if id(contract) not in self._family:
            result, queue = [], [contract]
            while queue:
                current = queue.pop(0)
                if current in result:
                    continue
                result.append(current)
                for name in reversed(current.bases):
                    queue += self.project.by_name.get(name, ())
            self._family[id(contract)] = result
        return self._family[id(contract)]

    def complete(self, contract):
        """The source of every base is here."""
        return all(name in self.project.by_name for name in self.project.ancestors(contract))

    def lookup(self, contract, name, modifier=False):
        """[(contract, function)] with this name in the contract and its bases; the nearest one that has a body. An empty list means that only the name is known."""
        found = [(c, f) for c in self.family(contract) for f in c.functions if f.name == name and (f.kind == "modifier") == modifier]
        bodies = [(c, f) for c, f in found if c.source.text(f.start - 1) == "{"]
        return bodies[:1]

    def stored(self, contract):
        """{name: type} of the state variables, with those of the bases."""
        return {v.name: v.type for c in reversed(self.family(contract)) for v in c.stored()}

    # --- a check of the caller ---------------------------------------------------------------------------------------

    def guarded(self, contract, function):
        return self.checks(contract, contract, function, 0)

    def checks(self, child, contract, function, depth):
        """`child` is the contract that is judged; `contract` is the one that holds the function."""
        key = (id(child), id(function))
        if key not in self._checked:
            self._checked[key] = False  # for a circle of helpers
            self._checked[key] = any(self.modifier_checks(child, name, depth) for name in function.guards()) or self.body_checks(child, contract, function, depth)
        return self._checked[key]

    def modifier_checks(self, child, name, depth):
        found = self.lookup(child, name, True)
        if found:
            return depth < 6 and self.checks(child, *found[0], depth + 1)
        return not NO_ACCESS.match(name) and name not in self.project.by_name  # from a package: its name has to be enough

    def body_checks(self, child, contract, function, depth):
        source, aliases = contract.source, set()
        for i in range(function.start, function.stop):
            token = source.tokens[i]
            if token.kind != "name":
                continue
            word, after = token.text, source.text(i + 1)
            if word == "caller" and after == "(" and source.text(i + 2) == ")":
                return True  # assembly
            span = (i - 2, i) if word == "sender" and source.text(i - 2) == "msg" else (i, i + 2) if word in ("_msgSender", "msgSender", "_msgSenderERC721A") and after == "(" else (i, i) if word in aliases else None
            if span:
                if source.text(span[0] - 1) == "=" and source.text(span[1] + 1) == ";" and source.tokens[span[0] - 2].kind == "name" and source.text(span[0] - 3) in ("address", "payable"):
                    aliases.add(source.text(span[0] - 2))
                elif self.caller_checked(source, function, *span):
                    return True
                continue
            if after != "(" or depth > 5:
                continue
            if word in SIGNED or re.match(r"_?authorize", word):
                return True
            before = source.text(i - 1)
            if before == ".":
                owner = source.text(i - 2)
                if owner == "super":
                    held = [(c, f) for c in self.family(contract)[1:] for f in c.functions if f.name == word and f.kind == "function"]
                    if not held or self.checks(child, *held[0], depth + 1):
                        return True
                elif owner in self.project.by_name:
                    held = [(c, f) for c in self.project.by_name[owner] if c.kind == "library" for f in c.functions if f.name == word]
                    if held and self.checks(held[0][0], *held[0], depth + 1) or not held and ASKS.match(word):
                        return True
                elif ASKS.match(word):
                    return True
            elif before not in ("function", "new", "event", "error", "emit", "revert"):
                held = self.lookup(child, word)
                if held:
                    if self.checks(child, *held[0], depth + 1):
                        return True
                elif ASKS.match(word):
                    return True
        return False

    @staticmethod
    def caller_checked(source, function, first, last):
        """The caller at these tokens is compared, or looked up in a condition that lets only some through."""
        text = source.text
        while text(first - 1) == "(" and text(last + 1) == ")" and text(first - 2) in ("address", "payable", "uint160", "uint256", "bytes32"):
            first, last = first - 2, last + 1
        if text(last + 1) in ("==", "!="):
            other = source.words(last + 2, last + 6)
        elif text(first - 1) in ("==", "!="):
            other = source.words(max(function.start, first - 5), first - 1)
            other = [text(source.open.get(first - 2, first - 2) - 1), *other[-3:]] if text(first - 2) == ")" else other[-3:]
        else:
            other = None
        if other is not None:
            joined = "".join(other)
            return not (joined.startswith(("tx.origin", "address(0")) or joined.endswith(("tx.origin", "address(0)", "(0)")))
        at = first - 1
        while at >= function.start:
            if at in source.open:
                at = source.open[at] - 1
                continue
            if text(at) == "(":
                callee = text(at - 1)
                if callee in MONEY:
                    if callee not in ("balanceOf",):
                        return False
                elif callee in CONDITIONS:
                    begin = at + 1
                    k = at + 1
                    while k < first:
                        if text(k) in ("&&", "||"):
                            begin = k + 1
                        k = source.close[k] + 1 if k in source.close and source.close[k] < first else k + 1
                    refuses = text(begin) == "!"
                    end = source.close.get(at, at)
                    compares = any(text(k) in ("<", ">", "<=", ">=", "==", "!=") for k in range(at, end))
                    if callee == "if":
                        body = end + 2 if text(end + 1) == "{" else end + 1
                        leaves = text(body) in ("revert", "return", "require") or text(body) == "assert"
                        return compares or refuses or not leaves  # `if (seen[msg.sender]) revert` turns some away and lets the rest in
                    return compares or not refuses
                elif ASKS.match(callee) or ASKED.match(callee):
                    return True
            elif text(at) in (";", "}") or text(at) == "{" and text(at - 1) != "call":
                break
            at -= 1
        return text(at + 1) == "bool"

    # --- any other condition -------------------------------------------------------------------------------------------

    def open(self, contract, function):
        """Anybody can call it at any time."""
        return function.is_open and not self.guarded(contract, function) and not self.gated(contract, function)

    def gated(self, contract, function, depth=0):
        """A condition on something that the caller does not choose: only once, only after a date, only while a flag is set."""
        source = contract.source
        for name in function.guards():
            held = self.lookup(contract, name, True)
            if NO_ACCESS.match(name) and "nitializ" not in name:
                continue  # a lock or a pause lets everybody through sooner or later
            if held and depth < 4 and self.gated(*held[0], depth + 1):
                return True
            if not held and re.match(r"(?i)^(re)?initializer$|^onlyInitializing$|^after|^before|^during|^when(?!NotPaused)|^at", name):
                return True
        known = {*function.parameters, *HARMLESS}
        for i in range(function.start, function.stop):  # `(bool ok, ) = to.call(...)` and `uint all = address(this).balance` decide nothing about the caller
            if source.text(i) == "bool" and source.text(i - 1) == "(" or source.text(i + 2) == "=" and source.words(i + 3, i + 9) == ["address", "(", "this", ")", ".", "balance"] \
                    or source.text(i) == "bool" and source.text(i + 2) == "=" and {"send", "call"} & set(source.words(i + 3, i + 12)):
                known.add(source.text(i + 1))
        for i in range(function.start, function.stop):
            if source.text(i) == "assembly":
                return True
            if source.text(i - 1) == "." and source.text(i - 2) == "super" and depth < 4:  # `super.initialize(...)`, where the base has the `initializer`
                held = [(c, f) for c in self.family(contract)[1:] for f in c.functions if f.name == source.text(i) and f.kind == "function"]
                if held and self.gated(*held[0], depth + 1):
                    return True
            if source.text(i + 1) == "(" and source.text(i - 1) not in (".", "new", "emit", "revert", "function") and source.tokens[i].kind == "name" and depth < 4:
                if any(self.gated(c, f, depth + 1) for c, f in self.lookup(contract, source.text(i)) if f is not function):
                    return True
            if source.text(i) in CONDITIONS and source.text(i + 1) == "(":
                end = source.parts(i + 1)[:1] if source.text(i) in ("require", "assert") else [(i + 2, source.close.get(i + 1, i + 1))]
                for start, stop in end:
                    names = [source.tokens[k] for k in range(start, stop) if source.tokens[k].kind == "name" and source.text(k - 1) != "."]
                    if any(t.text not in known for t in names):
                        return True
        return False
