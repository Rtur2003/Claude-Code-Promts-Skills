# Example: a pipeline and a plan, read before they run

> **Recorded on 24 December 2026.** The findings come from running the checks on the files shown. **Nothing was deployed:** there was no AWS account, no cluster, and no Terraform run. `plan.json` was written by hand in the format that `terraform show -json` produces, so its resources are illustrative.

**For:** developers who deploy to the cloud and have nobody who reviews infrastructure.
**Prompt:** [Cloud & Infrastructure](../agents/cloud-infrastructure-prompt.md) · **Skills:** [`workflow-audit`](../../../plugins/apei-infra/skills/workflow-audit/SKILL.md), [`container-check`](../../../plugins/apei-infra/skills/container-check/SKILL.md), [`plan-risk`](../../../plugins/apei-infra/skills/plan-risk/SKILL.md)

## The task

A Node API is built, pushed to a registry, and rolled out to Kubernetes on every push to `main`. The pipeline works. The question is what it would let through.

## Analyze: the pipeline that works

The first version gave one permission block to all jobs and used action tags:

```yaml
permissions:
  contents: read
  id-token: write
jobs:
  test: …
  build-and-push: …
      - uses: aws-actions/configure-aws-credentials@v6
  deploy: …
```

```text
$ audit_workflows.py
MEDIUM deploy.yml:31  [unpinned-action] aws-actions/configure-aws-credentials@v6 follows a tag that its owner
       can move; it receives AWS_ROLE_ARN.
MEDIUM deploy.yml:35  [unpinned-action] aws-actions/amazon-ecr-login@v2 follows a tag that its owner can move.
LOW    deploy.yml:12  [wide-token] 3 jobs inherit write access to id-token. Set it on the job that needs it.

$ check_containers.py
MEDIUM Dockerfile:3  [context-leak] There is no .dockerignore to exclude .git, so COPY . puts it into the image.
MEDIUM Dockerfile:6  [runs-as-root] The final stage never sets USER.
```

The `wide-token` line matters more than "LOW" sounds: `npm ci` runs install scripts of every dependency, and in this version it ran in a job that could ask for cloud credentials.

## Plan

1. Pin every action to a commit, with the version as a comment.
2. Give `id-token: write` only to jobs that talk to AWS, and use two roles: one may push images, one may deploy.
3. Deploy the digest that was built, not a tag.
4. Run as a normal user, and keep `.git` out of the image.

## Execute

```yaml
permissions:
  contents: read

concurrency: deploy-production   # one at a time, never cancelled half way

jobs:
  image:
    runs-on: ubuntu-26.04
    timeout-minutes: 20
    permissions:
      contents: read
      id-token: write
    outputs:
      digest: ${{ steps.push.outputs.digest }}
      registry: ${{ steps.ecr.outputs.registry }}
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - uses: aws-actions/configure-aws-credentials@789683517d297d8e6dae7a179e3ab5483a61a739 # v6.3.3
        with:
          role-to-assume: ${{ vars.BUILD_ROLE_ARN }}
          aws-region: us-east-1
      - uses: aws-actions/amazon-ecr-login@4e2d8e39d7a39068ab482ed3757ebcfbe06f5e47 # v2.2.1
        id: ecr
      - id: push
        env:
          IMAGE: ${{ steps.ecr.outputs.registry }}/api-server:${{ github.sha }}
        run: |
          docker build --tag "$IMAGE" .
          docker push "$IMAGE"
          echo "digest=$(docker inspect --format '{{index .RepoDigests 0}}' "$IMAGE" | cut -d@ -f2)" >> "$GITHUB_OUTPUT"

  deploy:
    needs: [test, image]
    runs-on: ubuntu-26.04
    timeout-minutes: 15
    environment: production        # reviewers and the role's trust policy hang on this name
    permissions:
      id-token: write
    steps:
      - uses: aws-actions/configure-aws-credentials@789683517d297d8e6dae7a179e3ab5483a61a739 # v6.3.3
        with:
          role-to-assume: ${{ vars.DEPLOY_ROLE_ARN }}
          aws-region: us-east-1
      - env:
          IMAGE: ${{ needs.image.outputs.registry }}/api-server@${{ needs.image.outputs.digest }}
        run: |
          aws eks update-kubeconfig --name main
          kubectl set image deployment/api-server api="$IMAGE" -n production
          kubectl rollout status deployment/api-server -n production --timeout=300s
```

The `test` job runs `npm ci && npm test` with `contents: read` and nothing else.

```text
workflow-audit: 0 high, 0 medium; 1 file checked
container-check: 0 high, 0 medium; 3 files checked
```

## Iterate: the next change is a Terraform plan

"We only turn on encryption, open the port for the reporting tool, and add one instance."

```text
$ read_plan.py plan.json
plan-risk: 2 high, 0 medium; 3 resources checked
HIGH   aws_db_instance.main  [data-loss] Replacing it destroys the old resource, and with it the database.
       Forced by a change to `storage_encrypted`.
HIGH   aws_security_group_rule.db  [open-to-internet] It lets the whole internet in on port 5432 (PostgreSQL).

total                         1       1       1       -
```

Encryption cannot be switched on for an existing RDS instance, so the AWS provider deletes it and creates an empty one. The way that keeps the data: snapshot, copy the snapshot with encryption, restore from the copy, switch over. That is a maintenance window and a decision for the owner, not a line in a pull request.

For the port, name the address range of the reporting tool, or let it connect through a private network.

## What this shows

- Everything here was found by reading files, before anything ran.
- The dangerous line in the plan was the one with the best intention.
- Not checked: whether the roles in AWS are as narrow as their names, whether the health checks of the app work, and whether a backup can be restored. Those need the account.
