---
name: solidity-check
description: First look at Solidity contracts without a compiler - functions without an access check, textbook reentrancy, ignored call results, open upgrades, weak randomness, storage layout changes behind proxies, keys in configs. Use when writing or reviewing a smart contract, or before an upgrade or deployment. Not an audit.
argument-hint: "[project folder | Contract.sol | --base main]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_solidity.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_solidity.py" *)
---

# Solidity check

A deployed contract holds other people's money and cannot be patched quietly. This script finds a short list of known mistakes in a second, without installing anything, and it compares the storage of an upgradeable contract with the version before. It is a filter before the real tools, not a replacement. A clean result says little: most expensive bugs are in the logic, and nothing here reads the logic.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_solidity.py"                          # all contracts; tests, scripts, and lib/ are left out
python3 "${CLAUDE_SKILL_DIR}/scripts/check_solidity.py" --base main              # only added lines, and the storage layout against main
python3 "${CLAUDE_SKILL_DIR}/scripts/check_solidity.py" --base v1.0.0 --proxies  # compare the layout of every contract with the deployed tag
python3 "${CLAUDE_SKILL_DIR}/scripts/check_solidity.py" src/Vault.sol            # single files
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = no HIGH finding, 1 = HIGH finding (`--strict`: MEDIUM too), 2 = something was not checked, or there is no contract. A comment `// apei-allow: reason` accepts a finding.

## What it reports

| Rule | Severity | Meaning |
|---|---|---|
| `storage-layout` | HIGH | A variable of an upgradeable contract moved, changed its type, or is gone; a gap was not adjusted; the bases changed their order |
| `open-upgrade`, `open-initializer`, `open-delegatecall`, `open-withdraw`, `open-mint` | HIGH | Anyone can replace the code, take over the contract, take the balance, or make tokens |
| `setter-without-access` | HIGH, LOW | Anyone can set the owner, an admin, or the implementation. LOW for other settings |
| `foreign-allowance` | HIGH | `transferFrom` with a `from` that the caller picks: everyone who approved the contract can be emptied |
| `reentrancy` | HIGH | Ether leaves through `call` before the balance that was checked is lowered, and no guard stands in between |
| `value-in-loop` | HIGH | `msg.value` counted once per round of a loop |
| `unchecked-call` | HIGH | The result of `call`, `send`, or `delegatecall` is ignored |
| `tx-origin` | HIGH, MEDIUM | HIGH when it decides who may act |
| `weak-randomness` | HIGH, MEDIUM | A number made from block values |
| `key-in-config`, `endpoint-key` | HIGH, MEDIUM | A private key, seed phrase, or RPC key in a configuration or deploy script |
| `stale-price`, `no-price-limit`, `zero-signer`, `packed-collision`, `locked-ether` | MEDIUM | An old oracle price, a swap that accepts any price, `ecrecover` without a check for zero, two inputs with one hash, ether that never gets out (LOW in a facet, a module, or other code that runs by `delegatecall`) |
| `implementation-not-locked`, `unsafe-erc20`, `unbounded-loop`, `selfdestruct`, `old-compiler` | MEDIUM | Read the message; each one names the fix. `selfdestruct` without an access check is HIGH |
| `floating-pragma`, `zero-address`, `removed-in-0-9` | LOW | Good practice |

`msg.sender` protects a function only where it is compared, looked up in a list of allowed callers, or passed to a check. `balances[msg.sender] += x` protects nothing. Modifiers and base contracts are read in the whole project, also when you name one file; the usual ones of OpenZeppelin, Solady, and Solmate are known by name.

## Then run the real tools

1. `slither .` ([Slither](https://github.com/crytic/slither), newest tag 0.11.6) for data flow and reentrancy across functions; its README lists 100 detectors. In a Foundry project also `forge lint`, which now has [reentrancy, unchecked-call, and initializer rules](https://github.com/foundry-rs/foundry/blob/master/crates/lint/README.md). Do not suggest Aderyn: it is [retired and no longer maintained](https://github.com/Cyfrin/aderyn).
2. `forge test` with fuzz tests, and invariant tests for what must always hold: the sum of balances equals the supply, nobody withdraws more than they put in. `forge coverage` shows what no test touches.
3. For an upgrade: the [OpenZeppelin Upgrades plugin](https://github.com/OpenZeppelin/openzeppelin-upgrades) or `forge inspect <Contract> storageLayout`. They see inherited storage from packages, which this script does not.
4. Before real money: a review by people who did not write the code. Say so in the answer. Never call a contract safe because the scripts are quiet.

## Act on the findings

- A key in a file is used within minutes once it is public. Move the funds and the roles to a new key first, clean the repository afterwards.
- `storage-layout`: keep the old order and add at the end. Shrink the gap by the slots you added. Never "clean up" old variables.
- An open function can be meant that way: a faucet, a public sync. Write the reason next to it. When it is not, add the modifier, and look for its siblings, because the same mistake is rarely alone.
- `reentrancy`: lower the balance first, then send. A guard alone does not protect a second contract that reads the same balance.
- Fix the pattern, then write the test that fails without the fix.

## Versions and changes (read on 24 December 2026)

- **Solidity 0.9.0** came out on [8 December 2026](https://github.com/argotorg/solidity/blob/v0.9.0/Changelog.md). [Gone](https://github.com/argotorg/solidity/blob/v0.9.0/docs/090-breaking-changes.rst): `virtual` and `override` modifiers, `pragma abicoder v1`, comparing internal function pointers. `^0.8.x` does not accept it, `>=0.8.0` does. Check that your tools support it before you move.
- **0.8.39** (19 November 2026) and **0.8.38** (22 October 2026) fix bugs marked important: storage corruption when a recursive struct is overwritten by a part of itself, and wrong loads by the Yul optimizer. Read the changelog before you pin an older 0.8 version.
- `transfer()` and `send()` for ether are [deprecated and will be removed](https://github.com/argotorg/solidity/blob/develop/docs/units-and-global-variables.rst). Use `call` with a checked result and a reentrancy guard.
- **`selfdestruct`** only sends the ether since [EIP-6780](https://github.com/ethereum/EIPs/blob/master/EIPS/eip-6780.md); code and storage stay.
- **EIP-7702** [breaks `msg.sender == tx.origin`](https://github.com/ethereum/EIPs/blob/master/EIPS/eip-7702.md) as a check for a plain account, and with it every guard against reentrancy that relied on it.
- **OpenZeppelin Contracts 5.7.0** (29 July 2026): [an EIP-712 name or version longer than 31 bytes now reverts](https://github.com/OpenZeppelin/openzeppelin-contracts/blob/master/CHANGELOG.md), and the ERC-4337 files lost their `draft-` prefix.

## Traps

- `block.prevrandao` is no safe random number either: a builder can skip a block it does not like, and a contract can read it in the same transaction.
- Some large tokens return nothing from `transfer`. `require(token.transfer(...))` then fails for them, and ignoring the result fails for others. `SafeERC20` handles both.
- An implementation contract without `_disableInitializers()` can be [taken over by anyone](https://github.com/OpenZeppelin/openzeppelin-upgrades/blob/master/docs/modules/ROOT/pages/writing-upgradeable.adoc), although the proxy is fine.
- A new base contract with state variables moves everything behind it, also when the contract itself did not change.
- A floating pragma is right in a library and harmless when `foundry.toml` pins `solc`.

## Measured

24 December 2026, first run of the present rules on 15 public projects found by a topic search on GitHub (1,149 files): 2 HIGH, both false, because `initialize` calls `super.initialize`, and the base has the `initializer` modifier. It is fixed, and none is left. So this run shows that the check gives few false alarms, not that it finds everything.

Older rules, same day: on smartbugs-curated, a public set with labelled faults that was also used for tuning, it marks 27 of 31 files with reentrancy, 52 of 52 with unchecked calls, 15 of 18 with missing access control, but only 2 of 8 with bad randomness and 1 of 6 with denial of service.

Three runs on projects it had not seen: 11 (1,555 files) gave 6 HIGH, 5 of them false; 9 (746 files) gave 3 HIGH, 2 false and 1 ignored on purpose; 10 small ones (336 files) gave none. The causes were fixed after each run. After that one HIGH was left in all 30: an open `mint` in a test token of GMX. Audited code should be quiet; the teaching sets show that it is not blind.

## Limits

- Reentrancy is found only inside one function and for ether. Through a token hook, a second function, or a second contract it is not, and neither are price manipulation, rounding, signature replay, and assembly.
- A modifier from a package that is not installed is judged by its name.
- Names, not types: a token in a struct or behind a getter is not recognized. Storage slots are calculated for value types, arrays, mappings, and structs in the project; otherwise only the order is compared.
- Vyper, Huff, and Yul files are not read.

## Remember

> Quiet scripts are where the review starts, not where it ends.
