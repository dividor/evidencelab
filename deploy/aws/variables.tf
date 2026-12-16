variable "name" {
  description = "Deployment name. Prefixes every resource and tags it, so several deployments can share an account."
  type        = string
  default     = "evidencelab"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,20}$", var.name))
    error_message = "name must be 2-21 lower-case letters, digits or hyphens, starting with a letter."
  }
}

variable "region" {
  description = "AWS region."
  type        = string
  default     = "us-east-2"
}

variable "evidencelab_image" {
  description = "Image for the api, mcp, pipeline and migrate containers, without the tag."
  type        = string
  default     = "docker.io/astrobagel/evidencelab"
}

variable "evidencelab_version" {
  description = "Tag of evidencelab_image to run, for example 1.6.5, 1.6.6-rc.1 or main."
  type        = string
}

variable "ui_image_tag" {
  description = "Web app image tag the deployment starts with, before scripts/build-ui-image.sh pushes its first image. Each build then pushes an image with a tag of its own and records it in the <name>/ui-image-tag parameter, which the ui service follows; changing this setting later has no effect."
  type        = string
  default     = "latest"
}

variable "embedding_image" {
  description = "Embedding server image. Leave it unset to run Evidence Lab's own build, published next to evidencelab_image as <evidencelab_image>-embedding with the same tag (docker/embedding/)."
  type        = string
  default     = null
}

variable "qdrant_image" {
  description = "Qdrant image for the virtual machine created when qdrant_url is empty. Leave it unset to run Evidence Lab's own build, published next to evidencelab_image as <evidencelab_image>-qdrant with the same tag (docker/qdrant/). Move Qdrant one minor version at a time."
  type        = string
  default     = null
}

variable "embedding_model" {
  description = "Model the embedding server loads (INFINITY_MODEL_ID)."
  type        = string
  default     = "intfloat/multilingual-e5-large"
}

variable "config_json_path" {
  description = "Path to the config.json the deployment runs with. The same file must be used to build the web app image."
  type        = string
}

variable "customize_assets_dir" {
  description = "Folder of your own branding for the web app (theme.css, logo, favicon, footer, fonts), relative to deploy/aws; see docs/admin/customization.md. Saved with the deployment, so every web app build uses it. Empty: the CUSTOMIZE_ASSETS environment variable if set, otherwise the stock customize/ folder."
  type        = string
  default     = ""

  validation {
    condition     = var.customize_assets_dir == "" || length(fileset(var.customize_assets_dir, "**")) > 0
    error_message = "customize_assets_dir must be empty, or a folder that holds at least one file."
  }
}

variable "services_enabled" {
  description = "Run the ui, api, mcp and embedding services. Leave false on the first apply, push the web app image and run the migrate task, then set true."
  type        = bool
  default     = false
}

variable "domain_name" {
  description = "Domain for the site, for example evidencelab.example.org. Empty serves the site on CloudFront's own HTTPS address with cloudfront_enabled, or otherwise on the load balancer's own address over plain HTTP, for testing only."
  type        = string
  default     = ""
}

variable "route53_zone_id" {
  description = "Route 53 hosted zone for domain_name. Used to validate the HTTPS certificate and to point the domain at CloudFront or the load balancer. Empty with a domain_name: the domain's DNS is elsewhere (for example Google Cloud DNS), and the records from the certificate_validation_records and domain_dns_record outputs are added there by hand; see domain_certificate_validated."
  type        = string
  default     = ""
}

variable "domain_certificate_validated" {
  description = "Only with a domain_name and no route53_zone_id. Leave false on the first apply, which only requests the certificate: add the certificate_validation_records output to the domain's DNS and wait until ACM shows the certificate as Issued. Then set true: the next apply puts the domain on CloudFront or the load balancer and makes it the site's address, after which point the domain_dns_record output at it. With a route53_zone_id Terraform does all of this itself and this is ignored."
  type        = bool
  default     = false
}

variable "cloudfront_enabled" {
  description = "Serve the site through CloudFront with an AWS WAF web ACL. The load balancer then moves to the private subnets and only CloudFront can reach it, and the site is HTTPS even without domain_name."
  type        = bool
  default     = false
}

variable "cloudfront_price_class" {
  description = "Edge locations CloudFront serves from: PriceClass_100 (the United States, Canada, Mexico, Europe, Israel and Türkiye; the cheapest), PriceClass_200 (adds Asia, the Middle East and Africa) or PriceClass_All (adds South America, Australia and New Zealand)."
  type        = string
  default     = "PriceClass_100"

  validation {
    condition     = contains(["PriceClass_100", "PriceClass_200", "PriceClass_All"], var.cloudfront_price_class)
    error_message = "cloudfront_price_class must be PriceClass_100, PriceClass_200 or PriceClass_All."
  }
}

variable "cloudfront_origin_read_timeout" {
  description = "Seconds CloudFront waits for a response to start, and between the parts of a streamed one. Chat answers send a heartbeat every 15 seconds; AI summaries send nothing between their first event and the model's first words. Above 60 needs a CloudFront quota increase first."
  type        = number
  default     = 60

  validation {
    condition     = var.cloudfront_origin_read_timeout >= 1 && var.cloudfront_origin_read_timeout <= 180
    error_message = "cloudfront_origin_read_timeout must be between 1 and 180 seconds."
  }
}

variable "waf_allowed_ip_ranges" {
  description = "With cloudfront_enabled, the only addresses (CIDR ranges, IPv4 or IPv6) that may reach the site, for example an organisation's office and VPN ranges. Empty lets every address through to the other rules."
  type        = list(string)
  default     = []

  validation {
    condition     = alltrue([for c in var.waf_allowed_ip_ranges : can(cidrhost(c, 0))])
    error_message = "Every waf_allowed_ip_ranges entry must be a CIDR range, for example 203.0.113.0/24."
  }
}

variable "waf_rate_limit" {
  description = "With cloudfront_enabled, requests one address may make in 5 minutes before AWS WAF blocks it until its rate drops. Visitors behind one office or VPN address share it. 0 turns the rule off."
  type        = number
  default     = 2000

  validation {
    condition     = var.waf_rate_limit == 0 || var.waf_rate_limit >= 10
    error_message = "waf_rate_limit must be 0 (off) or at least 10."
  }
}

variable "waf_core_rules_to_count" {
  description = "Rules in AWS's core rule set (AWSManagedRulesCommonRuleSet) that count matching requests instead of blocking them. SizeRestrictions_BODY blocks request bodies over 8 KB, and Evidence Lab accepts bodies up to 2 MB (MAX_REQUEST_BODY_BYTES). SizeRestrictions_QUERYSTRING blocks query strings over 2,048 bytes, and Microsoft sign-in sends visitors back to /api/auth/microsoft/callback with a longer one, so while it blocks no Microsoft sign-in can finish. A list you set replaces this one: keep both unless you have another way to let those requests through. null means the default."
  type        = list(string)
  default     = ["SizeRestrictions_BODY", "SizeRestrictions_QUERYSTRING"]
  nullable    = false
}

variable "waf_count_only" {
  description = "Run every AWS WAF rule in count mode: WAF records what each rule would have blocked, in CloudWatch metrics and sampled requests, and blocks nothing. For the first days of a new site; check the matches, then set false."
  type        = bool
  default     = false
}

variable "qdrant_url" {
  description = "URL of an existing Qdrant, such as a Qdrant Cloud cluster. Empty runs Qdrant on a small EC2 instance in the private subnets."
  type        = string
  default     = ""
}

variable "qdrant_api_key" {
  description = "API key for qdrant_url. Ignored when Qdrant runs on EC2, which gets a generated key."
  type        = string
  default     = ""
  sensitive   = true
}

variable "qdrant_instance_type" {
  description = "EC2 instance type for Qdrant when qdrant_url is empty (arm64)."
  type        = string
  default     = "t4g.medium"
}

variable "qdrant_volume_gb" {
  description = "Disk size for Qdrant on EC2, in GB."
  type        = number
  default     = 30
}

variable "provider_secret_names" {
  description = "Names of the model provider settings the containers need, for example [\"AZURE_FOUNDRY_KEY\", \"AZURE_FOUNDRY_ENDPOINT\"]. Their values go in the <name>/providers secret, which scripts/deploy.sh fills from your environment, so they never pass through Terraform."
  type        = list(string)
  default     = []
}

variable "user_module" {
  description = "Sign-in mode (USER_MODULE): on_passive lets visitors use the site signed out; on_active requires sign-in."
  type        = string
  default     = "on_passive"

  validation {
    condition     = contains(["on_passive", "on_active"], var.user_module)
    error_message = "user_module must be on_passive or on_active: the site is public, so sign-in must be on. For visitors who are not signed in, use anonymous_access."
  }
}

variable "anonymous_access" {
  description = "Let visitors use the site without signing in, as evidencelab.ai does. The web app is then built with the API key, which anyone can read from the page, so use it for demonstrations and public read-only sites only."
  type        = bool
  default     = false
}

variable "extra_environment" {
  description = "Further non-secret settings for the api, mcp, pipeline and migrate containers, such as RATE_LIMIT_DEFAULT."
  type        = map(string)
  default     = {}
}

variable "api" {
  description = "api service size and copies."
  type        = object({ cpu = number, memory = number, count = number })
  default     = { cpu = 2048, memory = 8192, count = 2 }
}

variable "mcp" {
  description = "mcp service size and copies."
  type        = object({ cpu = number, memory = number, count = number })
  default     = { cpu = 512, memory = 2048, count = 2 }
}

variable "ui" {
  description = "ui service size and copies."
  type        = object({ cpu = number, memory = number, count = number })
  default     = { cpu = 256, memory = 512, count = 2 }
}

variable "embedding" {
  description = "Embedding service size. One copy always runs."
  type        = object({ cpu = number, memory = number })
  default     = { cpu = 1024, memory = 4096 }
}

variable "migrate_task" {
  description = "migrate task size."
  type        = object({ cpu = number, memory = number })
  default     = { cpu = 512, memory = 1024 }
}

variable "pipeline_task" {
  description = "pipeline task size."
  type        = object({ cpu = number, memory = number })
  default     = { cpu = 4096, memory = 16384 }
}

variable "restore_task" {
  description = "restore task size (scripts/restore-data.sh): loads a Postgres export and a data archive."
  type        = object({ cpu = number, memory = number })
  default     = { cpu = 1024, memory = 4096 }
}

variable "transfer_retention_days" {
  description = "Days an upload stays in the transfer bucket (transfer.tf) before S3 deletes it."
  type        = number
  default     = 30

  validation {
    condition     = var.transfer_retention_days >= 1
    error_message = "transfer_retention_days must be at least 1."
  }
}

variable "pipeline_files_dir" {
  description = "Folder of your own pipeline files (for example a data source's downloader script and the spreadsheet it reads), relative to deploy/aws. They are copied into the pipeline task at /app/custom before each run, so a data source's download command can name /app/custom/<file>. Empty: none."
  type        = string
  default     = ""

  validation {
    condition     = var.pipeline_files_dir == "" || length(fileset(var.pipeline_files_dir, "**")) > 0
    error_message = "pipeline_files_dir must be empty, or a folder that holds at least one file."
  }
}

variable "db_instance_class" {
  description = "RDS instance class. It needs at least 2 GB of memory, so db.t4g.small is the smallest accepted. A database with 1 GB (a micro class) ran out of memory, used its disk as memory, and stopped accepting connections until it was restarted."
  type        = string
  default     = "db.t4g.medium"
  nullable    = false

  # The micro classes have 1 GB and the nano classes less. Every other RDS
  # class has 2 GB or more (AWS's "Hardware specifications for DB instance
  # classes" page).
  validation {
    condition     = !can(regex("\\.(micro|nano)$", var.db_instance_class))
    error_message = "db_instance_class needs at least 2 GB of memory. The micro and nano classes have 1 GB or less, and with 1 GB Evidence Lab's database ran out of memory and stopped accepting connections. The smallest size accepted is db.t4g.small (2 GB)."
  }
}

variable "db_allocated_storage_gb" {
  description = "RDS storage, in GB."
  type        = number
  default     = 50
}

variable "db_multi_az" {
  description = "Keep a standby database in a second availability zone."
  type        = bool
  default     = true
}

variable "db_engine_version" {
  description = "PostgreSQL major version for a new database, such as 17. It starts on that version's default minor version; an existing database keeps its version (see data.tf)."
  type        = string
  default     = "17"

  validation {
    condition     = can(regex("^[0-9]{2}$", var.db_engine_version))
    error_message = "db_engine_version is a major version only, such as \"17\"."
  }
}

variable "db_idle_in_transaction_timeout_minutes" {
  description = "Minutes a database session may stay in an open transaction without sending anything before Postgres ends it (idle_in_transaction_session_timeout), so a stuck client can't hold a connection for good. The research assistant keeps a transaction open while it writes an answer, and saves the conversation at the end, so a shorter limit loses long answers from the conversation history. Deep-research answers took up to 3.5 minutes in testing. 0 turns the limit off."
  type        = number
  default     = 10
  nullable    = false

  validation {
    condition     = var.db_idle_in_transaction_timeout_minutes >= 0 && var.db_idle_in_transaction_timeout_minutes <= 1440 && floor(var.db_idle_in_transaction_timeout_minutes) == var.db_idle_in_transaction_timeout_minutes
    error_message = "db_idle_in_transaction_timeout_minutes must be a whole number of minutes, from 0 (off) to 1440 (a day)."
  }
}

variable "db_backup_retention_days" {
  description = "Days of automated database backups."
  type        = number
  default     = 7
}

variable "db_credentials_rotation_schedule" {
  description = "When RDS changes the database password, which it makes and keeps in Secrets Manager, as a Secrets Manager cron expression in UTC. The change happens within the hour that starts then, and the api and mcp services restart after it (db_password_rotation.tf). The default is the first Saturday of January, April, July and October at 01:00. RDS's own default is every 7 days."
  type        = string
  default     = "cron(0 1 ? 1/3 SAT#1 *)"
  nullable    = false

  validation {
    condition     = can(regex("^cron\\(0 \\S+ \\S+ \\S+ \\S+ \\*\\)$", var.db_credentials_rotation_schedule))
    error_message = "db_credentials_rotation_schedule must be a Secrets Manager cron expression that starts on the hour and has * for the year, for example cron(0 1 ? 1/3 SAT#1 *)."
  }
}

variable "backups_enabled" {
  description = "Scheduled AWS Backup backups of Postgres, the EFS documents and Qdrant's instance (backup.tf). False turns them off."
  type        = bool
  default     = true
}

variable "backup_schedule" {
  description = "When the scheduled backups run, as an AWS Backup cron expression in UTC. The default is every Sunday at 03:00."
  type        = string
  default     = "cron(0 3 ? * SUN *)"

  validation {
    condition     = can(regex("^cron\\(.+\\)$", var.backup_schedule))
    error_message = "backup_schedule must be an AWS Backup cron expression, for example cron(0 3 ? * SUN *)."
  }
}

variable "backup_retention_days" {
  description = "Days each scheduled backup is kept."
  type        = number
  default     = 35

  validation {
    condition     = var.backup_retention_days >= 1
    error_message = "backup_retention_days must be at least 1."
  }
}

variable "db_skip_final_snapshot" {
  description = "Skip the final database snapshot on destroy. Keep false for real data; set true for throwaway test deployments."
  type        = bool
  default     = false
}

variable "deletion_protection" {
  description = "Protect the deployment's data against deletion. true: AWS refuses to delete the database, the backup vault is locked in governance mode so backups are kept for backup_retention_days, deleted secrets can be recovered for 7 days, and S3 buckets that still hold files are not deleted. Set it to false and run deploy.sh before teardown.sh. false (the default): teardown deletes everything."
  type        = bool
  default     = false
  nullable    = false
}

variable "redis_node_type" {
  description = "ElastiCache node type."
  type        = string
  default     = "cache.t4g.micro"
}

variable "log_retention_days" {
  description = "Days to keep container logs."
  type        = number
  default     = 30
}

variable "alert_emails" {
  description = "Addresses that get the deployment's alerts by email, such as bedrock_alarms. They are subscribed to an SNS topic named <name>-alerts in each region an alarm watches, and each address must click \"Confirm subscription\" in AWS's first email from each one. Empty sends no alerts."
  type        = list(string)
  default     = []
  nullable    = false

  validation {
    condition     = alltrue([for e in var.alert_emails : can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", e))])
    error_message = "Every alert_emails entry must be an email address."
  }
}

variable "db_alarm_free_memory_mb" {
  description = "With alert_emails, an email when the database has had less free memory than this, in MB (CloudWatch's FreeableMemory), for 15 minutes in a row. AWS suggests keeping a quarter of the memory free: 512 MB is a quarter of db.t4g.small's 2 GB, and an eighth of the default db.t4g.medium's 4 GB. A 1 GB database that later stopped accepting connections had 70 MB free the day before."
  type        = number
  default     = 512
  nullable    = false

  validation {
    condition     = var.db_alarm_free_memory_mb > 0
    error_message = "db_alarm_free_memory_mb must be more than 0."
  }
}

variable "db_alarm_swap_mb" {
  description = "With alert_emails, an email when the database has used more swap than this, in MB (CloudWatch's SwapUsage: disk used as memory, which is far slower), for 15 minutes in a row. A little swap is normal; a database short of memory uses much more. A 1 GB database that later stopped accepting connections used 1 GB of swap the day before."
  type        = number
  default     = 256
  nullable    = false

  validation {
    condition     = var.db_alarm_swap_mb > 0
    error_message = "db_alarm_swap_mb must be more than 0."
  }
}

variable "db_alarm_connections" {
  description = "With alert_emails, an email when the database has averaged more connections than this for 5 minutes in a row. Postgres refuses new connections beyond max_connections, which RDS sets from the instance's memory (the memory in bytes divided by 9,531,392): at most 225 on db.t4g.small and 450 on db.t4g.medium, and a little less in practice, because RDS keeps some memory for itself. 150 warns well before the limit on db.t4g.small. On a bigger instance, set about 90% of what SHOW max_connections returns."
  type        = number
  default     = 150
  nullable    = false

  validation {
    condition     = var.db_alarm_connections > 0
    error_message = "db_alarm_connections must be more than 0."
  }
}

variable "db_alarm_cpu_percent" {
  description = "With alert_emails, an email when the database has used more of its processor than this, in percent (CloudWatch's CPUUtilization), for 15 minutes in a row."
  type        = number
  default     = 80
  nullable    = false

  validation {
    condition     = var.db_alarm_cpu_percent > 0 && var.db_alarm_cpu_percent < 100
    error_message = "db_alarm_cpu_percent must be more than 0 and less than 100."
  }
}

variable "db_alarm_free_storage_gb" {
  description = "With alert_emails, an email when the database has had less free disk space than this, in GB (CloudWatch's FreeStorageSpace), for 15 minutes in a row. The disk doesn't grow by itself: raise db_allocated_storage_gb. 10 GB is a fifth of the default disk."
  type        = number
  default     = 10
  nullable    = false

  validation {
    condition     = var.db_alarm_free_storage_gb > 0
    error_message = "db_alarm_free_storage_gb must be more than 0."
  }
}

variable "health_alerts" {
  description = "With alert_emails, email when the site is down, failing, slow or running out of room (health_alerts.tf). See \"Alerts on AWS\" in docs/admin/cloud-deployment.md. false: only the Bedrock and database alarms."
  type        = bool
  default     = true
  nullable    = false
}

variable "web_alert_server_errors" {
  description = "With health_alerts, an email when this many requests or more get a server error (HTTP 5xx) within 5 minutes."
  type        = number
  default     = 5
  nullable    = false

  validation {
    condition     = var.web_alert_server_errors >= 1
    error_message = "web_alert_server_errors must be at least 1."
  }
}

variable "web_alert_slow_seconds" {
  description = "With health_alerts, an email when at least 1 in 100 requests over 15 minutes waits longer than this, in seconds, for an answer to start."
  type        = number
  default     = 5
  nullable    = false

  validation {
    condition     = var.web_alert_slow_seconds > 0
    error_message = "web_alert_slow_seconds must be more than 0."
  }
}

variable "alert_cpu_percent" {
  description = "With health_alerts, an email when a service, Redis or the Qdrant server has used more of its processor than this, in percent, for 15 minutes."
  type        = number
  default     = 85
  nullable    = false

  validation {
    condition     = var.alert_cpu_percent > 0 && var.alert_cpu_percent < 100
    error_message = "alert_cpu_percent must be more than 0 and less than 100."
  }
}

variable "alert_memory_percent" {
  description = "With health_alerts, an email when a service has used more of its memory than this, in percent, for 10 minutes, or Redis or the Qdrant server for 15."
  type        = number
  default     = 85
  nullable    = false

  validation {
    condition     = var.alert_memory_percent > 0 && var.alert_memory_percent < 100
    error_message = "alert_memory_percent must be more than 0 and less than 100."
  }
}

variable "qdrant_alert_disk_percent" {
  description = "With health_alerts, an email when the Qdrant server's disk is fuller than this, in percent."
  type        = number
  default     = 80
  nullable    = false

  validation {
    condition     = var.qdrant_alert_disk_percent > 0 && var.qdrant_alert_disk_percent < 100
    error_message = "qdrant_alert_disk_percent must be more than 0 and less than 100."
  }
}

variable "ai_alert_failures" {
  description = "With health_alerts, an email when Amazon Bedrock refuses or fails this many model calls or more within 15 minutes, in the deployment's region. Every caller in the AWS account counts."
  type        = number
  default     = 10
  nullable    = false

  validation {
    condition     = var.ai_alert_failures >= 1
    error_message = "ai_alert_failures must be at least 1."
  }
}

variable "bedrock_alarms" {
  description = "Email alerts on Amazon Bedrock use, keyed by the model's ModelId as CloudWatch shows it (aws cloudwatch list-metrics --namespace AWS/Bedrock; an inference profile shows as its own ID, such as us.amazon.nova-2-lite-v1:0). Each sets one or more levels for a rolling hour: input_tokens_per_hour, output_tokens_per_hour, invocations_per_hour. region is where the model is called, if not the deployment's region (rerank models are offered in only some). Base the levels on the busiest hour of normal use. Needs alert_emails. Empty sets no alarms."
  type = map(object({
    region                 = optional(string)
    input_tokens_per_hour  = optional(number)
    output_tokens_per_hour = optional(number)
    invocations_per_hour   = optional(number)
  }))
  default  = {}
  nullable = false

  validation {
    condition = alltrue([
      for a in values(var.bedrock_alarms) :
      anytrue([a.input_tokens_per_hour != null, a.output_tokens_per_hour != null, a.invocations_per_hour != null])
    ])
    error_message = "Every bedrock_alarms entry must set at least one of input_tokens_per_hour, output_tokens_per_hour and invocations_per_hour."
  }

  validation {
    condition = alltrue(flatten([
      for a in values(var.bedrock_alarms) : [
        for v in [a.input_tokens_per_hour, a.output_tokens_per_hour, a.invocations_per_hour] : v == null ? true : v > 0
      ]
    ]))
    error_message = "bedrock_alarms levels must be greater than 0."
  }

  validation {
    condition     = length(var.bedrock_alarms) == 0 || length(var.alert_emails) > 0
    error_message = "bedrock_alarms needs at least one address in alert_emails, or no one would hear of them."
  }
}

variable "bedrock_call_log" {
  description = "Amazon Bedrock's call log (bedrock_logging.tf): in each region the app calls Bedrock in, every call's caller, model and token counts go to the log group /aws/bedrock/<name>/model-invocations, without the text of prompts and answers. It is a setting of the whole AWS account in each region, so it records every caller, and only one deployment in an account should turn it on. false: off."
  type        = bool
  default     = true
  nullable    = false
}

variable "bedrock_call_log_retention_days" {
  description = "Days to keep the Bedrock call log."
  type        = number
  default     = 365
  nullable    = false

  validation {
    condition     = contains([1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365, 400, 545, 731, 1096, 1827, 2192, 2557, 2922, 3288, 3653], var.bedrock_call_log_retention_days)
    error_message = "bedrock_call_log_retention_days must be one CloudWatch Logs offers: 1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365, 400, 545, 731, 1096, 1827, 2192, 2557, 2922, 3288 or 3653."
  }
}

variable "security_logs" {
  description = "Security logs (security_logs.tf): load balancer access logs, VPC flow logs and, with cloudfront_enabled, CloudFront access logs go to an S3 bucket; AWS WAF's records go to a bucket in us-east-1; Postgres's log goes to CloudWatch. All are kept for security_log_retention_days. false: none of them, at no cost."
  type        = bool
  default     = false
  nullable    = false
}

variable "security_log_retention_days" {
  description = "Days to keep the security logs, in the S3 buckets and in CloudWatch."
  type        = number
  default     = 90
  nullable    = false

  validation {
    condition     = contains([1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365, 400, 545, 731, 1096, 1827, 2192, 2557, 2922, 3288, 3653], var.security_log_retention_days)
    error_message = "security_log_retention_days must be one CloudWatch Logs offers: 1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365, 400, 545, 731, 1096, 1827, 2192, 2557, 2922, 3288 or 3653."
  }
}

variable "bedrock_daily_stop" {
  description = "The daily hard stop on Amazon Bedrock spending (bedrock_daily_stop.tf), in US dollars per UTC day for each caller: evidence_lab_limit_usd for the app's own task role, other_caller_limit_usd for any other IAM role or user in the account. A caller past its cap is blocked from calling Bedrock models until a person removes the block. Checked every check_every_minutes (default 1). Needs bedrock_call_log, alert_emails and a price in config.json for every Bedrock model. null: off. See \"A daily hard stop\" in docs/admin/cloud-deployment.md."
  type = object({
    evidence_lab_limit_usd = number
    other_caller_limit_usd = number
    check_every_minutes    = optional(number, 1)
  })
  default = null

  validation {
    condition     = var.bedrock_daily_stop == null ? true : var.bedrock_daily_stop.evidence_lab_limit_usd > 0 && var.bedrock_daily_stop.other_caller_limit_usd > 0
    error_message = "bedrock_daily_stop's caps, evidence_lab_limit_usd and other_caller_limit_usd, must be more than 0 US dollars."
  }

  validation {
    condition = var.bedrock_daily_stop == null ? true : (
      var.bedrock_daily_stop.check_every_minutes >= 1
      && var.bedrock_daily_stop.check_every_minutes <= 60
      && floor(var.bedrock_daily_stop.check_every_minutes) == var.bedrock_daily_stop.check_every_minutes
    )
    error_message = "bedrock_daily_stop.check_every_minutes must be a whole number of minutes from 1 to 60."
  }

  validation {
    condition     = var.bedrock_daily_stop == null || length(var.alert_emails) > 0
    error_message = "bedrock_daily_stop needs at least one address in alert_emails, or no one would hear of a block."
  }

  validation {
    condition     = var.bedrock_daily_stop == null || var.bedrock_call_log
    error_message = "bedrock_daily_stop needs bedrock_call_log, which is how it finds what each caller used."
  }
}
