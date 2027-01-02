# Deploying to Cloud Platforms

Evidence Lab runs as a set of containers. On one machine, Docker Compose runs them all, databases included (see [Running from the Published Image](docker-images.md)). On a cloud's managed container service the same images run, with three differences:

- Each service can run several copies behind a load balancer.
- The databases and file storage are the cloud's managed services, not containers.
- A few settings tell the containers where everything is.

This page describes that layout and its settings, with tested example deployments for AWS, Azure and Google Cloud.

**What this guide covers**

| Section | What it covers |
|---|---|
| [The cloud layout](#the-cloud-layout) | What runs where, and why the databases are managed services |
| [Settings](#settings) | The settings a load-balanced deployment needs |
| [Example: AWS](#example-aws) | Amazon ECS on Fargate, with step-by-step deploy and teardown |
| [Example: Azure](#example-azure) | Azure Container Apps, with step-by-step deploy and teardown |
| [Example: Google Cloud](#example-google-cloud) | Cloud Run, with step-by-step deploy and teardown |
| [Your own domain](#your-own-domain) | Which examples can serve your own domain, and how to add one |
| [Not included](#not-included) | What this layout does not cover |

> **These are demonstration deployments, not a production design.** They show that Evidence Lab runs on each cloud's container service and how the parts fit together. Before running a production service, review the deployment for your organisation, including:
>
> - **Security:** Network access, sign-in settings, how keys and passwords are stored and rotated, and where the Terraform state is kept (it holds generated keys).
> - **Reliability:** Sizes and copies for your traffic, database backups and restores, and failover.
> - **Operations:** Monitoring and alerts, log retention, upgrades and running costs.
> - **Your obligations:** Data protection, data residency, and the terms of the documents you load.

## The cloud layout

Every example uses the same layout. Only the names of the cloud services change.

![What runs where in a cloud deployment](../images/admin/cloud-deployment.png)

### What runs where

| Part | Runs as | Notes |
|---|---|---|
| Load balancer | The cloud's load balancer | The only public entry point. It ends HTTPS and sends all traffic to the ui service. |
| ui | Container service, 2 or more copies | The production web app image (`ui/frontend/Dockerfile.prod`). nginx serves the web app, forwards `/api` to the api, and forwards `/mcp` and `/a2a` to the mcp service. It is built for each deployment, because the build fixes the sign-in mode, data sources and branding into the page. |
| api | Container service, 2 or more copies | The published `astrobagel/evidencelab` image. |
| mcp | Container service, 2 or more copies | The same image, started with `python -m mcp_server.http_server`. |
| embedding | Container service, 1 copy, always running | Evidence Lab's embedding server image, `evidencelab-embedding`, published with the same version as the main image. It must keep running, because loading the model takes several minutes. |
| migrate | A job, run before each release starts | The same image, running `alembic upgrade head`. |
| pipeline | A job, run when you ingest documents | The same image, running the pipeline orchestrator. |
| Postgres with pgvector (17 on AWS, 16 on Azure and Google Cloud) | The cloud's managed Postgres | Backups, a standby copy and patching come with the service. |
| Qdrant | Qdrant Cloud, or Qdrant on a small virtual machine | See below. |
| Redis | The cloud's managed Redis | Holds the rate-limit counts that all api and mcp copies share. |
| Documents and page images | The cloud's network file share | Mounted at `/app/data`. The pipeline writes the files and the api serves them. |

The sizes in the figure come from the memory limits in `docker-compose.prod.yml`.

### Why the databases are managed services

Managed container services don't keep a long-running service's disk when it is redeployed or restarted. On Amazon ECS, a block-storage volume attached to a service's container is deleted when the container stops. Azure Container Apps offers Azure Files shares and storage that lasts only as long as each replica. Google Cloud Run's documentation lists network file shares, Cloud Storage buckets and memory. Qdrant needs block storage and does not work on network file systems. So Postgres runs on the cloud's managed Postgres, and Qdrant runs on Qdrant Cloud or on its own virtual machine.

## Settings

Docker Compose needs none of these settings, because the defaults match it. A cloud deployment sets them on the containers listed.

### Where the ui finds the other services

The ui container writes these into its nginx configuration when it starts. If a value is not valid, the container stops with an error.

| Setting | Set on | Default | Set it to |
|---|---|---|---|
| `API_UPSTREAM` | ui | `http://api:8000` | The api service's address, for example `http://api.evidencelab.internal:8000` |
| `MCP_UPSTREAM` | ui | `http://mcp:8001` | The mcp service's address |
| `NGINX_RESOLVER` | ui | `127.0.0.11` (Docker's DNS server) | The cloud network's DNS server |
| `NGINX_REAL_IP_FROM` | ui | `127.0.0.1` (no proxy trusted) | The load balancer's address range, for example `10.0.0.0/16`. Several ranges are separated by commas. |
| `ORIGIN_SECRET` | ui | Empty: nothing refused | Only behind a proxy that adds an `X-Origin-Secret` header with this value (the Azure template's Front Door does). nginx then refuses (HTTP 403) every request without it, except `/health`. 32 to 128 letters and digits. |
| `UI_CSP_POLICY` | ui | Scripts from the site only, plus Google Analytics | Only if the site loads outside assets; see [Outside assets and the Content-Security-Policy](third-party-services.md#outside-assets-and-the-content-security-policy) |

nginx looks up the api and mcp addresses through `NGINX_RESOLVER` while it runs, so it follows a service when the platform replaces it at a new address.

### Visitors' real addresses

Rate limits count requests per visitor address. Behind a load balancer and nginx, every request reaches the api from nginx's address, so without these two settings all visitors share one count.

- **`NGINX_REAL_IP_FROM` on the ui.** nginx takes the visitor's address from the `X-Forwarded-For` header that the load balancer adds. Only proxies in this range are believed, so visitors cannot fake their address. The mcp server rate-limits on the address nginx passes on.
- **`FORWARDED_ALLOW_IPS` on the api.** List the addresses of the ui copies, for example `10.0.0.0/16`. The api then takes the visitor's address from the header nginx sends. Without it, the api trusts only its own machine (`127.0.0.1`).

### Rate limits shared by all copies

| Setting | Set on | Value |
|---|---|---|
| `RATELIMIT_STORAGE_URL` | api, mcp | `redis://<redis-host>:6379/0`, or `rediss://` for Redis over TLS |

Without it, each copy keeps its own counts, so with two copies a visitor gets twice the limit. The sign-in attempt limit (`AUTH_RATE_LIMIT_MAX`) is always counted by each copy separately.

### Postgres over verified TLS

| Setting | Set on | Value |
|---|---|---|
| `PGSSLMODE` | api, mcp, pipeline, migrate | `verify-full` |
| `PGSSLROOTCERT` | api, mcp, pipeline, migrate | The path, inside the container, to the cloud's certificate authority bundle |

Every Postgres connection Evidence Lab makes reads these standard settings. With `verify-full`, a connection is refused unless the server's certificate is signed by that authority and matches `POSTGRES_HOST`. Without them, connections are encrypted when the server supports TLS, but the certificate is not checked.

### Starting the api

Start the api copies without the migration step:

```bash
uvicorn ui.backend.main:app --host 0.0.0.0 --port 8000 --workers 1
```

Run `alembic upgrade head` once, as a job, before new api copies start. If every copy migrated at start-up, as the compose files do, they would run the same migration at the same time.

### Evaluation runs and Brief checks run in one copy

An experiment run or a Brief citation check started from the admin page runs inside the api copy that received the request, and writes its progress to Postgres after every case or passage. A copy that starts up leaves running jobs alone, since another copy may be running them; a job is marked failed only after 15 minutes without progress, with that reason stored on it. So stopping a copy mid-job (a deploy, a scale-down) loses that job, and its page says so a quarter of an hour later; the cases or passages finished until then are kept. On Cloud Run, a container gets CPU only while it handles a request unless `cpu_idle` is set to `false` on it (the example sets that only for the embedding service), so a job in the web service slows down once nobody is polling its page.

## Example: AWS

This example runs Evidence Lab on Amazon ECS with Fargate. The template and scripts are in [`deploy/aws`](../../deploy/aws/).

![What the AWS example deploys](../images/admin/cloud-aws.png)

### What the AWS example deploys

The sizes are the template's defaults. The demo below uses smaller ones.

| Part | AWS service | Default size |
|---|---|---|
| Network | A VPC (`10.0.0.0/16`) across two availability zones. A NAT gateway is in the public subnets, and so is the load balancer unless CloudFront is in front of it. Everything else is in private subnets. An S3 gateway endpoint carries the private subnets' S3 traffic. | One NAT gateway, through which the containers pull images and reach the model providers. AWS charges for every GB the NAT gateway carries, so S3 traffic (moving data in and out, pipeline files, the web app image's layers in ECR) goes through the gateway endpoint instead, which has no charge |
| Load balancer | Application Load Balancer. With a domain, it serves HTTPS with an ACM certificate and redirects HTTP. Without one, it serves plain HTTP on its own address, for testing only. With `cloudfront_enabled`, it is in the private subnets instead and only CloudFront can reach it (see [CloudFront and AWS WAF](#cloudfront-and-aws-waf)). | Idle timeout of 300 seconds, for streaming chat and MCP |
| CloudFront and AWS WAF | Only with `cloudfront_enabled`: a CloudFront distribution serving the site over HTTPS, with an AWS WAF web ACL in us-east-1 | North America and Europe edge locations (`PriceClass_100`) |
| ui | ECS service on Fargate (arm64), running the web app image that the deploy script pushes to ECR | 2 tasks, 0.25 vCPU and 0.5 GB each |
| api | ECS service on Fargate (arm64), `astrobagel/evidencelab` | 2 tasks, 2 vCPU and 8 GB each |
| mcp | ECS service on Fargate (arm64), `astrobagel/evidencelab` | 2 tasks, 0.5 vCPU and 2 GB each |
| embedding | ECS service on Fargate (arm64), `evidencelab-embedding` at the version in `evidencelab_version` | 1 task, 1 vCPU and 4 GB, always running |
| migrate | ECS task on Fargate, run by the deploy script before the services start | 0.5 vCPU, 1 GB |
| pipeline | ECS task on Fargate, run when you ingest documents | 4 vCPU, 16 GB |
| Postgres | Amazon RDS for PostgreSQL 17 (`db_engine_version`), Multi-AZ and encrypted, with its own parameter group (see [Database size, settings and alerts](#database-size-settings-and-alerts)). RDS keeps the password in Secrets Manager. | db.t4g.medium (4 GB of memory; db.t4g.small, 2 GB, is the smallest accepted), 50 GB storage, 7 days of backups |
| Qdrant | Qdrant (`evidencelab-qdrant`, at the version in `evidencelab_version`) on an EC2 instance in a private subnet, or your Qdrant Cloud cluster if you set `qdrant_url`. The instance reads Qdrant's key from its own secret, `<name>/qdrant`, when it starts, with a role that may read that secret and, with `health_alerts`, send the server's memory and disk readings to CloudWatch. It installs Amazon Linux's security updates when it starts and every night at 03:00 UTC. | t4g.medium, 30 GB disk |
| Redis | Amazon ElastiCache (Valkey, compatible with Redis), encrypted in transit. Clients must give a generated password. | cache.t4g.micro |
| Documents and page images | Amazon EFS, mounted at `/app/data` | Elastic throughput |
| Web app image | Amazon ECR repository `<name>/ui`. Each build is pushed under a tag of its own, and ECR refuses to overwrite a tag. ECR checks each image for known vulnerabilities when it is pushed. The tag the ui service runs is kept in the SSM parameter `/<name>/ui-image-tag`. | — |
| Keys and passwords | AWS Secrets Manager: `<name>/app` holds the generated keys and the Redis address with its password, `<name>/qdrant` Qdrant's key for its instance, `<name>/providers` any model provider keys | — |
| Firewall rules (security groups) | ui accepts only the load balancer, on port 80. The api and mcp accept only ui, on ports 8000 and 8001. The embedding server accepts only the api, mcp and the one-off tasks, on port 7997. The databases, file share and Qdrant accept only the api, mcp and the one-off tasks (migrate, pipeline and restore). ui and the embedding server go out to the internet only over HTTPS. | — |
| Model access | An IAM task role for the api, mcp, pipeline and migrate containers, allowed to call only the Amazon Bedrock models `config.json` lists, only in the regions the app calls them in, and only from the NAT gateway's address | — |
| Bedrock call log | Amazon Bedrock's model invocation logging, in each region the app calls Bedrock in: who called which model, and how many tokens, without the text (`bedrock_call_log`) | Kept 365 days |
| Logs | Amazon CloudWatch Logs, one log group per service, `/ecs/<name>/<service>` | 30 days |
| Alerts | With `alert_emails`: CloudWatch alarms, Route 53 checks on the site from outside and AWS's own failure events, all sent by email (see [Alerts on AWS](#alerts-on-aws)) | Off until `alert_emails` is set |
| Security logs | Off unless `security_logs` is set: load balancer, CloudFront, AWS WAF and VPC flow logs in S3, and the Postgres log in CloudWatch (see [Security logs](#security-logs)) | Kept 90 days |
| Backups | AWS Backup: a vault and plan named `<name>` backing up Postgres, the EFS file share and Qdrant's instance | Weekly, kept 35 days |
| Data transfer | A private S3 bucket `<name>-transfer-…` and a restore task with its own role, for moving existing data in | Uploads deleted after 30 days |
| Domain | A Route 53 record pointing at the load balancer, or at CloudFront with `cloudfront_enabled`, if you set a domain | — |

`<name>` is the deployment name you choose. Every resource is tagged `Deployment=<name>`, so the AWS console's Tag Editor can list them all.

What a deploy keeps, and how it is backed up:

- **Postgres** keeps its data across deploys. It starts on the default minor version of `db_engine_version` (PostgreSQL 17 unless set) and keeps that version: AWS applies minor upgrades itself in the weekly maintenance window, so a deploy never upgrades or restarts it. Changing `db_engine_version` only affects a new database; move an existing one to a new major version with an RDS upgrade in the AWS console, or recreate it and load its data back (see Moving existing data in). RDS keeps 7 days of automated backups (`db_backup_retention_days`), and removing the deployment takes a final snapshot unless `db_skip_final_snapshot` is set.
- **The database password** is made by RDS and kept in Secrets Manager. RDS changes it on the first Saturday of January, April, July and October, between 01:00 and 02:00 UTC. Set another time with `db_credentials_rotation_schedule`, a Secrets Manager cron expression in UTC; RDS's own default is every 7 days. The containers receive the password when they start. When the database refuses it, the `api`, `mcp` and pipeline containers read the new one from Secrets Manager and connect with that, so the site keeps working through a change. The template gives them the secret's address in `POSTGRES_PASSWORD_SECRET_ARN` and permission to read that one secret. After each change the `api` and `mcp` services also restart by themselves: Secrets Manager's `Secret Label Updated` event starts a state machine that forces a new deployment of both. If the restart fails, `alert_emails` get an email; then run `aws ecs update-service --cluster <name> --service api --force-new-deployment`, and the same for `mcp`. Setting the schedule doesn't change the password by itself.
- **Qdrant on EC2** keeps its index on the instance's own disk. The instance starts from the newest Amazon Linux image and keeps that image afterwards, so a newer Amazon Linux release never replaces it. Its start-up script runs at every boot. A deploy that changes the script, for example for a new Qdrant version, stops and starts the instance instead of replacing it: Qdrant is unavailable for a few minutes, and the index stays on the disk.
- **Documents and page images** on EFS are kept across deploys.
- **Scheduled backups:** AWS Backup backs up all three (the database, the EFS file share and Qdrant's instance) into a backup vault named after the deployment, every Sunday at 03:00 UTC, and keeps each backup for 35 days. Change this with `backup_schedule` (an AWS Backup cron expression) and `backup_retention_days`, or turn it off with `backups_enabled = false`. Restore from the AWS Backup console: a database or file share restores as a new one, and Qdrant's instance as a new instance with the index on its disk. Removing the deployment deletes the vault and its backups.

### Protection against deletion

A test deployment can be removed in one step. For a deployment with real data, set `deletion_protection = true` in `terraform.tfvars` and run `deploy.sh`. It is off by default. When it is on:

- AWS refuses to delete the database. Removing it still takes a final snapshot, as before.
- The backup vault is locked, so no one can delete a backup before `backup_retention_days` have passed. The vault is not deleted while it holds backups.
- A deleted secret in Secrets Manager can be recovered for 7 days, instead of being deleted at once.
- The transfer bucket and the pipeline files bucket are not deleted while they hold files.
- `teardown.sh` stops before deleting anything.

To remove a protected deployment, set `deletion_protection = false`, run `deploy.sh`, and then run `teardown.sh`. The deploy is needed because the protection is a setting on each AWS resource, and it must be turned off there first.

The vault lock is in governance mode. An administrator with the `backup:DeleteBackupVaultLockConfiguration` permission can remove it, and turning `deletion_protection` off does this. The template never uses compliance mode, which nobody can remove.

### How the AWS services find each other

The api, mcp and embedding services register their addresses in a private DNS namespace, `<name>.internal` (AWS Cloud Map). The template sets these values:

| Container | Setting | Value |
|---|---|---|
| ui | `API_UPSTREAM` | `http://api.<name>.internal:8000` |
| ui | `MCP_UPSTREAM` | `http://mcp.<name>.internal:8001` |
| ui | `NGINX_RESOLVER` | `10.0.0.2`, the VPC's DNS server |
| ui | `NGINX_REAL_IP_FROM` | `10.0.0.0/16` |
| api | `FORWARDED_ALLOW_IPS` | `10.0.0.0/16` |
| api, mcp, pipeline, migrate | `RATELIMIT_STORAGE_URL` | `rediss://:<password>@<ElastiCache endpoint>:6379/0`, from the `<name>/app` secret |
| api, mcp, pipeline, migrate | `POSTGRES_HOST` | The RDS endpoint |
| api, mcp, pipeline, migrate | `PGSSLMODE`, `PGSSLROOTCERT` | `verify-full`, and the RDS certificate bundle for the region |
| api, mcp, pipeline, migrate | `QDRANT_HOST`, `QDRANT_API_KEY` | The Qdrant instance's address and generated key, or your Qdrant Cloud URL and key |
| api, mcp, pipeline, migrate | `EMBEDDING_API_URL` | `http://embedding.<name>.internal:7997` |
| api, mcp, pipeline, migrate | `AWS_REGION` | The deployment's region, used for Amazon Bedrock calls |

`config.json` is too large for a container setting. It travels compressed, and each container writes it to `/app/config.json` when it starts.

### Database size, settings and alerts

**Size.** The database needs at least 2 GB of memory. `db_instance_class` is `db.t4g.medium` (4 GB) by default. The template refuses the micro and nano classes, which have 1 GB or less: Terraform stops with an error that names `db.t4g.small` (2 GB) as the smallest size it accepts. A database with 1 GB ran out of memory, used its disk as memory (swap), and then refused new connections, so the site stopped working until the database was restarted.

**Connections nobody uses.** The database has its own parameter group, named `<name>-` and a number, with these settings:

| Setting | Value | What it does |
|---|---|---|
| `tcp_keepalives_idle`, `tcp_keepalives_interval`, `tcp_keepalives_count` | 60 seconds, 10 seconds, 6 | The server checks a connection that has been silent for a minute, every 10 seconds, and closes it after 6 checks go unanswered. A connection left by a container that stopped or lost its network is closed within about 2 minutes, and its memory freed. |
| `idle_in_transaction_session_timeout` | 10 minutes (`db_idle_in_transaction_timeout_minutes`) | Ends a session that opened a transaction and then sent nothing for that long, so a stuck client can't hold a connection for good. The research assistant keeps a transaction open while it writes an answer, and saves the conversation at the end, so a much shorter limit would lose long answers from the conversation history. `0` turns the limit off. |

`max_connections` is left to RDS, which sets it from the instance's memory. There is no limit on how long one statement may run (`statement_timeout`), because migrations and restores run long statements.

**One restart after upgrading.** A new deployment's database starts with the parameter group. An existing database moves to it on the next deploy, but AWS applies a newly attached group's settings only after the database restarts ([AWS: Associating a DB parameter group](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_WorkingWithParamGroups.Associating.html)). Until then the group shows as `pending-reboot`. Restart the database once, at a quiet time. The site can't reach the database while it restarts.

```bash
aws rds reboot-db-instance --region <region> --db-instance-identifier <name>
aws rds describe-db-instances --region <region> --db-instance-identifier <name> \
  --query 'DBInstances[0].DBParameterGroups'
```

The second command should then show `in-sync`. Later changes to `db_idle_in_transaction_timeout_minutes` apply without a restart, because all four settings are dynamic ([AWS: RDS for PostgreSQL parameters](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Appendix.PostgreSQL.CommonDBATasks.Parameters.html)).

**After a major version upgrade** of an existing database (for example from 17 to 18 in the AWS console), set `db_engine_version` to the new version before the next deploy. A parameter group is made for one major version, so the deploy makes a new one for the new version, moves the database to it and deletes the old one. Then restart the database once more, as above.

**Email alerts.** With `alert_emails` set (see [Limiting and watching AI use](#limiting-and-watching-ai-use)), five CloudWatch alarms watch the database and email the same addresses:

| Alarm | Sends an email when | Setting (default) |
|---|---|---|
| `<name> database low on memory` | Free memory (`FreeableMemory`) stays below the level for 15 minutes | `db_alarm_free_memory_mb` (512 MB) |
| `<name> database using swap` | Swap, disk used as memory (`SwapUsage`), stays above the level for 15 minutes | `db_alarm_swap_mb` (256 MB) |
| `<name> database connections near the limit` | The number of connections (`DatabaseConnections`) stays above the level for 5 minutes | `db_alarm_connections` (150) |
| `<name> database processor busy` | More than this share of the processor (`CPUUtilization`) is used for 15 minutes | `db_alarm_cpu_percent` (80) |
| `<name> database low on disk space` | Free disk space (`FreeStorageSpace`) stays below the level for 15 minutes. The disk doesn't grow by itself: raise `db_allocated_storage_gb` | `db_alarm_free_storage_gb` (10 GB) |

- **Why these levels.** AWS suggests keeping a quarter of a database's memory free, and 512 MB is a quarter of db.t4g.small's 2 GB. The 1 GB database above had 70 MB free and 1 GB of swap the day before it stopped, past both levels.
- **The connections level depends on the size.** Postgres refuses new connections beyond `max_connections`. RDS sets it to the instance's memory in bytes divided by 9,531,392: at most 225 on db.t4g.small and 450 on db.t4g.medium, and a little less in practice, because RDS keeps some memory for itself. On a bigger instance, set `db_alarm_connections` to about 90% of what `SHOW max_connections` returns.
- **What to do.** The email names the setting that holds its level. Look in `pg_stat_activity` for heavy or long queries and for clients holding many connections, or choose a bigger `db_instance_class`.

### Deploying the AWS demo

These steps deploy a demo: 2 World Bank documents, processed with Amazon Bedrock models, on a site anyone with the address can use without signing in. Run every command from the root of the Evidence Lab checkout.

**1. Install the tools.** The tested versions are in brackets.

| Tool | Version | Used for |
|---|---|---|
| [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) | 2.32 or later (2.35.18) | Signing in with `aws login`, and the scripts' AWS calls |
| [Terraform](https://developer.hashicorp.com/terraform/install) | 1.9 or later (1.17.1) | Creating and removing the resources |
| [Docker Desktop](https://docs.docker.com/get-docker/) | A recent version, with buildx | Building the web app image for arm64 (any computer can: the JavaScript is built on the computer's own platform, so there's no emulation) |
| Python 3 and curl | Any recent version | The scripts' helpers and checks |

**2. Get the code** at the release you will deploy, replacing `X.Y.Z` with the version:

```bash
git clone https://github.com/dividor/evidencelab.git
cd evidencelab
git checkout vX.Y.Z
```

**3. Sign in to AWS.** This example uses the profile name `evidencelab` and the region `us-east-2`.

```bash
aws configure set region us-east-2 --profile evidencelab
aws login --region us-east-2 --profile evidencelab
export AWS_PROFILE=evidencelab
```

`aws login` opens your browser to sign in. Check which account the scripts will use with `aws sts get-caller-identity`.

**4. Create the settings file:**

```bash
cp deploy/aws/terraform.tfvars.example deploy/aws/terraform.tfvars
```

Edit `deploy/aws/terraform.tfvars`:

| Setting | What to set |
|---|---|
| `name` | A short name for this deployment, for example `evidencelab-demo`. |
| `region` | The region you signed in to, for example `us-east-2`. |
| `evidencelab_version` | The same version you checked out, for example `X.Y.Z`. |
| `config_json_path` | Leave as `"../../config.json"`. The demo uses its own configuration. |
| `domain_name`, `route53_zone_id` | Leave empty. The demo is served over plain HTTP on the load balancer's address. |
| `qdrant_url` | Leave empty, to run Qdrant on EC2. |
| The `#` lines at the end | Remove the `#` from each line, for smaller and cheaper single-zone settings. |

If your AWS account is on the Free plan, check you removed the `#` from the `qdrant_instance_type = "t4g.small"` line, and add the line below. The Free plan refuses the default Qdrant server size and the default of 7 days of database backups.

```
db_backup_retention_days = 1
```

AWS's Free plan lists only the micro database sizes as free, and the template refuses those as too small (see [Database size, settings and alerts](#database-size-settings-and-alerts)). If the Free plan refuses `db.t4g.small`, upgrade the account to the Paid plan.

**5. Check the Bedrock models.** The demo uses the **AWS Bedrock** models in `config.json`: Titan Text Embeddings V2, Amazon Nova 2 Lite and Amazon Rerank 1.0. No model keys are needed, because the containers call Bedrock with their task role. Check your region offers the first two:

```bash
aws bedrock list-foundation-models --region us-east-2 \
  --query "modelSummaries[?modelId=='amazon.titan-embed-text-v2:0' || modelId=='amazon.nova-2-lite-v1:0'].modelId"
```

Both IDs should be listed. If your region is outside the United States, or offers different models, edit the Bedrock entries in `config.json` first, as described in [Amazon Bedrock](pipeline-configuration.md#amazon-bedrock). Amazon Rerank 1.0 is called in `us-west-2`, because us-east-2 does not offer it.

To use Azure Foundry models instead, set `AZURE_FOUNDRY_KEY` and `AZURE_FOUNDRY_ENDPOINT` and add `--provider azure_foundry` to the command in step 6. The deploy script copies the keys into Secrets Manager.

**6. Deploy:**

```bash
deploy/aws/scripts/deploy.sh --demo 2
```

Terraform asks you to type `yes` twice: once to create the infrastructure, and once to start the services. The script runs these steps and prints each one as it starts:

1. Writes the demo configuration to `deploy/aws/.demo/`.
2. Creates the network, database, Redis, file share, Qdrant, image registry, load balancer and ECS cluster.
3. Stores any model provider keys in Secrets Manager (none for Bedrock).
4. Builds the web app image, pushes it to ECR under a new tag (the commit and the time, such as `7eabf5f7-20261203T101500Z`) and records that tag in `/<name>/ui-image-tag`.
5. Runs the database migrations.
6. Starts the services, and waits until they are all running.
7. Downloads 2 World Bank documents and processes them.
8. Checks that the site answers, and prints its address.

With `--demo`, the web app is built with the site's API key, so visitors can use the site without signing in, as on evidencelab.ai. Anyone who opens the site can read that key from the page, so use `--demo` only for demonstrations.

**7. Try it.** Open the address the script printed. Choose the dataset **Demo Data from World Bank**, and search for *What types of fraud are most commonly reported?*

**8. Remove everything:**

```bash
deploy/aws/scripts/teardown.sh
```

Terraform lists what it will delete and asks you to type `yes`. The database, file share and Qdrant are deleted with all their data, and the backup vault with its backups; RDS's final snapshot is kept unless `db_skip_final_snapshot` is set. The script then checks that Terraform manages nothing more for the deployment, and prints `Everything Terraform created for <name> is deleted.` It also prints a command to list anything else tagged with the deployment name. AWS's tag list keeps showing deleted resources for a while, so run that command later if you want to check. If `deletion_protection` is on, the script stops without deleting anything (see [Protection against deletion](#protection-against-deletion)).

### Deploying your own documents

1. In `deploy/aws/terraform.tfvars`, set `config_json_path` to your `config.json`. If it uses models from other providers than Amazon Bedrock, set `provider_secret_names` to the names of their keys, for example `["AZURE_FOUNDRY_KEY", "AZURE_FOUNDRY_ENDPOINT"]`, and export those keys.
2. Run `deploy/aws/scripts/deploy.sh` without `--demo`. Visitors must sign in, because the web app carries no API key. To let them use the site signed out, add `anonymous_access = true`, which puts the key in the page.
3. Ingest documents with the pipeline task, replacing `<data_subdir>` with the data source's `data_subdir` in your `config.json`:

```bash
deploy/aws/scripts/run-task.sh pipeline python -m pipeline.orchestrator --data-source <data_subdir>
```

Add `--num-records 3` to try a few documents first. `run-task.sh` waits for the task to finish and then shows its log.

### Moving existing data in

To start from another Evidence Lab installation's data (another cloud, or a Docker host), bring two files:

- **A Postgres export** of its database: a plain-SQL dump (`pg_dump`, or a managed database's SQL export), optionally gzipped, such as `postgres-evidencelab.sql.gz`.
- **An archive of the data source's folder**, the folder named after its `data_subdir` inside the data folder (`/app/data`). Make it on the old host so it holds that one folder:

```bash
tar -C <data folder> -czf reports-data.tar.gz reports
```

The Qdrant index does not come across: the restore empties the data source's search index, and the pipeline rebuilds it with this deployment's embedding model, without parsing, summarising or tagging again.

1. Upload both files to the deployment's transfer bucket:

```bash
bucket="$(terraform -chdir=deploy/aws output -raw transfer_bucket)"
aws s3 cp postgres-evidencelab.sql.gz "s3://$bucket/"
aws s3 cp reports-data.tar.gz "s3://$bucket/"
```

2. Check what the export holds. This changes nothing:

```bash
deploy/aws/scripts/restore-data.sh inspect postgres-evidencelab.sql.gz
```

It lists the export's tables and row counts, its extensions, and the roles its ownership and privilege statements name. Those statements are left out when it loads: here every object belongs to the deployment's one database user.

3. Load them. You confirm by typing the database's name:

```bash
deploy/aws/scripts/restore-data.sh restore postgres-evidencelab.sql.gz reports-data.tar.gz reports
```

The restore task unpacks the archive onto the file share (links the old machine wrote as its own absolute paths into the folder, such as the parsed folders' links to their original files, are made to point at the same files here; any other absolute link stops the restore), loads the export into a new database in one transaction that stops at the first error, and only then swaps it in. If the load fails, the running database is left as it was. Once the new database is in, the one it replaced is dropped. No copy of it is kept, so back the deployment up first if you may need its data again. The script then runs the migrations, empties the data source's search index and marks its documents for indexing.

4. Rebuild the search index, a few documents first:

```bash
deploy/aws/scripts/run-task.sh pipeline python -m pipeline.orchestrator --data-source reports \
  --skip-download --skip-scan --skip-parse --skip-summarize --skip-tag --num-records 5
```

Then run it again without `--num-records` for the rest.

Only the restore task can read the transfer bucket, and it can write only under `dumps/` (below): it runs as its own role, because a database export holds users' password hashes and sign-in tokens. The bucket refuses requests without HTTPS and deletes uploads after 30 days (`transfer_retention_days`).

### Copying a deployment's data out

To keep a copy of a deployment's data, or to load it into another deployment (for example a production site filled from a checked test site), dump it to the transfer bucket. This is the cloud counterpart of the Docker host's `dump_postgres.py` and `dump_qdrant.py` ([Database Maintenance](database-maintenance.md)), which need direct access to the database and Qdrant. Unlike the scheduled AWS Backup restore points, which stay in the account and are deleted with the deployment, a dump is a set of files you keep and can load anywhere:

```bash
deploy/aws/scripts/dump-data.sh reports
```

The restore task writes, under `dumps/<UTC time>/` in the transfer bucket:

| File | What it holds |
|---|---|
| `postgres-<database>-<time>.sql.gz` | The whole database as plain SQL, the format `restore-data.sh` loads, without ownership or privilege statements |
| `qdrant-chunks_<source>-<time>.snapshot`, `qdrant-documents_<source>-<time>.snapshot` | Snapshots of the data source's two Qdrant collections, taken through Qdrant's API and then removed from the Qdrant server |
| `<source>-<time>.tar` | The data source's folder on the file share (PDFs, parsed output, page images), links kept as links |
| `manifest.json` | Each file's size and SHA-256, and the Postgres, `pg_dump` and Qdrant versions that made them |

It writes one file at a time to the task's own storage, uploads it and deletes it, and changes nothing in the database, Qdrant or the file share. Then download it:

```bash
bucket="$(terraform -chdir=deploy/aws output -raw transfer_bucket)"
aws s3 ls "s3://$bucket/dumps/"
aws s3 cp --recursive "s3://$bucket/dumps/<time>/" <local folder>/
```

The transfer bucket deletes its files after `transfer_retention_days` and when the deployment is removed, so copy the dump somewhere that lasts, and check each file against the manifest's SHA-256. A dump holds users' password hashes and sign-in tokens: keep it as private as the database.

`restore_qdrant.py` does not take these files: it restores a Docker host's own Qdrant from `dump_qdrant.py`'s output.

### Loading a dump into another deployment

A dump loads whole into another AWS deployment, search index included, so nothing is indexed again. Both deployments must use the same embedding model, because the dump's search vectors come from the deployment that made it, and the same minor version of Qdrant.

1. **Copy it into this deployment's transfer bucket**, under the same keys. Sign in to both accounts first: `AWS_PROFILE` is this deployment's account, and `SOURCE_PROFILE` the account the dump is in:

```bash
SOURCE_PROFILE=<other account's profile> deploy/aws/scripts/restore-data.sh copy-dump \
  <other deployment's transfer bucket> dumps/<time>/manifest.json
```

Your machine only signs a download link for each file, which lasts as long as `SOURCE_PROFILE`'s sign-in, at most an hour. The restore task downloads each file inside AWS to its own storage, checks its size and SHA-256 against the manifest, and only then stores it; the manifest goes last. The file of links is deleted afterwards, as it is a key to the other bucket while the links last.

To bring in a dump you have downloaded instead, upload its folder to `s3://<bucket>/dumps/<time>/` with `aws s3 cp --recursive`.

2. **Load it.** You confirm by typing the database's name:

```bash
deploy/aws/scripts/restore-data.sh load-dump dumps/<time>/manifest.json
```

The restore task checks every file against the manifest again, and then loads the Postgres export and the folder archive, as `restore` does: the database it replaces is dropped, and no copy is kept. The migrations run next. Last, Qdrant replaces each of the data source's collections with its snapshot: it downloads the snapshot through a link that lasts an hour, checks its SHA-256 before loading it, and the task prints each collection's point count. A dump made by another minor version of Qdrant is refused before anything in Qdrant changes.

Users, groups and sign-in settings come with the database, as in any restore. A test site's dump gives the new site the test site's users and passwords.

### Your own branding and pipeline files

Two settings in `terraform.tfvars` keep a deployment's own files with its other settings, as paths relative to `deploy/aws`:

| Setting | What it does |
|---|---|
| `customize_assets_dir` | Your branding folder (theme, logo, favicon, footer, fonts; see [Customization](customization.md)). Every web app build uses it. When it is empty, the build uses the `CUSTOMIZE_ASSETS` environment variable if set, otherwise the stock look. |
| `pipeline_files_dir` | A folder of your own pipeline files, such as a data source's downloader script and the spreadsheet it reads. Terraform uploads them to a private S3 bucket, and the pipeline task copies them to `/app/custom` before every run, so a data source's download command in `config.json` can name `/app/custom/<file>`. A changed file is uploaded again on the next deploy. Teardown deletes the bucket with the files. |

### Signing in with Microsoft or Google

The template sets `OAUTH_CALLBACK_BASE_URL` to the site address followed by `/api`, so the sign-in provider sends visitors back to the site.

1. Register the redirect URI with the provider: `<site address>/api/auth/microsoft/callback` for Microsoft, or `<site address>/api/auth/google/callback` for Google. `terraform output site_url` prints the site address once the first apply has run.
2. Put the settings that are not secret in `extra_environment` in `deploy/aws/terraform.tfvars`, for example:

   ```
   user_module = "on_active"
   extra_environment = {
     OAUTH_MICROSOFT_CLIENT_ID  = "<application (client) ID>"
     OAUTH_MICROSOFT_TENANT_ID  = "<directory (tenant) ID>"
     AUTH_ALLOWED_EMAIL_DOMAINS = "example.org"
     DISABLE_EMAIL_LOGIN        = "true"
   }
   ```

3. Add the client secret's name to `provider_secret_names`, which takes any secret setting, not only model provider keys, and export its value before running `deploy.sh`. The script copies it into Secrets Manager, so it never passes through Terraform:

   ```
   provider_secret_names = ["OAUTH_MICROSOFT_CLIENT_SECRET"]
   ```

See [User Administration](user-administration.md) for what each sign-in setting does.

With `cloudfront_enabled`, AWS WAF's core rule set would block Microsoft's reply to the callback, because its query string is longer than the rule allows. The template counts that rule instead of blocking it (see [CloudFront and AWS WAF](#cloudfront-and-aws-waf)). If you set `waf_core_rules_to_count` yourself, keep `SizeRestrictions_QUERYSTRING` in it.

### CloudFront and AWS WAF

Set `cloudfront_enabled = true` to put Amazon CloudFront and an AWS WAF web ACL in front of the site:

- The load balancer moves to the private subnets and has no internet address. CloudFront reaches it through a [VPC origin](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-vpc-origins.html), and its security group accepts only CloudFront's origin-facing servers, so nothing can get past the firewall by going straight to the load balancer.
- The site is HTTPS even without a domain, on CloudFront's own `https://<id>.cloudfront.net` address. With `domain_name`, the template requests the certificate in us-east-1, where CloudFront needs it, and points the domain at CloudFront.
- Pages, the API, MCP and A2A are never cached, and reach nginx with every header, cookie and query string. The web app's built scripts, stylesheets and fonts under `/assets/` are cached and compressed.
- Between CloudFront and the load balancer the traffic is plain HTTP inside the VPC, because no certificate can match the load balancer's internal name.
- The api, the mcp server and nginx still see each visitor's own address, so rate limits and the audit log count visitors, not CloudFront's servers. CloudFront adds the visitor's address to `X-Forwarded-For`, and the load balancer passes that header on unchanged instead of adding CloudFront's address after it. Without CloudFront, the load balancer adds the visitor's address itself.

The web ACL is in us-east-1, as CloudFront requires. Its rules run in this order:

| Rule | What it does | Setting |
|---|---|---|
| `allowed-ip-ranges` | Blocks every address outside the ranges you list, for example an organisation's office and VPN ranges. Only made when the list is set. | `waf_allowed_ip_ranges` (default: empty, every address) |
| `rate-limit-per-ip` | Blocks an address that sends more requests in 5 minutes than the limit, until its rate drops. Visitors behind one office or VPN address share it. | `waf_rate_limit` (default `2000`; `0` turns it off) |
| `AWSManagedRulesAmazonIpReputationList` | AWS's list of addresses known for bots and attacks | — |
| `AWSManagedRulesKnownBadInputsRuleSet` | Requests that match known exploits | — |
| `AWSManagedRulesCommonRuleSet` | AWS's core rule set. Two of its rules would block normal use, so they only count. `SizeRestrictions_BODY` blocks request bodies over 8 KB, and Evidence Lab accepts up to 2 MB. `SizeRestrictions_QUERYSTRING` blocks query strings over 2,048 bytes, and Microsoft sign-in sends visitors back to `/api/auth/microsoft/callback` with a longer one, so while that rule blocks, no Microsoft sign-in can finish. A list you set replaces the default, so keep both in it. | `waf_core_rules_to_count` (default `["SizeRestrictions_BODY", "SizeRestrictions_QUERYSTRING"]`) |

Other settings:

| Setting | Default | What it does |
|---|---|---|
| `waf_count_only` | `false` | Every rule counts what it would block and blocks nothing. Use it for the first days of a new site: check the matches in the AWS WAF console (region us-east-1, the web ACL's sampled requests and metrics), add any rule that blocks normal use to `waf_core_rules_to_count`, then set it back to `false`. |
| `cloudfront_origin_read_timeout` | `60` | Seconds CloudFront waits for a response to start, and between the parts of a streamed one. Chat answers send a heartbeat every 15 seconds. AI summaries send nothing between their first event and the model's first words, so a slower model needs a longer wait. Above 60 needs a CloudFront quota increase first. |
| `cloudfront_price_class` | `PriceClass_100` | Which edge locations serve the site. `PriceClass_100` covers the United States, Canada, Mexico, Europe, Israel and Türkiye, and is the cheapest. |

Before you deploy:

- **The site check runs from anywhere.** The last step of `deploy.sh` (`scripts/check-site.sh`) normally fetches the site and `/api/health`. With `waf_allowed_ip_ranges` set and `waf_count_only = false`, the machine running it, such as a CI agent, may not be on the list. So it checks through AWS instead: CloudFront has finished deploying, and the load balancer reports the web app healthy.
- **Switching an existing deployment** moves the load balancer between the public and private subnets. Expect Terraform to replace it, and the site to be unavailable meanwhile: check the plan for `forces replacement` before you apply.
- **Costs**, at AWS's prices in November 2026: a web ACL is $5 a month, each rule or managed rule group $1 a month, and $0.60 per million requests ([AWS WAF pricing](https://aws.amazon.com/waf/pricing/)). CloudFront's pay-as-you-go pricing includes 1 TB of data and 10 million requests a month free ([CloudFront pricing](https://aws.amazon.com/cloudfront/pricing/)), and VPC origins cost nothing extra. CloudFront's flat-rate plans do not suit this layout: the Free and Pro plans do not allow VPC origins.

Terraform's own tests check these settings, but they have not yet been tried on a real deployment.

### Alerts on AWS

With `alert_emails` set, these alerts email every address in it. `health_alerts` (on by default) turns all of them off together, except the database's memory, connections, processor and disk alarms, which are always on with `alert_emails`.

| Alert | When it sends an email | Setting (default) |
|---|---|---|
| Site down, MCP server down | Amazon Route 53 asks `/api/health/ready` and `/mcp/health/ready` every 30 seconds from several places around the world. Those pages answer only when the database and search do (see [Is the site working?](system-monitoring.md#is-the-site-working)). The email comes after about 5 minutes of failures. | — |
| Web app not answering | No copy of the `ui` service has answered the load balancer for 3 minutes. | — |
| `api`, `mcp`, `ui` or `embedding` not running | No copy of the service has run for 10 minutes. | — |
| Server errors | The site answered this many requests or more with a server error (HTTP 5xx) in 5 minutes. | `web_alert_server_errors` (5) |
| Slow | At least 1 in 100 requests over 15 minutes waited longer than this for an answer to start. | `web_alert_slow_seconds` (5) |
| Database refusing connections | The `api`, `mcp` or pipeline log shows that the database refused a connection: a wrong password, or too many connections. | — |
| Database memory, swap, connections, processor, disk space | See [Database size, settings and alerts](#database-size-settings-and-alerts). | `db_alarm_…` |
| A service, Redis or the Qdrant server: processor busy | More than this share of the processor was used for 15 minutes. | `alert_cpu_percent` (85) |
| A service, Redis or the Qdrant server: low on memory | More than this share of the memory was used for 10 minutes (a service) or 15 minutes (Redis and Qdrant). | `alert_memory_percent` (85) |
| Qdrant server low on disk space | The disk was fuller than this for 15 minutes. | `qdrant_alert_disk_percent` (80) |
| Qdrant server down | The server has been stopped, or has failed AWS's checks, for 10 minutes. | — |
| AI model calls failing | Amazon Bedrock refused or failed this many calls or more in 15 minutes, in the deployment's region. Every caller in the AWS account counts. Only when `config.json` has a Bedrock model. | `ai_alert_failures` (10) |
| Certificate about to expire | The domain's certificate has less than 30 days left, and AWS has not renewed it. | — |
| Container stopped | A container crashed, ran out of memory or could not start. This includes pipeline and migrate tasks. | — |
| Deployment failed | ECS could not start a new version of a service and went back to the one before. | — |
| Database event | RDS reports a failure, a restart, a switch to the standby copy or a nearly full disk. | — |
| Backup failed | An AWS Backup job failed, was cancelled or ran out of time (with `backups_enabled`). | — |

Each email says what is wrong, where to look, and which setting holds the level. Limits on Bedrock use and the daily AI limit have their own alerts: see [Limiting and watching AI use](#limiting-and-watching-ai-use).

- **Confirm the emails first.** AWS sends nothing to an address that hasn't confirmed. The outside checks need a second topic in us-east-1, because Route 53 keeps its readings there, so a deployment in another region asks each address to confirm twice. See [Confirming the alert emails](#confirming-the-alert-emails).
- **Back to normal.** The alerts for the site, the MCP server, the web app, a service not running, the Qdrant server being down and server errors send a second email when they clear. They also send one when they are first made, so expect about ten "OK" emails after the first deploy.
- **One problem can send several emails.** When the database refuses connections, for example, the site, the MCP server, server errors and the database alert can all email.
- **During a deploy** that stops and starts the Qdrant server, search is unavailable for a few minutes, so the site and MCP server alerts may email and then clear.
- **With a blocking allow list** (`waf_allowed_ip_ranges`), the firewall refuses Route 53's checkers as it refuses everyone else, so there is no check from outside. Every other alert still works.
- **The Qdrant server's memory and disk.** AWS can't see these from outside the server. Its start-up script installs Amazon's CloudWatch agent, which sends both once a minute. If the readings stop, the memory alert emails with the state `INSUFFICIENT_DATA`. Qdrant Cloud (`qdrant_url`) watches its own servers.
- **Sending alerts elsewhere too**, for example to a chat channel: subscribe to the topics named `<name>-alerts`, one in the deployment's region and one in us-east-1.
- **Cost:** about $7 to $10 a month at AWS's US prices in December 2026: two Route 53 health checks over HTTPS ($1.50 to $2.75 each), about 30 CloudWatch alarms ($0.10 each) and three custom metrics. See [Route 53 pricing](https://aws.amazon.com/route53/pricing/) and [CloudWatch pricing](https://aws.amazon.com/cloudwatch/pricing/).

### Limiting and watching AI use

**Only the models in `config.json`, only from the deployment.** The containers' task role may call only the Amazon Bedrock models `config.json` offers: the `aws_bedrock` entries of `supported_llms`, `supported_embedding_models` and `supported_rerank_models`. A changed setting or a script running as the role can't call any other model, so it can't run up a bill on a pricier one. To use another Bedrock model, add it to `config.json` and deploy. Every model in `supported_llms` can be chosen per group in Group Settings > LLMs, so the role may call each of them: list only the models you're willing to pay for. A `config.json` with no Bedrock model gives the role no Bedrock permission at all.

The role is also limited in where it works:

- **Only from the deployment's own address.** Every container reaches AWS through the NAT gateway, which has one fixed public address. The role may call Bedrock only from that address, so a copy of its credentials used anywhere else is refused.
- **Only in the regions the app calls.** Chat and embedding models are allowed in the deployment's region, and a rerank model in its `region`. A cross-region inference profile, such as `us.amazon.nova-2-lite-v1:0`, is allowed in the deployment's region. Its base model is allowed in every region the profile may send a request to, but only for requests that came through the profile. So nobody can call a model directly in a region the alarms below don't watch.

**Email alerts on Bedrock use.** Set the addresses and, for each model, a level for a rolling hour:

```hcl
alert_emails = ["ops@example.org"]

bedrock_alarms = {
  "us.amazon.nova-2-lite-v1:0"   = { input_tokens_per_hour = 2000000, output_tokens_per_hour = 300000 }
  "amazon.titan-embed-text-v2:0" = { input_tokens_per_hour = 50000000 }
  "amazon.rerank-v1:0"           = { region = "us-west-2", invocations_per_hour = 5000 }
}
```

| Setting | Default | What it does |
|---|---|---|
| `alert_emails` | `[]` | Addresses subscribed to an SNS topic named `<name>-alerts`, made in the deployment's region and in any other region an alarm watches. Each address must confirm AWS's email for each topic within 48 hours, or no alert reaches it: see [Confirming the alert emails](#confirming-the-alert-emails). The same addresses get every other alert (see [Alerts on AWS](#alerts-on-aws)). |
| `bedrock_alarms` | `{}` | One CloudWatch alarm per model and level: `input_tokens_per_hour`, `output_tokens_per_hour` and `invocations_per_hour` (requests). Set at least one. `region` is where the model is called, when that isn't the deployment's region; rerank models are offered in only some regions. Needs `alert_emails`. |

- **The key is the `ModelId` CloudWatch records.** A call through an inference profile is recorded under the profile's ID. List the IDs your deployment has used with `aws cloudwatch list-metrics --namespace AWS/Bedrock --region <region>`.
- **Base the levels on normal use.** Look at each model's busiest hour over a couple of weeks (CloudWatch, `AWS/Bedrock`, the `Sum` of each metric per hour) and set the level well above it, for example three times. Pipeline runs embed and summarise whole documents, so their hours are the busiest.
- **How fast it reacts.** CloudWatch checks each alarm every minute against the hour just past, so an email follows within minutes of a level being passed. Hours with no use count as normal.
- **Who used it.** The alarm says which model. The admin **LLM Usage** tab shows which users, groups and pipeline documents used it.
- **Cost.** Each alarm is a standard-resolution CloudWatch alarm on one metric ([CloudWatch pricing](https://aws.amazon.com/cloudwatch/pricing/)); email notifications are charged by Amazon SNS ([SNS pricing](https://aws.amazon.com/sns/pricing/)).

**A daily AI limit.** `AI_DAILY_COST_LIMIT_USD` caps what the AI features may cost in one UTC day (see [Daily AI limit](system-monitoring.md#daily-ai-limit)). Set it with the containers' other settings:

```hcl
extra_environment = {
  AI_DAILY_COST_LIMIT_USD = "25"
}
```

With it set, the api and mcp containers refuse to start while config.json uses a model that has no price in `ui/backend/utils/llm_costs.py`; the error names the models.

With `alert_emails` set as well, the template watches the api and mcp logs for the line the limit writes when it is reached (`AI daily limit reached`) and emails the addresses once. The Bedrock alarms above are the ones that also cover pipeline runs, which the daily limit doesn't count.

#### The Bedrock call log

`bedrock_call_log` (on by default) turns on Amazon Bedrock's model invocation logging in each region the app calls Bedrock in. Every InvokeModel and Converse call, by any caller in the account, gets a record in the CloudWatch log group `/aws/bedrock/<name>/model-invocations` of that region. Each record holds who made the call (the role and its session, or the user), the model or inference profile, and the input and output token counts ([AWS: model invocation logging](https://docs.aws.amazon.com/bedrock/latest/userguide/model-invocation-logging.html)). The text of prompts and answers, images, embeddings and video are left out, so your documents and questions stay out of the log.

| Setting | Default | What it does |
|---|---|---|
| `bedrock_call_log` | `true` | Turns the call log on in each region the app calls Bedrock in. `false` turns it off. |
| `bedrock_call_log_retention_days` | `365` | Days to keep it, one of the values CloudWatch Logs offers. |

- **One per account.** Bedrock keeps one logging setting per account and region, so in an account that several deployments share, turn it on in only one.
- **Find who used a model.** Use CloudWatch Logs Insights on the log group, for example to total each caller's tokens today:

  ```text
  fields identity.arn, modelId, input.inputTokenCount, output.outputTokenCount
  | stats sum(input.inputTokenCount) as input, sum(output.outputTokenCount) as output by identity.arn, modelId
  ```

- **CloudTrail also records each call** with the caller and the address it came from, in the region it was made from, but not its tokens.
- **Cost.** CloudWatch Logs charges for each GB stored and kept ([pricing](https://aws.amazon.com/cloudwatch/pricing/)). Records without text are small.

#### A daily hard stop

The daily AI limit pauses the app's own AI features, and the alarms send email. Neither stops a pipeline run that has gone wrong, or someone else in the account using a stolen key. The daily hard stop does: it blocks any caller that spends more than its own cap on Amazon Bedrock in one UTC day. It is off unless you set it:

```hcl
alert_emails     = ["ops@example.org"]
bedrock_call_log = true

bedrock_daily_stop = {
  evidence_lab_limit_usd = 100  # the app's own role, per UTC day
  other_caller_limit_usd = 20   # each other IAM role or user, per UTC day
}
```

| Setting | Default | What it does |
|---|---|---|
| `bedrock_daily_stop` | `null` (off) | Turns the stop on. `evidence_lab_limit_usd` is the cap for the containers' task role, `<name>-ecs-task`, which is the site and its pipeline runs, all users together. `other_caller_limit_usd` is the cap for every other IAM role or user in the account, such as a person's sign-in or a script with its own role. Both are US dollars per UTC day, above 0. |
| `bedrock_daily_stop.check_every_minutes` | `1` | How often the stop checks, from 1 to 60 minutes. |

It needs three other things, and the plan stops with a message if one is missing:

- **`bedrock_call_log` on**, which is how it finds out who spent what.
- **At least one address in `alert_emails`**, so someone hears about a block.
- **A price for every Amazon Bedrock model in `config.json`**: `price_per_million` with `input` and `output` for chat models, `price_per_million` with `input` for embedding models, and `price_per_thousand_calls` for rerank models, all in US dollars. A `config.json` without any Bedrock model is refused too, because there would be nothing to watch.

How it works:

- **Counting.** A small Lambda function, `<name>-bedrock-daily-stop`, runs on a schedule. It adds up the day's use of every Bedrock model in `config.json`, from every caller, using the `AWS/Bedrock` CloudWatch metrics and the prices in `config.json`.
- **Finding who.** Once the day's total passes the smaller of the two caps, it also reads the call log with CloudWatch Logs Insights to find what each role or user used today. Until then no caller can be past its cap, so the log isn't read.
- **Blocking.** It attaches the policy `<name>-bedrock-stopped` to the role or user of each caller past its own cap, and to no one else. A caller under its cap is never blocked, whatever the day's total. The policy denies only model calls, so a blocked role can still deploy and use the console. AWS applies it within minutes, also to credentials already handed out. The function has permission to attach that one policy and no other.
- **How fast.** A caller is blocked at the first check after it passes its cap, once its calls have reached the call log. AWS doesn't say how long that takes, so a caller can spend a few minutes' worth more than its cap.
- **The email.** `alert_emails` gets the name of each caller it blocked, what that caller used today, its cap, and the command that removes the block.
- **If the stop itself breaks,** two alarms email `alert_emails`: one when a run fails, and one when no run has happened for an hour.
- **If the app's own role is blocked,** all its AI features stop until the block is removed. Search stops too if your embedding model is on Bedrock, because each query is embedded first.

**Removing a block.** A block stays until someone removes it. A deploy doesn't remove it, so a redeploy can't undo it by accident.

1. Find out why the caller spent so much. The email names it. Admin > LLM Usage shows the site's own calls, and the call log shows every caller. If it isn't normal use, stop the cause first, for example a script stuck in a loop, or credentials that leaked (replace them).
2. Make room under that caller's cap, or it is blocked again at the next check. Either wait for 00:00 UTC, when every caller's count starts again, or raise its cap and deploy.
3. Detach the policy named in the email. In AWS CloudShell, in the deployment's account:

   ```bash
   policy="arn:aws:iam::$(aws sts get-caller-identity --query Account --output text):policy/<name>-bedrock-stopped"
   # Who is blocked:
   aws iam list-entities-for-policy --policy-arn "$policy" --query '{roles: PolicyRoles[].RoleName, users: PolicyUsers[].UserName}'
   # Remove the block from one role, or one user:
   aws iam detach-role-policy --role-name <role> --policy-arn "$policy"
   aws iam detach-user-policy --user-name <user> --policy-arn "$policy"
   ```

Before turning the stop off or removing the deployment, remove every block: AWS won't delete the policy while it is attached to a role or user.

What it can't do:

- **Some callers can't be blocked this way:** the account's root user, federated users, and callers from other AWS accounts. When one of them passes the other-caller cap, every run fails and the "Bedrock daily stop failed" alarm emails. The function's log group, `/aws/lambda/<name>-bedrock-daily-stop`, says which caller it was. Stop them by hand.
- **Models not in `config.json` count as $0.** The stop only has prices for the models `config.json` lists. The app's own role can't call any other model, but another caller can, and the stop doesn't see that spending.
- **Only an organisation rule stops the whole account.** If your account belongs to an AWS Organization, a service control policy (SCP) set by the organisation's administrators is the only way to stop every caller, the root user included.

**Cost.** Small next to the spending it guards:

- **The schedule and the function** usually fit in AWS's free allowances, even running every minute: about 43,000 runs a month, against 14 million free scheduled runs and 1 million free function requests a month ([Lambda pricing](https://aws.amazon.com/lambda/pricing/), [EventBridge pricing](https://aws.amazon.com/eventbridge/pricing/)).
- **Reading the metrics** costs a little per metric read: each run reads two metrics per chat model and one per embedding or rerank model ([CloudWatch pricing](https://aws.amazon.com/cloudwatch/pricing/)). A larger `check_every_minutes` reads less often.
- **Reading the call log** with Logs Insights is charged per GB scanned, and only happens on days past the smaller cap.

#### Confirming the alert emails

AWS delivers alerts only to an address that has confirmed it wants them. Terraform subscribes each address in `alert_emails` but can't confirm it: AWS sends the confirmation link only to that mailbox, so nobody can sign a mailbox up without its owner's agreement. After a deploy that adds or changes an address, the owner of that mailbox:

1. **Within 48 hours**, opens the email from AWS Notifications titled *AWS Notification - Subscription Confirmation*, for the topic `<name>-alerts`. If it isn't in the inbox, check junk and any email quarantine.
2. Clicks **Confirm subscription** in the email, then **Confirm subscription** on the page that opens.
3. Checks it with the AWS CLI (or AWS CloudShell) in the deployment's account. Each address should show a full subscription ARN; `PendingConfirmation` means it isn't confirmed yet:

   ```bash
   aws sns list-subscriptions-by-topic --region <region> --topic-arn "arn:aws:sns:<region>:$(aws sts get-caller-identity --query Account --output text):<name>-alerts" --query 'Subscriptions[].[Endpoint,SubscriptionArn]' --output table
   ```

4. Sends a test alert, which should arrive within a few minutes. The alarm goes back to OK by itself at its next check. With a daily AI limit set:

   ```bash
   aws cloudwatch set-alarm-state --region <region> --alarm-name "<name> AI daily limit reached" --state-value ALARM --state-reason "Test of the alert email"
   ```

   Without one, use the alarm `<name> database low on memory`, which every deployment with `alert_emails` has.

- **Each region is one more email.** An alarm in another region gets a topic of its own there, and each address confirms that one too. The checks on the site from outside use us-east-1, and so does a CloudFront certificate. `region` in `bedrock_alarms` can add others.
- **Missed the 48 hours?** AWS deletes an unconfirmed subscription; the next deploy subscribes the address again and a new email arrives.
- **Don't use the unsubscribe link** at the bottom of an alert email. It removes the address (after one more click on the page it opens) until the next deploy subscribes it again, which then needs confirming again. With a group mailbox, anyone in the group can do this.

### Security logs

Set `security_logs = true` to keep records of who reached the site and what the network and database did. They help you look into an attack or a misuse after the event. The setting is off by default, so a test deployment pays nothing for it.

When it is on, the template sends these logs to storage it creates:

| Log | What it records | Where it goes |
|---|---|---|
| Load balancer access logs | One line per request: when, from which address, which path, the response code and how long it took | The S3 bucket `<name>-security-logs-…`, under `alb/` |
| VPC flow logs | One record per network connection in and out of the VPC (the deployment's private network): the addresses, ports and bytes, and whether it was accepted or rejected | The same bucket, under `vpc-flow-logs/` |
| CloudFront access logs (only with `cloudfront_enabled`) | One line per request CloudFront served. Cookies are left out. | The same bucket, under `cloudfront/` |
| AWS WAF logs (only with `cloudfront_enabled`) | One record per request the firewall checked, with the rule that matched and what it did. The `cookie`, `authorization` and `x-api-key` headers are left out, so sign-in tokens and API keys never reach the log. | A second S3 bucket in us-east-1, `aws-waf-logs-<name>-…`. WAF needs its bucket's name to start with `aws-waf-logs-`. |
| Postgres log | The database's own log: connections, errors and warnings | The CloudWatch log group `/aws/rds/instance/<name>/postgresql` |

| Setting | Default | What it does |
|---|---|---|
| `security_logs` | `false` | Turns all of these logs on. `false` creates none of them. |
| `security_log_retention_days` | `90` | Days to keep the logs. The buckets delete older files, and the log group deletes older records. It must be one of the values CloudWatch Logs offers, such as 30, 90, 180 or 365. |

Both buckets block public access, encrypt what they store with S3-managed keys, and refuse any request that does not use HTTPS. Removing the deployment deletes the buckets and the logs in them.

CloudFront's access logs use its older "standard (legacy)" logging, which cannot write to a bucket in a region you have to opt in to, such as Africa (Cape Town). With `cloudfront_enabled` and `security_logs` both on, deploy in a region that is on by default ([AWS: CloudFront standard logging](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/standard-logging-legacy-s3.html)).

**Costs.** What you pay depends on how much each log holds, and the prices differ by region, so check AWS's pages for yours:

- **S3 storage** for every log in the buckets ([S3 pricing](https://aws.amazon.com/s3/pricing/)). The retention limits how much builds up.
- **Delivery of AWS WAF and VPC flow logs to S3**, charged per GB as "vended logs" ([CloudWatch pricing](https://aws.amazon.com/cloudwatch/pricing/)).
- **Load balancer and CloudFront access logs** have no delivery charge, only the S3 storage.
- **The Postgres log in CloudWatch**, charged per GB taken in and per GB stored each month ([CloudWatch pricing](https://aws.amazon.com/cloudwatch/pricing/)).

These logs haven't been measured on a real deployment yet, so this page gives no monthly figure.

Terraform's own tests check these settings, but they have not yet been tried on a real deployment.

### Keeping Terraform's state in S3

Terraform records what it created in a state file. By default this file is `deploy/aws/terraform.tfstate` on the computer that ran the deploy. The state holds every key and password Terraform generates, in plain text. A test deployment made from your own computer can keep this local file.

For a production deployment, keep the state in an S3 bucket instead. The bucket keeps the keys off laptops, and it gives a team or a deploy pipeline one shared copy. Terraform locks that copy while it works, so two deploys cannot change it at once. Locking needs Terraform 1.10 or later.

1. Create the bucket. Pick a name nobody else will have, because bucket names are global across AWS:

   ```bash
   deploy/aws/scripts/create-state-bucket.sh <bucket-name> <region>
   ```

   The script uses your AWS credentials and prints the account it is using. It creates the bucket if it does not exist. It then blocks all public access, turns on versioning so earlier states can be recovered, turns on default encryption, and refuses any request that does not use HTTPS. You can run it again safely.
2. Save the `terraform { backend "s3" { ... } }` block the script prints as `deploy/aws/backend.tf`. Git ignores this file, because it names your private bucket.
3. If the deployment already exists, move its local state into the bucket:

   ```bash
   terraform -chdir=deploy/aws init -migrate-state
   ```

   Terraform asks before it copies the state. Once the copy is in the bucket, delete the local `terraform.tfstate` and `terraform.tfstate.backup` files, because they still hold the keys.

`deploy.sh` and `teardown.sh` work the same way with the backend file in place.

### Upgrading

1. Check out the new release of the code.
2. Set the new `evidencelab_version` in `deploy/aws/terraform.tfvars`.
3. Run `deploy/aws/scripts/deploy.sh` again, with `--demo 2` if the deployment is the demo.

The script applies any changes, rebuilds the web app image, runs the migrations and then replaces the services' tasks.

The first deploy of a release that gives the database its own parameter group needs one database restart afterwards: see [Database size, settings and alerts](#database-size-settings-and-alerts). A database with less than 2 GB of memory needs a bigger `db_instance_class` in `terraform.tfvars`, such as `db.t4g.small`, because the template refuses the smaller ones. The deploy then resizes the database, which takes it offline for a while. Afterwards, check the parameter group as described there, and restart once more if it still shows `pending-reboot`.

#### Upgrading to the release with alerts on the whole site

A deployment with `alert_emails` gets the alerts in [Alerts on AWS](#alerts-on-aws) at its first deploy of this release. Set `health_alerts = false` to leave them out.

- **Confirm a second email.** Outside us-east-1, each address gets a new confirmation email from AWS for the topic in us-east-1. Until it is confirmed, that address isn't told when the site is down.
- **Qdrant's instance is stopped and started once**, because its start-up script now installs the monitoring agent. Search is unavailable for a few minutes, and the index stays on its disk.
- **Expect a few emails.** The new health pages exist only once the new `api` and `mcp` copies run, so the site and MCP server alerts may say "down" during this first deploy and clear at the end of it. The alerts that also report recovery send one "OK" email each when they are made.
- **The role or user that deploys** needs permission to manage Route 53 health checks, EventBridge rules and CloudWatch alarms in us-east-1.

#### Upgrading to the release with Evidence Lab's own Qdrant and embedding images

From this release Qdrant and the embedding server run Evidence Lab's own images, `evidencelab-qdrant` and `evidencelab-embedding`, at the version in `evidencelab_version`. The first deploy changes these things:

- **Qdrant's instance is stopped and started once**, not replaced, so its index stays on its disk. Search is unavailable for a few minutes. Qdrant moves from 1.18.3 to 1.19.2. Qdrant can't skip a minor version when it opens its data, so an instance on 1.17 or older must first be moved to 1.18 by hand.
- **The instance installs Amazon Linux's security updates** at that start and every night at 03:00 UTC. A night when Docker itself is updated restarts Qdrant, which takes about a minute.
- **The embedding service** moves to Evidence Lab's embedding server. It takes the same settings and returns the same vectors.
- **`evidencelab_version` decides both images' version.** With a version such as `X.Y.Z@sha256:...`, they run at `X.Y.Z`. With a moving name such as `main@sha256:...`, the instance runs whatever `main` was when it last started. Pin `sha-<commit>@sha256:...` to keep it fixed.

#### Upgrading to the release with Redis passwords, split firewall rules and the Qdrant key secret

The first deploy of this release changes these things on an existing deployment. Nothing is deleted or recreated except firewall rules.

- **Qdrant's instance is stopped and started once**, not replaced, so its index stays on its disk. Search is unavailable for a few minutes while it restarts. The deploy gives the instance a role that may read Qdrant's key from the new `<name>/qdrant` secret, and replaces its start-up script with one that reads the key there instead of holding it. If the script cannot read the key, the Qdrant that was running keeps running, and the reason is in `/var/log/cloud-init-output.log` on the instance.
- **Redis gets a password in place.** AWS adds it without a restart and, for now, still accepts connections without it. The containers start using it when the deploy replaces their tasks. Once the deploy has finished, make the password required with one command (it takes a few minutes, and the site keeps working):

  ```bash
  out() { terraform -chdir=deploy/aws output -raw "$1"; }
  aws elasticache modify-replication-group --region "$(out region)" \
      --replication-group-id "$(out redis_replication_group_id)" \
      --auth-token "$(out redis_auth_token)" \
      --auth-token-update-strategy SET --apply-immediately
  ```

  A new deployment requires the password from the start and needs no command.
- **The containers move into separate firewall groups** (ui, embedding, and the existing `<name>-tasks` group for the api, mcp and one-off tasks), and the rule that let every container reach every port of every other one is removed. ECS replaces the tasks to move them. While that happens the site can fail for a minute or two, until the new ui tasks are running.
- **The web app image registry stops accepting a tag twice** and starts checking pushed images for known vulnerabilities. The image the site runs now keeps its `latest` tag; the deploy pushes the new build under a tag of its own and moves the ui service to it. Run `deploy.sh` for this upgrade, not `terraform apply` alone, so that a new image is built.

## Example: Azure

This example runs Evidence Lab on Azure Container Apps. The template and scripts are in [`deploy/azure`](../../deploy/azure/). Everything it creates is in one new resource group, named after the deployment.

![What the Azure example deploys](../images/admin/cloud-azure.png)

### What the Azure example deploys

The sizes are the template's defaults. The demo below uses smaller ones.

| Part | Azure service | Default size |
|---|---|---|
| Resource group | A new resource group named `<name>`, holding everything below. The first apply stops if a resource group of that name already exists. | — |
| Network | A virtual network (`10.0.0.0/16`) with a subnet for the Container Apps environment, one for Postgres, and one for Qdrant and the private endpoints of Redis and the models. Each subnet has its own network rules: the apps' subnet takes only web traffic from the internet, Postgres takes connections only from the apps, and Qdrant only from the apps. A NAT gateway gives outbound internet access. Nothing in the network has a public address of its own. | One NAT gateway, through which the apps pull images |
| Entry point | The ui app's ingress. Container Apps serves it over HTTPS at `https://ui.<environment domain>`, with a certificate it manages, and redirects plain HTTP. With `allowed_ip_ranges`, only those addresses can open it. With `waf_enabled`, Azure Front Door and its firewall stand in front of it instead; see [A firewall in front of the site on Azure](#a-firewall-in-front-of-the-site-on-azure). | — |
| Container platform | A Container Apps environment with the Consumption workload profile, in the network | Up to 4 vCPU and 8 GB per container |
| ui | Container app, running the web app image that the deploy script pushes to the registry | 2 replicas, 0.25 vCPU and 0.5 GB each |
| api | Container app, `astrobagel/evidencelab` | 2 replicas, 4 vCPU and 8 GB each |
| mcp | Container app, `astrobagel/evidencelab` | 2 replicas, 1 vCPU and 2 GB each |
| embedding | Container app, `evidencelab-embedding` at the version in `evidencelab_version`. Set `embedding_enabled = false` to leave it out when every model set in `config.json` uses Azure AI Foundry embeddings. | 1 replica, 2 vCPU and 4 GB, always running |
| migrate | Container Apps job, run by the deploy script before the apps start | 0.5 vCPU, 1 GB |
| pipeline | Container Apps job, run when you ingest documents | 4 vCPU, 8 GB, the Consumption profile's largest |
| Postgres | Azure Database for PostgreSQL flexible server 16, with a standby in a second zone, reachable only inside the network | General Purpose D2ds_v5, 128 GB storage, 7 days of backups |
| Qdrant | Qdrant (`evidencelab-qdrant` at the version in `evidencelab_version`, or the image in `qdrant_image`) on an Ubuntu virtual machine with no public address, or your Qdrant Cloud cluster if you set `qdrant_url`. The machine uses Trusted Launch (it only boots signed software) and reads Qdrant's key from Key Vault each time it starts. A new image restarts Qdrant on it, and the index on the disk is kept. Ubuntu installs its security updates by itself. | Standard_B2s, 30 GB Standard SSD (`qdrant_vm_size`, `qdrant_disk_gb`, `qdrant_disk_type`). Newer sizes such as Standard_E2as_v7 also need `qdrant_disk_controller_type = "NVMe"`. |
| Redis | Azure Managed Redis, reachable only through a private endpoint, over TLS | Balanced_B0, with a replica |
| Documents and page images | An Azure Files share, mounted at `/app/data`, accepting connections only from the apps' subnet. A deleted share can be recovered for 7 days, or 14 days with backups on. | 100 GB (`data_share_size_gb`). Azure bills what is stored. |
| Web app image | Azure Container Registry. The apps pull from it with a managed identity. | Basic |
| Models | An Azure AI Foundry resource with the models in `config.json`'s **Azure Foundry** set: `text-embedding-3-small`, `gpt-4.1-mini` and `Cohere-rerank-v4.0-fast`. It answers only inside the network, through a private endpoint, so its key is no use anywhere else. Every model uses the content filter named in `model_content_filter`; see [Security in the Azure example](#security-in-the-azure-example). | Global Standard deployments. `gpt-4.1-mini` gets capacity 1,000, which allows 1 million tokens a minute: one Brief sent it 147,000 input tokens a minute, and at the earlier 100 its sections failed with HTTP 429 (too many requests). The reranker gets capacity 20, which allows 20 requests and 20,000 tokens a minute. |
| Keys and passwords | Generated by Terraform and kept in an Azure Key Vault. The apps and jobs read them with their managed identity. Access to the vault is by Entra ID roles only. The generated passwords are never written to Terraform's state. The state does hold the keys Azure makes, so `deploy.sh` needs it kept in private Azure storage: see [Keeping Terraform's state in Azure storage](#keeping-terraforms-state-in-azure-storage). | — |
| Logs | A Log Analytics workspace, holding every app's and job's output, and the security logs: each AI model call (who called which model, and the result, but not the prompt), Postgres connections and errors, each Key Vault read, and each write or delete on the file share | 30 days, no daily cap (`log_daily_cap_gb`) |
| Spending limits | A stop that switches off every service that can be stopped, a resource group budget that runs it, and a job that switches off the AI models' key at a daily limit. Both are off until you set them. See [Limiting spending on Azure](#limiting-spending-on-azure). | — |
| Alerts | A health-check job and Azure Monitor alerts that email when part of the site stops working. On unless `health_alerts = false`. See [Alerts on Azure](#alerts-on-azure). | The job runs every 5 minutes |
| Backups | A Recovery Services vault with daily backups of the Qdrant machine and the file share. On unless `backups_enabled = false`. See [Backups on Azure](#backups-on-azure). | Kept 35 days |
| Firewall (optional) | Azure Front Door Standard with a web application firewall, in front of the site. Off unless `waf_enabled = true`. | — |
| Sleep (optional) | A small nginx "door" in front of the site, a `sleep` job and a `<name>-wake` Logic App. The site sleeps when nobody uses it and wakes when someone opens it. Off unless `sleep_after_idle_minutes` is set. See [Sleeping when nobody uses it on Azure](#sleeping-when-nobody-uses-it-on-azure). | The door: 0.25 vCPU and 0.5 GB, no copies while unused |
| Transfer container | A private blob container for moving a Postgres dump and Qdrant snapshots in. It takes Entra ID only, and deletes uploads after 7 days. | — |

`<name>` is the deployment name you choose. Every resource is tagged `Deployment=<name>`.

### How the Azure apps find each other

Apps in a Container Apps environment reach each other by app name. The api, mcp and embedding apps take plain TCP connections: the environment's HTTP routing picks an app by the request's host name, and nginx passes on the visitor's host name, so HTTP routing would not reach the api.

Containers in the environment look names up through `127.0.0.11`, and complete a bare app name such as `api` with the search domain `k8se-apps.svc.cluster.local`. nginx does not use search domains, so the ui is given the full names. Requests reach the ui, and the ui's requests reach the api, from the environment's own proxies, whose addresses are in `100.100.0.0/16`. The template sets these values:

| Container | Setting | Value |
|---|---|---|
| ui | `API_UPSTREAM` | `http://api.k8se-apps.svc.cluster.local:8000` |
| ui | `MCP_UPSTREAM` | `http://mcp.k8se-apps.svc.cluster.local:8001` |
| ui | `NGINX_RESOLVER` | `127.0.0.11` |
| ui | `NGINX_REAL_IP_FROM` | `100.100.0.0/16`, and with `waf_enabled` also Front Door's address ranges |
| ui | `ORIGIN_SECRET` | With `waf_enabled` only: the secret header Front Door adds, from Key Vault |
| api | `FORWARDED_ALLOW_IPS` | `100.100.0.0/16` |
| api, mcp, pipeline, migrate | `RATELIMIT_STORAGE_URL` | `rediss://` with the Redis key, address and port, from a secret |
| api, mcp, pipeline, migrate | `POSTGRES_HOST` | The flexible server's address, `<server>.postgres.database.azure.com` |
| api, mcp, pipeline, migrate | `PGSSLMODE`, `PGSSLROOTCERT` | `verify-full`, and `/etc/ssl/certs/ca-certificates.crt`. Azure's Postgres certificates chain to roots already in the image. |
| api, mcp, pipeline, migrate | `QDRANT_HOST`, `QDRANT_API_KEY` | The Qdrant machine's address and generated key, or your Qdrant Cloud URL and key |
| api, mcp, pipeline, migrate | `EMBEDDING_API_URL` | `http://embedding:7997` |
| api, mcp, pipeline, migrate | `AZURE_FOUNDRY_ENDPOINT`, `AZURE_FOUNDRY_KEY` | The deployment's own Foundry resource, `https://<resource>.openai.azure.com/`, and its key. Inside the network the address leads to the private endpoint. |

Every setting that holds a key or password comes from Key Vault, through a Container Apps secret that names the Key Vault secret. A changed Key Vault secret reaches the apps within 30 minutes, or at their next restart.

As on AWS, `config.json` travels compressed and each container writes it to `/app/config.json` when it starts.

### Deploying the Azure demo

These steps deploy a demo: 2 World Bank documents, processed with the deployment's own Azure AI Foundry models, on a site anyone with the address can use without signing in. Run every command from the root of the Evidence Lab checkout.

**1. Install the tools.** The tested versions are in brackets.

| Tool | Version | Used for |
|---|---|---|
| [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli) | 2.81 or later (2.81.0) | Signing in with `az login`, and the scripts' Azure calls |
| [Terraform](https://developer.hashicorp.com/terraform/install) | 1.9 or later (1.17.1) | Creating and removing the resources |
| [Docker Desktop](https://docs.docker.com/get-docker/) | A recent version, with buildx | Building the web app image for amd64 (any computer can: the JavaScript is built on the computer's own platform, so there's no emulation) |
| Python 3 and curl | Any recent version | The scripts' helpers and checks |

**2. Get the code** at the release you will deploy, replacing `X.Y.Z` with the version:

```bash
git clone https://github.com/dividor/evidencelab.git
cd evidencelab
git checkout vX.Y.Z
```

**3. Sign in to Azure** and note your subscription's ID:

```bash
az login
az account show --query "{name:name, id:id}"
```

`az login` opens your browser to sign in. Your account needs the Owner role on the subscription, because the template gives the apps permission to pull from the registry. If `az account show` names the wrong subscription, run `az account set --subscription <id>`.

**4. Create the settings file:**

```bash
cp deploy/azure/terraform.tfvars.example deploy/azure/terraform.tfvars
```

Edit `deploy/azure/terraform.tfvars`:

| Setting | What to set |
|---|---|
| `subscription_id` | The ID that `az account show` printed. |
| `name` | A short name for this deployment, for example `evidencelab-demo`. It is also the name of the new resource group, so it must not be the name of one you already have. |
| `location` | The region, for example `eastus2`. |
| `evidencelab_version` | The same version you checked out, for example `X.Y.Z`. |
| `config_json_path` | Leave as `"../../config.json"`. The demo uses its own configuration. |
| `qdrant_url` | Leave empty, to run Qdrant on a virtual machine. |
| The `#` lines at the end | Remove the `#` from each line, for smaller and cheaper single-zone settings. The database keeps the smallest General Purpose size: in testing, Azure refused the cheaper Burstable sizes in eastus2 with `SkuNotAvailable`. |

Keep passwords and keys out of this file.

**Make private storage for Terraform's state.** Follow [Keeping Terraform's state in Azure storage](#keeping-terraforms-state-in-azure-storage). `deploy.sh` stops if you skip this.

**5. Check your region offers the models.** The template deploys `text-embedding-3-small`, `gpt-4.1-mini` and `Cohere-rerank-v4.0-fast` as Global Standard deployments. List what your region offers:

```bash
az cognitiveservices model list --location eastus2 \
  --query "[?model.name=='text-embedding-3-small' || model.name=='gpt-4.1-mini' || model.name=='Cohere-rerank-v4.0-fast'].model.name" -o tsv | sort -u
```

All three names should be listed. If your subscription has no quota for one of them, the first apply stops with an error naming it. Request quota in the Azure AI Foundry portal, or choose another region.

The reranker's quota is shared by every Foundry resource in your subscription and region. Check how much is free with this command, which prints the units in use and the limit:

```bash
az cognitiveservices usage list --location eastus2 \
  --query "[?name.value=='AIServices.GlobalStandard.Cohere-Rerank-V4-Fast'].[currentValue, limit]" -o tsv
```

The template takes 20 units. If fewer are free, set a lower `capacity` for `Cohere-rerank-v4.0-fast` in `model_deployments` (copy the whole setting from `deploy/azure/variables.tf` into `terraform.tfvars`). In testing, 1 unit was too few: the first search failed with a reranker error (HTTP 429, too many requests). 19 units worked.

**6. Deploy:**

```bash
deploy/azure/scripts/deploy.sh --demo 2
```

Terraform asks you to type `yes` twice: once to create the infrastructure, and once to start the apps. The script runs these steps and prints each one as it starts:

1. Writes the demo configuration to `deploy/azure/.demo/`.
2. Creates the resource group, network, database, Redis, file share, Qdrant, registry, models, Container Apps environment and jobs.
3. Builds the web app image and pushes it to the registry.
4. Runs the database migrations.
5. Creates the ui, api, mcp and embedding apps, and waits until they are all running.
6. Downloads 2 World Bank documents and processes them.
7. Checks that the site answers, and prints its address.

With `--demo`, the web app is built with the site's API key, so visitors can use the site without signing in, as on evidencelab.ai. Anyone who opens the site can read that key from the page, so use `--demo` only for demonstrations.

**7. Try it.** Open the address the script printed. Choose the dataset **Demo Data from World Bank**, and search for *What types of fraud are most commonly reported?*

**8. Remove everything:**

```bash
deploy/azure/scripts/teardown.sh
```

Terraform lists what it will delete and asks you to type `yes`. The database, file share and Qdrant are deleted with all their data, and the Foundry resource is purged so its name and quota are free at once. The backups are deleted too. Azure Backup puts a delete lock of its own, `AzureBackupProtectionLock`, on the storage account it backs up, and the script removes that lock first, because Terraform did not make it. The script then checks that Terraform manages nothing more and that the resource group is gone, and prints `Everything Terraform created for <name> is deleted, and the resource group is gone.`

The storage that holds Terraform's state is not deleted, because it is in a resource group of its own. Delete that group yourself if you no longer need it.

The template registers the Azure services it uses with your subscription (for example `Microsoft.App`). These registrations are subscription settings that stay after teardown. They cost nothing.

### Deploying your own documents

1. In `deploy/azure/terraform.tfvars`, set `config_json_path` to your `config.json`. Its models can be the deployment's own (the **Azure Foundry** set). For models from other providers, set their keys in the `TF_VAR_provider_secrets` environment variable before you deploy, for example `export TF_VAR_provider_secrets='{"HUGGINGFACE_API_KEY": "..."}'`. Set it every time you run `deploy.sh`: without it, the keys are removed from the deployment. They go to Key Vault, and Terraform's state holds them too. `deploy.sh` stops if `terraform.tfvars` sets `provider_secrets` or `qdrant_api_key`, because that file is plain text. Set a Qdrant Cloud key in `TF_VAR_qdrant_api_key`.
   For your own look, set `customize_assets_dir` to your branding folder (theme, logo, favicon, footer, fonts; see [Customization](customization.md)), relative to `deploy/azure`. It is saved with the deployment, so every web app build uses it. When it is empty, the build uses the `CUSTOMIZE_ASSETS` environment variable if set, otherwise the stock look. A separate repository can hold both, for example `config_json_path = "../../../my-config/config.json"` and `customize_assets_dir = "../../../my-config/branding"`.
2. Run `deploy/azure/scripts/deploy.sh` without `--demo`. Visitors must sign in, because the web app carries no API key. To let them use the site signed out, add `anonymous_access = true`, which puts the key in the page.
3. Ingest documents with the pipeline job, replacing `<data_subdir>` with the data source's `data_subdir` in your `config.json`:

```bash
deploy/azure/scripts/run-job.sh pipeline python -m pipeline.orchestrator --data-source <data_subdir>
```

### Signing in with Microsoft or Google on Azure

The template sets `OAUTH_CALLBACK_BASE_URL` to the site address followed by `/api`, so the sign-in provider sends visitors back to the site. Earlier versions of the template left it unset, and sign-in sent visitors to `localhost`.

**Microsoft.** Set `microsoft_sign_in` in `deploy/azure/terraform.tfvars` and run `deploy/azure/scripts/deploy.sh`. Terraform then does the whole setup:

- It registers the site as an app in Microsoft Entra ID, in the directory of the account running Terraform, with the site's callback address (`<site address>/api/auth/microsoft/callback`).
- It makes the app's client secret and keeps it in Key Vault with the other app secrets.
- It gives the api the client ID and tenant.

`microsoft_sign_in` says who can sign in:

| Value | Who can sign in |
|---|---|
| `organization` | Accounts in your own Entra directory only. |
| `any_organization` | Work and school accounts from any organization. |
| `personal_and_work` | Those, and personal Microsoft accounts such as Outlook.com. |

The account running Terraform must be allowed to register apps in Entra. Every user can by default, unless your organization has turned that off. The app's owner is that account, and `terraform output microsoft_sign_in_client_id` prints its client ID.

The client secret is replaced at the first deploy after `microsoft_sign_in_secret_days` have passed (default 180). Each secret lasts twice as long, so a late deploy still finds a working one. Run `deploy.sh` at least that often, or sign-in stops when the secret expires.

To offer Microsoft sign-in only, add `DISABLE_EMAIL_LOGIN = "true"` to `extra_environment`. `FIRST_SUPERUSER_EMAIL` makes that account an administrator once it has signed in, and `AUTH_ALLOWED_EMAIL_DOMAINS` limits who can create an account:

```
microsoft_sign_in = "organization"
extra_environment = {
  DISABLE_EMAIL_LOGIN        = "true"
  FIRST_SUPERUSER_EMAIL      = "you@example.org"
  AUTH_ALLOWED_EMAIL_DOMAINS = "example.org"
}
```

**Google.** Register the redirect URI `<site address>/api/auth/google/callback` in Google Cloud, put `OAUTH_GOOGLE_CLIENT_ID` in `extra_environment` and `OAUTH_GOOGLE_CLIENT_SECRET` in `TF_VAR_provider_secrets`. `provider_secrets` takes any secret setting, not only model provider keys. Its values become Key Vault secrets and are kept in Terraform's state.

See [User Administration](user-administration.md) for what each sign-in setting does.

### Security in the Azure example

The template follows the same rules as the AWS example:

- **Only the web app faces the internet.** The api, mcp and embedding apps, Postgres, Redis, Qdrant, the file share and the AI models are reachable only inside the deployment's network.
- **Network rules on every subnet.** The apps' subnet takes only web traffic (ports 80 and 443) from the internet. Postgres takes connections only from the apps' subnet. Qdrant takes only port 6333, only from the apps' subnet.
- **An optional allow list.** `allowed_ip_ranges` limits who can open the site, for example to your organisation's addresses: `allowed_ip_ranges = ["203.0.113.0/24"]`. If your organisation has its own web application firewall in front of the site, set this to that firewall's addresses, so visitors can only arrive through it.
- **An optional firewall.** `waf_enabled = true` puts Azure Front Door and its firewall in front of the site. See [A firewall in front of the site on Azure](#a-firewall-in-front-of-the-site-on-azure).
- **A content filter on every model.** Each model deployment names its content filter (`model_content_filter`). The default is Azure's own, `Microsoft.DefaultV2`. It blocks hate, sexual content, violence and self-harm at medium severity, in both the question and the answer. It also blocks jailbreak attempts (questions written to make the model ignore its instructions) and copyrighted text in answers, and it flags copyrighted code without blocking it. A blocked request fails with an error. To use stricter or looser levels, make a custom filter on the Foundry resource and give its name.
- **Secrets in Key Vault**, read with managed identities. The Qdrant machine may read only its own key.
- **Generated passwords are only in Key Vault.** Terraform makes the API key, the key that signs sign-ins, and the Postgres and Qdrant passwords, and sends them to Key Vault without saving them anywhere else. To replace them all, raise `generated_secrets_version` by 1 and deploy. The deploy restarts Qdrant with its new password and keeps its index. Everyone is then signed out, and the apps can take up to 30 minutes to read the new values, so the site may not work during that time.
- **TLS everywhere.** The site is HTTPS only. Postgres refuses connections without TLS, and the apps check its certificate. Redis is reached over TLS.
- **Postgres closes dead connections** (TCP keepalives) and ends sessions left idle in a transaction after `db_idle_in_transaction_timeout_minutes` (10 by default), so a stuck client can't hold a connection for good. It logs every connection.
- **An email before the database fills up.** When the database's storage passes `db_alert_storage_percent` (80 by default, `0` for no email), the subscription's Owners and `alert_emails` get an email. At 95% Azure makes the database read-only, and the site can't save anything until `db_storage_mb` is raised.
- **Images can't change under a running app.** Each web app image tag is locked after it is pushed: it can't be pushed over or deleted. The registry has no password: images are pushed with your Azure sign-in and pulled with the apps' managed identity.
- **Security logs** in the Log Analytics workspace (see the table above).

### Keeping Terraform's state in Azure storage

Terraform records what it created in a state file. The passwords Terraform generates are not in it. It does hold, in plain text, keys that Terraform has to read or compare:

- the keys Azure makes for the file share, Redis, the AI models and the logs
- the links that stop the site, and wake it when it sleeps
- the Microsoft sign-in secret, and any `provider_secrets`
- the secret header that shows a request came through Front Door or the door
- a sign-in key for the Qdrant machine, which accepts no sign-ins from outside

So `deploy.sh` refuses to run with the state in a file on your computer. Keep it in private Azure storage instead. This needs Terraform 1.11 or later.

1. Create the storage. Give it a resource group of its own, because `teardown.sh` deletes the deployment's. Storage account names are 3 to 24 lowercase letters and digits, and no two in Azure can be the same:

   ```bash
   deploy/azure/scripts/create-state-storage.sh <resource-group> <storage-account> <location>
   ```

   The script prints the subscription it is using. The storage only accepts Entra ID sign-ins: it has no working keys, no anonymous access and no plain HTTP. It keeps earlier versions of the state, and keeps a deleted state for 30 days. You can run the script again safely.
2. Save the `terraform { backend "azurerm" { ... } }` block the script prints as `deploy/azure/backend.tf`. Git ignores this file. For a second deployment in the same storage, change `key` to another name.
3. If the deployment already exists, move its local state into the storage:

   ```bash
   terraform -chdir=deploy/azure init -migrate-state
   ```

   Run `terraform -chdir=deploy/azure state list` to check that the deployment is still listed. Then delete the local `terraform.tfstate` and `terraform.tfstate.backup` files, because they still hold keys. `deploy.sh` stops while they are there.

A deployment made by an earlier version has its generated passwords in the state. The first `deploy.sh` moves them to Key Vault without changing them. Use `deploy.sh` for that upgrade: running `terraform apply` yourself would replace every password. Earlier versions of the state, kept by the storage, still hold the old copies.

Terraform's own tests check these settings, but they have not yet been tried on a real deployment.

### Alerts on Azure

With `health_alerts` (on by default), these send an email to the subscription's Owners and to `alert_emails`, once when something goes wrong and again when it clears:

| Alert | When it fires |
|---|---|
| A health check failed | The `health-check` job asks the api, mcp, ui and Qdrant for their health pages every `health_check_minutes` (5 by default), from inside the deployment's network. One of them did not answer, or answered with an error. The email's search results name the part and the reason. |
| No health checks | The job has logged nothing for 30 minutes, so the site is not being watched. Read the job's executions and logs. |
| Database down | Postgres is not answering. |
| Database busy | Postgres's processor has been busier than `db_alert_cpu_percent` (90% by default) for 15 minutes. |
| Qdrant machine down | Azure reports the Qdrant machine as unavailable. Only when Qdrant runs on the deployment's own machine. |
| Qdrant memory low | On average over the last 15 minutes, less than `qdrant_alert_free_memory_percent` (10% by default) of the Qdrant machine's memory was free, and the machine was up the whole time. Azure records no free memory for a minute or so each time the machine starts, so the alert waits until it has been up for 15 minutes. Searches slow down once the index no longer fits in memory. |
| App restarted | The api, mcp, ui or embedding app's container restarted in the last 15 minutes, because it crashed or failed its checks. |
| Server errors | The site answered more than `web_alert_server_errors` (10 by default) requests with a server error (HTTP 5xx) in 5 minutes. |
| Backup failed | A daily backup failed (with `backups_enabled`). |

The health-check job runs in the same small image as the AI limit job (`job_image`). Each run downloads the image through the NAT gateway, which charges for each GB, so it runs every 5 minutes rather than every minute.

### Backups on Azure

With `backups_enabled` (on by default), a Recovery Services vault named `<name>-backups` backs up, every day:

- **The Qdrant machine**, at 02:00 UTC, with the search index on its disk. The two most recent backups are also kept as disk snapshots, for faster restores. Only when Qdrant runs on the deployment's own machine.
- **The file share** with the documents, parsed output and page images, at 02:30 UTC, as snapshots of the share.

Both are kept for `backup_retention_days` (35 by default; the file share keeps at most 200). `backup_storage_redundancy` says where the machine's backups are stored: `LocallyRedundant` (the default), `ZoneRedundant`, or `GeoRedundant`, which also copies them to the paired region at about twice the storage price. It can't change once a backup has been taken.

Postgres is backed up by Azure itself: it can be restored to any minute in the last `db_backup_retention_days` (7 by default).

With `deletion_protection`, the vault is immutable: nobody can delete a backup, or shorten how long it is kept, before `backup_retention_days` have passed. An administrator can still turn this off in the vault's settings, like the governance lock of the AWS example.

At list prices in East US 2, each protected machine costs $10 a month and each protected file share $5 a month, plus the storage the backups use. Azure Backup keeps only what changed since the last backup.

To restore, use the vault in the Azure portal: **Backup items**, then the machine or the share, then **Restore**. A restored Qdrant disk can replace the machine's disk. A restored share can replace the files in place or go to another location.

### A firewall in front of the site on Azure

`waf_enabled = true` puts Azure Front Door (Standard) in front of the site, with a web application firewall (WAF). It is off by default. If your organisation already has a firewall in front of its sites, leave it off and set `allowed_ip_ranges` to that firewall's addresses instead.

With it on:

- **Visitors use Front Door's address**, `https://<name>-<suffix>.z01.azurefd.net`, which `terraform output site_url` prints. Sign-in, the site's links and its allowed origins use it too.
- **The firewall's rules** are listed below. Each one can be changed or turned off.
- **`waf_mode`** is `Prevention` (block what the rules match) or `Detection` (only log it), for checking the rules before they block anyone.
- **Nobody can go around it.** Front Door adds a secret header to every request it passes on, and nginx refuses requests without it. The secret is generated by Terraform and kept in Key Vault.
- **The app still sees each visitor's own address.** nginx trusts Front Door's address ranges, which Terraform reads from Azure's list of them at each deploy, so rate limits still count each visitor separately.
- **Front Door's request log and the firewall's log** go to the Log Analytics workspace, without the cookie, authorization and API key headers.

The firewall checks each request against these rules, in this order, and blocks it at the first one it breaks. "Address" here means the address Front Door sees the request come from. It is not the `X-Forwarded-For` header, which a visitor can set to anything.

| Rule | What it blocks | Setting (default) |
|---|---|---|
| Allowed addresses | With `allowed_ip_ranges`, every other address. | `allowed_ip_ranges` (empty: no rule) |
| Countries | Visitors from countries not on `waf_allowed_countries`, or from countries on `waf_blocked_countries`. An allow list also lets in addresses Azure can't place in a country, as Microsoft advises. Set one list or the other. | `waf_allowed_countries`, at most 9 two-letter codes such as `"US"`; `waf_blocked_countries`, at most 10 (both empty: no rule) |
| Unused methods | Request methods the app doesn't use, such as TRACE and CONNECT. GET, HEAD, POST, PUT, PATCH, DELETE and OPTIONS are allowed. | `waf_block_unused_methods` (`true`) |
| Scanners' paths | Paths that automated scanners try and Evidence Lab never serves, such as `/.env`, `/.git`, `/wp-admin`, `/phpmyadmin`, `/cgi-bin` and any `.php`, `.asp` or `.jsp` page. Only the path is checked, so a search for "index.php" still works. | `waf_block_probe_paths` (`true`) |
| Long query strings | A query string (the part of the address after `?`) longer than the setting. On a test deployment, the longest was 1,432 bytes, from Microsoft sign-in, and searches stayed under 600. Front Door itself refuses query strings over 4,096 bytes. | `waf_max_query_string_bytes` (3,072; `0` turns it off) |
| Long headers | A `Cookie`, `User-Agent` or `Referer` header longer than the setting. The web app's nginx refuses headers over 8 KB anyway; this refuses them before they reach it. | `waf_max_header_bytes` (8,192; `0` turns it off) |
| Sign-in rate | More than this many requests a minute from one address to the sign-in, registration and password pages (`/api/auth/`). It slows down password guessing before it reaches the site, which has its own limit too. A busy user on a test deployment made at most 8 such requests in a minute. | `waf_sign_in_rate_limit_per_minute` (20; `0` turns it off) |
| Overall rate | More than this many requests a minute from one address. Opening a page makes many requests, and everyone in an office may share one address, so keep it generous. | `waf_rate_limit_per_minute` (1,000; `0` turns it off) |

A blocked request gets an HTTP 403 page from Front Door, and one over a rate limit gets a 429. A blocked address stays blocked by a rate rule for the rest of that minute. Front Door counts requests separately at each of its locations, so a visitor whose requests reach two locations gets twice the limit. To check the rules before they block anyone, deploy with `waf_mode = "Detection"` and read the firewall's log in Log Analytics (`AzureDiagnostics`, category `FrontDoorWebApplicationFirewallLog`). The log can take 20 minutes or more to arrive, and on a test deployment some of its first rows had no rule name. To be sure, test in Prevention mode and look for the 403s. These custom rules are included in Front Door Standard's price.

Front Door Standard has no managed rule sets, Microsoft's ready-made rules against common attacks such as SQL injection. Those need Front Door Premium, which the template does not offer. Front Door ends any response after 240 seconds, so a single request, such as an MCP stream, can't last longer. A custom domain would be added to Front Door rather than the ui app; the template does not do that.

At list prices, Front Door Standard costs $35 a month, plus a charge for each request and each GB sent.

### Protection against deletion on Azure

For a deployment with real data, set `deletion_protection = true`. It puts a lock on the resource group, so nothing in it can be deleted, and keeps a deleted Key Vault recoverable for 90 days. A teardown, or a change that replaces a resource, then fails until you set it back to `false` and apply again.

### Limiting spending on Azure

Azure has no hard spending cap for pay-as-you-go subscriptions: its budgets only send alerts. So the template's limits act on the deployment itself. Each is off until you set it.

**The stop.** Every deployment has a Logic App named `<name>-stop`. When it runs, it stops the apps, deallocates the Qdrant machine, stops Postgres and switches off the AI models' key. All data is kept. It uses its own managed identity, whose role allows only those actions in the deployment's resource group. Run it yourself with:

```bash
deploy/azure/scripts/stop.sh
```

The script waits until everything is stopped. While stopped, Azure still bills storage (the file share, the Qdrant disk, Postgres storage, the registry and logs), Redis and the NAT gateway, which it can't stop. Azure starts a stopped Postgres server again by itself after 7 days.

**A monthly budget.** `monthly_budget_usd = 100` creates a budget for the resource group. It emails the subscription's Owners, and the addresses in `alert_emails`, at 50% and 80% of the amount. At 100% it runs the stop. Azure's cost data arrives 8 to 24 hours late, so spending can pass the budget by up to a day's cost before the stop runs. Treat it as a backstop, not a precise cap.

**A daily AI limit.** `ai_daily_limit_usd = 20` adds a job, `ai-limit`, that runs every `ai_check_minutes` (15 by default). It reads the day's input tokens, output tokens and requests for each model from Azure Monitor, which has them within minutes. It prices them with the prices in `model_deployments`, and when the cost since 00:00 UTC reaches the limit, it switches off the AI models' key. That stops the site's AI features, the pipeline's AI steps, and anyone else using the key. Search with the **Azure Foundry** model set stops too, because it turns each query into a vector with `text-embedding-3-small`. The job emails the Owners when it switches the key off, and when it has not checked for an hour. The job runs in a small Python image (`job_image`, `python:3.13-alpine` by default), because it downloads its image on every run, and the download passes through the NAT gateway, which charges for each GB. Running it in the 4.3 GB Evidence Lab image cost about $19 a day. Deployment names are matched to their prices without regard to case, because Azure Monitor reports them in lower case.

Each entry in `model_deployments` has three price fields, in US dollars: `input_price_per_million` and `output_price_per_million` (per million input and output tokens), and `price_per_thousand_requests` (per thousand calls, for the reranker). The template's defaults hold Azure's list prices when it was written. Check them against the [Azure OpenAI pricing page](https://azure.microsoft.com/pricing/details/cognitive-services/openai-service/), and give the prices of any model you add:

```hcl
model_deployments = {
  "gpt-4.1-mini" = {
    format                   = "OpenAI"
    model                    = "gpt-4.1-mini"
    version                  = "2025-04-14"
    sku                      = "GlobalStandard"
    capacity                 = 1000
    input_price_per_million  = 0.4
    output_price_per_million = 1.6
  }
}
```

Setting `model_deployments` replaces the whole default list, so include every model the deployment uses; the example shows one entry only. A price field left out counts as 0, and a negative price is refused at plan. A model with use but no price makes the job fail, and the "has not checked" email tells you so.

The site's own limit, `AI_DAILY_COST_LIMIT_USD` (see [Daily AI limit](system-monitoring.md#daily-ai-limit)), works differently. It counts the site's AI features only, and makes them answer "limit reached" until midnight UTC while search keeps working. Set it lower than `ai_daily_limit_usd`, through `extra_environment`:

```hcl
extra_environment = { AI_DAILY_COST_LIMIT_USD = "15" }
```

With this limit set, the api refuses to start if any model in `config.json`'s `supported_llms` has no price. The stock file's Hugging Face models have none, so remove them, or give them a `price_per_million`, before setting it.

Each model's `capacity`, in thousands of tokens per minute, also caps how fast it can spend. The limit job checks every `ai_check_minutes`, so a model used flat out between two checks can pass `ai_daily_limit_usd` by up to its capacity times those minutes. For `gpt-4.1-mini` at 1,000 and 15 minutes, that is 15 million input tokens, about $6. Give every chat model a Brief uses enough capacity: a Brief's sections, citation checks and highlighting all call the models at once.

**Starting again.** Nothing switches anything back on by itself, except that a site the sleep job put to sleep wakes when someone opens it (see [Sleeping when nobody uses it on Azure](#sleeping-when-nobody-uses-it-on-azure)). After the budget's stop, raise `monthly_budget_usd` and apply, then run:

```bash
deploy/azure/scripts/start.sh
```

After the AI limit, wait for the next UTC day, or raise `ai_daily_limit_usd` and apply, then switch only the key back on:

```bash
deploy/azure/scripts/start.sh --models-only
```

A deploy never switches the key back on.

### Sleeping when nobody uses it on Azure

A site that is used only now and then, such as a staging copy, can sleep when nobody is using it and wake up when someone opens it. Asleep, it pays only for storage, the network and backups. It is off by default. Turn it on in `terraform.tfvars`:

```hcl
sleep_after_idle_minutes = 60
```

The number is how long the site waits without a visitor before it goes to sleep. It must be at least 15 minutes. Then deploy as usual.

**What visitors see.** Someone who opens a sleeping site sees a page saying Evidence Lab is starting. On a test deployment that page took 20 to 50 seconds to appear, and the site was working 4 to 5 minutes after the first visit. The page reloads by itself every 15 seconds and opens Evidence Lab when it is ready. A request to the API or the MCP server while the site sleeps gets the same answer with status 503. It wakes the site too, so an AI assistant using the MCP server can try again a few minutes later.

**How it works.**

- **The door.** A small web server stands in front of the site and takes its public address. It is a stock nginx image (`door_image`), with settings from `deploy/azure/door.conf.tftpl`. It passes every request on to the web app, which then accepts requests only from inside the deployment. When nobody visits, the door runs no copies, so it costs almost nothing. The site's address becomes `https://evidencelab.<environment domain>`. Run `terraform output site_url` to see it.
- **Going to sleep.** A job named `sleep` runs every `sleep_check_minutes` (5 by default). It counts the requests the door passed on in the last `sleep_after_idle_minutes`. When there were none, it stops the apps, the Qdrant machine and Postgres. Before that it checks that no pipeline or migration job is running, and that the API has been up for at least that long.
- **Waking up.** When the API doesn't answer, the door calls a Logic App named `<name>-wake`. That Logic App starts Postgres and the Qdrant machine, then the apps. It does this only for a site the `sleep` job put to sleep.
- **Recording the state.** The site's state is kept in a tag on the resource group, `evidencelab-sleep`. Its values are `asleep`, `waking`, `awake` or `stopped`.

**Safeguards.**

- A visit never undoes a spending stop. The stop, whether the budget or `stop.sh` runs it, marks the site `stopped`. A visitor to a stopped site gets a page saying it is not available, and the site stays stopped until you run `start.sh`.
- Sleeping leaves the AI models' key alone. Waking therefore never switches back on a key that the daily AI limit switched off.
- Only the door can call the wake Logic App. The Logic App's address carries a secret signature, which is kept in the door's secrets and never sent to a browser. The Logic App also accepts calls only from the deployment's own outbound address.
- The door sends none of the visitor's headers to the Logic App, so cookies and keys never leave the deployment.
- The web app accepts requests only when they carry a secret header that the door adds. Behind the firewall (`waf_enabled`), the door instead checks for Front Door's header.
- Each visitor's own address still reaches the API's rate limits and logs. The web app trusts the door's subnet to report it.

**Alerts.** While the site is asleep, waking up or stopped on purpose, the health check logs "skipped" instead of failing, so no failure email is sent. The Qdrant machine's "down" alert is left out when sleep is on, because the health check covers Qdrant. If a woken site hasn't answered within `sleep_wake_timeout_minutes` (30 by default), the health check goes back to checking it, and its alerts email as usual.

**Deploying a sleeping site.** Terraform reads Postgres's settings, and it can't while Postgres is stopped. Run `deploy/azure/scripts/start.sh` before `deploy.sh`. `start.sh` marks the site waking first, as a visit does. So the `sleep` job doesn't stop it again, visitors see the starting page, and the health check waits until the site answers.

**Cost.** Awake, the parts that sleep cost what they always do. Asleep, the site pays for storage (the file share, the Qdrant disk, Postgres storage, the registry and logs), Redis, the NAT gateway, private connections and backups. Each run of the `sleep` job downloads `job_image` through the NAT gateway, as the health check's runs do.

### Moving existing data in on Azure

`deploy/azure/scripts/load-data.sh` moves a Postgres dump, Qdrant snapshots and a documents folder from another Evidence Lab into the deployment. Deploy first, so the database and Qdrant exist. Then:

**1. Dump the source.** On the source machine, dump the data source's two tables, replacing `<data_subdir>` with its `data_subdir` in `config.json`, and snapshot its two Qdrant collections:

```bash
pg_dump --format=custom --table docs_<data_subdir> --table chunks_<data_subdir> > source.pgdump
curl -X POST -H "api-key: $QDRANT_API_KEY" "http://localhost:6333/collections/chunks_<data_subdir>/snapshots"
curl -X POST -H "api-key: $QDRANT_API_KEY" "http://localhost:6333/collections/documents_<data_subdir>/snapshots"
```

Qdrant writes the snapshots to its snapshots folder and answers with each file's name. Set `qdrant_image` to the source's Qdrant version before deploying: Qdrant restores only snapshots made by its own version. Afterwards you can move to a newer version one minor version at a time, by changing `qdrant_image` and applying.

**2. Upload them.** For each file, make an upload link with your Azure sign-in, and upload with [azcopy](https://learn.microsoft.com/azure/storage/common/storage-use-azcopy-v10) from the machine that has it:

```bash
deploy/azure/scripts/load-data.sh upload-url source.pgdump
azcopy copy source.pgdump "<link>"
```

Each link writes one file and lasts 24 hours.

**3. Restore them.** The restores run inside the deployment's network, as the pipeline job:

```bash
deploy/azure/scripts/load-data.sh restore-postgres source.pgdump
deploy/azure/scripts/load-data.sh restore-qdrant chunks_<data_subdir> <chunks snapshot file>
deploy/azure/scripts/load-data.sh restore-qdrant documents_<data_subdir> <documents snapshot file>
```

The dump streams into `pg_restore`, so it needs no room on the job's disk. Each table in the dump replaces the deployment's table of the same name, with its rows. The site creates a data source's tables, empty, the first time it uses that data source, so they usually exist already. The restore runs as one transaction, so if it fails, nothing changes. The site keeps running, but searches of that data source wait until the restore finishes. While it runs, the database holds the old tables and the new ones at once, plus its transaction log. So it needs free space for about twice the tables being restored: restoring UNEG's 30 GB of tables over an earlier copy filled a 64 GB database. At 95% full, Azure makes the database read-only, which ends the restore and changes nothing. Raise `db_storage_mb` first if needed. Azure can grow the storage without downtime, but it can't shrink it.

Qdrant downloads each snapshot itself, and needs disk room for the snapshot and the restored collection at once, about twice the collection's size (`qdrant_disk_gb`). It also needs memory for the collection: UNEG's 2.6 million chunks use about 11.5 GB of a 16 GB machine, and restoring a second copy of them alongside ran it out of memory. A large restore takes many minutes: UNEG's 50 GB chunks snapshot took 27. The site also creates a data source's collections, empty, the first time it uses that data source. `restore-qdrant` deletes an empty collection of the same name before restoring. It leaves a collection that holds points alone: Qdrant then restores over it only if the two have the same settings, and otherwise the restore stops with an error. To replace such a collection, delete it yourself first.

**4. Copy the documents folder.** The file share accepts connections only from the apps, so let the machine running azcopy in first. If the source is another Azure file share, azcopy copies server to server, and the files don't pass through that machine:

```bash
deploy/azure/scripts/load-data.sh share-url <your public IP address>
azcopy copy "<source folder link>" "<link>" --recursive
deploy/azure/scripts/load-data.sh close-share <your public IP address>
```

`share-url` prints a link to the top of the share, valid for 24 hours. The address takes a minute or so to be let in; until then azcopy stops with a 403 error, so wait a minute before copying. The copy puts the folder there under its own name, so the source folder must be named after the data source's `data_subdir`, for example `uneg`. The source folder link is the folder's address with a read and list SAS added, for example from `az storage share generate-sas --permissions rl`.

### Upgrading

1. Check out the new release of the code.
2. Set the new `evidencelab_version` in `deploy/azure/terraform.tfvars`.
3. Run `deploy/azure/scripts/deploy.sh` again, with `--demo 2` if the deployment is the demo.

The deploy also moves Qdrant to the release's `evidencelab-qdrant` image: a run command on the machine restarts Qdrant on it, and the index on the disk is kept. Move Qdrant one minor version at a time, because it can't skip one when it opens its data. If a release moves Qdrant more than one minor version, set `qdrant_image` to each version in turn and deploy each.

The script applies any changes, builds a new web app image, runs the migrations and then moves each app to a new revision.

#### Upgrading to the release with backups, alerts and the optional firewall

- **Backups and alerts start at the next deploy.** Both are on by default. Backups cost about $15 a month plus the storage they use; set `backups_enabled = false` to leave them out. Alerts email the subscription's Owners and `alert_emails`; set `health_alerts = false` to leave them out.
- **`ai_limit_image` is now `job_image`**, because the health-check job uses it too. Rename it in `terraform.tfvars` if you set it.
- **The template registers two more Azure services** with the subscription: `Microsoft.AlertsManagement` (to email backup failures) and `Microsoft.Cdn` (Front Door).
- **The web app image must be rebuilt** for the firewall option. `deploy.sh` always rebuilds it.

#### Upgrading to the release with Key Vault and private AI models

This release changes three things that an existing Azure deployment notices.

- **The Qdrant machine is replaced.** It now starts with secure boot (Azure's Trusted Launch) and reads its key from Key Vault. A new machine has an empty disk, so the search index must be restored. Before you upgrade, make a snapshot of each collection and copy it somewhere outside the deployment. After the deploy, upload each snapshot and restore it with `deploy/azure/scripts/load-data.sh upload-url` and `restore-qdrant`, as described under [Moving existing data in on Azure](#moving-existing-data-in-on-azure). The snapshot must come from the same Qdrant version as the new machine runs. The new machine runs the release's `evidencelab-qdrant`, while machines made by earlier versions of this template run `qdrant/qdrant:v1.18.3`. So set `qdrant_image = "qdrant/qdrant:v1.18.3"` for the upgrade and the restore. Then remove the setting and deploy again: Qdrant restarts on the release's image and keeps the index, one minor version at a time.
- **The apps read their secrets from Key Vault.** The deploy creates the vault, copies each secret into it and switches the apps over. Nothing needs to be done by hand.
- **The AI models are only reachable from inside the deployment's network.** A program outside it that used the models' key, for example a pipeline run from your own computer, stops working. Run it as the deployment's pipeline job instead.

## Example: Google Cloud

This example runs Evidence Lab on Cloud Run. The template and scripts are in [`deploy/gcp`](../../deploy/gcp/). Use a Google Cloud project of its own: every resource the template creates is in that project.

![What the Google Cloud example deploys](../images/admin/cloud-gcp.png)

### What the Google Cloud example deploys

The sizes are the template's defaults. The demo below uses smaller ones.

| Part | Google Cloud service | Default size |
|---|---|---|
| APIs | The template enables the APIs it uses, such as Cloud Run, Cloud SQL and Vertex AI. They stay enabled after teardown. | — |
| Network | A VPC network with one subnet, a private connection for Cloud SQL and Memorystore, and Cloud NAT for outbound internet access. Nothing in the network has a public address of its own. | — |
| Entry point | The web service's own Cloud Run address, `https://<name>-web-<project number>.<region>.run.app`, served over HTTPS by Cloud Run | — |
| web | One Cloud Run service whose instances run three containers together: ui (the web app image the deploy script pushes to Artifact Registry), api and mcp (`astrobagel/evidencelab`) | 2 to 4 instances, each with ui 1 vCPU and 0.5 GB, api 2 vCPU and 8 GB, mcp 1 vCPU and 2 GB |
| embedding | Cloud Run service, `evidencelab-embedding` at the version in `evidencelab_version`, reachable only from the network | 1 instance, 2 vCPU and 8 GB, always running |
| migrate | Cloud Run job, run by the deploy script before the services start | 1 vCPU, 1 GB |
| pipeline | Cloud Run job, run when you ingest documents | 4 vCPU, 16 GB |
| Postgres | Cloud SQL for PostgreSQL 16, with a standby in a second zone, a private address only, and encrypted connections required | 2 vCPU, 8 GB, 50 GB storage, automated backups |
| Qdrant | Qdrant (`evidencelab-qdrant`, at the version in `evidencelab_version` when the machine is created) on a Debian virtual machine with no public address, or your Qdrant Cloud cluster if you set `qdrant_url`. Debian installs its security updates by itself | e2-medium, 30 GB disk |
| Redis | Memorystore for Redis with a replica, a password and TLS | 1 GB, Standard tier |
| Documents and page images | A Cloud Storage bucket, mounted at `/app/data` | — |
| Images | Artifact Registry: one repository for the web app image, and one that fetches the Docker Hub images and keeps a copy | — |
| Models | Vertex AI: the **Google Vertex** model set in `config.json` (Gemini embeddings, `gemini-3.8-flash` and the Vertex ranker). The containers call them as their own service account, so no keys are needed. | — |
| Keys and passwords | Secret Manager, generated by Terraform | — |
| Logs | Cloud Logging | — |

`<name>` is the deployment name you choose. Every resource that takes labels is labelled `deployment=<name>`.

### How the Google Cloud services find each other

Cloud Run picks the service for each request by its host name, and nginx passes on the visitor's, so nginx could not reach a separate api service. The web service therefore runs the ui, api and mcp containers side by side in each instance, and nginx reaches the api and mcp on `127.0.0.1`. The api and mcp listen on all addresses, because Cloud Run's startup checks do not reach a server listening on `127.0.0.1` only. Visitors still reach only nginx, the one container with a port. The api and mcp copies scale with the web service's instances.

| Container | Setting | Value |
|---|---|---|
| ui | `API_UPSTREAM`, `MCP_UPSTREAM` | `http://127.0.0.1:8000`, `http://127.0.0.1:8001` |
| ui | `NGINX_RESOLVER` | `169.254.169.254`, the metadata server, which containers resolve names through |
| ui | `NGINX_REAL_IP_FROM` | `169.254.0.0/16`: Cloud Run's front end connects to nginx from a link-local address |
| api | `FORWARDED_ALLOW_IPS` | Left at its default, `127.0.0.1`, since nginx is in the same instance |
| api, mcp, pipeline, migrate | `RATELIMIT_STORAGE_URL` | `rediss://` with the Redis password, address and port, and `ssl_ca_certs=/tmp/redis-ca.pem` to check Memorystore's own certificate authority, from Secret Manager |
| api, mcp, pipeline, migrate | `POSTGRES_HOST` | The Cloud SQL instance's DNS name, **with its trailing dot**, for example `abc123.def456.us-central1.sql-psa.goog.` |
| api, mcp, pipeline, migrate | `PGSSLMODE`, `PGSSLROOTCERT` | `verify-full`, and Cloud SQL's certificate authority, written to `/tmp/pg-ca.pem` at start |
| api, mcp, pipeline, migrate | `EMBEDDING_API_URL` | The embedding service's address, `https://<name>-embedding-<project number>.<region>.run.app` |
| api, mcp, pipeline, migrate | `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION` | The project, and `global` for the Gemini models |

Cloud SQL's server certificate names the instance's DNS name, so connections must use that name to be verified. Cloud SQL reports the name but does not publish it, so the template adds a private DNS zone that points it at the private address. The certificate's name ends with a dot, and both Postgres drivers the app uses (psycopg2 and asyncpg) match it only when the host does too.

**Response size.** Cloud Run fails a non-streamed response above 32 MiB with HTTP 500, logged as "Response size was too large", without the api failing or restarting. The largest responses Evidence Lab sends are search results, and a Heatmap cell asks for the most at once. The api keeps them small: a result carries only the document fields readers use, the Heatmap asks for lean results, and `SEARCH_MAX_LIMIT` caps what any client may ask for. See [Search response size](performance-and-scaling.md#search-response-size) before raising `SEARCH_MAX_LIMIT` or `application.search.heatmap_cell_limit`.

### Deploying the Google Cloud demo

These steps deploy a demo: 2 World Bank documents, processed with Vertex AI models, on a site anyone with the address can use without signing in. Run every command from the root of the Evidence Lab checkout.

**1. Install the tools.** The tested versions are in brackets.

| Tool | Version | Used for |
|---|---|---|
| [Google Cloud CLI](https://cloud.google.com/sdk/docs/install) | A recent version (553.0.0) | Signing in, and the scripts' Google Cloud calls |
| [Terraform](https://developer.hashicorp.com/terraform/install) | 1.9 or later (1.17.1) | Creating and removing the resources |
| [Docker Desktop](https://docs.docker.com/get-docker/) | A recent version, with buildx | Building the web app image for amd64 (any computer can: the JavaScript is built on the computer's own platform, so there's no emulation) |
| Python 3 and curl | Any recent version | The scripts' helpers and checks |

**2. Get the code** at the release you will deploy, replacing `X.Y.Z` with the version:

```bash
git clone https://github.com/dividor/evidencelab.git
cd evidencelab
git checkout vX.Y.Z
```

**3. Create a project and sign in.** In the [Cloud Console](https://console.cloud.google.com/), create a new project and link a billing account to it. Then sign in twice, once for the command-line tools and once for Terraform, and choose the project, replacing `PROJECT_ID` with its ID:

```bash
gcloud auth login
```

```bash
gcloud auth application-default login
```

```bash
gcloud config set project PROJECT_ID
```

**4. Create the settings file:**

```bash
cp deploy/gcp/terraform.tfvars.example deploy/gcp/terraform.tfvars
```

Edit `deploy/gcp/terraform.tfvars`:

| Setting | What to set |
|---|---|
| `project_id` | The project's ID. |
| `name` | A short name for this deployment, for example `evidencelab-demo`. |
| `region` | The region, for example `us-central1`. |
| `evidencelab_version` | The same version you checked out, for example `X.Y.Z`. |
| `config_json_path` | Leave as `"../../config.json"`. The demo uses its own configuration. |
| `qdrant_url` | Leave empty, to run Qdrant on a virtual machine. |
| The `#` lines at the end | Remove the `#` from each line, for smaller and cheaper single-zone settings. `db_deletion_protection = false` lets teardown delete the database. |

**5. Turn on Gemini for the project.** The demo uses the **Google Vertex** model set in `config.json`: Gemini embeddings, `gemini-3.8-flash`, and the Vertex ranker. In testing, a new project answered every Gemini model with HTTP 404 ("Publisher model ... was not found or your project does not have access to it"). They worked after these steps:

1. Open [Agent Platform Studio](https://console.cloud.google.com/agent-platform/studio) in the Cloud Console, with your project selected. Google renamed Vertex AI to Agent Platform.
2. Accept its prompt to enable APIs, and send any prompt to a Gemini model there.
3. Check that the project can call `gemini-3.8-flash`, replacing `PROJECT_ID`:

```bash
curl -s -X POST -H "Authorization: Bearer $(gcloud auth print-access-token)" -H "Content-Type: application/json" \
  "https://aiplatform.googleapis.com/v1/projects/PROJECT_ID/locations/global/publishers/google/models/gemini-3.8-flash:generateContent" \
  -d '{"contents":[{"role":"user","parts":[{"text":"Say OK"}]}]}'
```

The reply should contain `"text": "OK"`. In testing, the check failed with 404 on some calls for over an hour after the APIs were enabled, and then passed every time. Wait until it passes before you deploy. The Gemini 3 models answer only on the `global` location, which is what the template sets.

**6. Deploy:**

```bash
deploy/gcp/scripts/deploy.sh --demo 2
```

Terraform asks you to type `yes` twice: once to create the infrastructure, and once to start the services. The script runs these steps and prints each one as it starts:

1. Writes the demo configuration to `deploy/gcp/.demo/`.
2. Enables the Cloud Resource Manager API, which Terraform needs before it can read the project, then creates the network, database, Redis, bucket, Qdrant, secrets, registries and jobs, and enables the other APIs.
3. Builds the web app image and pushes it to Artifact Registry.
4. Runs the database migrations.
5. Creates the web and embedding services, and waits until they are running. The first start pulls the 4.5 GB image and loads the embedding model, which can take 10 minutes or more.
6. Downloads 2 World Bank documents and processes them.
7. Checks that the site answers, and prints its address.

With `--demo`, the web app is built with the site's API key, so visitors can use the site without signing in, as on evidencelab.ai. Anyone who opens the site can read that key from the page, so use `--demo` only for demonstrations.

**7. Try it.** Open the address the script printed. Choose the dataset **Demo Data from World Bank**, and search for *What types of fraud are most commonly reported?*

**8. Remove everything:**

```bash
deploy/gcp/scripts/teardown.sh
```

Terraform lists what it will delete and asks you to type `yes`. The database, bucket and Qdrant are deleted with all their data. Cloud Run keeps the addresses it reserved in the network's subnet for 1 to 2 hours after its services and jobs are deleted, and the subnet cannot be deleted until then. When Terraform stops with `resourceInUseByAnotherResource` on the subnet, the script prints `Waiting for Cloud Run to release its addresses`, checks every 5 minutes for up to 3 hours, and then deletes the network and subnet without asking again. If you stop it while it waits, run `teardown.sh` again later. The script then checks that Terraform manages nothing more, and prints `Everything Terraform created for <name> in <project> is deleted.` The APIs the deployment enabled stay enabled; they cost nothing. To remove everything else in the project too, delete the project.

### Deploying your own documents

1. In `deploy/gcp/terraform.tfvars`, set `config_json_path` to your `config.json`. Its models can be Vertex AI models, which need no keys. For models from other providers, add their keys as `provider_secrets`, for example `provider_secrets = { HUGGINGFACE_API_KEY = "..." }`. They are stored in Secret Manager and kept in Terraform's state.
2. Run `deploy/gcp/scripts/deploy.sh` without `--demo`. Visitors must sign in, because the web app carries no API key. To let them use the site signed out, add `anonymous_access = true`, which puts the key in the page.
3. Ingest documents with the pipeline job, replacing `<data_subdir>` with the data source's `data_subdir` in your `config.json`:

```bash
deploy/gcp/scripts/run-job.sh pipeline python -m pipeline.orchestrator --data-source <data_subdir>
```

### Upgrading

1. Check out the new release of the code.
2. Set the new `evidencelab_version` in `deploy/gcp/terraform.tfvars`.
3. Run `deploy/gcp/scripts/deploy.sh` again, with `--demo 2` if the deployment is the demo.

The deploy doesn't change the Qdrant machine. Changing its start-up script would replace the machine and delete the index on its disk, so a new Qdrant image applies to new machines only. To move an existing machine to the release's Qdrant, open a shell on it (`gcloud compute ssh`), pull `docker.io/astrobagel/evidencelab-qdrant:<version>`, remove the `qdrant` container and start it again with the same `docker run` line and the new image. The storage folder keeps the index. Move Qdrant one minor version at a time: it can't skip one when it opens its data. Machines created before this release run the upstream `qdrant/qdrant:v1.18.3` image.

The script applies any changes, builds a new web app image, runs the migrations and then moves each service to a new revision.

## Your own domain

Each example serves the site at an address the cloud gives it. Of the three templates, only AWS can serve it on your own domain.

| Cloud | Address without a domain | Your own domain |
|---|---|---|
| AWS | `http://<load balancer>.<region>.elb.amazonaws.com`, over plain HTTP. With `cloudfront_enabled`, `https://<id>.cloudfront.net`. | Set `domain_name` and `route53_zone_id` in `terraform.tfvars`. The domain must be in a Route 53 hosted zone in the same account. The template then requests an ACM certificate, proves you own the domain with a Route 53 record, serves HTTPS on the load balancer, redirects HTTP to HTTPS, and points the domain at the load balancer. With `cloudfront_enabled`, the certificate is in us-east-1 and the domain points at CloudFront instead. If the domain's DNS is elsewhere, see [A domain whose DNS is not in Route 53](#a-domain-whose-dns-is-not-in-route-53). Terraform's own tests check these settings, but they have not yet been tried on a real deployment. |
| Azure | `https://ui.<environment domain>`, over HTTPS with a certificate Container Apps manages | Not set up by the template |
| Google Cloud | `https://<name>-web-<project number>.<region>.run.app`, over HTTPS from Cloud Run | Not set up by the template |

### What the site address controls

Each template works out one site address and passes it to the containers and the web app:

| Setting | What uses it |
|---|---|
| `APP_BASE_URL` on the api and mcp | Links in account verification and password reset emails, the MCP sign-in page, and the A2A Agent Card |
| `CORS_ALLOWED_ORIGINS` on the api | The page address browsers may call the API from |
| `AUTH_COOKIE_SECURE` on the api | Whether sign-in cookies are sent over HTTPS only. It is on in every example except AWS with neither a domain nor CloudFront. |
| `OAUTH_CALLBACK_BASE_URL` on the api (AWS) | Where Google and Microsoft send visitors back after they sign in: the site address followed by `/api` |
| `REACT_APP_SITE_URL`, built into the web app image | The site address shown in the web app, for example in the MCP and A2A instructions |

So adding a domain by hand in the cloud's console is not enough: these settings would still name the old address. A domain has to be set in the template, and the deploy script run again so that it rebuilds the web app image.

### Recommendations

- **Use a domain or CloudFront for anything beyond a test on AWS.** With neither, the site is plain HTTP, so passwords, sign-in cookies and any API key in the page cross the internet unencrypted.
- **Use a domain for a long-lived site on any cloud.** The Azure and Google Cloud addresses are HTTPS already, but they are long, and they change if you deploy again under another name, environment or project. Links people have saved and MCP clients set up with the old address then stop working.
- **Use a subdomain**, such as `evidencelab.example.org`, rather than the bare domain. Azure needs only a CNAME record for a subdomain, but an A record for the bare domain.
- **Keep the domain's DNS in the same cloud** (Route 53, Azure DNS or Cloud DNS), so Terraform can create the records itself, as the AWS template does. With DNS elsewhere, you add the records by hand, as below.
- **Try a new domain on a test deployment first**, since the certificate is only issued once the DNS records are in place.

### A domain whose DNS is not in Route 53

On AWS, a domain whose DNS is somewhere else, such as Google Cloud DNS or your organisation's DNS, takes two applies, with records added by hand in between:

1. Set `domain_name` and leave `route53_zone_id` empty. Apply. The template requests the certificate only, and the site stays on its current address.
2. Add each record in the `certificate_validation_records` output (`terraform output certificate_validation_records`) to the domain's DNS. They are CNAME records. Leave them there: ACM renews the certificate with them.
3. Wait until `certificate_status` (after `terraform apply -refresh-only`) or the ACM console shows the certificate as Issued, usually minutes after the records resolve.
4. Set `domain_certificate_validated = true` and run the deploy again. CloudFront, or the load balancer, now serves the domain, and the site address changes to it, so register `https://<domain>/api` with Google and Microsoft sign-in before this step if you use them.
5. Point the domain at the site with the record in the `domain_dns_record` output, a CNAME to CloudFront or the load balancer.

A CNAME cannot be the bare domain at the top of a DNS zone. For that name, move the zone to Route 53 and set `route53_zone_id`.

To add a domain to the Azure or Google Cloud template, follow the cloud's own guidance:

- **Azure:** bind the domain to the ui app with a free managed certificate, as in [Custom domain names and free managed certificates](https://learn.microsoft.com/azure/container-apps/custom-domains-managed-certificates). The app proves you own the domain with a TXT record named `asuid.<subdomain>`, and the subdomain is a CNAME to the ui app's own address. If the domain has a CAA record, it must allow DigiCert (`0 issue digicert.com`), and the ui app must stay running while the certificate is issued and renewed. Microsoft says issuing it can take several minutes.
- **Google Cloud:** put a global external Application Load Balancer in front of the web service, which Google recommends in [Mapping custom domains](https://docs.cloud.google.com/run/docs/mapping-custom-domains). Cloud Run's own domain mapping is in Preview, works in only some regions, and Google does not recommend it for production. The load balancer is a separately charged resource. Visitors would then reach nginx through the load balancer rather than Cloud Run's front end, so check `NGINX_REAL_IP_FROM` (see [Visitors' real addresses](#visitors-real-addresses)) keeps rate limits counting each visitor separately.

Then set the template's site address to `https://<your domain>`, and run the deploy script again.

## Not included

- **Reprocessing from the admin screens.** The reprocess actions queue tasks for a Celery worker, which this layout does not run.
- **Large ingestions.** Processing many documents needs far more memory than serving them. Give the pipeline task more memory, or run large ingestions elsewhere and copy the results in (see [Database Maintenance](database-maintenance.md)). On Azure, the Consumption profile stops at 8 GB per container.
- **Your own domain on Azure or Google Cloud.** These examples serve the site at the platform's own address. See [Your own domain](#your-own-domain).
- **Separate scaling of the api on Google Cloud.** The api and mcp run in the same Cloud Run instances as the web app, so they scale together.
