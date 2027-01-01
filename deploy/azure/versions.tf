terraform {
  # 1.11 added write-only arguments, which keep the generated passwords out of
  # the state (security.tf).
  required_version = ">= 1.11"

  required_providers {
    azuread = {
      source  = "hashicorp/azuread"
      version = "~> 3.10"
    }
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.12"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.9"
    }
    tls = {
      source  = "hashicorp/tls"
      version = "~> 4.2"
    }
    time = {
      source  = "hashicorp/time"
      version = "~> 0.13"
    }
  }
}

# Registers the site for Microsoft sign-in (sign_in.tf), in the directory of
# the account running Terraform. Used only when microsoft_sign_in is set.
provider "azuread" {}

provider "azurerm" {
  subscription_id = var.subscription_id

  # Register only the services this template uses. Registration is a
  # subscription setting that stays after the deployment is removed.
  resource_provider_registrations = "none"
  resource_providers_to_register = [
    "Microsoft.AlertsManagement",
    "Microsoft.App",
    "Microsoft.Cache",
    "Microsoft.Cdn",
    "Microsoft.CognitiveServices",
    "Microsoft.Compute",
    "Microsoft.ContainerRegistry",
    "Microsoft.Consumption",
    "Microsoft.DBforPostgreSQL",
    "Microsoft.Insights",
    "Microsoft.KeyVault",
    "Microsoft.Logic",
    "Microsoft.ManagedIdentity",
    "Microsoft.Network",
    "Microsoft.OperationalInsights",
    "Microsoft.RecoveryServices",
    "Microsoft.Storage",
  ]

  features {
    # Delete outright on destroy, so a new deployment can reuse the names and
    # the model quota straight away.
    cognitive_account {
      purge_soft_delete_on_destroy = true
    }
    log_analytics_workspace {
      permanently_delete_on_destroy = true
    }
    # Without deletion_protection, a destroyed Key Vault is purged so a new
    # deployment can reuse its name. With it, the vault has purge protection
    # and stays recoverable for 90 days.
    key_vault {
      purge_soft_delete_on_destroy    = !var.deletion_protection
      recover_soft_deleted_key_vaults = false
    }
    # Destroying a deployment deletes its backups, so the vault can go too.
    # With deletion_protection the vault keeps them (immutability) and the
    # resource group lock stops the destroy anyway.
    recovery_service {
      vm_backup_stop_protection_and_retain_data_on_destroy = false
      purge_protected_items_from_vault_on_destroy          = !var.deletion_protection
    }
    virtual_machine {
      # Qdrant's disk holds the index; deleting the machine deletes it too.
      delete_os_disk_on_deletion = true
    }
    resource_group {
      prevent_deletion_if_contains_resources = true
    }
  }
}
