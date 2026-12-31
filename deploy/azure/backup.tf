# Daily backups (backups_enabled, on by default) of what a deploy can't
# recreate quickly, kept for backup_retention_days:
#
# - the Qdrant machine, whose disk holds the search index (when Qdrant runs on
#   a machine of its own), backed up whole in a Recovery Services vault;
# - the file share with the documents, parsed output and page images, kept as
#   snapshots of the share.
#
# Postgres has its own backups: Azure can restore it to any minute in the last
# db_backup_retention_days.
#
# Azure Backup puts a delete lock (AzureBackupProtectionLock) on the storage
# account when it starts backing up the share. scripts/teardown.sh removes it
# before destroying the deployment.
#
# A failed backup emails the subscription's Owners and alert_emails.

locals {
  backups_vm = var.backups_enabled && local.qdrant_on_vm
}

resource "azurerm_recovery_services_vault" "main" {
  count               = var.backups_enabled ? 1 : 0
  name                = "${var.name}-backups"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  sku                 = "Standard"
  storage_mode_type   = var.backup_storage_redundancy
  # With deletion_protection, nobody can delete a backup or shorten how long
  # it is kept before backup_retention_days have passed. An administrator can
  # still turn this off, as AWS Backup's governance lock allows.
  immutability = var.deletion_protection ? "Unlocked" : "Disabled"
  tags         = local.tags

  monitoring {
    alerts_for_all_job_failures_enabled            = true
    alerts_for_critical_operation_failures_enabled = true
  }
}

# The Qdrant machine uses Trusted Launch, which needs the enhanced (V2) policy.
resource "azurerm_backup_policy_vm" "qdrant" {
  count               = local.backups_vm ? 1 : 0
  name                = "qdrant-daily"
  resource_group_name = azurerm_resource_group.main.name
  recovery_vault_name = azurerm_recovery_services_vault.main[0].name
  policy_type         = "V2"
  timezone            = "UTC"
  # Snapshots kept beside the disk for fast restores, billed as disk snapshots.
  instant_restore_retention_days = 2

  backup {
    frequency = "Daily"
    time      = "02:00"
  }

  retention_daily {
    count = var.backup_retention_days
  }
}

resource "azurerm_backup_protected_vm" "qdrant" {
  count               = local.backups_vm ? 1 : 0
  resource_group_name = azurerm_resource_group.main.name
  recovery_vault_name = azurerm_recovery_services_vault.main[0].name
  source_vm_id        = azurerm_linux_virtual_machine.qdrant[0].id
  backup_policy_id    = azurerm_backup_policy_vm.qdrant[0].id
}

resource "azurerm_backup_container_storage_account" "data" {
  count               = var.backups_enabled ? 1 : 0
  resource_group_name = azurerm_resource_group.main.name
  recovery_vault_name = azurerm_recovery_services_vault.main[0].name
  storage_account_id  = azurerm_storage_account.data.id
}

resource "azurerm_backup_policy_file_share" "data" {
  count               = var.backups_enabled ? 1 : 0
  name                = "data-daily"
  resource_group_name = azurerm_resource_group.main.name
  recovery_vault_name = azurerm_recovery_services_vault.main[0].name
  timezone            = "UTC"

  backup {
    frequency = "Daily"
    time      = "02:30"
  }

  # Share snapshots keep at most 200 days.
  retention_daily {
    count = min(var.backup_retention_days, 200)
  }
}

resource "azurerm_backup_protected_file_share" "data" {
  count                     = var.backups_enabled ? 1 : 0
  resource_group_name       = azurerm_resource_group.main.name
  recovery_vault_name       = azurerm_recovery_services_vault.main[0].name
  source_storage_account_id = azurerm_backup_container_storage_account.data[0].storage_account_id
  source_file_share_name    = azurerm_storage_share.data.name
  backup_policy_id          = azurerm_backup_policy_file_share.data[0].id
}

# Azure Backup raises an alert for each failed backup job; this sends those
# alerts to the notify action group (spending.tf).
resource "azurerm_monitor_alert_processing_rule_action_group" "backups" {
  count                = var.backups_enabled ? 1 : 0
  name                 = "${var.name}-backup-failures"
  resource_group_name  = azurerm_resource_group.main.name
  scopes               = [azurerm_recovery_services_vault.main[0].id]
  add_action_group_ids = [azurerm_monitor_action_group.notify.id]
  description          = "Emails Azure Backup's alerts for this deployment's vault."
  tags                 = local.tags
}
