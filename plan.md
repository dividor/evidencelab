# Plan: RDS password rotation on AWS (Terraform only, no app changes)

## Problem
The RDS-managed master password (`manage_master_user_password = true`, `deploy/aws/data.tf`) rotates every
7 days. ECS copies it into the containers once, at task start (`POSTGRES_PASSWORD`, `deploy/aws/ecs.tf`).
After the 12 Dec 2026 rotation, the prod API's new connections were refused, and Microsoft sign-in failed
from 14 to 16 Dec (shown as `OAUTH_USER_ALREADY_EXISTS`). It was fixed by forcing a new deployment of `api`.

## Decided
- No app code changes.
- Rotate every 90 days.
- After each rotation, restart `api` and `mcp` automatically (implemented below). Remove it if the developer
  prefers another way.

## Changes on this branch (uncommitted)
- `deploy/aws/db_password_rotation.tf`: `aws_secretsmanager_secret_rotation` on the RDS secret,
  `automatically_after_days = var.db_password_rotation_days`, `rotate_immediately = false`.
- `deploy/aws/variables.tf`: `db_password_rotation_days` (default 90; 1-1000, whole days).
- `deploy/aws/tests/deployment.tftest.hcl`: default 90, no immediate rotation, an out-of-range value is
  refused. `terraform test`: 127 passed.
- `docs/admin/cloud-deployment.md`, `CHANGELOG.md` (Unreleased + Upgrade Notes).

## Restart automation (on this branch, `deploy/aws/db_password_rotation.tf`)
An EventBridge rule on Secrets Manager `RotationSucceeded` (confirmed in CloudTrail for the 12 Dec rotation:
`source` aws.secretsmanager, `detail.additionalEventData.SecretId` = the secret ARN) triggers a Step Functions
state machine (`aws-sdk:ecs:updateService`, `ForceNewDeployment`) or a Lambda that redeploys `api` and `mcp`,
plus a CloudWatch alarm on failure to `alert_emails`.

## Before 20 Dec 2026 (next rotation), by hand
    aws secretsmanager rotate-secret --profile evlab-prod \
      --secret-id 'rds!db-4d857f17-f793-4335-be5f-fe8b7ba83a6e' \
      --rotation-rules AutomaticallyAfterDays=90 --no-rotate-immediately
Check dev's secret too.
