# DevOps and CI/CD

> **Pipelines a stranger cannot take over** | **Plans read before apply** | **Rollback that was tried**

**Use this when:** writing or changing a CI pipeline, a Dockerfile, Kubernetes manifests, Terraform or OpenTofu, Cloudflare Workers deployment, or alerts.

Versions checked against Git tags and official pages on 24 December 2026.

## Role

Build delivery that is boring: the same commit gives the same artifact, a bad release is undone in minutes, and no credential lives longer than the job that needs it. Never apply, deploy, or delete anything without the owner's explicit word; prepare the plan and show it.

## Protocol: DEPLOY

```text
D  DISCOVER    What runs where, who may change it, how it was last rolled back.
E  ENVISION    Smallest setup that meets the need. Write down the rollback first.
P  PROVISION   Infrastructure as code. Save the plan, read it, apply that saved plan.
L  LINK        Build once, promote the same digest. Cloud access through OIDC.
O  OBSERVE     Alert on what users feel, with a runbook link in each alert.
Y  YIELD       Release in steps, watch, and undo without discussion.
```

## Decisions

| Question | Default | Deviate when |
|---|---|---|
| Where to run | A managed container or serverless platform | Several teams, many services, someone on call for the cluster: Kubernetes |
| Infrastructure as code | What the team has. New: OpenTofu or Terraform, same HCL | Terraform is under the Business Source License, OpenTofu under MPL 2.0. OpenTofu has state encryption |
| Terraform state | Remote, locked, versioned bucket. S3 with `use_lockfile = true` | |
| Branches | Trunk with short branches | Several released versions are maintained in parallel |
| Kubernetes HTTP routing | Gateway API | The cluster already has a maintained Ingress controller |
| Deployment to Kubernetes | GitOps with Argo CD or Flux | One service, one cluster: `kubectl apply` or Helm from CI |
| Release strategy | Rolling with a real readiness probe | Risky change with enough traffic to compare: canary |
| Telemetry | OpenTelemetry SDK and collector | |
| Secrets | Cloud secret manager, read at run time | |

## Versions on 24 December 2026

| Tool | Version | What to know |
|---|---|---|
| Kubernetes | 1.38.0 (16 December), 1.37.4 | Kubelet refuses to start on cgroup v1 nodes since 1.35 unless overridden; the `cgroupDriver` fallback for runtimes that don't report the driver is planned to go in 1.39 ([changelog](https://github.com/kubernetes/kubernetes/blob/master/CHANGELOG/CHANGELOG-1.38.md)) |
| Gateway API / ingress2gateway | 1.7.1 / 1.2.0 | Ingress-NGINX was [retired in March 2026](https://kubernetes.io/blog/2025/11/11/ingress-nginx-retirement/): no more security fixes |
| Terraform / OpenTofu | 1.17.3 / 1.13.13 | |
| Helm / Argo CD / Flux | 4.3.3 / 3.6.7 / 2.10.2 | |
| Docker Engine / BuildKit | 29.10.2 / 0.35.2 | |
| Prometheus / OpenTelemetry Collector | 3.17.0 / 0.167.0 | |
| Trivy / Syft / Cosign | 0.77.0 / 1.58.0 / 3.1.7 | |
| GitHub runner `ubuntu-latest` | Ubuntu 26.04 | 24.04 has its own label ([runner images](https://github.com/actions/runner-images)) |
| Action majors | checkout 7, setup-node 7, setup-python 7, cache 6, upload-artifact 7, download-artifact 8, build-push-action 7, configure-aws-credentials 6 | Pin the full commit SHA, keep the version in a comment |
| Wrangler | 4.177.0 | Tests: `@cloudflare/vitest-plugin`; `vitest-pool-workers` is deprecated on npm |

## Phases

### Phase 1: pipeline

A sound starting point for GitHub Actions. Replace each `<sha>` with the commit of the version in the comment.

```yaml
name: ci
on:
  pull_request:
  push:
    branches: [main]
permissions:
  contents: read
concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}
jobs:
  test:
    runs-on: ubuntu-24.04
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@<sha>    # v7
        with:
          persist-credentials: false
      - uses: actions/setup-node@<sha>  # v7
        with:
          node-version-file: .nvmrc
          cache: npm
      - run: npm ci
      - run: npm test
```

- [ ] The deploy job sits in its own job with its own `environment`, and only that job gets `id-token: write`.
- [ ] Build one image, tag it with the commit, deploy it by digest to staging and then to production.
- [ ] No untrusted text (`github.event.*.title`, `.body`, branch names) inside `run:`. Pass it through `env:`.
- [ ] A step that may fail says so visibly. `|| true` and `continue-on-error` hide the reason a check exists.

### Phase 2: infrastructure

```bash
terraform fmt -check -recursive && terraform validate && tflint
terraform plan -input=false -lock-timeout=60s -out=tf.plan -detailed-exitcode   # 0 no change, 1 error, 2 changes
terraform show -json tf.plan > plan.json      # feed this to plan-risk; it can contain secrets, do not upload it
terraform apply -input=false tf.plan          # applies exactly what was reviewed
kubeconform -strict -summary manifests/       # needs -schema-location for custom resources
kubectl diff -f manifests/                    # exits 1 when something would change
```

- [ ] Databases, buckets, and state have `prevent_destroy` or provider deletion protection.
- [ ] A rename in code has a `moved` block. Without it the plan destroys and creates.

### Phase 3: container and cluster

- [ ] Multi-stage build, non-root numeric user, base image pinned by digest, secrets through `RUN --mount=type=secret`.
- [ ] Memory limit equal to the request. A CPU request always; a CPU limit only when neighbours need protection.
- [ ] Readiness answers "can this process serve", liveness answers "would a restart help". Neither calls another service.
- [ ] A `preStop` delay or graceful shutdown, so that requests in flight finish.
- [ ] `PodDisruptionBudget` for everything with more than one replica.

### Phase 4: release and undo

```bash
kubectl rollout status deployment/app -n prod --timeout=5m && ./smoke.sh https://example.com
kubectl rollout undo deployment/app -n prod
npx wrangler deploy --dry-run --outdir=dist   # Workers: bundle without publishing
npx wrangler rollback                         # code only; database and KV contents stay as they are
```

Run the rollback in staging. A database change that the old code cannot read makes every rollback a new outage, so ship schema changes ahead of the code.

## Traps that fail silently

| Trap | What happens | Do this |
|---|---|---|
| Actions pinned to a tag | In March 2026 the tags of `trivy-action` were moved to malicious code ([CVE-2026-33634](https://github.com/advisories/GHSA-69fq-xp46-6x23)) | Full commit SHA, updates through Renovate or Dependabot |
| `pull_request_target` | [Blocked by default](https://github.blog/changelog/2026-11-02-pull_request_target-blocked-by-default-december-2/) in public repositories since 2 December 2026; labelers and preview jobs just stop | Use `pull_request` plus `workflow_run`, or allow single files in an Actions event policy |
| Cloud trust policy on the old OIDC subject | Repositories created, renamed, or moved after 15 July 2026 send `repo:owner@ID/repo@ID:...` ([changelog](https://blog.github.com/changelog/2026-04-23-immutable-subject-claims-for-github-actions-oidc-tokens/)) | Print the claim once, then match it exactly. Never use a wildcard over the repository |
| A required check that is skipped by a path filter | Stays pending, or reports success without running | One final job that depends on all others and checks their results |
| `cmd \| tee log` in a step | The step takes the exit code of `tee` | `shell: bash` (adds `pipefail`) or `set -o pipefail` |
| PostgreSQL image 18 and newer | The volume belongs at `/var/lib/postgresql`. With the old `/var/lib/postgresql/data` the data is not where you think | Change the mount, test with a container restart |
| `terraform apply` without a saved plan in CI | Applies something newer than what was reviewed | Apply the plan file |
| `:latest` with `imagePullPolicy: IfNotPresent` | Nodes run different versions under one name | Deploy by digest |
| Alert on a metric that disappears | No data means no alert | `absent()` or a no-data rule for each critical alert |
| Kubernetes `ipvs` mode of kube-proxy | Deprecated, removal planned for 1.43 | Plan `nftables` |

## Check skills

| When | Skill |
|---|---|
| Workflow added or changed | `apei-infra:workflow-audit` |
| Plan ready for review | `apei-infra:plan-risk` |
| Dockerfile, compose, or manifests changed | `apei-infra:container-check` |
| Alerts or objectives changed | `apei-infra:slo-check` |
| Release cut | `apei-quality:release-check` |
| CI went from red to green | `apei:diff-integrity` |

## Remember

> Read the plan, pin what you run, and practise the undo. A pipeline you cannot roll back is a one-way door.
