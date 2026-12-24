"""Tests for plugins/apei-apps/skills/solidity-check. Nothing is compiled and there is no network."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mobile_release import AppCase, load_app  # noqa: E402
from test_scripts import write  # noqa: E402

tool = load_app("solidity-check", "check_solidity")


class SolidityCase(AppCase):
    tool = tool

    def contract(self, body, head="contract A", pragma="0.8.30", before=""):
        self.check({"src/A.sol": f"// SPDX-License-Identifier: MIT\npragma solidity {pragma};\n{before}\n{head} {{\n{body}\n}}\n"})
        return self.found


class Patterns(SolidityCase):
    def each(self, wrong, quiet):
        for body, expected in wrong:
            with self.subTest(body):
                self.assertEqual({expected} if isinstance(expected, tuple) else set(), self.contract(body))
        for body in quiet:
            with self.subTest(quiet=body):
                self.assertFalse(self.contract(body))

    def test_tx_origin(self):
        self.each([("function f() external view { require(tx.origin == owner); }", ("HIGH", "tx-origin")), ("function f() external view { if (msg.sender != tx.origin) revert(); }", ("MEDIUM", "tx-origin"))],
                  ["function f() external { emit Log(tx.origin); }", "// require(tx.origin == owner)\nfunction f() external view { require(msg.sender == owner); }"])

    def test_low_level_calls(self):
        self.each([("function f(address a) external { a.call{value: 1}(\"\"); }", ("HIGH", "unchecked-call")), ("function f(address payable a) external { a.send(1); }", ("HIGH", "unchecked-call")),
                   ("function f(address a) external { (bool ok, ) = a.call(\"\"); emit Done(); }", ("HIGH", "unchecked-call")), ("function f(address a) external { (, bytes memory r) = a.call(\"\"); g(r); }", ("MEDIUM", "unchecked-call"))],
                  ["function f(address a) external { (bool ok, ) = a.call(\"\"); require(ok); }", "function f(address a) external returns (bool ok) { (ok, ) = a.call(\"\"); }", "function f(address payable a) external { require(a.send(1)); }",
                   "function f(address a) external { Address.verify(a.call(\"\")); }", "function f(IToken t) external { t.send(a, 1, \"\"); }", 'string s = "a.call()";'])

    def test_call_that_may_fail(self):
        body = "function f(address a) external {\n// %s\na.call{value: 1}(\"\"); }"
        self.assertEqual({("LOW", "unchecked-call")}, self.contract(body % "must not revert when the receiver refuses"))
        self.assertEqual({("HIGH", "unchecked-call")}, self.contract(body % "pay the receiver"))

    def test_delegatecall(self):
        body = "address owner;\nfunction run(address to, bytes calldata data) external {} {{ (bool ok, ) = to.delegatecall(data); require(ok); }}"
        self.assertEqual({("HIGH", "open-delegatecall")}, self.contract(body.format("")))
        self.assertFalse(self.contract(body.format("onlyOwner")))
        self.assertFalse(self.contract("address immutable impl;\nfunction run(bytes calldata data) external { (bool ok, ) = impl.delegatecall(data); require(ok); }"))

    def test_selfdestruct_and_withdraw(self):
        self.each([("function f() external { selfdestruct(payable(msg.sender)); }", ("HIGH", "selfdestruct")), ("function f() external onlyOwner { selfdestruct(payable(msg.sender)); }", ("MEDIUM", "selfdestruct")), ("function f() external { selfdestruct(payable(address(1))); }", ("HIGH", "selfdestruct")),
                   ("function withdraw(address payable to) external { (bool ok, ) = to.call{value: address(this).balance}(\"\"); require(ok); }", ("HIGH", "open-withdraw"))],
                  ["function withdraw(address payable to) external onlyOwner { (bool ok, ) = to.call{value: address(this).balance}(\"\"); require(ok); }"])

    def test_randomness(self):
        self.each([("function draw() external { uint256 n = uint256(keccak256(abi.encodePacked(block.timestamp, msg.sender))) % 10; pay(n); }", ("HIGH", "weak-randomness")),
                   ("function f() external { uint256 n = uint256(keccak256(abi.encode(block.prevrandao))) % 10; g(n); }", ("MEDIUM", "weak-randomness"))],
                  ["function f() external view returns (bool) { return block.timestamp > end; }", "function id() external returns (bytes32) { return keccak256(abi.encode(block.chainid, address(this))); }"])

    def test_token_transfers(self):
        self.each([("function pay(IERC20 token, address to) external { token.transfer(to, 1); }", ("MEDIUM", "unsafe-erc20")), ("function pay(address t, address to) external { IERC20(t).transferFrom(msg.sender, to, 1); }", ("MEDIUM", "unsafe-erc20"))],
                  ["using SafeERC20 for IERC20;\nfunction pay(IERC20 token, address to) external { token.safeTransfer(to, 1); }", "function pay(IERC20 token, address to) external { require(token.transfer(to, 1)); }",
                   "function pay(IERC721 nft, address to) external { nft.transferFrom(address(this), to, 1); }", "function pay(address payable to) external { to.transfer(1); }"])

    def test_loops(self):
        body = "address[] users;\nfunction join() external {} {{ users.push(tx_()); }}\nfunction payAll() external {{ for (uint i; i < users.length; ++i) pay(users[i]); }}"
        self.assertEqual({("MEDIUM", "unbounded-loop")}, self.contract(body.format("")))
        self.assertFalse(self.contract(body.format("onlyOwner")))
        self.assertFalse(self.contract(body.format("").replace("payAll() external", "count() external view")))

    def test_setters(self):
        body = "address owner; uint fee; address to;\nfunction setTo(address a) external onlyOwner {{ {} to = a; }}\nfunction setFee(uint f) external {{ {} fee = f; }}"
        self.assertEqual({("MEDIUM", "setter-without-access"), ("LOW", "zero-address")}, self.contract(body.format("", "")))
        self.assertFalse(self.contract(body.format("require(a != address(0));", "_checkOwner();")))
        self.assertFalse(self.contract("mapping(address => uint) limit;\nfunction setLimit(uint l) external { limit[msg.sender] = l; }"))

    def test_pragma(self):
        self.contract("uint x;", pragma="^0.8.20")
        self.assertEqual({("LOW", "floating-pragma")}, self.found)
        self.check({"foundry.toml": '[profile.default]\nsolc = "0.8.30"\n'})
        self.assertFalse(self.found)
        self.assertFalse(self.contract("", "library A", "^0.8.20"))
        self.assertEqual({("MEDIUM", "old-compiler")}, self.contract("uint x;", pragma="0.7.6"))
        (self.root / "foundry.toml").unlink()
        self.assertEqual({("LOW", "removed-in-0-9")}, self.contract("modifier m() virtual { _; }", "abstract contract A", ">=0.8.0"))
        self.assertFalse(self.contract("modifier m() virtual { _; }", "abstract contract A", ">=0.8.0 <0.9.0"))


class Caller(SolidityCase):
    """Naming the caller is no check of the caller."""

    def high(self, body, rule, **more):
        self.assertIn(("HIGH", rule), self.contract("address owner; mapping(address => bool) admins; mapping(address => uint) paid; address[] users;\n" + body, **more), body)

    def quiet(self, body, **more):
        self.assertFalse([f for f in self.contract("address owner; mapping(address => bool) admins; mapping(address => uint) paid; address[] users;\n" + body, **more) if f[0] == "HIGH"], body)

    def test_the_caller_is_only_named(self):
        self.high("function initialize() external { owner = msg.sender; }", "open-initializer")
        self.high("function withdrawAll() external { payable(msg.sender).transfer(address(this).balance); }", "open-withdraw")
        self.high("function claim() external { (bool ok, ) = msg.sender.call{value: address(this).balance}(\"\"); require(ok); }", "open-withdraw")
        self.high("function out() external { uint all = address(this).balance; require(all > 0); payable(msg.sender).transfer(all); }", "open-withdraw")
        self.high("function setOwner(address o) external { require(o != address(0)); owner = o; }", "setter-without-access")
        self.high("function setOwner(address o) external { require(msg.sender != address(0)); owner = o; }", "setter-without-access")
        self.high("function add(address a) external { admins[a] = true; }", "setter-without-access")
        self.high("function grab() external { _transferOwnership(msg.sender); }", "setter-without-access")
        self.assertIn(("MEDIUM", "unbounded-loop"), self.contract("address[] users;\nfunction join() external payable { users.push(msg.sender); }\nfunction payAll() external { for (uint i; i < users.length; ++i) pay(users[i]); }"))

    def test_real_checks(self):
        for check in ("require(msg.sender == owner);", "if (msg.sender != owner) revert();", "if (owner != _msgSender()) { revert Denied(); }", "require(admins[msg.sender], \"no\");", "if (!admins[msg.sender]) revert();", "_checkOwner();", "_checkRole(ADMIN, msg.sender);",
                      "require(authority.canCall(msg.sender, address(this), msg.sig));", "address who = msg.sender; require(who == owner);", "LibDiamond.enforceIsContractOwner();", "require(owner == address(0));", "require(msg.sender == address(this));", "require(paid[msg.sender] > 5);"):
            with self.subTest(check):
                self.quiet(f"function setOwner(address o) external {{ {check} owner = o; }}")
                self.quiet(f"function withdraw() external {{ {check} payable(msg.sender).transfer(address(this).balance); }}")
        for check in ("require(!admins[msg.sender]);", "if (admins[msg.sender]) revert();"):  # turns some away and lets the rest in
            with self.subTest(check):
                self.assertFalse(self.contract(f"mapping(address => bool) admins; uint fee;\nfunction setFee(uint f) external onlyOwner {{ fee = f; }}\nfunction setTax(uint f) external {{ {check} fee = f; }}") - {("MEDIUM", "setter-without-access")})

    def test_modifier_of_this_project(self):
        base = "contract Base {{ address owner; modifier onlyGood {{ {} _; }} }}"
        use = "function setOwner(address o) external onlyGood { owner = o; }"
        for check, bad in (("require(msg.sender == owner);", False), ("_look();", True), ("require(owner != address(1));", False), ("", True)):
            with self.subTest(check):
                found = self.contract(use, head="contract A is Base", before=base.format(check))
                self.assertEqual(bad, ("HIGH", "setter-without-access") in found)
        for name in ("onlyOwner", "onlyRole(ADMIN)", "onlyRolesOrOwner(1)", "requiresAuth", "restricted", "auth"):  # OpenZeppelin, Solady, Solmate, DappHub: from a package
            with self.subTest(name):
                self.quiet(f"function setOwner(address o) external {name} {{ owner = o; }}")
        self.high("function setOwner(address o) external nonReentrant { owner = o; }", "setter-without-access")
        self.quiet("function helper() internal { require(msg.sender == owner); }\nfunction setOwner(address o) external { helper(); owner = o; }")

    def test_one_file_of_a_project(self):
        """A modifier that lives in another file is read, whatever part of the project is named."""
        files = {"foundry.toml": '[profile.default]\nsolc = "0.8.30"\n', "src/a/A.sol": 'pragma solidity ^0.8.20;\nimport "../Base.sol";\ncontract A is Base { function setOwner(address o) external onlyGood { owner = o; } }\n',
                 "src/Base.sol": "pragma solidity ^0.8.20;\ncontract Base { address owner; modifier onlyGood() { _; } }\n"}
        for place in ([], ["src"], ["src/a"], ["src/a/A.sol"]):
            with self.subTest(place):
                self.assertEqual(self.check(files, *place), 1)
                self.assertEqual({("HIGH", "setter-without-access")}, self.found)
        for place in ([], ["src/a"], ["src/a/A.sol"]):
            self.assertEqual(self.check({**files, "src/Base.sol": files["src/Base.sol"].replace("_;", "require(msg.sender == owner); _;")}, *place), 0)

    def test_look_alikes(self):
        self.quiet("function initialize() external initializer { owner = msg.sender; }")
        self.quiet("constructor() { owner = msg.sender; }")
        self.quiet("function withdraw() external { payable(owner).transfer(address(this).balance); }")  # anybody may start it, the receiver is fixed
        self.quiet("function refundETH() external payable { payable(msg.sender).transfer(address(this).balance); }")
        self.quiet("function approve(address o) external { admin[msg.sender] = o; }")
        self.assertFalse([f for f in self.contract("address owner;\nfunction A() public { owner = msg.sender; }", pragma="0.4.24") if f[0] == "HIGH"])
        self.quiet("uint version;\nfunction once(uint v) internal { if (version != 0) revert(); version = v; }\nfunction initialize(address o) external { once(1); _grantRole(ADMIN, o); }")
        self.quiet("function look(address to, bytes calldata d) external { (bool ok, bytes memory r) = to.delegatecall(d); revert Result(ok, r); }")
        self.high("function Owned() public { owner = msg.sender; }", "setter-without-access", pragma="0.4.24")


class Money(SolidityCase):
    STATE = "mapping(address => uint) balances; bool locked;\n"

    def test_reentrancy(self):
        send = "(bool ok, ) = msg.sender.call{value: a}(\"\"); require(ok);"
        self.assertEqual({("HIGH", "reentrancy")}, self.contract(self.STATE + f"function w(uint a) external {{ require(balances[msg.sender] >= a); {send} balances[msg.sender] -= a; }}"))
        self.assertEqual({("HIGH", "reentrancy")}, self.contract("struct Account { uint sum; }\nmapping(address => Account) balances;\n" + f"function w(uint a) external {{ Account storage x = balances[msg.sender]; require(x.sum >= a); {send} x.sum -= a; }}"))
        for quiet in (f"function w(uint a) external {{ require(balances[msg.sender] >= a); balances[msg.sender] -= a; {send} }}", f"function w(uint a) external nonReentrant {{ require(balances[msg.sender] >= a); {send} balances[msg.sender] -= a; }}",
                      f"function w(uint a) external {{ require(!locked); locked = true; require(balances[msg.sender] >= a); {send} balances[msg.sender] -= a; locked = false; }}",
                      "function w(uint a) external { require(balances[msg.sender] >= a); payable(msg.sender).transfer(a); balances[msg.sender] -= a; }"):
            with self.subTest(quiet):
                self.assertFalse(self.contract(self.STATE + quiet))
        old = "function w(uint a) public { if (balances[msg.sender] >= a) { if (msg.sender.call.value(a)()) { balances[msg.sender] -= a; } } }"
        self.assertIn(("HIGH", "reentrancy"), self.contract(self.STATE + old, pragma="0.4.24"))
        self.assertIn(("HIGH", "unchecked-call"), self.contract("function f(address a) public { a.call.value(1)(\"\"); }", pragma="0.4.24"))

    def test_tokens_of_others(self):
        body = "function deposit(IERC20 t, address from, uint a) external {{ {} t.transferFrom({}, address(this), a); }}"
        rules = {f[1] for f in self.contract(body.format("", "from"))}
        self.assertIn("foreign-allowance", rules)
        for check, who in (("", "msg.sender"), ("require(from == msg.sender);", "from"), ("_checkSignature(from);", "from"), ("require(trusted[from]);", "from")):
            with self.subTest(check):
                self.assertNotIn("foreign-allowance", {f[1] for f in self.contract(body.format(check, who))})
        self.assertNotIn("foreign-allowance", {f[1] for f in self.contract(body.format("", "from").replace("external", "internal"))})

    def test_open_mint(self):
        body = "function mint(address to, uint a) external {} {{ {}_mint(to, a); }}"
        self.assertEqual({("HIGH", "open-mint")}, self.contract(body.format("", ""), "contract A is ERC20"))
        self.assertEqual({("HIGH", "open-mint")}, self.contract("function burn(address from, uint a) external { _burn(from, a); }", "contract A is ERC20"))
        for quiet, head in ((body.format("onlyOwner", ""), "contract A is ERC20"), (body.format("", "asset.safeTransferFrom(msg.sender, address(this), a); "), "contract A is ERC20"), (body.format("", ""), "contract MockToken is ERC20"),
                            ("function burn(uint a) external { _burn(msg.sender, a); }", "contract A is ERC20"), ("function burnFrom(address from, uint a) external { _spendAllowance(from, msg.sender, a); _burn(from, a); }", "contract A is ERC20")):
            with self.subTest(quiet, head=head):
                self.assertFalse(self.contract(quiet, head))

    def test_value_in_loop(self):
        body = "mapping(address => uint) balances;\nfunction f(address[] calldata to) external payable {{ for (uint i; i < to.length; ++i) {{ {} }} }}\nfunction g() external onlyOwner {{ pay.sendValue(1); }}"
        self.assertEqual({("HIGH", "value-in-loop")}, self.contract(body.format("balances[to[i]] += msg.value;")))
        self.assertFalse(self.contract(body.format("balances[to[i]] += msg.value / to.length;")))
        self.assertFalse(self.contract(body.format("sum += 5; require(sum <= msg.value);")))

    def test_prices_and_swaps(self):
        self.assertEqual({("MEDIUM", "stale-price")}, self.contract("function p() external view returns (int) { (, int a, , , ) = feed.latestRoundData(); return a; }"))
        self.assertEqual({("MEDIUM", "stale-price")}, self.contract("function p() external view returns (int) { return feed.latestAnswer(); }"))
        self.assertFalse(self.contract("function p() external view returns (int) { (, int a, , uint at, ) = feed.latestRoundData(); require(block.timestamp - at < 3600); return a; }"))
        swap = "function s(uint a, uint min, address[] calldata p) external { router.swapExactTokensForTokens(a, %s, p, address(this), block.timestamp); }"
        self.assertEqual({("MEDIUM", "no-price-limit")}, self.contract(swap % "0"))
        self.assertFalse(self.contract(swap % "min"))

    def test_signer_and_packing(self):
        body = "address signer;\nfunction f(bytes32 h, uint8 v, bytes32 r, bytes32 s) external view returns (bool) {{ address a = ecrecover(h, v, r, s); {} return a == signer; }}"
        self.assertEqual({("MEDIUM", "zero-signer")}, self.contract(body.format("")))
        self.assertFalse(self.contract(body.format("require(a != address(0));")))
        body = "function f(string calldata a, string calldata b, uint n) external pure returns (bytes32) { return keccak256(abi.%s(a, %s)); }"
        self.assertEqual({("MEDIUM", "packed-collision")}, self.contract(body % ("encodePacked", "b")))
        self.assertFalse(self.contract(body % ("encodePacked", "n, b")))
        self.assertFalse(self.contract(body % ("encode", "b")))

    def test_locked_ether(self):
        self.assertEqual({("MEDIUM", "locked-ether")}, self.contract("uint sum;\nfunction pay() external payable { sum += msg.value; }"))
        for quiet in ("function pay() external payable {}\nfunction out() external onlyOwner { payable(owner).transfer(1); }", "receive() external payable { revert(); }"):
            self.assertFalse(self.contract(quiet))
        self.assertFalse(self.contract("function pay() external payable {}", "contract A is Vault"))  # the base is not here

    def test_ether_in_code_that_runs_by_delegatecall(self):
        body = "uint sum;\nfunction pay() external payable %s { sum += msg.value; }"
        low, medium = {("LOW", "locked-ether")}, {("MEDIUM", "locked-ether")}
        self.assertEqual(low, self.contract(body % "", "contract PayFacet"))
        self.assertEqual(low, self.contract(body % "", "contract TransferModule"))
        self.assertEqual(low, self.contract(body % "", "contract A", before="/// @notice Called by the vault with delegatecall.\n/// @dev Must not be called directly, only by delegatecall."))
        self.assertEqual(low, self.contract("modifier onlyDelegateCall() { require(address(this) != self); _; }\naddress immutable self = address(this);\n" + body % "onlyDelegateCall"))
        self.assertFalse(self.contract((body % "").replace("uint sum;", "").replace("sum += msg.value;", "emit Paid(msg.value);"), "library Pay"))
        self.assertEqual(medium, self.contract(body % "", "contract PaymentHandler"))
        self.assertEqual(medium, self.contract(body % "", "contract A", before="/// @dev Never run this by delegatecall."))
        self.assertEqual(medium, self.contract(body % "", "contract A", before="/// A facet of the diamond.\ncontract Other {}\n/// Takes money."))


class Upgradeable(SolidityCase):
    HEAD = "contract A is UUPSUpgradeable, OwnableUpgradeable"

    def test_initializers(self):
        body = "{}function initialize(address o) external {} {{ __Ownable_init(o); }}\nfunction _authorizeUpgrade(address) internal override {} {{}}"
        lock = "constructor() { _disableInitializers(); }\n"
        self.assertEqual({("MEDIUM", "implementation-not-locked"), ("HIGH", "open-upgrade")}, self.contract(body.format("", "initializer", ""), self.HEAD))
        self.assertEqual({("HIGH", "open-initializer")}, self.contract(body.format(lock, "", "onlyOwner"), self.HEAD))
        self.assertFalse(self.contract(body.format(lock, "initializer", "onlyOwner"), self.HEAD))

    def test_initializer_of_the_base(self):
        """`super.initialize()` runs once because the base says so."""
        text = "pragma solidity 0.8.30;\ncontract Base is Initializable, OwnableUpgradeable { address token; constructor() { _disableInitializers(); } function initialize(address o) public virtual %s { __Ownable_init(o); } }\n" \
               "contract A is Base { uint n; address pool; function initialize(address o) public override { super.initialize(o); n = 1; pool = o; } }\n"
        for guard, expected in (("initializer", set()), ("", {("HIGH", "open-initializer")})):
            self.check({"src/A.sol": text % guard})
            self.assertEqual(expected, self.found, guard)

    def test_initializer_that_changes_nothing_here(self):
        lock = "constructor() { _disableInitializers(); }\nfunction _authorizeUpgrade(address) internal override onlyOwner {}\n"
        self.assertFalse(self.contract(lock + "function initialize(address) external pure { revert(); }", self.HEAD))
        self.assertFalse(self.contract(lock + "function initialize(string calldata n) external { ISuperToken(address(this)).initialize(n); }", self.HEAD))

    def layout(self, before, after, *args, head=None, bases=""):
        head = head or self.HEAD
        text = "pragma solidity 0.8.30;\n{}\n{} {{\n{}\n}}\n"
        old = text.format("", head, before)

        def git(_root, *command):  # no process: Runs.test_base_and_paths and the test below use the real one
            return {"merge-base": "abc", "show": old, "ls-files": "src/A.sol\0"}.get(command[0], "src/A.sol\0" if "--name-only" in command else "")
        with mock.patch.object(tool.apei_report, "git", git):
            code = self.check({"src/A.sol": text.format("", bases or head, after)}, "--base", "main", *args)
        return code, {(f["severity"], f["line"]) for f in self.rule("storage-layout")}

    def test_storage_layout(self):
        old = "address owner;\nuint256 total;\nmapping(address => uint) balance;"
        for new, expected in ((old + "\nuint256 added;", set()), ("uint256 constant MAX = 5;\n" + old, set()), (old.replace("balance", "balances"), {("LOW", 6)}), ("bytes32 added;\n" + old, {("HIGH", 4)}),
                              ("uint256 total;\naddress owner;\nmapping(address => uint) balance;", {("HIGH", 4)}), (old.replace("uint256 total;\n", ""), {("HIGH", 5)}), (old.replace("uint256 total", "uint128 total"), {("HIGH", 5)})):
            with self.subTest(new):
                self.assertEqual(expected, self.layout(old, new)[1])

    def test_packing_and_gap(self):
        self.assertEqual(set(), self.layout("bool a;\nuint256 b;", "bool a;\nbool c;\nuint256 b;")[1])  # fills the free bytes of slot 0
        self.assertEqual(set(), self.layout("uint256 a;\nuint256[49] __gap;", "uint256 a;\nuint256 b;\nuint256[48] __gap;")[1])
        self.assertEqual({("HIGH", 6)}, self.layout("uint256 a;\nuint256[49] __gap;", "uint256 a;\nuint256 b;\nuint256[49] __gap;")[1])

    def test_with_a_repository(self):
        head = "pragma solidity 0.8.30;\ncontract A is Initializable {\n%s\n}\n"
        write(self.root, {"src/A.sol": head % "uint a;"})
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-qm", "one")
        self.assertEqual(1, self.check({"src/A.sol": head % "bytes32 b;\nuint a;"}, "--base", "main"))
        self.assertEqual({("HIGH", "storage-layout")}, self.found)

    def test_order_of_bases(self):
        code, found = self.layout("uint a;", "uint a;", bases="contract A is OwnableUpgradeable, UUPSUpgradeable")
        self.assertEqual((1, {("HIGH", 3)}), (code, found))

    def test_plain_contracts(self):
        self.assertEqual((0, set()), self.layout("uint a;\nbool b;", "bool b;\nuint a;", head="contract A"))
        self.assertIn("--proxies", self.output)
        self.assertEqual((1, {("HIGH", 4)}), self.layout("uint a;\nbool b;", "bool b;\nuint a;", "--proxies", head="contract A"))

    def test_namespaces(self):
        text = "/// @custom:storage-location erc7201:a.main\nstruct Main {{ {} }}"
        self.assertEqual(1, self.layout(text.format("uint a; address b;"), text.format("uint a; bool c; address b;"))[0])
        self.assertEqual((0, set()), self.layout(text.format("uint a;"), text.format("uint a; bool c;")))

    def test_version_named_in_a_comment(self):
        self.check({"src/V.sol": "pragma solidity 0.8.30;\ncontract V1 is Initializable {\n uint a;\n address b;\n}\n/// @custom:oz-upgrades-from V1\ncontract V2 is Initializable {\n address b;\n uint a;\n}\n"})
        self.assertEqual({("HIGH", "storage-layout")}, self.found)


class Configs(SolidityCase):
    def test_keys(self):
        key, words = "4f" * 8 + "3a9c" * 12, " ".join(["apple", "river", "stone", "cloud", "tiger", "plant", "chair", "bread", "house", "light", "queen", "zebra"])
        config = "module.exports = { networks: { main: { accounts: ['0x%s'] } } }\n"
        self.assertEqual(1, self.check({"hardhat.config.js": config % key}))
        self.assertNotIn(key, self.output)
        self.check({"hardhat.config.js": f"const mnemonic = '{words}'\n"})
        self.assertEqual({("MEDIUM", "key-in-config")}, self.found)
        self.assertNotIn(words, self.output)
        self.check({"hardhat.config.js": "accounts: [process.env.PRIVATE_KEY]\nconst mnemonic = 'test test test test test test test test test test test junk'\nconst topic = '0x" + key + "'\n", ".env.example": f"PRIVATE_KEY=0x{key}\n"})
        self.assertFalse(self.found)


class Runs(SolidityCase):
    BAD = "pragma solidity 0.8.30;\ncontract A { function f() external view { require(tx.origin == owner); } }\n"

    def test_says_it_is_no_audit(self):
        self.contract("uint x;")
        self.assertIn("Not an audit", self.output)
        self.assertIn("slither", self.output)
        self.assertIn("forge lint", self.output)

    def test_tests_and_libraries_are_left_out(self):
        self.assertEqual(self.check({"test/A.t.sol": self.BAD, "lib/x/B.sol": self.BAD, "script/D.s.sol": self.BAD}), 2)
        self.assertEqual(self.check({}, "test/A.t.sol"), 1)

    def test_base_and_paths(self):
        write(self.root, {"src/A.sol": self.BAD})
        self.git("init", "-q", "-b", "main")
        self.git("add", ".")
        self.git("commit", "-qm", "one")
        self.assertEqual(self.check({"src/B.sol": self.BAD.replace("contract A", "contract B")}, "--base", "main"), 1)
        self.assertEqual({f["path"] for f in self.data["findings"]}, {"src/B.sol"})
        self.assertEqual(self.check({}, "missing"), 2)
        self.assertEqual(self.check({"mein Ordner ü/A.sol": self.BAD}, "mein Ordner ü"), 1)
        self.assertEqual(self.check({"open.sol": "pragma solidity 0.8.30;\ncontract A { function f() {"}, "open.sol"), 2)

    def test_reason_accepts_a_finding(self):
        self.assertEqual(self.check({"src/A.sol": self.BAD.replace("contract A {", "contract A {\n// apei-allow: only read by our own keeper\n")}), 0)
        self.assertEqual(len(self.data["allowed"]), 1)


if __name__ == "__main__":
    unittest.main()
