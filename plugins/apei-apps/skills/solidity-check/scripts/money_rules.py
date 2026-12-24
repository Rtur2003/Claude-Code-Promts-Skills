"""Rules about who gets the money: open owner functions, reentrancy, other people's allowances, open minting, prices, and trades without a limit."""

import re

from access_rules import MONEY  # noqa: F401  (one list of transfer names)

POWER = re.compile(r"^_?(s_|m_)?(owner|admin|governor|governance|gov|dao|minter|controller|implementation|impl|logic|masterCopy|proxyAdmin|timelock|multisig|guardian|keeper|operator|upgrader|beacon|authority|creator)$", re.I)
POWER_LIST = re.compile(r"^_?(is_?)?(owner|admin|minter|ward|authori[sz]ed|governor|superuser)s?$", re.I)
GIVES_POWER = {"_transferOwnership", "_setOwner", "_initializeOwner", "_upgradeTo", "_upgradeToAndCall", "_setImplementation", "_changeAdmin", "_setAdmin", "_grantRole", "_setupRole", "_grantRoles", "_setRole"}
SENDS_ETHER = {"sendValue", "safeTransferETH", "safeSendETH", "forceSafeTransferETH", "functionCallWithValue"}
LOCK = re.compile(r"(?i)re_?entran|^lock|^un?lock|locked$|mutex|entered|^guard")
SWAPS = {"swapExactTokensForTokens": 1, "swapExactTokensForETH": 1, "swapExactETHForTokens": 0, "swapExactTokensForTokensSupportingFeeOnTransferTokens": 1,
         "swapExactETHForTokensSupportingFeeOnTransferTokens": 0, "swapExactTokensForETHSupportingFeeOnTransferTokens": 1}
SENDERS = {"transfer", "send", "call", "delegatecall", "callcode", "selfdestruct", "suicide", *SENDS_ETHER}
SAMPLE = re.compile(r"(?i)mock|test|faucet|demo|sample|example|dummy|fake")
PLAIN_LIBRARIES = {"SafeMath", "SafeERC20", "Strings", "Counters", "EnumerableSet", "EnumerableMap", "Math", "SignedMath", "SafeCast", "ECDSA", "MerkleProof", "SafeTransferLib"}
# Code that runs inside another contract: the ether that comes in belongs to the caller.
BORROWED_NAME = re.compile(r"(?:Facet|Module|Delegate[cC]all\w*|Delegatee?)(?:V?\d+)?$|^(?:Facet|Module|Delegatecall)")
BORROWED_WORDS = re.compile(r"(?i)\bdelegate[- ]?call(?:ed|s|ing)?\b|\bfacet\b|\bdiamond\b|\bmodule (?:of|for)\b|\b(?:is|as) an? \w* ?module\b")
NOT_BORROWED = re.compile(r"(?i)\b(?:not|never|no|without|cannot|prevents?|forbids?|disallows?)\b(?!\s+be\s+(?:called|used|run)\s+directly)[^.;,]{0,40}$")
WRITES = ("=", "+=", "-=", "++", "--")


class MoneyRules:
    """Mixed into Rules, which gives `add`, `access`, `project`, and `statement`."""

    def money(self, source, contract, function):
        if function.kind == "modifier" or function.start >= function.stop:
            return
        ether = list(self.ether(source, function))
        stored = self.access.stored(contract)
        if function.is_open and not function.is_view and function.kind != "constructor" and contract.kind != "library":
            self.power(source, contract, function, stored)
            self.whole_balance(source, contract, function, ether)
            self.other_allowance(source, contract, function)
            self.supply(source, contract, function)
        if contract.kind != "library":
            self.reentrancy(source, contract, function, ether, stored)
        self.values(source, contract, function)

    def open_to_all(self, contract, function):
        return self.access.open(contract, function)

    # --- taking the contract ---------------------------------------------------------------------------------------------

    def power(self, source, contract, function, stored):
        """An open function that sets the owner, the admin, or the implementation to the caller or to a parameter."""
        chosen = {*function.parameters, "msg", "_msgSender"}
        for i in range(function.start, function.stop):
            word, name = source.text(i), None
            if word in stored and POWER.match(word) and word not in function.parameters and source.text(i + 1) == "=" and source.text(i - 1) in ("{", ";", "}", ")"):
                value = [w for w in source.words(i + 2, i + 7) if w not in ("payable", "address", "(")]
                if value[:1] and value[0] in chosen and (value[0] != "msg" or value[2:3] == ["sender"]) and stored[word] in ("address", "address payable") or stored[word][:1].isupper() and value[:1] and value[0] in function.parameters:
                    name = word
            elif word in GIVES_POWER and source.text(i + 1) == "(" and source.text(i - 1) in ("{", ";", "}", ")"):
                inside = set(source.words(i + 2, source.close.get(i + 1, i)))
                helper = self.access.lookup(contract, word)
                if inside & chosen and word != function.name and not any(self.access.guarded(c, f) or self.access.gated(c, f) for c, f in helper):
                    name = word
            elif word in stored and stored[word].startswith("mapping") and POWER_LIST.match(word) and source.text(i + 1) == "[" and source.text(i - 1) in ("{", ";", "}", ")"):
                end = source.close.get(i + 1, i)
                if source.text(end + 1) == "=" and source.text(end + 2) not in ("false", "0") and source.words(i + 2, end) in ([p] for p in (*function.parameters, "_msgSender")) or source.words(i + 2, end + 3) == ["msg", ".", "sender", "]", "=", "true"]:
                    name = word
            if not name or not self.open_to_all(contract, function):
                continue
            if re.match(r"(?i)^_*init", function.name) or function.name in ("setup", "setUp"):
                self.add("HIGH", "open-initializer", source, function.line, f"Anyone can call `{function.name}` again and become the owner: it sets `{name}`, and nothing makes sure that it runs only once. Add the `initializer` modifier, or set the value in the constructor.")
            else:
                old = re.sub(r"\W", "", function.name).lower() != contract.name.lower() and any(f.kind == "constructor" for f in contract.functions)
                hint = "" if old or not self.is_old(source) else " If this was meant to be the constructor, the name has to be that of the contract."
                self.add("HIGH", "setter-without-access", source, source.tokens[i].line, f"Anyone can take over the contract: `{function.name}` sets `{name}` and nothing checks who calls it. Add `onlyOwner` or a role.{hint}")
            return

    @staticmethod
    def is_old(source):
        return bool(re.search(r"pragma\s+solidity\s*[\^=>]*\s*0\.4\.", source.raw))

    def ether(self, source, function):
        """(position, first token of the receiver, tokens of the amount) of each place that sends ether with enough gas to call back, or with transfer and send."""
        text = source.text
        for i in range(function.start, function.stop):
            word = text(i)
            if word == "call" and text(i - 1) == ".":
                if text(i + 1) == "{":
                    parts = [source.words(*p) for p in source.parts(i + 1)]
                    value = next((p[2:] for p in parts if p[:2] == ["value", ":"]), None)
                    if value is not None and not any(p[:1] == ["gas"] for p in parts):
                        yield i, self.receiver(source, i - 2), value, True
                elif text(i + 1) == "." and text(i + 2) == "value" and text(i + 3) == "(" and text(source.close.get(i + 3, i) + 1) != ".":
                    yield i, self.receiver(source, i - 2), source.words(i + 4, source.close.get(i + 3, i)), True
            elif word in ("transfer", "send") and text(i - 1) == "." and text(i + 1) == "(" and len(source.parts(i + 1)) == 1:
                yield i, self.receiver(source, i - 2), source.words(i + 2, source.close.get(i + 1, i)), False
            elif word in SENDS_ETHER and text(i + 1) == "(" and text(i - 1) != "function":
                parts = source.parts(i + 1)
                if len(parts) == 2:
                    first = [w for w in source.words(*parts[0]) if w not in ("payable", "address", "(", ")")]
                    yield i, ".".join(first[::2]) if first[1:2] == ["."] else "".join(first), source.words(*parts[1]), True
                elif len(parts) == 1 and text(i - 1) == ".":
                    yield i, self.receiver(source, i - 2), source.words(*parts[0]), True

    @staticmethod
    def receiver(source, end):
        """The address before `.call`, without `payable(...)` and `address(...)`: msg.sender, to, owner."""
        if source.text(end) == ")":
            start = source.open.get(end, end)
            words = source.words(start + 1, end)
            while words[:2] in (["payable", "("], ["address", "("]):
                words = words[2:-1]
            return "".join(words) if source.text(start - 1) in ("payable", "address", "(", "=", ";", "{", ",") or not re.match(r"\w", source.text(start - 1)) else source.text(start - 1) + "()"
        first = end
        while source.text(first - 1) == ".":
            first -= 2
        return "".join(source.words(first, end + 1))

    def whole_balance(self, source, contract, function, ether):
        """An open function sends everything to the caller or to an address the caller names."""
        if re.search(r"(?i)refund|unwrap", function.name) or "payable" in function.head and not re.match(r"(?i)^(withdraw|drain|sweep|claim|rescue)", function.name):
            return  # a router gives back what is left over in the same transaction
        balance = re.compile(r"^(?:address\(this\)|this)\.balance$")
        locals_ = {source.text(k - 1) for k in range(function.start, function.stop) if source.text(k) == "=" and balance.match("".join(source.words(k + 1, self.end_of(source, k))))}
        for i, receiver, value, _ in ether:
            if not balance.match("".join(value)) and not (len(value) == 1 and value[0] in locals_):
                continue
            if receiver not in ("msg.sender", "_msgSender()", "_msgSender") and function.parameters.get(receiver) not in ("address", "addresspayable", "address payable"):
                continue  # a fixed receiver: anybody may start the payment
            if self.open_to_all(contract, function):
                self.add("HIGH", "open-withdraw", source, function.line, f"`{function.name}` sends the whole balance to {'the caller' if 'ender' in receiver else 'an address that the caller names'}, and nothing checks who calls it. Add `onlyOwner` or a role.")
                return

    @staticmethod
    def end_of(source, i):
        while i < len(source.tokens) and source.text(i) != ";":
            i = source.close.get(i, i) + 1
        return i

    # --- other people's tokens -----------------------------------------------------------------------------------------------

    def other_allowance(self, source, contract, function):
        """transferFrom(from, ...) with a `from` that the caller picks: takes the tokens of everybody who approved this contract."""
        if re.search(r"(?i)transfer|permit|^on[A-Z]|callback|^execute|^burn", function.name):
            return
        for i in range(function.start, function.stop):
            if source.text(i) not in ("transferFrom", "safeTransferFrom") or source.text(i + 1) != "(" or source.text(i - 1) != ".":
                continue
            parts = source.parts(i + 1)
            library = source.text(i - 2) in self.project.by_name and self.project.by_name[source.text(i - 2)][0].kind == "library" or source.text(i - 2) in ("SafeERC20", "TransferHelper", "SafeTransferLib")
            at = 1 if library and len(parts) == 4 else 0
            if len(parts) != (4 if library else 3):
                continue
            words = source.words(*parts[at])
            if len(words) != 1 or function.parameters.get(words[0]) != "address":
                continue
            name = words[0]
            if source.words(function.start, function.stop).count(name) > 1 and self.in_condition(source, function, name) or not self.open_to_all(contract, function):
                continue
            self.add("HIGH", "foreign-allowance", source, source.tokens[i].line, f"The caller of `{function.name}` picks whose tokens are moved (`{name}`). Everybody who has approved this contract can lose them. Use `msg.sender`, or check a signature of `{name}`.")
            return

    @staticmethod
    def in_condition(source, function, name):
        for i in range(function.start, function.stop):
            if (source.text(i) in ("require", "if", "assert") or re.search(r"(?i)sig|check|verif|valid|auth|allow|approv|permit", source.text(i))) and source.text(i + 1) == "(" and name in source.words(i + 2, source.close.get(i + 1, i)):
                return True
        return False

    def supply(self, source, contract, function):
        """`_mint(to, amount)` or `_burn(from, amount)` that anybody can call."""
        if SAMPLE.search(contract.name) or not any(re.match(r"^ERC20|^IERC20|^Token$", n) for n in self.project.ancestors(contract)) or "payable" in function.head:
            return
        for i in range(function.start, function.stop):
            if source.text(i) not in ("_mint", "_burn") or source.text(i + 1) != "(" or source.text(i - 1) not in ("{", ";", "}", ")"):
                continue
            parts = [source.words(*p) for p in source.parts(i + 1)]
            if len(parts) != 2 or len(parts[1]) != 1 or parts[1][0] not in function.parameters:
                continue
            words = source.words(function.start, function.stop)
            if MONEY & set(words) or "." in [w for k, w in enumerate(words) if words[k - 1:k] != ["msg"] and words[k + 1:k + 2] != ["sender"]] or not self.open_to_all(contract, function):
                return  # something is paid for it, or another contract is asked
            if source.text(i) == "_mint":
                self.add("HIGH", "open-mint", source, source.tokens[i].line, f"Anyone can make as many tokens as they like through `{function.name}`. Add `onlyOwner` or a minter role.")
            elif len(parts[0]) == 1 and function.parameters.get(parts[0][0]) == "address":
                self.add("HIGH", "open-mint", source, source.tokens[i].line, f"Anyone can destroy the tokens of `{parts[0][0]}` through `{function.name}`. Burn those of `msg.sender`, or call `_spendAllowance` first.")
            return

    # --- reentrancy -------------------------------------------------------------------------------------------------------------

    def reentrancy(self, source, contract, function, ether, stored):
        """The textbook form in one function: a balance is read, the ether is sent, and only then the balance is changed."""
        for k in range(function.start, function.stop):  # `Account storage a = accounts[msg.sender]` stands for the storage itself
            if source.text(k) in ("storage", "var") and source.text(k + 2) == "=" and source.text(k + 3) in stored:
                stored = {**stored, source.text(k + 1): ""}
        for i, receiver, _, calls_back in ether:
            if not calls_back or re.fullmatch(r"(address\()?(this|owner|_owner|treasury|weth|WETH)\)?", receiver) or not ("ender" in receiver or receiver.split("[")[0].split(".")[0] in function.parameters):
                continue
            after = i + 1
            while source.text(after) in ("{", "(", ".", "value", "gas"):
                after = source.close.get(after, after) + 1
            for k in range(after, function.stop):
                name = source.text(k)
                if name not in stored or source.text(k - 1) == "." or name in function.parameters or LOCK.search(name):
                    continue
                at = k + 1
                while source.text(at) in ("[", "."):
                    at = source.close.get(at, at) + 1 if source.text(at) == "[" else at + 2
                if source.text(at) not in WRITES and source.text(k - 1) != "delete":
                    continue
                before = [j for j in range(function.start, after) if source.text(j) == name and source.text(j - 1) not in (".", "storage", "var")]
                if not before or any(self.written(source, j) for j in before) or self.same_branch(source, function, i, k) is False:
                    continue
                if self.locked(source, contract, function, stored) or not function.is_open or self.owner_only(contract, function):
                    return
                where = source.tokens[k].line
                self.add("HIGH", "reentrancy", source, source.tokens[i].line, f"The ether leaves before `{name}` changes (line {where}). The receiver can call back into `{function.name}` in between and take the same amount again, until the contract is empty. Change `{name}` first, then send; add `nonReentrant` as a second wall.")
                return

    def owner_only(self, contract, function):
        return any(re.search(r"(?i)owner|admin|role|auth|govern|only", g) for g in function.guards()) and self.access.guarded(contract, function)

    @staticmethod
    def written(source, j):
        at = j + 1
        while source.text(at) in ("[", "."):
            at = source.close.get(at, at) + 1 if source.text(at) == "[" else at + 2
        return source.text(at) in WRITES or source.text(j - 1) == "delete"

    @staticmethod
    def same_branch(source, function, i, k):
        """False when the write stands in the `else` of the branch that sends, or the send is followed by a return."""
        for opening, closing in source.close.items():
            if source.text(opening) == "{" and function.start <= opening < i < closing < k and source.text(opening - 1) != "call":
                if source.text(closing + 1) == "else" or source.text(closing - 1) == ";" and "return" in source.words(max(opening, closing - 12), closing):
                    return False
        return True

    def locked(self, source, contract, function, stored):
        if any(LOCK.search(g) for g in function.guards()):
            return True
        for name in function.guards():
            for owner, modifier in self.access.lookup(contract, name, True):
                if any(LOCK.search(w) for w in owner.source.words(modifier.start, modifier.stop)):
                    return True
        return any(LOCK.search(source.text(k)) and (source.text(k + 1) == "=" or source.text(k + 1) == "(") for k in range(function.start, function.stop))

    # --- numbers --------------------------------------------------------------------------------------------------------------------

    def values(self, source, contract, function):
        text = source.text
        for i in range(function.start, function.stop):
            word, after = text(i), text(i + 1)
            if word == "latestRoundData" and after == "(":
                self.price(source, function, i)
            elif word == "latestAnswer" and after == "(" and text(i - 1) == "." and source.name not in self.old_prices:
                self.old_prices.add(source.name)
                self.add("MEDIUM", "stale-price", source, source.tokens[i].line, "`latestAnswer` gives a price without its age, and Chainlink has deprecated it. Use `latestRoundData` and refuse an answer that is older than the feed's heartbeat.")
            elif word in SWAPS and after == "(" and text(i - 1) == ".":
                parts = source.parts(i + 1)
                if text(source.close.get(i + 1, i) + 1) and len(parts) > SWAPS[word] and source.words(*parts[SWAPS[word]]) == ["0"]:
                    self.no_limit(source, contract, i)
            elif word in ("amountOutMinimum", "minAmountOut", "amountOutMin") and after == ":" and text(i + 2) == "0" and text(i + 3) in (",", "}"):
                self.no_limit(source, contract, i)
            elif word == "value" and text(i - 2) == "msg" and self.in_loop(source, function, i):
                before = text(i - 3)
                line = source.words(self.statement(source, function, i), self.end_of(source, i))
                summed = any(text(k + 1) == "+=" and text(k) in line for k in range(function.start, function.stop))  # require(total <= msg.value)
                if after not in ("/", "-") and not (summed and before != "+=") and (before in ("+=", "==", ">=", "<=") or after in (">=", "==") or before == ":" and text(i - 4) == "value"):
                    self.add("HIGH", "value-in-loop", source, source.tokens[i].line, "`msg.value` stays the same in every round of this loop, so one payment counts several times. Keep what is left in a variable and take from it, or compare the sum once after the loop.")
            elif word == "ecrecover" and after == "(" and "assembly" not in source.words(function.start, function.stop):
                self.signer(source, contract, function, i)
            elif word == "keccak256" and after == "(" and source.words(i + 2, i + 6) == ["abi", ".", "encodePacked", "("]:
                self.packed(source, contract, function, i + 5)

    def no_limit(self, source, contract, i):
        if contract.name in self.no_limits:
            return
        self.no_limits.add(contract.name)
        self.add("MEDIUM", "no-price-limit", source, source.tokens[i].line, "This swap accepts any result, also almost nothing (minimum 0). Bots see it, move the price before it, and keep the difference. Let the caller pass a minimum that was computed outside of the chain.")

    def price(self, source, function, i):
        first = self.statement(source, function, i)
        if source.text(first) != "(" or source.text(source.close.get(first, first) + 1) != "=":
            return
        words = source.words(first + 1, source.close[first])
        parts, current = [], []
        for w in words:
            if w == ",":
                parts.append(current)
                current = []
            else:
                current.append(w)
        parts.append(current)
        rest = source.words(self.end_of(source, i), function.stop)
        if len(parts) == 5 and (not parts[3] or parts[3][-1] not in rest):
            self.add("MEDIUM", "stale-price", source, source.tokens[i].line, "The time of this price (`updatedAt`, the fourth value) is not looked at. When the feed stops, the contract goes on trading at the old price. Refuse an answer that is older than the feed's heartbeat.")

    @staticmethod
    def in_loop(source, function, i):
        at = i - 1
        while at > function.start:
            if at in source.open:
                at = source.open[at] - 1
                continue
            if source.text(at) == "{" and source.text(at - 1) == ")" and source.text(source.open.get(at - 1, 0) - 1) in ("for", "while"):
                return True
            at -= 1
        return False

    def signer(self, source, contract, function, i):
        """ecrecover gives the zero address for a broken signature."""
        words = "".join(source.words(function.start, function.stop))
        if "address(0" in words or "address(0x0" in words or "isValidSignature" in words:
            return
        first = self.statement(source, function, i)
        here = source.words(first, self.end_of(source, i))
        if here[:1] == ["return"] or source.text(i - 1) == "=" and function.name not in ("permit",) and not any(w in ("==", "!=") for w in source.words(i, function.stop)):
            return  # the caller of this helper has to compare
        self.add("MEDIUM", "zero-signer", source, source.tokens[i].line, "`ecrecover` returns the zero address for a broken signature. If the expected signer was never set, anybody passes. Refuse `address(0)`, or use `ECDSA.recover` of OpenZeppelin, which also refuses the second form of a signature.")

    def packed(self, source, contract, function, opening):
        """keccak256(abi.encodePacked(a, b)) with two texts side by side."""
        state = self.access.stored(contract)

        def dynamic(part):
            words = source.words(*part)
            if len(words) != 1:
                return False
            kind = function.parameters.get(words[0]) or next((source.text(k - 2) for k in range(function.start, opening) if source.text(k) == words[0] and source.text(k - 1) in ("memory", "calldata")), None) or state.get(words[0], "")
            return kind in ("string", "bytes") or kind.endswith("[]")
        flags = [dynamic(p) for p in source.parts(opening)]
        if any(a and b for a, b in zip(flags, flags[1:])):
            self.add("MEDIUM", "packed-collision", source, source.tokens[opening].line, "Two texts, byte strings, or arrays stand side by side in `abi.encodePacked`, so (\"ab\", \"c\") and (\"a\", \"bc\") give the same hash. A signature or key for one is good for the other. Use `abi.encode`.")

    def libraries(self, contract):
        """Names after `using`, and libraries of the project that the contract calls."""
        source = contract.source
        for i in range(contract.start, contract.stop):
            if source.text(i) == "using" or source.text(i + 1) == "." and any(c.kind == "library" for c in self.project.by_name.get(source.text(i), ())):
                yield source.text(i + 1) if source.text(i) == "using" else source.text(i)

    def runs_elsewhere(self, source, contract):
        """True when the name, a guard, or a comment on the contract says that others run this code by delegatecall."""
        if any(BORROWED_NAME.search(c.name) for c in self.access.family(contract)) or any(re.match(r"(?i)_?only_?(?:via_?|by_?)?delegate", g) for f in contract.functions for g in f.guards()):
            return True
        first, last = contract.line - 1, source.tokens[min(contract.stop, len(source.tokens) - 1)].line
        while first > 0 and re.match(r"\s*(?://|/\*|\*|$|abstract$)", source.lines[first - 1]):
            first -= 1
        for line in source.lines[first:last]:
            note = re.search(r"//.*|/\*.*|^\s*\*.*", line)
            match = BORROWED_WORDS.search(note.group()) if note else None
            if match and not NOT_BORROWED.search(note.group()[:match.start()]):
                return True
        return False

    def locked_ether(self, source, contract):
        """The contract takes ether and has no way to send any."""
        if contract.kind != "contract" or not self.access.complete(contract):
            return
        takes = None
        for owner in self.access.family(contract):
            if owner.kind == "library":
                continue
            if any(w not in PLAIN_LIBRARIES for w in self.libraries(owner)):
                return  # a library can send it
            for function in owner.functions:
                words = owner.source.words(function.start, function.stop)
                if SENDERS & set(words) or "assembly" in words or any(words[k] == "{" and words[k + 1:k + 3] == ["value", ":"] or words[k] == "." and words[k + 1:k + 3] == ["value", "("] for k in range(len(words))):
                    return
                if "payable" in function.head and not {"override", "view"} & set(function.head) and function.kind != "constructor" and owner.source.text(function.start - 1) == "{" and not {"revert"} & set(words[:3]):
                    takes = takes or (function if owner is contract else None)
        if takes and self.runs_elsewhere(source, contract):
            self.add("LOW", "locked-ether", source, takes.line, f"`{contract.name}` accepts ether (`{takes.name}`) and sends none out. That is right when it only runs by delegatecall, because the ether then belongs to the calling contract. Check that nobody can send ether to this contract itself.")
        elif takes:
            self.add("MEDIUM", "locked-ether", source, takes.line, f"`{contract.name}` accepts ether (`{takes.name}`), and no function sends any out, so it stays there forever. Remove `payable`, or add a withdrawal.")
