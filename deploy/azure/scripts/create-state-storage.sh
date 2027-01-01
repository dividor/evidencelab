#!/usr/bin/env bash
# Create private Azure storage to keep Terraform's state in.
#
# Usage: deploy/azure/scripts/create-state-storage.sh RESOURCE_GROUP ACCOUNT [LOCATION]
#
#   RESOURCE_GROUP  Resource group for the storage, made if it does not exist.
#                   Use one of its own: teardown.sh deletes the deployment's.
#   ACCOUNT         Name of the storage account: 3 to 24 lowercase letters and
#                   digits. Names are global across Azure, so pick one nobody
#                   else will have.
#   LOCATION        Azure region. Defaults to eastus2.
#
# The state holds the keys Azure makes for the deployment, in plain text. This
# script creates the storage account if it does not exist, then always:
#   - switches off the account's own keys, so only Entra ID sign-ins work
#   - refuses anonymous access, and any request that does not use HTTPS
#   - keeps earlier versions, and deleted state for 30 days
#   - lets you, the signed-in user, read and write the state
# It is safe to run again. Afterwards it prints the backend block to save as
# deploy/azure/backend.tf, and the command that moves an existing local state
# into the storage.
# Needs the az CLI, signed in as a user with the Owner role. It uses the
# subscription that "az account show" names.
set -euo pipefail

usage="usage: create-state-storage.sh RESOURCE_GROUP ACCOUNT [LOCATION]"
if [ "$#" -lt 2 ] || [ "$#" -gt 3 ] || [ -z "$1" ]; then
    echo "$usage" >&2
    exit 2
fi
group="$1"
account="$2"
location="${3:-eastus2}"

if ! [[ "$account" =~ ^[a-z0-9]{3,24}$ ]]; then
    echo "\"$account\" is not a valid storage account name. Use 3 to 24 lowercase letters and digits." >&2
    exit 2
fi

subscription="$(az account show --query id --output tsv)"
echo "Using Azure subscription $subscription."

if [ "$(az group exists --subscription "$subscription" --name "$group")" = true ]; then
    echo "Resource group $group already exists."
else
    echo "Creating resource group $group in $location."
    az group create --subscription "$subscription" --name "$group" --location "$location" --output none
fi

access=(--allow-shared-key-access false --allow-blob-public-access false
    --https-only true --min-tls-version TLS1_2)
found="$(az storage account list --subscription "$subscription" --resource-group "$group" \
    --query "[?name=='$account'].name" --output tsv)"
if [ -n "$found" ]; then
    echo "Storage account $account already exists. Checking its settings."
    az storage account update --subscription "$subscription" --resource-group "$group" \
        --name "$account" "${access[@]}" --output none
else
    echo "Creating storage account $account."
    az storage account create --subscription "$subscription" --resource-group "$group" \
        --name "$account" --location "$location" --kind StorageV2 --sku Standard_LRS \
        "${access[@]}" --output none
fi

echo "Keeping earlier versions, and deleted state for 30 days."
az storage account blob-service-properties update --subscription "$subscription" \
    --resource-group "$group" --account-name "$account" \
    --enable-versioning true \
    --enable-delete-retention true --delete-retention-days 30 \
    --enable-container-delete-retention true --container-delete-retention-days 30 \
    --output none

echo "Creating the private container tfstate."
az storage container-rm create --subscription "$subscription" --resource-group "$group" \
    --storage-account "$account" --name tfstate --public-access off --output none

echo "Letting you read and write the state."
az role assignment create --role "Storage Blob Data Contributor" \
    --assignee-object-id "$(az ad signed-in-user show --query id --output tsv)" \
    --assignee-principal-type User \
    --scope "/subscriptions/$subscription/resourceGroups/$group/providers/Microsoft.Storage/storageAccounts/$account" \
    --output none

cat <<EOF

The storage is ready. Save this as deploy/azure/backend.tf (git ignores it):

terraform {
  backend "azurerm" {
    subscription_id      = "$subscription"
    resource_group_name  = "$group"
    storage_account_name = "$account"
    container_name       = "tfstate"
    key                  = "evidencelab.tfstate"
    use_azuread_auth     = true
  }
}

Your permission can take a few minutes to work. Until then Terraform says
AuthorizationPermissionMismatch.

If this deployment already has a local state, move it into the storage:

  terraform -chdir=deploy/azure init -migrate-state

Check that "terraform -chdir=deploy/azure state list" still shows the
deployment, then delete the local terraform.tfstate files: they hold keys.
EOF
