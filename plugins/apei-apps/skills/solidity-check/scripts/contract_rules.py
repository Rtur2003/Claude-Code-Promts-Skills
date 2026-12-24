"""Rules for single contracts. Each one is a pattern with few exceptions; what needs data flow is left to Slither."""

import re

from access_rules import Access
from money_rules import GIVES_POWER, POWER, MoneyRules

BLOCK_VALUES = {"timestamp", "difficulty", "prevrandao", "number", "coinbase"}
RANDOM = re.compile(r"(?i)rand|lotter|winner|roll|dice|lucky|shuffle|draw|seed|raffle|gambl|jackpot")
SETTER = re.compile(r"^(set|update|change|configure|add|remove|enable|disable|toggle|pause|unpause)([A-Z]\w*)?$")
ERC20 = re.compile(r"^I?ERC20\w*$|^IERC20\w*$|^IToken$|^IWETH\d*$")
UPGRADEABLE = re.compile(r"Upgradeable$|^Initializable$|^UUPS")


class Rules(MoneyRules):
    def __init__(self, project, report, pinned):
        self.project, self.report, self.pinned, self.access = project, report, pinned, Access(project)
        self.seen, self.no_limits, self.old_prices = set(), set(), set()

    def add(self, severity, rule, source, line, message):
        if (rule, source.name, line) in self.seen:
            return
        self.seen.add((rule, source.name, line))
        self.report.add(severity, rule, source.name, line, message, allow_in=source.lines)

    def run(self):
        floating, self.old = [], []
        for source in self.project.sources:
            self.pragma(source, floating)
            for contract in source.contracts:
                if contract.kind == "interface":
                    continue
                self.upgradeable(source, contract)
                self.setters(source, contract)
                self.locked_ether(source, contract)
                for function in contract.functions:
                    self.body(source, contract, function)
                    self.money(source, contract, function)
        if self.old:
            source, line, words = self.old[0]
            more = f" and {len(self.old) - 1} more file(s)" if len(self.old) > 1 else ""
            self.add("MEDIUM", "old-compiler", source, line, f"`{words}`{more}: before 0.8.0 numbers wrap around without an error, and nothing here checks for it (no SafeMath, no checked `add` or `sub`). Move to 0.8 or check every calculation.")
        if floating and not self.pinned:
            source, line, words = floating[0]
            more = f" and {len(floating) - 1} more file(s)" if len(floating) > 1 else ""
            self.add("LOW", "floating-pragma", source, line, f"`{words}`{more}: a deployed contract should name one compiler version, so that what was tested is what gets deployed. Pin it here or as `solc` in foundry.toml. In a library that others import, a range is right.")

    def pragma(self, source, floating):
        found = None
        for i, token in enumerate(source.tokens):
            if token.text == "pragma" and source.text(i + 1) == "solidity":
                end = i
                while end < len(source.tokens) and source.text(end) != ";":
                    end += 1
                found = (token.line, source.raw[token.start:source.tokens[min(end, len(source.tokens) - 1)].start].strip())
                break
        deployable = any(c.kind == "contract" for c in source.contracts)
        if not found:
            if deployable:
                self.add("LOW", "floating-pragma", source, 1, "The file has no `pragma solidity`, so any compiler version is accepted.")
            return
        line, words = found
        version = re.sub(r"^pragma\s+solidity\s*", "", words)
        numbers = [tuple(map(int, m)) for m in re.findall(r"(\d+)\.(\d+)\.(\d+)", version)]
        if deployable and re.search(r"[\^~>*x]", version):
            floating.append((source, line, words))
        if deployable and numbers and max(numbers) < (0, 8, 0) and not re.search(r">", version) or deployable and version.startswith("^") and numbers and numbers[0][:2] < (0, 8):
            if not re.search(r"SafeMath|\bfunction\s+_?(add|sub|mul|safeAdd|safeSub|safeMul)\d*\s*\(", source.raw):
                self.old.append((source, line, words))
        if version.startswith(">=") and "<" not in version or numbers and max(numbers) >= (0, 9, 0) and "<" not in version:
            for contract in source.contracts:
                for function in contract.functions:
                    if function.kind == "modifier" and {"virtual", "override"} & set(function.head):
                        self.add("LOW", "removed-in-0-9", source, function.line, "Solidity 0.9.0 (8 December 2026) has no `virtual` or `override` modifiers any more, and the pragma allows it. Move the check into a virtual function, or limit the pragma to `<0.9.0`.")
                        return

    # --- one function --------------------------------------------------------------------------------------------------

    def body(self, source, contract, function):
        words = source.words(function.start, function.stop)
        random_name = RANDOM.search(function.name)
        i = function.start
        while i < function.stop:
            token = source.tokens[i]
            word, after = token.text, source.text(i + 1)
            if word == "assembly" and token.kind == "name":
                while i < function.stop and source.text(i) != "{":
                    i += 1
                i = source.close.get(i, i) + 1
                continue
            if token.kind == "name":
                if word == "tx" and after == "." and source.text(i + 2) == "origin":
                    self.origin(source, i)
                elif word in ("call", "delegatecall", "send", "staticcall") and source.text(i - 1) == "." and (after in ("(", "{") or after == "." and source.text(i + 2) in ("value", "gas")):
                    self.low_level(source, contract, function, i, word)
                elif word in ("selfdestruct", "suicide") and after == "(":
                    guarded = not self.open_to_all(contract, function)
                    self.add("MEDIUM" if guarded or not function.is_open else "HIGH", "selfdestruct", source, token.line,
                             ("Anyone can call this and take the balance. " if not guarded and function.is_open else "") + "Since the Cancun upgrade `selfdestruct` only sends the ether away; the code and the storage stay, except in the transaction that created the contract. "
                             "Send the ether with a call instead, and switch the contract off with a flag.")
                elif word == "keccak256" and after == "(" and self.reads_block(source, i + 2, source.close.get(i + 1, i)):
                    numeric = source.text(i - 1) == "(" and re.match(r"uint\d*$", source.text(i - 2)) or "%" in source.words(source.close.get(i + 1, i), min(source.close.get(i + 1, i) + 6, function.stop))
                    if numeric or random_name:
                        self.add("HIGH" if (random_name or RANDOM.search(" ".join(w for w in words if w != "prevrandao"))) and not function.is_view else "MEDIUM", "weak-randomness", source, token.line, "This number comes from block values, which the block builder knows or chooses, and which another contract can compute in the same transaction. "
                                 "For anything of value use a VRF, or commit and reveal.")
                elif word in ("transfer", "transferFrom") and source.text(i - 1) == "." and after == "(":
                    self.token_transfer(source, contract, function, i, word)
                elif word == "for" and after == "(":
                    self.loop(source, contract, function, i)
            i += 1

    @staticmethod
    def reads_block(source, start, stop):
        return any(source.text(k) == "block" and source.text(k + 1) == "." and source.text(k + 2) in BLOCK_VALUES or source.text(k) == "blockhash" for k in range(start, stop))

    def origin(self, source, i):
        around = [source.text(i - 1), source.text(i + 3)]
        if not {"==", "!="} & set(around):
            return
        other = source.words(i + 4, i + 7) if source.text(i + 3) in ("==", "!=") else source.words(i - 4, i - 1)
        if "sender" in other or "_msgSender" in other:
            self.add("MEDIUM", "tx-origin", source, source.tokens[i].line, "`msg.sender == tx.origin` no longer means that the caller is a plain account: since EIP-7702 such an account can run code. It also locks out smart wallets. If it guards against reentrancy or flash loans, use a real guard.")
        elif other and "0" not in other[:3]:
            head = i
            while head > 0 and source.text(head) not in (";", "{", "}") and not (source.text(head) == "if" and source.text(head + 1) == "("):
                head -= 1
            body = source.close.get(head + 1, head) + 1
            decides = source.text(head) != "if" or source.text(body + (source.text(body) == "{")) in ("revert", "return", "require")
            self.add("HIGH" if decides else "MEDIUM", "tx-origin", source, source.tokens[i].line, "`tx.origin` is the account that started the transaction, not the caller. If the owner touches a malicious contract, that contract passes this check. Compare `msg.sender`.")

    def statement(self, source, function, i):
        """The first token of the statement that holds position i."""
        at = i
        while at > function.start and source.text(at - 1) not in (";", "{", "}"):
            at = source.open.get(at - 1, at - 1)
        return at

    def low_level(self, source, contract, function, i, word):
        at = i + 1
        if source.text(at) == "{":
            at = source.close.get(at, at) + 1
        while source.text(at) == "." and source.text(at + 1) in ("value", "gas"):  # before 0.7: a.call.value(x).gas(y)(data)
            at = source.close.get(at + 2, at + 2) + 1
        if source.text(at) != "(":
            return
        end = source.close.get(at, at)
        if word == "send" and len(source.parts(at)) != 1:
            return
        line = source.tokens[i].line
        receiver = source.text(i - 2)
        if word == "delegatecall" and receiver in function.parameters and function.is_open and contract.kind != "library" and self.open_to_all(contract, function) \
                and source.text(self.statement(source, function, function.stop - 1)) != "revert":  # EntryPoint.delegateAndRevert: nothing of it stays
            self.add("HIGH", "open-delegatecall", source, line, f"Anyone can name the contract (`{receiver}`) whose code runs here with this contract's storage and balance. Fix the target, or keep a list that only the owner changes.")
        first = self.statement(source, function, i)
        before = source.words(first, i)
        if source.text(end + 1) == ";" and not {"=", "return", "require", "assert", "if"} & set(before) and source.open.get(end) is not None and self.top_level(source, first, i):
            said = re.search(r"(?i)not revert|ignor|on purpose|intentional|deliberate|best.effort|may fail|can fail", "\n".join(source.lines[max(0, line - 4):line]))  # the author thought about it
            self.add("HIGH" if word != "staticcall" and not said else "LOW" if said else "MEDIUM", "unchecked-call", source, line, f"The result of `.{word}` is thrown away, so the contract goes on as if the call had worked. Check it: `(bool ok, ) = target.call(...); require(ok);`")
        elif "=" in before and before[:2] == ["(", "bool"] and before[2:3] and re.match(r"\w", before[2]):
            flag = before[2]
            rest = [source.tokens[k] for k in range(end, function.stop)]
            if not any(t.text == flag for t in rest) and flag not in " ".join(function.head):
                self.add("HIGH", "unchecked-call", source, line, f"`{flag}` is stored and never looked at, so the contract goes on when the call fails. Add `require({flag})`.")
        elif "=" in before and before[:2] == ["(", ","]:
            self.add("MEDIUM", "unchecked-call", source, line, f"The success value of `.{word}` is left out, so a failed call is not noticed.")

    @staticmethod
    def top_level(source, first, i):
        """The call is the statement itself and no argument of another call."""
        at = first
        while at < i:
            if source.text(at) in ("(", "[") and source.close.get(at, at) > i:
                return False
            at = source.close.get(at, at) + 1
        return True

    def token_transfer(self, source, contract, function, i, word):
        count = len(source.parts(i + 1))
        if count != (2 if word == "transfer" else 3) or source.text(source.close.get(i + 1, i) + 1) != ";":
            return
        first = self.statement(source, function, i)
        if {"=", "return", "require", "assert", "if"} & set(source.words(first, i)) or not self.top_level(source, first, i):
            return
        kind = self.type_of(source, contract, function, i - 2)
        if kind and ERC20.match(kind):
            self.add("MEDIUM", "unsafe-erc20", source, source.tokens[i].line, f"The result of `{word}` is not checked. Some tokens return false instead of reverting, and the contract then books a payment that did not happen. Use `SafeERC20`: `token.safe{word[0].upper() + word[1:]}(...)`.")

    def type_of(self, source, contract, function, at):
        """The declared type of the expression that ends at `at`: IERC20(x), a parameter, a local, or a state variable."""
        if source.text(at) == ")":
            return source.text(source.open.get(at, 0) - 1)
        name = source.text(at)
        if source.text(at - 1) == ".":
            return None
        if name in function.parameters:
            return function.parameters[name]
        for k in range(function.start, at):
            if source.text(k) == name and source.tokens[k - 1].kind == "name" and source.text(k + 1) in ("=", ";"):
                return source.text(k - 1)
        return next((v.type for v in contract.variables if v.name == name), None)

    def loop(self, source, contract, function, i):
        head = source.words(i + 1, source.close.get(i + 1, i))
        arrays = {v.name for v in contract.stored() if v.type.endswith("[]")}
        name = next((head[k] for k in range(len(head) - 2) if head[k + 1:k + 3] == [".", "length"] and head[k] in arrays and (k == 0 or head[k - 1] != ".")), None)
        if not name or function.is_view or not function.is_open and function.kind != "function":
            return
        for other in contract.functions:
            pushes = any(source.text(k) == name and source.words(k + 1, k + 3) == [".", "push"] for k in range(other.start, other.stop))
            if pushes and other.is_open and not self.protected(source, contract, other):
                body = source.words(i, source.close.get(source.close.get(i + 1, i) + 1, i))
                if "break" not in body:
                    self.add("MEDIUM", "unbounded-loop", source, source.tokens[i].line, f"This loop runs over `{name}`, which anyone can make longer through `{other.name}`. Once it needs more gas than a block has, `{function.name}` can never run again. Let users claim one by one, or work in pages.")
                return

    # --- access ----------------------------------------------------------------------------------------------------------

    def protected(self, source, contract, function):
        return self.access.guarded(contract, function)

    def setters(self, source, contract):
        if contract.kind == "library":
            return
        stored = {v.name: v.type for v in contract.stored()}
        siblings, bare, zero = 0, [], []
        for function in contract.functions:
            if function.kind != "function" or not function.is_open or function.is_view or function.start >= function.stop:
                continue
            writes = [k for k in range(function.start, function.stop) if source.text(k) in stored and source.text(k + 1) == "=" and source.text(k - 1) in ("{", ";", "}", ")")]
            safe = self.protected(source, contract, function)
            if SETTER.match(function.name):
                siblings += safe
                if writes and not (POWER.match(source.text(writes[0])) and stored[source.text(writes[0])] == "address") and self.open_to_all(contract, function):
                    bare.append((function, source.text(writes[0])))
            for k in writes:
                value = source.text(k + 2)
                if function.parameters.get(value) == "address" and source.text(k + 3) == ";" and source.words(function.start, function.stop).count(value) == 1 and safe:
                    zero.append((source.tokens[k].line, source.text(k)))
        for function, name in bare:
            self.add("MEDIUM" if siblings else "LOW", "setter-without-access", source, function.line, f"Anyone can change `{name}` through `{function.name}`" + (f"; {siblings} other setter(s) of `{contract.name}` check the caller." if siblings else ".")
                     + " Add the access check, or write down why this is open.")
        if zero:
            line, name = zero[0]
            more = f" and {len(zero) - 1} more" if len(zero) > 1 else ""
            self.add("LOW", "zero-address", source, line, f"`{name}`{more} can be set to the zero address by mistake. For an owner or a fee receiver that cannot be undone: check it, or use a two-step change.")

    def sets_up(self, source, contract, function):
        """The body changes the contract itself. One that only calls another contract is protected there, or not at all."""
        stored = self.access.stored(contract)
        return any(source.text(k) in stored and source.text(k + 1) in ("=", "[", ".") or re.match(r"__\w+_init\w*$", source.text(k)) or source.text(k) in GIVES_POWER for k in range(function.start, function.stop))

    def upgradeable(self, source, contract):
        names = self.project.ancestors(contract)
        if contract.kind != "contract" or not any(UPGRADEABLE.search(n) for n in names):
            return
        for function in contract.functions:
            body = source.words(function.start, function.stop)
            if function.name == "_authorizeUpgrade" and not self.protected(source, contract, function) and not {"require", "revert"} & set(body) and function.stop >= function.start and "(" not in body:
                self.add("HIGH", "open-upgrade", source, function.line, "`_authorizeUpgrade` checks nothing, so anyone can replace the code of the proxy and take everything in it. Add `onlyOwner` or a role.")
            if function.name in ("initialize", "init") and function.is_open and not function.is_view and self.sets_up(source, contract, function) and not re.search(r"(?i)initializ", " ".join(function.guards())) and function.start < function.stop and "_checkInitializing" not in body and self.open_to_all(contract, function):
                self.add("HIGH", "open-initializer", source, function.line, f"`{function.name}` has no `initializer` modifier, so anyone can call it again and become the owner.")
        starts = [f for f in contract.functions if f.kind == "function" and any(g == "initializer" for g in f.guards())]
        maker = next((f for f in contract.functions if f.kind == "constructor"), None)
        locked = maker and ("_disableInitializers" in source.words(maker.start, maker.stop) or "initializer" in maker.head)
        inherited = any(any(f.kind == "constructor" and "_disableInitializers" in b.source.words(f.start, f.stop) for f in b.functions) for n in names for b in self.project.by_name.get(n, ()))
        if starts and not locked and not inherited:
            self.add("MEDIUM", "implementation-not-locked", source, starts[0].line, f"The implementation contract behind the proxy can be initialized by anyone. Add `constructor() {{ _disableInitializers(); }}` to `{contract.name}`.")
