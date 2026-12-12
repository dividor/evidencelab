# Spending limits.
#
# Azure has no hard spending cap for pay-as-you-go subscriptions: budgets
# only send alerts. So the limits here act on the deployment itself:
#
#   - monthly_budget_usd: a resource group budget that emails at 50% and 80%,
#     and at 100% runs the "stop" Logic App, which stops the apps, deallocates
#     the Qdrant machine, stops Postgres and switches off the AI models' key.
#     Azure's cost data arrives 8 to 24 hours late, so it is a backstop.
#   - ai_daily_limit_usd: a job that every ai_check_minutes adds up the day's
#     model use from Azure Monitor, prices it with model_deployments' prices,
#     and switches off the models' key when the day's cost reaches the limit
#     (ai_daily_limit.py). Model metrics arrive within minutes.
#
# Nothing switches anything back on by itself: scripts/start.sh does.

locals {
  # What the stop Logic App does, by action name: each is a call to Azure's
  # management API, made with the Logic App's own identity.
  stop_authentication = { type = "ManagedServiceIdentity", audience = "https://management.azure.com/" }
  stop_posts = merge(
    { for name, app in merge(azurerm_container_app.backend, { for app in azurerm_container_app.embedding : "embedding" => app }, { for app in azurerm_container_app.ui : "ui" => app }) :
      "stop_app_${name}" => "${app.id}/stop?api-version=2025-01-01"
    },
    { for vm in azurerm_linux_virtual_machine.qdrant : "deallocate_qdrant" => "${vm.id}/deallocate?api-version=2024-07-01" },
    { stop_postgres = "${azurerm_postgresql_flexible_server.main.id}/stop?api-version=2024-08-01" },
  )
  stop_actions = merge(
    { for name, path in local.stop_posts : name => jsonencode({
      type     = "Http"
      runAfter = {}
      inputs   = { method = "POST", uri = "https://management.azure.com${path}", authentication = local.stop_authentication }
    }) },
    # With sleep (sleep.tf): a visit may only wake a site the sleep job put
    # to sleep, never one this stop stopped.
    local.sleep_on ? {
      mark_stopped = jsonencode({
        type     = "Http"
        runAfter = {}
        inputs = {
          method         = "PATCH"
          uri            = "https://management.azure.com${azurerm_resource_group.main.id}/providers/Microsoft.Resources/tags/default?api-version=2021-04-01"
          authentication = local.stop_authentication
          headers        = { "Content-Type" = "application/json" }
          body           = { operation = "Merge", properties = { tags = { "evidencelab-sleep" = "stopped" } } }
        }
      })
    } : {},
    {
      switch_off_models_key = jsonencode({
        type     = "Http"
        runAfter = {}
        inputs = {
          method         = "PATCH"
          uri            = "https://management.azure.com${azurerm_cognitive_account.models.id}?api-version=2024-10-01"
          authentication = local.stop_authentication
          headers        = { "Content-Type" = "application/json" }
          body           = { properties = { disableLocalAuth = true } }
        }
      })
    },
  )

  # The day's cost of each model is input tokens, output tokens and requests,
  # each times its price.
  model_prices = {
    for name, d in var.model_deployments : name => {
      input_per_million     = d.input_price_per_million
      output_per_million    = d.output_price_per_million
      per_thousand_requests = d.price_per_thousand_requests
    }
  }
}

# The only things the stops may do: stop and start the apps, jobs, Qdrant
# machine and Postgres, and change the AI models' resource (to switch its key
# off). Scoped to this resource group.
resource "azurerm_role_definition" "stop" {
  name        = "${local.unique_name}-stop"
  scope       = azurerm_resource_group.main.id
  description = "Evidence Lab spending stops: stop the deployment's services and switch off its AI models' key."

  permissions {
    actions = concat([
      "Microsoft.App/containerApps/read",
      "Microsoft.App/containerApps/stop/action",
      "Microsoft.App/jobs/read",
      "Microsoft.App/jobs/stop/action",
      "Microsoft.Compute/virtualMachines/read",
      "Microsoft.Compute/virtualMachines/deallocate/action",
      "Microsoft.DBforPostgreSQL/flexibleServers/read",
      "Microsoft.DBforPostgreSQL/flexibleServers/stop/action",
      "Microsoft.CognitiveServices/accounts/read",
      "Microsoft.CognitiveServices/accounts/write",
      ],
      # With sleep (sleep.tf), it also marks the site stopped.
      local.sleep_on ? ["Microsoft.Resources/tags/write"] : [],
    )
  }

  assignable_scopes = [azurerm_resource_group.main.id]
}

# The stop Logic App: one HTTP request starts it; each action calls Azure's
# management API with the Logic App's own identity. The actions run side by
# side, so one failing (Postgres already stopped, say) doesn't hold up the
# others. scripts/stop.sh starts it too.
resource "azurerm_logic_app_workflow" "stop" {
  name                = "${var.name}-stop"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  tags                = local.tags

  identity {
    type = "SystemAssigned"
  }
}

resource "azurerm_role_assignment" "stop_logic_app" {
  scope              = azurerm_resource_group.main.id
  role_definition_id = azurerm_role_definition.stop.role_definition_resource_id
  principal_id       = azurerm_logic_app_workflow.stop.identity[0].principal_id
}

resource "azurerm_logic_app_trigger_http_request" "stop" {
  name         = "stop"
  logic_app_id = azurerm_logic_app_workflow.stop.id
  method       = "POST"
  schema       = jsonencode({})
}

resource "azurerm_logic_app_action_custom" "stop" {
  for_each     = local.stop_actions
  name         = each.key
  logic_app_id = azurerm_logic_app_workflow.stop.id

  body = each.value

  depends_on = [azurerm_logic_app_trigger_http_request.stop]
}

# Emails go to the subscription's Owners, and to alert_emails.
resource "azurerm_monitor_action_group" "notify" {
  name                = "${var.name}-notify"
  resource_group_name = azurerm_resource_group.main.name
  short_name          = "evlabnotify"
  tags                = local.tags

  arm_role_receiver {
    name                    = "owners"
    role_id                 = "8e3af657-a8ff-443c-a75c-2fe8c4bcb635" # Owner
    use_common_alert_schema = true
  }

  dynamic "email_receiver" {
    for_each = var.alert_emails
    content {
      name                    = "email-${email_receiver.key}"
      email_address           = email_receiver.value
      use_common_alert_schema = true
    }
  }
}

# Emails, and runs the stop Logic App.
resource "azurerm_monitor_action_group" "stop" {
  name                = "${var.name}-stop"
  resource_group_name = azurerm_resource_group.main.name
  short_name          = "evlabstop"
  tags                = local.tags

  arm_role_receiver {
    name                    = "owners"
    role_id                 = "8e3af657-a8ff-443c-a75c-2fe8c4bcb635" # Owner
    use_common_alert_schema = true
  }

  dynamic "email_receiver" {
    for_each = var.alert_emails
    content {
      name                    = "email-${email_receiver.key}"
      email_address           = email_receiver.value
      use_common_alert_schema = true
    }
  }

  logic_app_receiver {
    name                    = "stop"
    resource_id             = azurerm_logic_app_workflow.stop.id
    callback_url            = azurerm_logic_app_trigger_http_request.stop.callback_url
    use_common_alert_schema = true
  }
}

resource "azurerm_consumption_budget_resource_group" "main" {
  count             = var.monthly_budget_usd > 0 ? 1 : 0
  name              = "${var.name}-monthly"
  resource_group_id = azurerm_resource_group.main.id
  amount            = var.monthly_budget_usd
  time_grain        = "Monthly"

  time_period {
    # A budget starts on the first of a month. Set when it is created.
    start_date = formatdate("YYYY-MM-01'T'00:00:00Z", plantimestamp())
  }

  notification {
    operator       = "GreaterThanOrEqualTo"
    threshold      = 50
    threshold_type = "Actual"
    contact_groups = [azurerm_monitor_action_group.notify.id]
  }

  notification {
    operator       = "GreaterThanOrEqualTo"
    threshold      = 80
    threshold_type = "Actual"
    contact_groups = [azurerm_monitor_action_group.notify.id]
  }

  notification {
    operator       = "GreaterThanOrEqualTo"
    threshold      = 100
    threshold_type = "Actual"
    contact_groups = [azurerm_monitor_action_group.stop.id]
  }

  lifecycle {
    ignore_changes = [time_period]
  }
}

# The AI daily limit job and its identity, which may read the models' metrics
# and use the stop role (it only switches off the models' key).
resource "azurerm_user_assigned_identity" "ai_limit" {
  count               = var.ai_daily_limit_usd > 0 ? 1 : 0
  name                = "${var.name}-ai-limit"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  tags                = local.tags
}

resource "azurerm_role_assignment" "ai_limit_metrics" {
  count                = var.ai_daily_limit_usd > 0 ? 1 : 0
  scope                = azurerm_cognitive_account.models.id
  role_definition_name = "Monitoring Reader"
  principal_id         = azurerm_user_assigned_identity.ai_limit[0].principal_id
}

resource "azurerm_role_assignment" "ai_limit_stop" {
  count              = var.ai_daily_limit_usd > 0 ? 1 : 0
  scope              = azurerm_cognitive_account.models.id
  role_definition_id = azurerm_role_definition.stop.role_definition_resource_id
  principal_id       = azurerm_user_assigned_identity.ai_limit[0].principal_id
}

resource "azurerm_container_app_job" "ai_limit" {
  count                        = var.ai_daily_limit_usd > 0 ? 1 : 0
  name                         = "ai-limit"
  resource_group_name          = azurerm_resource_group.main.name
  location                     = azurerm_resource_group.main.location
  container_app_environment_id = azurerm_container_app_environment.main.id
  workload_profile_name        = "Consumption"
  replica_timeout_in_seconds   = 300
  replica_retry_limit          = 1
  tags                         = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.ai_limit[0].id]
  }

  schedule_trigger_config {
    cron_expression          = "*/${var.ai_check_minutes} * * * *"
    parallelism              = 1
    replica_completion_count = 1
  }

  template {
    container {
      name   = "ai-limit"
      image  = var.job_image
      cpu    = 0.25
      memory = "0.5Gi"
      # The script travels in a setting, so the limit works with any image.
      command = ["sh", "-c", "printf %s \"$AI_LIMIT_SCRIPT\" | base64 -d > /tmp/ai_daily_limit.py && exec python /tmp/ai_daily_limit.py"]

      env {
        name  = "AI_LIMIT_SCRIPT"
        value = base64encode(file("${path.module}/ai_daily_limit.py"))
      }
      env {
        name  = "AI_LIMIT_ACCOUNT_ID"
        value = azurerm_cognitive_account.models.id
      }
      env {
        name  = "AI_LIMIT_USD"
        value = tostring(var.ai_daily_limit_usd)
      }
      env {
        name  = "AI_LIMIT_PRICES"
        value = jsonencode(local.model_prices)
      }
      env {
        name  = "AZURE_CLIENT_ID"
        value = azurerm_user_assigned_identity.ai_limit[0].client_id
      }
    }
  }

  depends_on = [azurerm_role_assignment.ai_limit_metrics, azurerm_role_assignment.ai_limit_stop]
}

# Emails when the job switches the key off, and when it has not checked for
# an hour (it is failing, or not running). The job's log table only appears
# with its first log line, after these rules are made. The fuzzy union with an
# empty table keeps each query valid before that, so Azure can check it.
locals {
  ai_limit_logs = "union isfuzzy=true ContainerAppConsoleLogs_CL, (datatable(ContainerGroupName_s: string, Log_s: string)[]) | where ContainerGroupName_s startswith 'ai-limit-'"
}

resource "azurerm_monitor_scheduled_query_rules_alert_v2" "ai_limit" {
  for_each = var.ai_daily_limit_usd > 0 ? {
    reached = {
      description = "The AI daily limit was reached: the AI models' key is switched off. Start it again with scripts/start.sh."
      query       = "${local.ai_limit_logs} | where Log_s has 'AI daily limit reached'"
      operator    = "GreaterThan"
      threshold   = 0
      severity    = 1
    }
    not_checking = {
      description = "The AI daily limit job has not checked the models' use for an hour. Read its logs: the limit is not being enforced."
      query       = "${local.ai_limit_logs} | where Log_s has 'AI daily limit checked'"
      operator    = "LessThan"
      threshold   = 1
      severity    = 2
    }
  } : {}
  name                 = "${var.name}-ai-limit-${replace(each.key, "_", "-")}"
  resource_group_name  = azurerm_resource_group.main.name
  location             = azurerm_resource_group.main.location
  description          = each.value.description
  scopes               = [azurerm_log_analytics_workspace.main.id]
  severity             = each.value.severity
  evaluation_frequency = "PT15M"
  window_duration      = "PT1H"
  # One email when it fires; it clears by itself when the condition ends,
  # instead of firing again at every evaluation.
  auto_mitigation_enabled = true
  tags                    = local.tags

  criteria {
    query                   = each.value.query
    time_aggregation_method = "Count"
    operator                = each.value.operator
    threshold               = each.value.threshold
  }

  action {
    action_groups = [azurerm_monitor_action_group.notify.id]
  }

  depends_on = [azurerm_container_app_job.ai_limit]
}

# Emails before the database fills up: at 95% Azure makes it read-only.
resource "azurerm_monitor_metric_alert" "db_storage" {
  count               = var.db_alert_storage_percent > 0 ? 1 : 0
  name                = "${var.name}-db-storage"
  resource_group_name = azurerm_resource_group.main.name
  scopes              = [azurerm_postgresql_flexible_server.main.id]
  description         = "The database's storage is over ${var.db_alert_storage_percent}% full. At 95% Azure makes it read-only. Raise db_storage_mb."
  severity            = 2
  frequency           = "PT5M"
  window_size         = "PT15M"
  tags                = local.tags

  criteria {
    metric_namespace = "Microsoft.DBforPostgreSQL/flexibleServers"
    metric_name      = "storage_percent"
    aggregation      = "Maximum"
    operator         = "GreaterThan"
    threshold        = var.db_alert_storage_percent
  }

  action {
    action_group_id = azurerm_monitor_action_group.notify.id
  }
}
