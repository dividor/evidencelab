# A private blob container for moving existing data into the deployment: a
# Postgres dump and Qdrant snapshots are uploaded here, and
# scripts/load-data.sh restores them from inside the deployment's network.
# It takes Entra ID only: uploads and downloads use short-lived user
# delegation links that scripts/load-data.sh makes, and Azure deletes every
# upload after transfer_retention_days.

resource "azurerm_storage_account" "transfer" {
  name                            = "${substr(local.compact_name, 0, 16)}${random_string.suffix.result}tx"
  resource_group_name             = azurerm_resource_group.main.name
  location                        = azurerm_resource_group.main.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = false
  default_to_oauth_authentication = true
  tags                            = local.tags
}

resource "azurerm_storage_container" "transfer" {
  name                  = "transfer"
  storage_account_id    = azurerm_storage_account.transfer.id
  container_access_type = "private"
}

resource "azurerm_storage_management_policy" "transfer" {
  storage_account_id = azurerm_storage_account.transfer.id

  rule {
    name    = "delete-uploads"
    enabled = true
    filters {
      blob_types   = ["blockBlob"]
      prefix_match = ["transfer/"]
    }
    actions {
      base_blob {
        delete_after_days_since_creation_greater_than = var.transfer_retention_days
      }
    }
  }
}

# Whoever runs Terraform may upload, and make the links the restore uses.
resource "azurerm_role_assignment" "transfer_writer" {
  scope                = azurerm_storage_account.transfer.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = data.azurerm_client_config.current.object_id
}
