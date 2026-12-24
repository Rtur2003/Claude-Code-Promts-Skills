---
name: plan-risk
description: Lists what a Terraform, OpenTofu, CloudFormation, or Pulumi plan would destroy, replace, open to the internet, or stop protecting. Use before terraform apply, when reviewing an infrastructure change, or when asking whether a plan deletes a database. Never prints values.
argument-hint: "[plan.json | changeset.json | - ]"
allowed-tools: Bash(python "${CLAUDE_SKILL_DIR}/scripts/read_plan.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/read_plan.py" *)
---

# Plan risk

A plan can run to thousands of lines, and the replacement of a database looks much like the update of a tag. This script reads the JSON form of the plan and lists the few changes that cannot be taken back.

## Run it

```bash
terraform plan -out tfplan && terraform show -json tfplan > plan.json      # or: tofu
python3 "${CLAUDE_SKILL_DIR}/scripts/read_plan.py" plan.json

aws cloudformation describe-change-set --stack-name S --change-set-name C --include-property-values > plan.json
pulumi preview --json > plan.json
```

On Windows, run `python` instead of `python3`. Outside Claude Code, `${CLAUDE_SKILL_DIR}` is the folder of this file. Without a file it reads standard input. Making a plan talks to the cloud account and locks the state, so ask before you run one yourself; reading a file does neither.

Exit code 0 = no HIGH finding, 1 = HIGH finding, 2 = something could not be judged. A value that exists only after apply, such as a policy with the ARN of a new resource, is listed as not checked and gives 2; `--accept-unknown` keeps the list and drops the 2. `--allow 'aws_db_instance.old=reason'` accepts the findings on one address.

**Treat the JSON file as a secret.** `terraform show -json` writes sensitive values [in plain text](https://developer.hashicorp.com/terraform/cli/commands/show). Do not open it, commit it, upload it as an artifact, or paste it. The script prints addresses, attribute names, and ports, never a value.

## What the findings mean

| Finding | Severity | What it says |
|---|---|---|
| `data-loss` | HIGH | A resource that holds data is deleted or replaced, with the attribute that forces it. MEDIUM when CloudFormation is not sure |
| `open-to-internet` | HIGH for SSH, databases, or every port; MEDIUM for others | A new opening for `0.0.0.0/0`, `::/0`, or the two halves of it. Ports 80 and 443 are not reported. MEDIUM too when something private becomes public: a subnet that hands out public addresses, a route table that now leads to an internet gateway, a load balancer, a cluster API |
| `secret-output` | HIGH when the value or its source is a secret, MEDIUM by name | An output without `sensitive = true`. The plan and the CI log print it |
| `admin-access`, `public-access` | HIGH, MEDIUM | `*` on `*`, a new owner or admin role, a policy open to everyone, a role that any GitHub repository can assume |
| `public-storage` | HIGH, MEDIUM | A bucket or container that becomes readable by everyone |
| `protection-off`, `safeguard-removed` | HIGH, MEDIUM | Deletion protection, backups, encryption, versioning, or an audit log that ends |
| `destroyed` | MEDIUM | No data store, but its address, name servers, local disk, or generated password is gone |
| `rename-without-moved`, `count-shift` | MEDIUM | The code moved, not the infrastructure. A `moved` block or `for_each` avoids the destruction |
| `left-behind` | LOW | It leaves the state and keeps running |

After the findings come drift (what somebody changed by hand, and whether this plan undoes it), Terraform actions that the apply runs beside the resources, moved and imported counts, and a table of creates, updates, replacements, and deletes per type.

## What to do with a data-loss finding

1. Read the attribute that forces it. Often it was changed by accident: a new default in a module, another order of zones, an upgraded provider.
2. If only the code moved, add a `moved` block and plan again. The finding has to disappear.
3. If it is meant: name the backup, its age, and who restored one before. Then let the person decide. Never answer this one yourself.
4. Turning off `deletion_protection` and destroying are two applies on purpose. Do not fold them into one.

## Traps

- `terraform plan -json` is an event stream without values. The script needs `terraform show -json <plan file>`.
- OpenTofu writes the same format, without `complete`. It does not say that a plan was limited with `-target` or `-exclude`, so a clean result may cover half of the change. The script notes it; ask how the plan was made. An encrypted plan file has to go through `tofu show -json` first.
- `sensitive = true` hides an output on the screen. It still lies in the state, and `terraform output -raw` prints it.
- A subnet that becomes public changes nothing for machines without a public address. Look at which subnets use the route table, and what stands in them.
- `create_before_destroy` does not save data. The new database is empty.
- Changing `backup_retention_period` from 0 to another number, or back to 0, causes an [outage of the RDS instance](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_WorkingWithAutomatedBackups.BackupRetention.html).
- `google_project_iam_binding` replaces all members of the role, and `google_project_iam_policy` the whole policy ([docs](https://registry.terraform.io/providers/hashicorp/google/latest/docs/resources/google_project_iam)). A plan that "adds" one can take access away from people it does not show.
- A CloudFormation change set of a parent stack does not list what happens in nested stacks. Each has its own.
- A clean plan says nothing about an apply an hour later. Apply the saved plan file, not a new plan.

## Limits and better tools

- It judges what changes, not what was already open before. For the full state of the code, use [checkov](https://www.checkov.io/) or [trivy](https://trivy.dev/); for your own rules, [conftest](https://www.conftest.dev/).
- It knows about 180 types that hold data, mostly AWS, Google Cloud, Azure, Kubernetes, and Cloudflare. A type it does not know appears only in the table: read the replace and delete columns.
- It does not follow a security group to what is behind it, or a policy through conditions.
- Pulumi types are mapped to Terraform names; Azure Native types mostly appear in the table only.

## Measured

On 23 December 2026, on 93 public Terraform plan files not used while writing the rules (362 resources, from the test data of trivy, regula, terraform, conftest, policy-engine, and terrascan): 44 HIGH and 6 MEDIUM findings, none judged false on reading. Such files mostly create resources; real plans that destroy a database are rarely published, so those rules rest on tests and a few samples. CloudFormation was tried on the four change sets in the AWS documentation, and Pulumi only on made-up previews.

On 24 December 2026, 103 plan files from the tests of trivy, checkov, regula, conftest, policy-engine, terrascan, infracost, and terraform-json (551 resources, 93 outputs): the new rules added four `secret-output`, all for one output called `secret` in copies of the same plan, whose value the plan does not show. No published plan with a subnet that becomes public was found except one made-up example, where it is reported. The 41 sample outputs in the sources of Terraform and OpenTofu are read; the two that describe a failed plan give exit code 2.

## Remember

> Read the replacements first. A plan with one replaced database and two hundred harmless updates is a dangerous plan.
