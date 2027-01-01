variable "subscription_id" {
  description = "Azure subscription to deploy into. Check it with: az account show --query id -o tsv"
  type        = string
}

variable "name" {
  description = "Deployment name. Names the resource group that holds everything, and prefixes and tags every resource."
  type        = string
  default     = "evidencelab"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,17}$", var.name))
    error_message = "name must be 2-18 lower-case letters, digits or hyphens, starting with a letter."
  }
}

variable "location" {
  description = "Azure region. It must offer Container Apps, PostgreSQL flexible server, Managed Redis and the models in model_deployments."
  type        = string
  default     = "eastus2"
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
  description = "Tag of the web app image in this deployment's registry. scripts/build-ui-image.sh pushes a new tag on every build, and scripts/deploy.sh passes it here."
  type        = string
  default     = "latest"
}

variable "embedding_image" {
  description = "Embedding server image. Leave it unset to run Evidence Lab's own build, published next to evidencelab_image as <evidencelab_image>-embedding with the same tag (docker/embedding/)."
  type        = string
  default     = null
}

variable "qdrant_image" {
  description = "Qdrant image for the virtual machine created when qdrant_url is empty. Leave it unset to run Evidence Lab's own build, published next to evidencelab_image as <evidencelab_image>-qdrant with the same tag (docker/qdrant/). Changing it restarts Qdrant on the new image, and the index stays on the disk. Move Qdrant one minor version at a time, and restore a snapshot with the Qdrant version it was made with."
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

variable "services_enabled" {
  description = "Create the ui, api, mcp and embedding apps. Leave false on the first apply, push the web app image and run the migrate job, then set true."
  type        = bool
  default     = false
}

variable "model_deployments" {
  description = "Models deployed in the deployment's Azure AI Foundry resource. Each key is the deployment name, which config.json refers to as the model. capacity is in thousands of tokens per minute for OpenAI models, and also caps how fast a model can spend. The prices, in US dollars from Azure's price list, are what ai_daily_limit_usd counts with: per million input tokens, per million output tokens, and per thousand requests (rerank models are priced per search)."
  type = map(object({
    format                      = string
    model                       = string
    version                     = string
    sku                         = string
    capacity                    = number
    input_price_per_million     = optional(number, 0)
    output_price_per_million    = optional(number, 0)
    price_per_thousand_requests = optional(number, 0)
  }))
  default = {
    "text-embedding-3-small"  = { format = "OpenAI", model = "text-embedding-3-small", version = "1", sku = "GlobalStandard", capacity = 150, input_price_per_million = 0.02 }
    "gpt-4.1-mini"            = { format = "OpenAI", model = "gpt-4.1-mini", version = "2025-04-14", sku = "GlobalStandard", capacity = 1000, input_price_per_million = 0.4, output_price_per_million = 1.6 }
    "Cohere-rerank-v4.0-fast" = { format = "Cohere", model = "Cohere-rerank-v4.0-fast", version = "1", sku = "GlobalStandard", capacity = 20, price_per_thousand_requests = 2 }
  }

  validation {
    condition = alltrue([for d in values(var.model_deployments) :
      d.input_price_per_million >= 0 && d.output_price_per_million >= 0 && d.price_per_thousand_requests >= 0
    ])
    error_message = "Model prices can't be negative."
  }
}

variable "model_content_filter" {
  description = "The content filter every model deployment uses. Microsoft.DefaultV2, Azure's default, blocks hate, sexual content, violence and self-harm at medium severity, jailbreak attempts, and copyrighted text in answers. Name a custom filter made on the Foundry resource to use stricter or looser levels."
  type        = string
  default     = "Microsoft.DefaultV2"

  validation {
    condition     = trimspace(var.model_content_filter) != ""
    error_message = "model_content_filter must name a content filter, such as Microsoft.DefaultV2."
  }
}

variable "qdrant_url" {
  description = "URL of an existing Qdrant, such as a Qdrant Cloud cluster. Empty runs Qdrant on a small virtual machine in the deployment's network."
  type        = string
  default     = ""
}

variable "qdrant_api_key" {
  description = "API key for qdrant_url. Ignored when Qdrant runs on the virtual machine, which gets a generated key. Do not write it in terraform.tfvars: set it in the TF_VAR_qdrant_api_key environment variable."
  type        = string
  default     = ""
  sensitive   = true
}

variable "qdrant_vm_size" {
  description = "Virtual machine size for Qdrant when qdrant_url is empty. Qdrant reads vectors kept on disk through memory, so give it memory for the vectors your searches use: Standard_B2s (4 GB) suits a few thousand documents, Standard_E2s_v5 (16 GB) tens of thousands. Not every size has capacity in every region: list them with az vm list-skus --location <region> --size Standard_E2 --output table."
  type        = string
  default     = "Standard_B2s"
}

variable "qdrant_disk_gb" {
  description = "Disk size for Qdrant on the virtual machine, in GB. Restoring a snapshot needs room for the snapshot and the restored collection at once, about twice the collection's size."
  type        = number
  default     = 30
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

  validation {
    condition     = var.microsoft_sign_in == "" || length(setintersection(keys(var.extra_environment), ["OAUTH_MICROSOFT_CLIENT_ID", "OAUTH_MICROSOFT_TENANT_ID"])) == 0
    error_message = "With microsoft_sign_in set, Terraform sets OAUTH_MICROSOFT_CLIENT_ID and OAUTH_MICROSOFT_TENANT_ID itself. Remove them from extra_environment."
  }
}

variable "microsoft_sign_in" {
  description = "Let people sign in with Microsoft. Terraform registers the site as an app in your Microsoft Entra directory and keeps its client secret in Key Vault, so the account running Terraform must be allowed to register apps. organization: accounts in your own directory only. any_organization: work and school accounts from any organization. personal_and_work: those and personal Microsoft accounts such as Outlook.com. Empty: no Microsoft sign-in."
  type        = string
  default     = ""

  validation {
    condition     = contains(["", "organization", "any_organization", "personal_and_work"], var.microsoft_sign_in)
    error_message = "microsoft_sign_in must be empty, organization, any_organization or personal_and_work."
  }
}

variable "microsoft_sign_in_secret_days" {
  description = "How often Terraform replaces the Microsoft sign-in client secret, in days. The first apply after this many days makes a new one. Each secret lasts twice as long, so run deploy.sh at least this often or sign-in stops when the secret expires."
  type        = number
  default     = 180

  validation {
    # Entra refuses client secrets that last more than two years.
    condition     = var.microsoft_sign_in_secret_days >= 1 && var.microsoft_sign_in_secret_days <= 365
    error_message = "microsoft_sign_in_secret_days must be between 1 and 365: each secret lasts twice as long, and Entra allows two years at most."
  }
}

# Container sizes. On the Consumption profile, memory must be twice the vCPU
# count in GB (for example 2 vCPU with 4Gi), up to 4 vCPU and 8Gi.

variable "api" {
  description = "api app size and replicas."
  type        = object({ cpu = number, memory = string, replicas = number })
  default     = { cpu = 4, memory = "8Gi", replicas = 2 }
}

variable "mcp" {
  description = "mcp app size and replicas."
  type        = object({ cpu = number, memory = string, replicas = number })
  default     = { cpu = 1, memory = "2Gi", replicas = 2 }
}

variable "ui" {
  description = "ui app size and replicas."
  type        = object({ cpu = number, memory = string, replicas = number })
  default     = { cpu = 0.25, memory = "0.5Gi", replicas = 2 }
}

variable "embedding" {
  description = "Embedding app size. One replica always runs."
  type        = object({ cpu = number, memory = string })
  default     = { cpu = 2, memory = "4Gi" }
}

variable "migrate_job" {
  description = "migrate job size."
  type        = object({ cpu = number, memory = string })
  default     = { cpu = 0.5, memory = "1Gi" }
}

variable "pipeline_job" {
  description = "pipeline job size. 4 vCPU and 8Gi is the Consumption profile's largest."
  type        = object({ cpu = number, memory = string })
  default     = { cpu = 4, memory = "8Gi" }
}

variable "pipeline_timeout_hours" {
  description = "Longest a pipeline job may run before Container Apps stops it."
  type        = number
  default     = 12
}

variable "db_sku" {
  description = "PostgreSQL flexible server size."
  type        = string
  default     = "GP_Standard_D2ds_v5"
}

variable "db_storage_mb" {
  description = "PostgreSQL storage, in MB (one of the sizes Azure offers, such as 32768 or 131072)."
  type        = number
  default     = 131072
}

variable "db_high_availability" {
  description = "Keep a standby database in a second availability zone. Not available on the Burstable sizes."
  type        = bool
  default     = true
}

variable "db_backup_retention_days" {
  description = "Days of automated database backups, 7 to 35."
  type        = number
  default     = 7
}

variable "redis_sku" {
  description = "Azure Managed Redis size."
  type        = string
  default     = "Balanced_B0"
}

variable "redis_high_availability" {
  description = "Keep a Redis replica. It only holds rate-limit counts, which are rebuilt if lost."
  type        = bool
  default     = true
}

variable "log_retention_days" {
  description = "Days to keep container logs, 30 to 730."
  type        = number
  default     = 30
}

variable "provider_secrets" {
  description = "Keys for model providers other than this deployment's Azure AI Foundry models, by setting name, for example { HUGGINGFACE_API_KEY = \"...\" }. They go to Key Vault, and are also kept in Terraform's state. Do not write them in terraform.tfvars: set them in the TF_VAR_provider_secrets environment variable, as JSON."
  type        = map(string)
  default     = {}
  sensitive   = true

  validation {
    condition     = var.microsoft_sign_in == "" || !contains(nonsensitive(keys(var.provider_secrets)), "OAUTH_MICROSOFT_CLIENT_SECRET")
    error_message = "With microsoft_sign_in set, Terraform makes the Microsoft client secret itself. Remove OAUTH_MICROSOFT_CLIENT_SECRET from provider_secrets."
  }
}

variable "generated_secrets_version" {
  description = "Raise this by 1 to replace every password Terraform generates: the API key, the key that signs sign-ins (everyone is signed out), and the Postgres and Qdrant passwords. The deploy restarts Qdrant with its new password. The apps can take up to 30 minutes to pick up the new values from Key Vault."
  type        = number
  default     = 1

  validation {
    condition     = var.generated_secrets_version >= 1 && floor(var.generated_secrets_version) == var.generated_secrets_version
    error_message = "generated_secrets_version must be a whole number, 1 or more."
  }
}

variable "existing_secrets" {
  description = "Values to store in Key Vault instead of newly generated ones, by setting name. scripts/deploy.sh fills it when it upgrades a deployment whose passwords are still in Terraform's state, so they stay the same. Never saved. Leave it empty otherwise."
  type        = map(string)
  default     = {}
  sensitive   = true
  ephemeral   = true

  validation {
    condition     = length(setsubtract(keys(var.existing_secrets), ["API_SECRET_KEY", "AUTH_SECRET_KEY", "KEY_ENCRYPTION_KEY", "POSTGRES_PASSWORD", "QDRANT_API_KEY"])) == 0
    error_message = "existing_secrets only takes API_SECRET_KEY, AUTH_SECRET_KEY, KEY_ENCRYPTION_KEY, POSTGRES_PASSWORD and QDRANT_API_KEY."
  }
}

variable "embedding_enabled" {
  description = "Run the embedding server app. It serves the local embedding model (embedding_model) to model sets that search with it. A config.json whose model sets all use Azure AI Foundry embeddings can leave it out and save its always-on container."
  type        = bool
  default     = true
}

variable "qdrant_disk_controller_type" {
  description = "How the Qdrant machine's disk is attached: SCSI or NVMe. Newer sizes, such as the v6 and v7 series (Standard_E2as_v7), only support NVMe, and Azure refuses to create them without it. null lets Azure choose, which suits the older sizes such as the default Standard_B2s. Before changing it on an existing machine, read the plan: the index is on that machine's disk."
  type        = string
  default     = null

  validation {
    condition     = var.qdrant_disk_controller_type == null ? true : contains(["SCSI", "NVMe"], var.qdrant_disk_controller_type)
    error_message = "qdrant_disk_controller_type must be SCSI, NVMe or null."
  }
}

variable "customize_assets_dir" {
  description = "Folder of your own branding for the web app (theme.css, logo, favicon, footer, fonts), relative to deploy/azure; see docs/admin/customization.md. Saved with the deployment, so every web app build uses it. Empty: the CUSTOMIZE_ASSETS environment variable if set, otherwise the stock customize/ folder."
  type        = string
  default     = ""

  validation {
    condition     = var.customize_assets_dir == "" || length(fileset(var.customize_assets_dir, "**")) > 0
    error_message = "customize_assets_dir must be empty, or a folder that holds at least one file."
  }
}

variable "qdrant_disk_type" {
  description = "Disk type for Qdrant on the virtual machine: StandardSSD_LRS, or Premium_LRS for faster searches over vectors kept on disk."
  type        = string
  default     = "StandardSSD_LRS"

  validation {
    condition     = contains(["StandardSSD_LRS", "Premium_LRS"], var.qdrant_disk_type)
    error_message = "qdrant_disk_type must be StandardSSD_LRS or Premium_LRS."
  }
}

variable "data_share_size_gb" {
  description = "Largest size of the file share that holds documents and page images, in GB. Azure bills what is stored, not this size."
  type        = number
  default     = 100

  validation {
    condition     = var.data_share_size_gb >= 1 && var.data_share_size_gb <= 102400 && floor(var.data_share_size_gb) == var.data_share_size_gb
    error_message = "data_share_size_gb must be a whole number of GB, from 1 to 102400."
  }
}

variable "allowed_ip_ranges" {
  description = "Addresses that may open the site, in CIDR form such as 203.0.113.0/24. Empty lets anyone on the internet open it."
  type        = list(string)
  default     = []

  validation {
    condition     = alltrue([for r in var.allowed_ip_ranges : can(cidrhost(r, 0))])
    error_message = "Each entry of allowed_ip_ranges must be an address range in CIDR form, such as 203.0.113.0/24 or 198.51.100.7/32."
  }
}

variable "deletion_protection" {
  description = "Lock the resource group so nothing in it can be deleted, and keep a deleted Key Vault recoverable for 90 days. Turn it on for deployments with real data. A destroy, or a change that replaces a resource, then fails until it is turned off again."
  type        = bool
  default     = false
}

variable "db_alert_storage_percent" {
  description = "Email the deployment's alert addresses when the database's storage passes this percentage. At 95% Azure makes the database read-only, so the site can't save anything. A restore over existing tables needs room for both copies at once (scripts/load-data.sh). 0 turns the alert off."
  type        = number
  default     = 80

  validation {
    condition     = var.db_alert_storage_percent >= 0 && var.db_alert_storage_percent < 95
    error_message = "db_alert_storage_percent must be from 0 (off) to 94."
  }
}

variable "db_idle_in_transaction_timeout_minutes" {
  description = "Minutes a database session may stay in an open transaction without sending anything before Postgres ends it (idle_in_transaction_session_timeout), so a stuck client can't hold a connection for good. The research assistant keeps a transaction open while it writes an answer, so a shorter limit loses long answers from the conversation history. 0 turns the limit off."
  type        = number
  default     = 10

  validation {
    condition     = var.db_idle_in_transaction_timeout_minutes >= 0 && var.db_idle_in_transaction_timeout_minutes <= 1440 && floor(var.db_idle_in_transaction_timeout_minutes) == var.db_idle_in_transaction_timeout_minutes
    error_message = "db_idle_in_transaction_timeout_minutes must be a whole number of minutes, from 0 (off) to 1440 (a day)."
  }
}

variable "log_daily_cap_gb" {
  description = "Most log data, in GB, the Log Analytics workspace takes in each day. Logs past the cap are dropped until the next day, security logs included. -1 means no cap."
  type        = number
  default     = -1

  validation {
    condition     = var.log_daily_cap_gb == -1 || var.log_daily_cap_gb >= 0.023
    error_message = "log_daily_cap_gb must be -1 (no cap) or at least 0.023, Azure's smallest cap."
  }
}

variable "alert_emails" {
  description = "Addresses that get the deployment's spending, AI-limit and health emails, besides the subscription's Owners, who always get them."
  type        = list(string)
  default     = []
}

variable "monthly_budget_usd" {
  description = "Monthly budget for the resource group, in US dollars. Emails go out at 50% and 80%. At 100% every service that can be stopped is stopped: the apps, the Qdrant virtual machine and Postgres, and the AI models' key is switched off. Data is kept, and scripts/start.sh starts everything again. Azure's cost data arrives 8 to 24 hours late, so spending can pass the budget by up to a day's cost before the stop. 0 means no budget."
  type        = number
  default     = 0

  validation {
    condition     = var.monthly_budget_usd >= 0
    error_message = "monthly_budget_usd must be 0 (no budget) or more."
  }
}

variable "ai_daily_limit_usd" {
  description = "Most the deployment's AI models may cost in one UTC day, in US dollars, priced with the prices in model_deployments. A job checks the models' use every ai_check_minutes and switches the models' key off when the day's cost reaches this, which stops every AI feature and the pipeline's AI steps. Unlike the site's own AI_DAILY_COST_LIMIT_USD, it also counts the pipeline and anyone else holding the key. scripts/start.sh switches the key back on. 0 means no limit."
  type        = number
  default     = 0

  validation {
    condition     = var.ai_daily_limit_usd >= 0
    error_message = "ai_daily_limit_usd must be 0 (no limit) or more."
  }
}

variable "ai_check_minutes" {
  description = "How often, in minutes, the AI limit job checks the day's model use."
  type        = number
  default     = 15

  validation {
    condition     = contains([5, 10, 15, 20, 30, 60], var.ai_check_minutes)
    error_message = "ai_check_minutes must be 5, 10, 15, 20, 30 or 60."
  }
}

variable "job_image" {
  description = "Image the small ai-limit and health-check jobs run in. They need only Python's standard library, and each run pulls the image again, so a small image keeps that traffic down: the 4.3 GB Evidence Lab image cost about $19 a day in NAT gateway data charges."
  type        = string
  default     = "docker.io/library/python:3.13-alpine"
}

variable "transfer_retention_days" {
  description = "Days an upload stays in the transfer container before Azure deletes it."
  type        = number
  default     = 7

  validation {
    condition     = var.transfer_retention_days >= 1 && floor(var.transfer_retention_days) == var.transfer_retention_days
    error_message = "transfer_retention_days must be a whole number of days, at least 1."
  }
}

variable "health_alerts" {
  description = "Email when the site stops working: a health-check job asks the api, mcp, ui and Qdrant for their health pages every health_check_minutes, and Azure Monitor watches the database, the Qdrant machine, app restarts and server errors. See alerts.tf."
  type        = bool
  default     = true
}

variable "health_check_minutes" {
  description = "How often the health-check job runs, in minutes. Each run pulls job_image through the NAT gateway."
  type        = number
  default     = 5

  validation {
    condition     = contains([5, 10, 15, 20, 30], var.health_check_minutes)
    error_message = "health_check_minutes must be 5, 10, 15, 20 or 30."
  }
}

variable "db_alert_cpu_percent" {
  description = "With health_alerts, email when the database's processor is busier than this, in percent, for 15 minutes."
  type        = number
  default     = 90

  validation {
    condition     = var.db_alert_cpu_percent > 0 && var.db_alert_cpu_percent <= 100
    error_message = "db_alert_cpu_percent must be between 1 and 100."
  }
}

variable "qdrant_alert_free_memory_percent" {
  description = "With health_alerts and Qdrant on its own machine, email when, on average over the last 15 minutes and with the machine up throughout, less than this share of the machine's memory, in percent, was free."
  type        = number
  default     = 10

  validation {
    condition     = var.qdrant_alert_free_memory_percent > 0 && var.qdrant_alert_free_memory_percent < 100
    error_message = "qdrant_alert_free_memory_percent must be between 1 and 99."
  }
}

variable "web_alert_server_errors" {
  description = "With health_alerts, email when the site answers more than this many requests with a server error (HTTP 5xx) in 5 minutes."
  type        = number
  default     = 10

  validation {
    condition     = var.web_alert_server_errors >= 0
    error_message = "web_alert_server_errors can't be negative."
  }
}

variable "backups_enabled" {
  description = "Back up the Qdrant machine (with the search index on its disk) and the file share (documents, parsed output and page images) every day, kept for backup_retention_days. Postgres has its own backups (db_backup_retention_days). See backup.tf."
  type        = bool
  default     = true
}

variable "backup_retention_days" {
  description = "How many daily backups of the Qdrant machine and the file share to keep. The file share keeps at most 200."
  type        = number
  default     = 35

  validation {
    condition     = var.backup_retention_days >= 7 && var.backup_retention_days <= 9999
    error_message = "backup_retention_days must be between 7 and 9999."
  }
}

variable "backup_storage_redundancy" {
  description = "Where the Qdrant machine's backups are stored: LocallyRedundant (three copies in one data centre), ZoneRedundant (across the region's zones) or GeoRedundant (also copied to the paired region, about twice the storage price). It can't change once a backup has been taken."
  type        = string
  default     = "LocallyRedundant"

  validation {
    condition     = contains(["LocallyRedundant", "ZoneRedundant", "GeoRedundant"], var.backup_storage_redundancy)
    error_message = "backup_storage_redundancy must be LocallyRedundant, ZoneRedundant or GeoRedundant."
  }
}

variable "waf_enabled" {
  description = "Put Azure Front Door (Standard) with a web application firewall in front of the site. Visitors then use Front Door's address (site_url). It costs about $35 a month plus a charge per request. An organisation with its own firewall leaves this off and sets allowed_ip_ranges to that firewall's addresses. See waf.tf."
  type        = bool
  default     = false
}

variable "waf_mode" {
  description = "With waf_enabled: Prevention blocks the requests the WAF's rules match; Detection only logs them, to check the rules before they block anyone."
  type        = string
  default     = "Prevention"

  validation {
    condition     = contains(["Prevention", "Detection"], var.waf_mode)
    error_message = "waf_mode must be Prevention or Detection."
  }
}

variable "waf_rate_limit_per_minute" {
  description = "With waf_enabled, the most requests one address may make in a minute before the WAF blocks it for the rest of that minute. Opening a page makes many requests, and an office may share one address, so keep it generous. 0 turns the limit off."
  type        = number
  default     = 1000

  validation {
    condition     = var.waf_rate_limit_per_minute == 0 || var.waf_rate_limit_per_minute >= 10
    error_message = "waf_rate_limit_per_minute must be 0 (off) or at least 10."
  }
}

variable "waf_sign_in_rate_limit_per_minute" {
  description = "With waf_enabled, the most requests one address may make in a minute to the sign-in, registration and password pages (/api/auth/) before the WAF blocks it for the rest of that minute. It slows down password guessing before it reaches the site. A busy user on a test deployment made at most 8 such requests in a minute. 0 turns the limit off."
  type        = number
  default     = 20

  validation {
    condition     = var.waf_sign_in_rate_limit_per_minute == 0 || var.waf_sign_in_rate_limit_per_minute >= 5
    error_message = "waf_sign_in_rate_limit_per_minute must be 0 (off) or at least 5."
  }
}

variable "waf_block_probe_paths" {
  description = "With waf_enabled, block requests for paths Evidence Lab never serves that automated scanners try, such as /.env, /.git, /wp-admin, /phpmyadmin and any .php or .asp page."
  type        = bool
  default     = true
}

variable "waf_block_unused_methods" {
  description = "With waf_enabled, block requests whose method Evidence Lab doesn't use. It allows GET, HEAD, POST, PUT, PATCH, DELETE and OPTIONS, and blocks the rest, such as TRACE and CONNECT."
  type        = bool
  default     = true
}

variable "waf_max_query_string_bytes" {
  description = "With waf_enabled, block requests whose query string (the part of the address after ?) is longer than this many bytes. The longest a test deployment saw was 1,432 bytes, from Microsoft sign-in; searches stayed under 600. Front Door itself refuses query strings over 4,096 bytes. 0 turns the check off."
  type        = number
  default     = 3072

  validation {
    condition     = var.waf_max_query_string_bytes == 0 || (var.waf_max_query_string_bytes >= 2048 && var.waf_max_query_string_bytes <= 4096)
    error_message = "waf_max_query_string_bytes must be 0 (off), or from 2048 to 4096."
  }
}

variable "waf_max_header_bytes" {
  description = "With waf_enabled, block requests whose Cookie, User-Agent or Referer header is longer than this many bytes. The web app's nginx refuses a header over 8 KB anyway; this refuses it at Front Door instead. 0 turns the check off."
  type        = number
  default     = 8192

  validation {
    condition     = var.waf_max_header_bytes == 0 || (var.waf_max_header_bytes >= 4096 && var.waf_max_header_bytes <= 65536)
    error_message = "waf_max_header_bytes must be 0 (off), or from 4096 to 65536."
  }
}

variable "waf_allowed_countries" {
  description = "With waf_enabled, allow only visitors from these countries, as two-letter codes such as [\"US\", \"CH\"], at most 9. Addresses Azure can't place in a country are also allowed, as Microsoft advises. Empty (the default) allows every country. Can't be set together with waf_blocked_countries."
  type        = list(string)
  default     = []
  nullable    = false

  validation {
    condition     = length(var.waf_allowed_countries) <= 9 && alltrue([for c in var.waf_allowed_countries : can(regex("^[A-Z]{2}$", c))])
    error_message = "waf_allowed_countries takes at most 9 two-letter country codes in capitals, such as \"US\"."
  }
}

variable "waf_blocked_countries" {
  description = "With waf_enabled, block visitors from these countries, as two-letter codes such as [\"XX\"], at most 10. Empty (the default) blocks none. Can't be set together with waf_allowed_countries."
  type        = list(string)
  default     = []
  nullable    = false

  validation {
    condition     = length(var.waf_blocked_countries) <= 10 && alltrue([for c in var.waf_blocked_countries : can(regex("^[A-Z]{2}$", c))])
    error_message = "waf_blocked_countries takes at most 10 two-letter country codes in capitals, such as \"US\"."
  }

  validation {
    condition     = length(var.waf_blocked_countries) == 0 || length(var.waf_allowed_countries) == 0
    error_message = "Set waf_allowed_countries or waf_blocked_countries, not both."
  }
}

variable "sleep_after_idle_minutes" {
  description = "Put the site to sleep when nobody has used it for this many minutes, and wake it when someone opens it. 0 (the default) keeps it running all the time. Asleep, the apps, the Qdrant machine and Postgres are stopped, so only storage, the network and backups are billed. A visitor to a sleeping site sees a page saying it is starting, which reloads by itself until the site is ready, in about 5 minutes. A small web server (the door, door_image) then stands in front of the site to do this. See sleep.tf."
  type        = number
  default     = 0

  validation {
    condition     = var.sleep_after_idle_minutes == 0 || (var.sleep_after_idle_minutes >= 15 && var.sleep_after_idle_minutes <= 1440 && floor(var.sleep_after_idle_minutes) == var.sleep_after_idle_minutes)
    error_message = "sleep_after_idle_minutes must be 0 (never sleep) or a whole number of minutes from 15 to 1440."
  }
}

variable "sleep_check_minutes" {
  description = "With sleep_after_idle_minutes, how often the sleep job checks whether anyone has used the site, in minutes. Each run pulls job_image through the NAT gateway."
  type        = number
  default     = 5

  validation {
    condition     = contains([5, 10, 15], var.sleep_check_minutes)
    error_message = "sleep_check_minutes must be 5, 10 or 15."
  }
}

variable "sleep_wake_timeout_minutes" {
  description = "With sleep_after_idle_minutes, how long the site may take to wake before the health check stops treating it as asleep and its alerts can email."
  type        = number
  default     = 30

  validation {
    condition     = var.sleep_wake_timeout_minutes >= 10 && var.sleep_wake_timeout_minutes <= 120
    error_message = "sleep_wake_timeout_minutes must be between 10 and 120."
  }
}

variable "door_image" {
  description = "With sleep_after_idle_minutes, the image of the door: the small web server in front of the site that passes visitors on to it, or wakes it when it is asleep. A stock nginx image; its settings come from door.conf.tftpl."
  type        = string
  default     = "docker.io/library/nginx:1.30.9-alpine-slim"
}
