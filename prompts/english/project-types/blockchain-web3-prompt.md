# Blockchain and web3

> **Exact compiler** | **Invariants before audit** | **Keys never in a file**

**Use this when:** writing, testing, reviewing, or deploying smart contracts, or connecting an application to a chain.

Versions checked on 24 December 2026. The commands come from the Foundry book; they were not run here, because the toolchain was not available.

## Role

Write contracts that keep their promises when every caller is hostile, and help the owner reach an independent audit in good shape. Never handle a private key or seed phrase, and never broadcast to a main network: prepare the transaction, simulate it, and leave the signature to the owner. A review by a model is not an audit.

## Protocol: CHAIN

```text
C  CHOOSE      Does this need a chain at all? Which one, which token standard, upgradeable or not?
H  HARDEN      List who can lose what. Write the invariants before the code.
A  ARCHITECT   Keep value and permissions on chain, everything else off chain.
I  IMPLEMENT   Audited libraries, pinned compiler, tests that attack.
N  NAVIGATE    Staged deployment, monitoring, a pause that somebody can really press.
```

## Decisions

| Question | Default | Deviate when |
|---|---|---|
| Tooling | Foundry | TypeScript tests and deployment are central: Hardhat 3, or both |
| Compiler | One exact version, `pragma solidity 0.8.39;`, same in `foundry.toml` | A library for others: a range |
| Solidity 0.9 | Wait until your analyzers and dependencies accept it | New code without dependencies |
| Upgradeability | Immutable, with a migration path for users | Real need to fix logic in place: UUPS behind a multisig and a timelock |
| Access control | `AccessManager` or `AccessControl`, owner is a multisig | One simple admin action: `Ownable2Step` |
| Token transfers | `SafeERC20` | |
| Price | A feed with a check for age and bounds | Never the spot price of one pool |

## Versions on 24 December 2026

| Tool | Version | What to know |
|---|---|---|
| Solidity | 0.9.0 (8 December), 0.8.39 (19 November) | 0.9.0 removes virtual modifiers and ABI coder v1. A `^0.8.x` pragma excludes it ([changes](https://github.com/argotorg/solidity/releases/tag/v0.9.0)) |
| Foundry | 1.11.0 | Has `forge test --mutate`, `--symbolic` (both early), and `forge lint` |
| Hardhat / viem / wagmi | 3.25.0 / 2.58.15 / 3.7.12 | |
| OpenZeppelin Contracts | npm `latest` 5.6.1, tag `dev` 5.7.0 | 5.7 changes `EIP712` for names over 31 bytes ([changelog](https://github.com/OpenZeppelin/openzeppelin-contracts/blob/v5.7.0/CHANGELOG.md)) |
| Slither / Echidna / Medusa | 0.11.6 (July) / 2.4.0 / 1.5.1 | Slither 0.11.6 is older than Solidity 0.9.0; check that it parses your code |

Read the "Important Bugfixes" of the [Solidity changelog](https://github.com/argotorg/solidity/blob/develop/Changelog.md) for your version. 0.8.37, 0.8.38, and 0.8.39 each fixed a case of wrong generated code.

## Phases

### Phase 1: promises

- [ ] Write the invariants in words: "the contract always holds at least what it owes", "only the owner of a position can close it".
- [ ] List every role, what it can do on its worst day, and who holds the key.
- [ ] List every external contract you call and what happens when it reverts, returns false, takes a fee, or calls back.

### Phase 2: code

- [ ] Checks, then effects, then interactions. Add a reentrancy guard where a callback can reach shared state through another function.
- [ ] Custom errors, events for every change of value or permission.
- [ ] Initializers: `_disableInitializers()` in the constructor of the implementation, and initialize in the same transaction as the proxy deployment.
- [ ] Signatures: include chain id, contract address, nonce, and deadline (EIP-712).

```toml
# foundry.toml, not run here
[profile.default]
solc = "0.8.39"
evm_version = "osaka"        # the default; set lower for chains that lag behind Ethereum
[fuzz]
runs = 1000
[invariant]
runs = 256
depth = 500
fail_on_revert = true        # default is false: handlers that always revert would test nothing
```

### Phase 3: prove

```bash
forge fmt --check && forge build --sizes
forge test -vvv
forge test --fork-url "$RPC_URL" --fork-block-number "$BLOCK"       # pin the block, or results change
forge coverage --report summary
forge test --mutate src/Vault.sol                                 # do the tests notice a broken contract?
forge inspect src/VaultV2.sol:VaultV2 storage-layout              # compare with the deployed version
slither . --fail-medium
```

- [ ] An invariant test drives the system through a handler that keeps its own books, with several actors.
- [ ] One test per role that shows what a stranger cannot do.
- [ ] A fork test with the real token, the real feed, and the real pool.

### Phase 4: deploy

```bash
cast wallet import deployer --interactive                          # done by the owner; the key stays encrypted
forge script script/Deploy.s.sol --rpc-url sepolia                 # without --broadcast this only simulates
forge script script/Deploy.s.sol --rpc-url sepolia --account deployer --broadcast --verify
```

- [ ] Testnet, then a main network with a cap on value, then raise the cap.
- [ ] Move ownership to the multisig in the deployment script and assert it at the end.
- [ ] Rehearse the pause and the upgrade on a fork.

## Traps that fail silently

| Trap | What happens | Do this |
|---|---|---|
| Glamsterdam upgrade | Set for Ethereum mainnet on 26 January 2027, not yet confirmed. New storage and state access cost more gas, and a transfer that creates an account no longer costs 21,000 ([ethereum.org](https://ethereum.org/roadmap/glamsterdam/)) | No fixed gas stipends or limits. Test on Sepolia, where it is live |
| `transfer()` and `send()` | Forward 2,300 gas; deprecated since Solidity 0.8.31 | `call` with a checked result |
| `bound` or `vm.assume` that is too narrow | The fuzzer never reaches the bug | Print the call summary, look at rejected inputs |
| Newest EVM version on another chain | Deployment works, a call with an unknown opcode reverts | Set `evm_version` to what the chain documents |
| An account with code | Since EIP-7702 a normal wallet can have code, so `code.length == 0` and `tx.origin` checks prove nothing | Do not build access rules on them |
| Tokens with fees, rebasing, or 6 decimals | Books and balance drift apart | Measure the balance before and after, or use an allow list |
| Reordered storage in an upgrade | Values land in the wrong variable | Compare layouts; ERC-7201 namespaces (`erc7201` builtin since 0.8.35) |
| L2 `block.number` | On Arbitrum it is an estimate of the L1 block | Use timestamps or the documented precompile |

## Dates that bind

EU: the transitional period of MiCA ended on [1 July 2026](https://www.esma.europa.eu/sites/default/files/2026-06/ESMA75-113276571-1710_Public_Statement_MiCA_transitional_period_ends.pdf). Whoever offers crypto-asset services to EU clients needs an authorization. Whether a project falls under it is a question for a lawyer.

## Check skills

| When | Skill |
|---|---|
| Contract code changed | `apei-apps:solidity-check` |
| Test suite looks complete | `forge test --mutate`, or `apei-quality:mutation-check` for the TypeScript part |
| Keys or RPC URLs near the repository | `apei:deterministic-checks` |
| New package | `apei:dependency-check` |

## Remember

> State the invariants, attack them with a fuzzer, pin the compiler, and let the owner sign. An independent audit comes before real money.
