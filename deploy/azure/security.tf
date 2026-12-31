# The deployment's secrets in Key Vault, the security logs, and the optional
# lock against deletion.

data "azurerm_client_config" "current" {}

# The apps' keys and passwords live in Key Vault. Container Apps reads them
# with the apps' managed identity, and the Qdrant machine reads its own key
# with its identity. Access is by Entra ID roles only; the vault has no keys
# or access policies of its own. Terraform generates the values, so they are
# also in Terraform's state: keep the state private.
resource "azurerm_key_vault" "main" {
  name                       = "${local.compact_name}${random_string.suffix.result}"
  resource_group_name        = azurerm_resource_group.main.name
  location                   = azurerm_resource_group.main.location
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  soft_delete_retention_days = var.deletion_protection ? 90 : 7
  purge_protection_enabled   = var.deletion_protection
  tags                       = local.tags
}

# Whoever runs Terraform writes the secrets.
resource "azurerm_role_assignment" "key_vault_writer" {
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
}

resource "azurerm_role_assignment" "apps_key_vault_reader" {
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.apps.principal_id
}

# The Qdrant machine may read its own key and nothing else.
resource "azurerm_role_assignment" "qdrant_key_reader" {
  count                = local.qdrant_on_vm ? 1 : 0
  scope                = azurerm_key_vault_secret.this["QDRANT_API_KEY"].resource_versionless_id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_linux_virtual_machine.qdrant[0].identity[0].principal_id
}

# New role assignments take a minute or two to reach Key Vault.
resource "time_sleep" "key_vault_roles" {
  create_duration = "120s"
  triggers = {
    writer = azurerm_role_assignment.key_vault_writer.id
    apps   = azurerm_role_assignment.apps_key_vault_reader.id
  }
}

resource "azurerm_key_vault_secret" "this" {
  for_each     = local.app_secret_settings
  name         = each.value
  value        = local.secret_settings[each.key]
  key_vault_id = azurerm_key_vault.main.id
  content_type = "Evidence Lab setting ${each.key}"

  depends_on = [time_sleep.key_vault_roles]
}

# With deletion_protection, nothing in the resource group can be deleted, the
# group included, until the lock is removed by turning the setting off.
resource "azurerm_management_lock" "main" {
  count      = var.deletion_protection ? 1 : 0
  name       = "deletion-protection"
  scope      = azurerm_resource_group.main.id
  lock_level = "CanNotDelete"
  notes      = "Set by Evidence Lab's deletion_protection setting."
}

# Security logs, kept in the deployment's Log Analytics workspace with the
# app logs: every AI model call (who, which model, result; not the prompt),
# Postgres connections and errors, every Key Vault read, and every write and
# delete on the file share.
locals {
  diagnostic_targets = {
    models     = { id = azurerm_cognitive_account.models.id, groups = ["allLogs"], categories = [] }
    postgres   = { id = azurerm_postgresql_flexible_server.main.id, groups = [], categories = ["PostgreSQLLogs"] }
    key_vault  = { id = azurerm_key_vault.main.id, groups = ["audit"], categories = [] }
    file_share = { id = "${azurerm_storage_account.data.id}/fileServices/default", groups = [], categories = ["StorageWrite", "StorageDelete"] }
  }
}

resource "azurerm_monitor_diagnostic_setting" "this" {
  for_each                   = local.diagnostic_targets
  name                       = "security-logs"
  target_resource_id         = each.value.id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id

  dynamic "enabled_log" {
    for_each = each.value.groups
    content {
      category_group = enabled_log.value
    }
  }
  dynamic "enabled_log" {
    for_each = each.value.categories
    content {
      category = enabled_log.value
    }
  }
}
