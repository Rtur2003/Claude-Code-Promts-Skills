---
name: container-check
description: Checks Dockerfiles, compose files, and Kubernetes manifests for root users, secrets in images, floating tags, missing probes and resources, and Services that reach no pod. Use when writing or reviewing a Dockerfile, docker-compose.yml, or k8s YAML, or when a Service has no endpoints or a pod is OOMKilled.
argument-hint: "[path ...] [--base main]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/check_containers.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/check_containers.py" *)
---

# Container check

Container files are valid on their own and still do not fit together: a Service that selects no pod, a `COPY . .` that takes `.env` along, a disruption budget that blocks every node upgrade. This script reads the files together. It builds and starts nothing.

## Run it

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/check_containers.py"                         # everything in the project
python3 "${CLAUDE_SKILL_DIR}/scripts/check_containers.py" k8s/ Dockerfile         # folders or files
python3 "${CLAUDE_SKILL_DIR}/scripts/check_containers.py" --base main             # what this branch adds, and HIGH findings it causes on older lines
helm template ./chart | python3 "${CLAUDE_SKILL_DIR}/scripts/check_containers.py" -
kubectl kustomize overlays/prod | python3 "${CLAUDE_SKILL_DIR}/scripts/check_containers.py" -
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Exit code 0 = no HIGH finding, 1 = HIGH finding (`--strict`: MEDIUM too), 2 = something was not checked, or nothing was found. Helm templates are not YAML until they are rendered, so a chart gives 2 until you pipe `helm template` in. A comment `# apei-allow: reason` accepts a finding.

## What the findings mean

| Where | Findings |
|---|---|
| Dockerfile | `secret-in-image`, `secret-copied` (HIGH in the final stage), `secret-in-build-arg`, `runs-as-root`, `floating-base`, `context-leak`, `download-pipe`, `ignored-cmd` (MEDIUM), `apt-lists`, `apt-update-alone` (LOW) |
| Compose | `secret-in-file`, `privileged`, `docker-socket`, `published-database`, `missing-dockerfile`, `floating-image` |
| Kubernetes, one object | `privileged`, `docker-socket`, `removed-api`, `root-refused` (HIGH), `runs-as-root`, `host-access`, `secret-in-file`, `floating-image`, `heap-above-limit` (MEDIUM) |
| Kubernetes, rights | `cluster-admin` (HIGH for the `default` account or for everyone), `open-to-everyone` (HIGH), `wildcard-role` (MEDIUM) |
| Kubernetes, objects together | `dead-selector`, `dead-port`, `missing-key` (HIGH), `dead-scaler`, `scaler-without-request`, `no-readiness`, `no-resources`, `blocked-drain` (MEDIUM), `same-probes` (LOW) |

A password inside an address, such as `postgres://user:password@host`, counts as a secret in all three kinds of file.

What HIGH asks for:

- A secret in an image or a repository is out. Change it at its source first, then the file. Deleting it in a later layer or commit does not help.
- `dead-selector` and `dead-port` mean that the Service has no endpoint. Fix the label or the port name, then look at `kubectl get endpointslices`.
- `removed-api` is rejected by every cluster from that version on. Fields moved too, so check the result with kubeconform or `kubectl apply --dry-run=server`.

`runs-as-root` needs judgment. Some official images start as root and drop the rights in their entrypoint; the script looks for `gosu`, `su-exec`, and `setpriv`, but not inside a base image. When you add `USER`, give that user the folders it writes to, or the container fails at start.

## A pod that does not run

`kubectl describe pod` and `kubectl logs --previous` say what happened; these places in the files say why. Look here first, then debug the program.

| State | Look at |
|---|---|
| `OOMKilled`, exit code 137 | `limits.memory` against the heap: `-Xmx`, `--max-old-space-size`, `GOMEMLIMIT`, number of workers. `heap-above-limit` finds the first two |
| `CrashLoopBackOff` | Exit 1: a missing variable, or a folder the user cannot write. Exit 126 or 127: `command` hides the entrypoint, or the image has no shell. Exit 0: the program is a job, not a server. Restarts at a steady interval without an error: the liveness probe, so add a `startupProbe` |
| `CreateContainerConfigError` | A ConfigMap, a Secret, or a key that does not exist (`missing-key`), or `root-refused` |
| `ImagePullBackOff` | Name, tag, `imagePullSecrets`, and the platform of the image (arm64 or amd64) |
| `Pending` | Requests larger than any node, a volume claim without a matching class, taints, a node selector |
| Running, but no traffic | `dead-selector`, `dead-port`, a readiness probe on the wrong port or path |

## Traps

- `ARG` and `ENV` both [stay in the image](https://docs.docker.com/build/building/secrets/), also when a later step unsets them. Use `RUN --mount=type=secret`.
- `:ro` on the Docker socket protects the file, not the API behind it. Whoever can talk to it can start a privileged container.
- `ports: "5432:5432"` listens on every interface, and Docker's rules come [before ufw](https://docs.docker.com/engine/network/packet-filtering-firewalls/#docker-and-ufw). Write `127.0.0.1:5432:5432`.
- A liveness probe is optional, and a bad one is worse than none. The same check as readiness is [common practice](https://kubernetes.io/docs/concepts/workloads/pods/probes/), but with a higher `failureThreshold`, so that a slow dependency takes pods out of the Service instead of restarting all of them.
- Do not add a CPU limit because a linter wants one. A memory limit and a CPU request matter; a CPU limit throttles.
- `containerPort` is a label for people. A wrong number there breaks nothing, but a named `targetPort` has to exist.
- `minAvailable: 1` with one replica never lets the pod go, so [the drain never completes](https://kubernetes.io/docs/tasks/run-application/configure-pdb/).
- `Dockerfile.dockerignore` next to a Dockerfile replaces the `.dockerignore` of the build context.
- A Deployment with a `ReadWriteOnce` volume can hang in a rolling update: the new pod may land on another node while the old one holds the volume. Use `strategy: Recreate` or a StatefulSet.

## Limits and better tools

- It reads what is in the files. Labels that kustomize, an operator, or an admission webhook adds are not visible; pipe rendered output in where you can.
- The build context is taken from compose, or guessed from where the `COPY` sources lie. The message says when it is assumed.
- Folders named `testdata` or `fixtures` are left out unless you name them.
- For style and shell rules in Dockerfiles use [hadolint](https://github.com/hadolint/hadolint), for the full Kubernetes rule set [kube-linter](https://docs.kubelinter.io/), for schemas and versions [kubeconform](https://github.com/yannh/kubeconform), and for vulnerabilities in the image a scanner such as trivy. This script is for the mistakes between the files, and for places where you cannot install those.

## Measured

On 24 December 2026, after the rules for rights, autoscalers, keys, and addresses: on 14 projects not used for tuning, picked because they contain such objects, 10 HIGH, all what the message says: 4 `cluster-admin` for the `default` account, 4 removed APIs, a privileged container, and a `runAsUser: 0` next to `runAsNonRoot: true`. On 52 other public projects the new rules gave no HIGH and seven findings below it.

On 23 December 2026, on ten projects not used while writing the rules (1,139 files, among them harbor, kserve, and linkerd2): 65 HIGH findings, two of them false; both patterns were then fixed. On all 41 projects together (7,348 files), 75 HIGH remain. None was judged false on reading, but most are in old release manifests, archived examples, and demo keys, so read the path before you act.

## Remember

> Most container files are fine one by one. Check what reaches what, and what gets copied along.
