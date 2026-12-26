# The GitHub Action

Read this to set up the checks on pull requests, or when the job is red and the log does not explain it.

The action at the root of the repository runs the check scripts on the pull request, whichever tool wrote the change. It needs Python 3.10 or newer on the runner, which GitHub's hosted runners have.

```yaml
name: Diff integrity
on: pull_request
permissions:
  contents: read
jobs:
  integrity:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0          # the script needs the commit where the branch started
      - uses: Rtur2003/Claude-Code-Promts-Skills@v4.0.1
        with:
          exclude: "^tests/fixtures/"
```

## Inputs

| Input | Default | Meaning |
|---|---|---|
| `base` | the pull request's base branch | Git ref to compare with. Needed when the workflow does not run on `pull_request` |
| `checks` | `diff-integrity dependency-check` | Checks to run, separated by spaces. Also available: `workflow-audit`, `migration-check`, `privacy-check`, `locale-check`, `a11y-check`, `claude-api-scan` |
| `strict` | `false` | Fail on MEDIUM findings too |
| `exclude` | none | Regular expression of paths that every check ignores, also when a file there cannot be read |
| `fail-on-allow` | `false` | Fail when the pull request adds an `integrity-allow` mark. Without it, each new mark is a notice |
| `annotations` | `true` | Mark the findings on the changed lines |
| `sarif-file` | none | Write a SARIF 2.1.0 file to this path, also when the job fails |
| `dependencies` | `true` | `false` turns off `dependency-check` and with it all network access |
| `private` | none | Package name patterns that are never sent to a registry, such as `@acme/*` |
| `osv` | `false` | Also ask osv.dev about known vulnerabilities in the added versions |

## Results

| Exit code | Meaning |
|---|---|
| 0 | Nothing blocking. A check that has nothing to look at in this pull request, or only excluded files, says so and passes |
| 1 | At least one HIGH finding, or MEDIUM with `strict` |
| 2 | A check could not run or could not judge the change: no base, no common history, a misspelled check name, a registry that did not answer, or only test files in a language without patterns |

The log and the job summary hold the full reports. Annotations are the short form: GitHub shows only a limited number for each step, so use the summary as the complete list.

The title of the pull request counts as a claim: "Fix the cart total" on a change that touches no product file and only edits an expected value is a HIGH finding.

Known key formats, passwords in addresses, and values after names such as `token=` are replaced by `***` in the log, the summary, the annotations, and the SARIF file. That is a safety net, not a scanner: a credential in the diff is already public, so revoke it.

Text from the pull request is printed between `::stop-commands::` markers, because the runner would otherwise obey a changed line that looks like a workflow command. Give the job no more than `contents: read`.

## Findings in the Security tab

```yaml
permissions:
  contents: read
  security-events: write
# ... in the steps:
      - uses: Rtur2003/Claude-Code-Promts-Skills@v4.0.1
        with:
          sarif-file: apei.sarif
      - if: always()
        uses: github/codeql-action/upload-sarif@v4
        with:
          sarif_file: apei.sarif
```

The token of a pull request from a fork is read-only, so the upload step fails there. Skip it for forks, or rely on the annotations.
