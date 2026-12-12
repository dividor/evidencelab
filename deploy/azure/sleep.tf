# With sleep_after_idle_minutes: the site sleeps when nobody uses it, and
# wakes when someone opens it. Off by default; nothing here is made then.
#
# - The door: a stock nginx app (door_image, settings in door.conf.tftpl)
#   that takes the site's public address and passes every request on to the
#   web app, which moves inside the network. It drops to no running copies
#   when nobody is using the site, so it costs almost nothing.
# - The sleep job (sleep.py), every sleep_check_minutes: when the door has
#   passed on no requests for sleep_after_idle_minutes and no job is running,
#   it marks the site asleep and stops the apps, the Qdrant machine and
#   Postgres. Storage, the network and backups keep running.
# - The wake Logic App: when the api doesn't answer, the door calls it. If
#   the site is asleep, it starts Postgres and the Qdrant machine, then the
#   apps, and answers with a page saying the site is starting, which reloads
#   by itself. Otherwise it answers that the site is not available.
#
# The site's state is one tag on the resource group (azure_rest.py). Only
# "asleep" lets a visit wake the site: the stop Logic App (the budget, or
# scripts/stop.sh) marks it "stopped", so a visit never undoes a spending
# stop. Sleeping leaves the AI models' key alone, so waking never undoes the
# AI daily limit either. The health check skips the site while it is asleep,
# waking or stopped, and the Qdrant machine's "down" alert is left out, since
# the health check covers Qdrant.
#
# Only the door can call the wake Logic App: its address carries a secret
# signature, kept in the door's secrets, and the Logic App accepts calls only
# from the deployment's outbound (NAT gateway) address.

locals {
  sleep_on     = var.sleep_after_idle_minutes > 0
  sleep_active = local.sleep_on && var.services_enabled
  door_name    = "evidencelab"
  # The name the door app stores the wake address under.
  wake_url_ref = "wake-url"
  door_fqdn    = "${local.door_name}.${azurerm_container_app_environment.main.default_domain}"

  # Inside the environment the web app takes plain TCP, like the api, so the
  # door can pass on each visitor's Host header unchanged.
  ui_port     = 8080
  ui_internal = "http://ui.k8se-apps.svc.cluster.local:${local.ui_port}"

  # The apps the sleep job stops and the wake Logic App starts.
  sleeping_apps = merge(
    { for name, app in azurerm_container_app.backend : name => app.id },
    { for app in azurerm_container_app.embedding : "embedding" => app.id },
    { for app in azurerm_container_app.ui : "ui" => app.id },
  )

  sleep_management = { type = "ManagedServiceIdentity", audience = "https://management.azure.com/" }
  sleep_tags_uri   = "https://management.azure.com${azurerm_resource_group.main.id}/providers/Microsoft.Resources/tags/default?api-version=2021-04-01"
  sleep_tag_value  = "@coalesce(body('read_sleep_state')?['properties']?['tags']?['evidencelab-sleep'], '')"

  # The wake Logic App's actions once it knows the site is asleep: mark it
  # waking, start Postgres and the Qdrant machine, wait for both, then start
  # the apps. Each start waits for Azure to finish it.
  wake_starts = merge(
    {
      mark_waking = {
        type     = "Http"
        runAfter = {}
        inputs = {
          method         = "PATCH"
          uri            = local.sleep_tags_uri
          authentication = local.sleep_management
          headers        = { "Content-Type" = "application/json" }
          body = {
            operation  = "Merge"
            properties = { tags = { "evidencelab-sleep" = "@{concat('waking ', formatDateTime(utcNow(), 'yyyy-MM-ddTHH:mm:ssZ'))}" } }
          }
        }
      }
      start_postgres = {
        type     = "Http"
        runAfter = { mark_waking = ["Succeeded"] }
        inputs = {
          method         = "POST"
          uri            = "https://management.azure.com${azurerm_postgresql_flexible_server.main.id}/start?api-version=2024-08-01"
          authentication = local.sleep_management
        }
      }
    },
    { for vm in azurerm_linux_virtual_machine.qdrant : "start_qdrant" => {
      type     = "Http"
      runAfter = { mark_waking = ["Succeeded"] }
      inputs = {
        method         = "POST"
        uri            = "https://management.azure.com${vm.id}/start?api-version=2024-07-01"
        authentication = local.sleep_management
      }
    } },
    { for name, id in local.sleeping_apps : "start_app_${name}" => {
      type     = "Http"
      runAfter = merge({ start_postgres = ["Succeeded"] }, local.qdrant_on_vm ? { start_qdrant = ["Succeeded"] } : {})
      inputs = {
        method         = "POST"
        uri            = "https://management.azure.com${id}/start?api-version=2025-01-01"
        authentication = local.sleep_management
      }
    } },
  )

}

# The sleep job may read the site's use and state, and stop it.
resource "azurerm_role_definition" "sleep" {
  count       = local.sleep_on ? 1 : 0
  name        = "${local.unique_name}-sleep"
  scope       = azurerm_resource_group.main.id
  description = "Evidence Lab sleep job: read the site's use and sleep state, and stop the apps, the Qdrant machine and Postgres."

  permissions {
    actions = [
      "Microsoft.App/containerApps/read",
      "Microsoft.App/containerApps/stop/action",
      "Microsoft.App/containerApps/revisions/read",
      "Microsoft.App/containerApps/revisions/replicas/read",
      "Microsoft.App/jobs/read",
      "Microsoft.App/jobs/executions/read",
      "Microsoft.Compute/virtualMachines/read",
      "Microsoft.Compute/virtualMachines/instanceView/read",
      "Microsoft.Compute/virtualMachines/deallocate/action",
      "Microsoft.DBforPostgreSQL/flexibleServers/read",
      "Microsoft.DBforPostgreSQL/flexibleServers/stop/action",
      "Microsoft.Insights/metrics/read",
      "Microsoft.Resources/tags/read",
      "Microsoft.Resources/tags/write",
    ]
  }

  assignable_scopes = [azurerm_resource_group.main.id]
}

# The wake Logic App may read and set the sleep state, and start the site.
resource "azurerm_role_definition" "wake" {
  count       = local.sleep_on ? 1 : 0
  name        = "${local.unique_name}-wake"
  scope       = azurerm_resource_group.main.id
  description = "Evidence Lab wake Logic App: read and set the sleep state, and start the apps, the Qdrant machine and Postgres."

  permissions {
    actions = [
      "Microsoft.App/containerApps/read",
      "Microsoft.App/containerApps/start/action",
      "Microsoft.Compute/virtualMachines/read",
      "Microsoft.Compute/virtualMachines/start/action",
      "Microsoft.DBforPostgreSQL/flexibleServers/read",
      "Microsoft.DBforPostgreSQL/flexibleServers/start/action",
      "Microsoft.Resources/tags/read",
      "Microsoft.Resources/tags/write",
    ]
  }

  assignable_scopes = [azurerm_resource_group.main.id]
}

# The health check only reads the sleep state.
resource "azurerm_role_definition" "sleep_state_reader" {
  count       = local.sleep_on && var.health_alerts ? 1 : 0
  name        = "${local.unique_name}-sleep-state-reader"
  scope       = azurerm_resource_group.main.id
  description = "Evidence Lab health check: read the site's sleep state."

  permissions {
    actions = ["Microsoft.Resources/tags/read"]
  }

  assignable_scopes = [azurerm_resource_group.main.id]
}

resource "azurerm_user_assigned_identity" "sleep" {
  count               = local.sleep_on ? 1 : 0
  name                = "${var.name}-sleep"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  tags                = local.tags
}

resource "azurerm_role_assignment" "sleep" {
  count              = local.sleep_on ? 1 : 0
  scope              = azurerm_resource_group.main.id
  role_definition_id = azurerm_role_definition.sleep[0].role_definition_resource_id
  principal_id       = azurerm_user_assigned_identity.sleep[0].principal_id
}

resource "azurerm_user_assigned_identity" "health" {
  count               = local.sleep_on && var.health_alerts ? 1 : 0
  name                = "${var.name}-health"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  tags                = local.tags
}

resource "azurerm_role_assignment" "health_sleep_state" {
  count              = local.sleep_on && var.health_alerts ? 1 : 0
  scope              = azurerm_resource_group.main.id
  role_definition_id = azurerm_role_definition.sleep_state_reader[0].role_definition_resource_id
  principal_id       = azurerm_user_assigned_identity.health[0].principal_id
}

resource "azurerm_container_app_job" "sleep" {
  count                        = local.sleep_active ? 1 : 0
  name                         = "sleep"
  resource_group_name          = azurerm_resource_group.main.name
  location                     = azurerm_resource_group.main.location
  container_app_environment_id = azurerm_container_app_environment.main.id
  workload_profile_name        = "Consumption"
  replica_timeout_in_seconds   = 300
  replica_retry_limit          = 0
  tags                         = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.sleep[0].id]
  }

  schedule_trigger_config {
    cron_expression          = "*/${var.sleep_check_minutes} * * * *"
    parallelism              = 1
    replica_completion_count = 1
  }

  template {
    container {
      name   = "sleep"
      image  = var.job_image
      cpu    = 0.25
      memory = "0.5Gi"
      # The scripts travel in settings, so the job works with any image.
      command = ["sh", "-c", "printf %s \"$AZURE_REST_SCRIPT\" | base64 -d > /tmp/azure_rest.py && printf %s \"$SLEEP_SCRIPT\" | base64 -d > /tmp/sleep.py && exec python /tmp/sleep.py"]

      dynamic "env" {
        for_each = {
          AZURE_REST_SCRIPT          = base64encode(file("${path.module}/azure_rest.py"))
          SLEEP_SCRIPT               = base64encode(file("${path.module}/sleep.py"))
          SLEEP_GROUP_ID             = azurerm_resource_group.main.id
          SLEEP_AFTER_MINUTES        = tostring(var.sleep_after_idle_minutes)
          SLEEP_WAKE_TIMEOUT_MINUTES = tostring(var.sleep_wake_timeout_minutes)
          SLEEP_DOOR_ID              = azurerm_container_app.door[0].id
          SLEEP_API_ID               = azurerm_container_app.backend["api"].id
          SLEEP_API_HEALTH_URL       = "${local.api_url}/health"
          SLEEP_APP_IDS              = jsonencode(values(local.sleeping_apps))
          SLEEP_JOB_IDS              = jsonencode([for job in azurerm_container_app_job.this : job.id])
          SLEEP_POSTGRES_ID          = azurerm_postgresql_flexible_server.main.id
          SLEEP_QDRANT_VM_ID         = local.qdrant_on_vm ? azurerm_linux_virtual_machine.qdrant[0].id : ""
          AZURE_CLIENT_ID            = azurerm_user_assigned_identity.sleep[0].client_id
        }
        content {
          name  = env.key
          value = env.value
        }
      }
    }
  }

  depends_on = [azurerm_role_assignment.sleep]
}

# The wake Logic App. Only the deployment's outbound address may call it.
resource "azurerm_logic_app_workflow" "wake" {
  count               = local.sleep_active ? 1 : 0
  name                = "${var.name}-wake"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  tags                = local.tags

  identity {
    type = "SystemAssigned"
  }

  access_control {
    trigger {
      allowed_caller_ip_address_range = ["${azurerm_public_ip.nat.ip_address}/32"]
    }
  }
}

resource "azurerm_role_assignment" "wake" {
  count              = local.sleep_active ? 1 : 0
  scope              = azurerm_resource_group.main.id
  role_definition_id = azurerm_role_definition.wake[0].role_definition_resource_id
  principal_id       = azurerm_logic_app_workflow.wake[0].identity[0].principal_id
}

resource "azurerm_logic_app_trigger_http_request" "wake" {
  count        = local.sleep_active ? 1 : 0
  name         = "wake"
  logic_app_id = azurerm_logic_app_workflow.wake[0].id
  method       = "POST"
  schema       = jsonencode({})
}

resource "azurerm_logic_app_action_custom" "wake_read_state" {
  count        = local.sleep_active ? 1 : 0
  name         = "read_sleep_state"
  logic_app_id = azurerm_logic_app_workflow.wake[0].id
  body = jsonencode({
    type     = "Http"
    runAfter = {}
    inputs = {
      method         = "GET"
      uri            = local.sleep_tags_uri
      authentication = local.sleep_management
    }
  })

  depends_on = [azurerm_logic_app_trigger_http_request.wake]
}

# Asleep or waking: answer "starting" at once; if asleep, start the site.
# Anything else (stopped on purpose, or running but not answering): answer
# that the site is not available.
resource "azurerm_logic_app_action_custom" "wake_decide" {
  count        = local.sleep_active ? 1 : 0
  name         = "asleep_or_waking"
  logic_app_id = azurerm_logic_app_workflow.wake[0].id
  body = jsonencode({
    type     = "If"
    runAfter = { read_sleep_state = ["Succeeded"] }
    expression = {
      or = [
        { startsWith = [local.sleep_tag_value, "asleep "] },
        { startsWith = [local.sleep_tag_value, "waking "] },
      ]
    }
    actions = {
      respond_starting = {
        type     = "Response"
        kind     = "Http"
        runAfter = {}
        inputs   = { statusCode = 503 }
      }
      if_asleep = {
        type       = "If"
        runAfter   = {}
        expression = { and = [{ startsWith = [local.sleep_tag_value, "asleep "] }] }
        actions    = local.wake_starts
        else       = { actions = {} }
      }
    }
    else = {
      actions = {
        respond_unavailable = {
          type     = "Response"
          kind     = "Http"
          runAfter = {}
          inputs   = { statusCode = 409 }
        }
      }
    }
  })

  depends_on = [azurerm_logic_app_action_custom.wake_read_state]
}

# If the state can't be read, the visitor still gets an answer.
resource "azurerm_logic_app_action_custom" "wake_state_unreadable" {
  count        = local.sleep_active ? 1 : 0
  name         = "respond_state_unreadable"
  logic_app_id = azurerm_logic_app_workflow.wake[0].id
  body = jsonencode({
    type     = "Response"
    kind     = "Http"
    runAfter = { read_sleep_state = ["Failed", "TimedOut"] }
    inputs   = { statusCode = 409 }
  })

  depends_on = [azurerm_logic_app_action_custom.wake_read_state]
}

# The door: the site's public address. Its secrets are the wake Logic App's
# address and the header that lets requests into the web app.
resource "azurerm_container_app" "door" {
  count                        = local.sleep_active ? 1 : 0
  name                         = local.door_name
  resource_group_name          = azurerm_resource_group.main.name
  container_app_environment_id = azurerm_container_app_environment.main.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  tags                         = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.apps.id]
  }

  secret {
    name  = local.wake_url_ref
    value = azurerm_logic_app_trigger_http_request.wake[0].callback_url
  }

  secret {
    name                = azurerm_key_vault_secret.origin_secret[0].name
    key_vault_secret_id = azurerm_key_vault_secret.origin_secret[0].versionless_id
    identity            = azurerm_user_assigned_identity.apps.id
  }

  ingress {
    external_enabled           = true
    target_port                = 80
    transport                  = "http"
    allow_insecure_connections = false
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }

    # With allowed_ip_ranges, only those addresses may open the site. Behind
    # Front Door (waf_enabled) the WAF checks them instead.
    dynamic "ip_security_restriction" {
      for_each = var.waf_enabled ? [] : var.allowed_ip_ranges
      content {
        name             = "allowed-${ip_security_restriction.key}"
        action           = "Allow"
        ip_address_range = ip_security_restriction.value
      }
    }
  }

  template {
    # No running copy while nobody visits; the first request starts one.
    min_replicas = 0
    max_replicas = 1

    http_scale_rule {
      name                = "requests"
      concurrent_requests = "50"
    }

    container {
      name   = "door"
      image  = var.door_image
      cpu    = 0.25
      memory = "0.5Gi"
      # The settings travel in a setting; nginx's own entrypoint fills in the
      # DOOR_ secrets (NGINX_ENVSUBST_FILTER) and starts it.
      command = ["sh", "-c", "mkdir -p /etc/nginx/templates /usr/share/nginx/door-pages && printf %s \"$NGINX_DOOR_CONF\" | base64 -d > /etc/nginx/templates/default.conf.template && printf %s \"$NGINX_DOOR_STARTING_PAGE\" | base64 -d > /usr/share/nginx/door-pages/starting.html && printf %s \"$NGINX_DOOR_UNAVAILABLE_PAGE\" | base64 -d > /usr/share/nginx/door-pages/unavailable.html && exec /docker-entrypoint.sh nginx -g 'daemon off;'"]

      env {
        name = "NGINX_DOOR_CONF"
        value = base64encode(templatefile("${path.module}/door.conf.tftpl", {
          resolver              = local.dns_server
          ui_upstream           = local.ui_internal
          api_health_url        = "${local.api_url}/health"
          require_origin_secret = var.waf_enabled
        }))
      }
      env {
        name  = "NGINX_DOOR_STARTING_PAGE"
        value = base64encode(file("${path.module}/sleep_pages/starting.html"))
      }
      env {
        name  = "NGINX_DOOR_UNAVAILABLE_PAGE"
        value = base64encode(file("${path.module}/sleep_pages/unavailable.html"))
      }
      env {
        name  = "NGINX_ENVSUBST_FILTER"
        value = "^DOOR_"
      }
      env {
        name        = "DOOR_START_URL"
        secret_name = local.wake_url_ref
      }
      env {
        name        = "DOOR_ORIGIN_SECRET"
        secret_name = azurerm_key_vault_secret.origin_secret[0].name
      }
    }
  }

  depends_on = [azurerm_role_assignment.apps_key_vault_reader, time_sleep.key_vault_roles, azurerm_container_app.ui]
}
