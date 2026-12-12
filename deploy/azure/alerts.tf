# Alerts when the site stops working (health_alerts, on by default). Every
# alert emails the subscription's Owners and alert_emails, through the notify
# action group in spending.tf, once when it fires and again when it clears.
#
# - A health-check job, inside the deployment's network, asks the api, mcp,
#   ui and Qdrant for their health pages every health_check_minutes and logs
#   the result. One alert fires when a check fails, another when no check has
#   been logged for 30 minutes (the job itself is broken).
# - Azure Monitor metrics: Postgres down or its processor busy for 15
#   minutes, the Qdrant machine down or short of memory, an app's container
#   restarting, and the site answering with server errors.

locals {
  health_checks_enabled = var.health_alerts && var.services_enabled

  health_checks = [
    { name = "api", url = "${local.api_url}/health" },
    { name = "mcp", url = "${local.mcp_url}/health" },
    # The ui answers on its app name inside the environment, whatever
    # allowed_ip_ranges says. Behind the door (sleep.tf) it takes plain TCP.
    { name = "ui", url = local.sleep_on ? "http://ui:${local.ui_port}/health" : "http://ui/health" },
    { name = "qdrant", url = "${local.qdrant_url}/readyz", key_setting = "QDRANT_API_KEY" },
  ]

  health_logs = "union isfuzzy=true ContainerAppConsoleLogs_CL, (datatable(ContainerGroupName_s: string, Log_s: string)[]) | where ContainerGroupName_s startswith 'health-check-'"

  # The apps whose restarts are worth an email.
  watched_apps = var.health_alerts ? merge(
    { for name, app in azurerm_container_app.backend : name => app.id },
    { for app in azurerm_container_app.ui : "ui" => app.id },
    { for app in azurerm_container_app.embedding : "embedding" => app.id },
    { for app in azurerm_container_app.door : "door" => app.id },
  ) : {}
}

resource "azurerm_container_app_job" "health_check" {
  count                        = local.health_checks_enabled ? 1 : 0
  name                         = "health-check"
  resource_group_name          = azurerm_resource_group.main.name
  location                     = azurerm_resource_group.main.location
  container_app_environment_id = azurerm_container_app_environment.main.id
  workload_profile_name        = "Consumption"
  replica_timeout_in_seconds   = 120
  replica_retry_limit          = 0
  tags                         = local.tags

  # The apps' identity, to read Qdrant's key from Key Vault; with sleep
  # (sleep.tf), also its own, to read the sleep state.
  identity {
    type         = "UserAssigned"
    identity_ids = concat([azurerm_user_assigned_identity.apps.id], [for identity in azurerm_user_assigned_identity.health : identity.id])
  }

  secret {
    name                = azurerm_key_vault_secret.this["QDRANT_API_KEY"].name
    key_vault_secret_id = azurerm_key_vault_secret.this["QDRANT_API_KEY"].versionless_id
    identity            = azurerm_user_assigned_identity.apps.id
  }

  schedule_trigger_config {
    cron_expression          = "*/${var.health_check_minutes} * * * *"
    parallelism              = 1
    replica_completion_count = 1
  }

  template {
    container {
      name   = "health-check"
      image  = var.job_image
      cpu    = 0.25
      memory = "0.5Gi"
      # The scripts travel in settings, so the check works with any image.
      command = ["sh", "-c", "printf %s \"$AZURE_REST_SCRIPT\" | base64 -d > /tmp/azure_rest.py && printf %s \"$HEALTH_CHECK_SCRIPT\" | base64 -d > /tmp/health_check.py && exec python /tmp/health_check.py"]

      env {
        name  = "AZURE_REST_SCRIPT"
        value = base64encode(file("${path.module}/azure_rest.py"))
      }
      env {
        name  = "HEALTH_CHECK_SCRIPT"
        value = base64encode(file("${path.module}/health_check.py"))
      }
      # With sleep (sleep.tf): where the sleep state is, and the identity
      # that may read it.
      dynamic "env" {
        for_each = local.sleep_on ? {
          HEALTH_SLEEP_GROUP_ID = azurerm_resource_group.main.id
          AZURE_CLIENT_ID       = azurerm_user_assigned_identity.health[0].client_id
        } : {}
        content {
          name  = env.key
          value = env.value
        }
      }
      env {
        name  = "HEALTH_CHECKS"
        value = jsonencode(local.health_checks)
      }
      env {
        name        = "QDRANT_API_KEY"
        secret_name = azurerm_key_vault_secret.this["QDRANT_API_KEY"].name
      }
    }
  }

  depends_on = [azurerm_role_assignment.apps_key_vault_reader, time_sleep.key_vault_roles, azurerm_role_assignment.health_sleep_state]
}

# The job's log table only appears with its first log line, after these
# rules are made. The fuzzy union with an empty table keeps each query valid
# before that, so Azure can check it.
resource "azurerm_monitor_scheduled_query_rules_alert_v2" "health" {
  for_each = local.health_checks_enabled ? {
    failed = {
      description = "A part of the site did not answer its health check. The email's search results show which part and why: read that app's logs, or Qdrant's on its machine."
      query       = "${local.health_logs} | where Log_s has 'Evidence Lab health check failed'"
      operator    = "GreaterThan"
      threshold   = 0
      window      = "PT10M"
      frequency   = "PT5M"
      severity    = 1
    }
    not_checking = {
      description = "The health-check job has logged nothing for 30 minutes, so the site is not being watched. Read the health-check job's executions and logs."
      query       = "${local.health_logs} | where Log_s has 'Evidence Lab health check'"
      operator    = "LessThan"
      threshold   = 1
      window      = "PT30M"
      frequency   = "PT15M"
      severity    = 2
    }
  } : {}
  name                    = "${var.name}-health-${replace(each.key, "_", "-")}"
  resource_group_name     = azurerm_resource_group.main.name
  location                = azurerm_resource_group.main.location
  description             = each.value.description
  scopes                  = [azurerm_log_analytics_workspace.main.id]
  severity                = each.value.severity
  evaluation_frequency    = each.value.frequency
  window_duration         = each.value.window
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

  depends_on = [azurerm_container_app_job.health_check]
}

# Metric alerts on the database and the Qdrant machine.
locals {
  metric_alerts = var.health_alerts ? merge(
    {
      db-down = {
        scope       = azurerm_postgresql_flexible_server.main.id
        namespace   = "Microsoft.DBforPostgreSQL/flexibleServers"
        metric      = "is_db_alive"
        aggregation = "Minimum"
        operator    = "LessThan"
        threshold   = 1
        window      = "PT5M"
        machine_up  = false
        severity    = 1
        description = "The database is not answering. The site can't sign anyone in, search or show documents until it is back."
      }
      db-cpu = {
        scope       = azurerm_postgresql_flexible_server.main.id
        namespace   = "Microsoft.DBforPostgreSQL/flexibleServers"
        metric      = "cpu_percent"
        aggregation = "Average"
        operator    = "GreaterThan"
        threshold   = var.db_alert_cpu_percent
        window      = "PT15M"
        machine_up  = false
        severity    = 2
        description = "The database's processor has been over ${var.db_alert_cpu_percent}% busy for 15 minutes, so the site is slowing down. A larger db_sku gives it more."
      }
    },
    # A sleeping site's Qdrant machine is down on purpose; the health check
    # (which skips a sleeping site) watches Qdrant instead.
    local.qdrant_on_vm && !local.sleep_on ? {
      qdrant-vm-down = {
        scope       = azurerm_linux_virtual_machine.qdrant[0].id
        namespace   = "Microsoft.Compute/virtualMachines"
        metric      = "VmAvailabilityMetric"
        aggregation = "Minimum"
        operator    = "LessThan"
        threshold   = 1
        window      = "PT5M"
        machine_up  = false
        severity    = 1
        description = "The Qdrant machine is down, so search is not working."
      }
    } : {},
    local.qdrant_on_vm ? {
      # As the machine starts, Azure records 0% free memory for a minute or
      # two, and before that the machine is off, so the first 15 minutes hold
      # little else. The alert therefore also needs the machine to have been
      # up for the whole 15 minutes (machine_up). Replayed over a 24-hour test
      # deployment, it caught the one real shortage and none of the 8 starts.
      qdrant-memory = {
        scope       = azurerm_linux_virtual_machine.qdrant[0].id
        namespace   = "Microsoft.Compute/virtualMachines"
        metric      = "Available Memory Percentage"
        aggregation = "Average"
        operator    = "LessThan"
        threshold   = var.qdrant_alert_free_memory_percent
        window      = "PT15M"
        machine_up  = true
        severity    = 2
        description = "On average over the last 15 minutes, with the machine up throughout, less than ${var.qdrant_alert_free_memory_percent}% of the Qdrant machine's memory was free. Searches slow down as the index stops fitting in memory. A larger qdrant_vm_size gives it more."
      }
    } : {},
  ) : {}
}

resource "azurerm_monitor_metric_alert" "health" {
  for_each            = local.metric_alerts
  name                = "${var.name}-${each.key}"
  resource_group_name = azurerm_resource_group.main.name
  scopes              = [each.value.scope]
  description         = each.value.description
  severity            = each.value.severity
  frequency           = "PT1M"
  window_size         = each.value.window
  tags                = local.tags

  criteria {
    metric_namespace = each.value.namespace
    metric_name      = each.value.metric
    aggregation      = each.value.aggregation
    operator         = each.value.operator
    threshold        = each.value.threshold
  }

  # The machine answered throughout the window, so readings taken while it
  # was off or starting don't count.
  dynamic "criteria" {
    for_each = each.value.machine_up ? [1] : []
    content {
      metric_namespace = "Microsoft.Compute/virtualMachines"
      metric_name      = "VmAvailabilityMetric"
      aggregation      = "Minimum"
      operator         = "GreaterThanOrEqual"
      threshold        = 1
    }
  }

  action {
    action_group_id = azurerm_monitor_action_group.notify.id
  }
}

# An app whose container keeps restarting is crashing or failing its checks.
resource "azurerm_monitor_metric_alert" "restarts" {
  for_each            = local.watched_apps
  name                = "${var.name}-${each.key}-restarts"
  resource_group_name = azurerm_resource_group.main.name
  scopes              = [each.value]
  description         = "The ${each.key} app's container restarted in the last 15 minutes. Read its logs (Log stream, or ContainerAppConsoleLogs_CL in Log Analytics) for the reason."
  severity            = 2
  frequency           = "PT5M"
  window_size         = "PT15M"
  tags                = local.tags

  criteria {
    metric_namespace = "Microsoft.App/containerApps"
    metric_name      = "RestartCount"
    aggregation      = "Maximum"
    operator         = "GreaterThan"
    threshold        = 0
  }

  action {
    action_group_id = azurerm_monitor_action_group.notify.id
  }
}

# Server errors (HTTP 5xx) the site sent visitors, its api's included.
resource "azurerm_monitor_metric_alert" "server_errors" {
  count               = var.health_alerts && var.services_enabled ? 1 : 0
  name                = "${var.name}-server-errors"
  resource_group_name = azurerm_resource_group.main.name
  scopes              = [azurerm_container_app.ui[0].id]
  description         = "The site answered more than ${var.web_alert_server_errors} requests with a server error (HTTP 5xx) in 5 minutes. Read the api's and the ui's logs."
  severity            = 2
  frequency           = "PT1M"
  window_size         = "PT5M"
  tags                = local.tags

  criteria {
    metric_namespace = "Microsoft.App/containerApps"
    metric_name      = "Requests"
    aggregation      = "Total"
    operator         = "GreaterThan"
    threshold        = var.web_alert_server_errors

    dimension {
      name     = "statusCodeCategory"
      operator = "Include"
      values   = ["5xx"]
    }
  }

  action {
    action_group_id = azurerm_monitor_action_group.notify.id
  }
}
