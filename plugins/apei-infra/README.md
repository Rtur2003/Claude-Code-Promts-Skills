# apei-infra

Checks for the things that run your software: CI workflows, infrastructure plans, containers, and alerts. The four checks are Python scripts that read your files: no install step, no network, nothing of your project is executed.

```text
/plugin install apei-infra --marketplace Rtur2003/Claude-Code-Promts-Skills
```

| Skill | Use it for |
|---|---|
| [`workflow-audit`](skills/workflow-audit/SKILL.md) | GitHub Actions workflows that a stranger can take over or start with a comment, unpinned actions, and AI agent steps open to everyone |
| [`plan-risk`](skills/plan-risk/SKILL.md) | What a Terraform, OpenTofu, CloudFormation, or Pulumi plan would destroy, expose, or stop protecting |
| [`container-check`](skills/container-check/SKILL.md) | Dockerfiles, compose files, and Kubernetes manifests, whether they fit together, and which file facts explain a pod that is OOMKilled or not ready |
| [`slo-check`](skills/slo-check/SKILL.md) | Error budgets and burn rates, Prometheus rules, metric labels, and runbooks with dead commands |

Claude loads the skill that fits when you ask, for example, "is it safe to apply this plan?" or "why does my Service have no endpoints?".

## What a result looks like

From four small sample files, shortened:

```text
workflow-audit: 2 high, 0 medium; 1 file checked
HIGH   .github/workflows/preview.yml:15  [pr-code-in-privileged-job] `pull_request_target` checks out a stranger's code
       (`github.event.pull_request.head.sha`), then runs it with secrets (DEPLOY_TOKEN): npm ci. ...

plan-risk: 2 high, 0 medium; 3 resources checked
HIGH   module.db.aws_db_instance.main  [data-loss] Replacing it destroys the old resource, and with it the database.
       Forced by a change to `db_subnet_group_name`. `skip_final_snapshot` is true, so no copy is kept. ...
type                 create  update replace  delete
aws_db_instance           -       -       1       -

container-check: 1 high, 1 medium; 1 file checked
HIGH   k8s/web.yaml:19  [dead-selector] Service `checkout` selects no pod: `app` does not match the pod labels of
       Deployment `checkout` (k8s/web.yaml:1). Requests get no endpoint.

page   1h/5m burn rate 13.44 (over 1.344%, 2% of the budget): FIRES
```

Exit code 0 means nothing blocking was found, 1 means a HIGH finding (or an alert that fires), and 2 means that something could not be checked, which is never a pass. For CI, `--format github` writes annotations and `--format sarif` a report. All but `plan-risk` take `--base main` to report only what a branch adds, and HIGH findings that it causes on older lines.

## What it does not do

It does not see your cloud account, your cluster, your repository settings, or your Prometheus server. Each skill names the tool that does: zizmor, checkov, kube-linter, promtool, and others. Where you can install those, use them as well.

Requires Python 3.10 or newer. License: [MIT](LICENSE).
