output "site_url" {
  description = "Where the site is served."
  value       = local.site_url
}

output "name" {
  value = var.name
}

output "resource_group" {
  description = "Resource group holding everything this deployment created."
  value       = azurerm_resource_group.main.name
}

output "subscription_id" {
  value = var.subscription_id
}

output "services_enabled" {
  value = var.services_enabled
}

output "registry" {
  description = "Container registry for the web app image."
  value       = azurerm_container_registry.main.name
}

output "registry_login_server" {
  value = azurerm_container_registry.main.login_server
}

output "ui_image_tag" {
  description = "Tag of the web app image the ui app runs."
  value       = var.ui_image_tag
}

output "user_module" {
  value = var.user_module
}

output "anonymous_access" {
  value = var.anonymous_access
}

output "config_json_path" {
  value = var.config_json_path
}

output "api_secret_key" {
  description = "The site's API key. scripts/build-ui-image.sh builds it into the web app when anonymous_access is true."
  value       = random_password.api_secret_key.result
  sensitive   = true
}

output "job_ids" {
  description = "Container Apps jobs, started by scripts/run-job.sh."
  value       = { for k, job in azurerm_container_app_job.this : k => job.id }
}

output "apps" {
  description = "Container apps, once services_enabled is true."
  value = concat(
    [for app in azurerm_container_app.backend : app.name],
    [for app in azurerm_container_app.embedding : app.name],
    [for app in azurerm_container_app.ui : app.name],
  )
}

output "app_image" {
  description = "Image the api, mcp, migrate and pipeline containers run."
  value       = local.app_image
}

output "log_workspace_id" {
  description = "Log Analytics workspace that holds the app and job logs (its workspace ID, for queries)."
  value       = azurerm_log_analytics_workspace.main.workspace_id
}

output "stop_url" {
  description = "Starts the stop Logic App, which stops every service that can be stopped (scripts/stop.sh)."
  value       = azurerm_logic_app_trigger_http_request.stop.callback_url
  sensitive   = true
}

output "postgres_server" {
  value = azurerm_postgresql_flexible_server.main.name
}

output "qdrant_vm" {
  description = "Qdrant's virtual machine, when Qdrant runs on one."
  value       = one(azurerm_linux_virtual_machine.qdrant[*].name)
}

output "models_account" {
  description = "The Azure AI Foundry resource that holds the models."
  value       = azurerm_cognitive_account.models.name
}

output "key_vault" {
  value = azurerm_key_vault.main.name
}

output "data_storage_account" {
  description = "Storage account of the file share mounted at /app/data."
  value       = azurerm_storage_account.data.name
}

output "transfer_storage_account" {
  description = "Storage account of the transfer container used by scripts/load-data.sh."
  value       = azurerm_storage_account.transfer.name
}

output "customize_assets_dir" {
  description = "Branding folder the web app image is built with (empty: CUSTOMIZE_ASSETS or the stock customize/ folder)."
  value       = var.customize_assets_dir
}

output "microsoft_sign_in_client_id" {
  description = "Client ID of the app Terraform registered for Microsoft sign-in (empty without microsoft_sign_in)."
  value       = local.microsoft_sign_in_enabled ? azuread_application.sign_in[0].client_id : ""
}

output "sleep_after_idle_minutes" {
  description = "Minutes without use before the site sleeps; 0 when it never does. scripts/start.sh marks a sleeping site awake."
  value       = var.sleep_after_idle_minutes
}

output "resource_group_id" {
  value = azurerm_resource_group.main.id
}
