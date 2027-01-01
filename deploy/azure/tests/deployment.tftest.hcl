# Plan-only tests with mocked providers: they check the template's choices
# without an Azure subscription. Run with: terraform test (in deploy/azure).

mock_provider "azurerm" {
  mock_resource "azurerm_container_app_environment" {
    override_during = plan
    defaults = {
      id             = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/evidencelab/providers/Microsoft.App/managedEnvironments/evidencelab"
      default_domain = "example-1234.eastus2.azurecontainerapps.io"
    }
  }
  mock_resource "azurerm_cognitive_account" {
    # Known while planning, so tests can check the endpoint built from it.
    override_during = plan
    defaults = {
      id                    = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/evidencelab/providers/Microsoft.CognitiveServices/accounts/evidencelab-abc123"
      custom_subdomain_name = "evidencelab-abc123"
    }
  }
  mock_resource "azurerm_managed_redis" {
    override_during = plan
    defaults = {
      id       = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/evidencelab/providers/Microsoft.Cache/redisEnterprise/evidencelab-abc123"
      hostname = "evidencelab-abc123.eastus2.redis.azure.net"
      default_database = {
        port               = 10000
        primary_access_key = "test-key"
      }
    }
  }
  mock_resource "azurerm_container_registry" {
    defaults = {
      login_server = "evidencelababc123.azurecr.io"
    }
  }
  mock_resource "azurerm_key_vault" {
    override_during = plan
    defaults = {
      id        = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/evidencelab/providers/Microsoft.KeyVault/vaults/evidencelababc123"
      vault_uri = "https://evidencelababc123.vault.azure.net/"
    }
  }
  mock_resource "azurerm_key_vault_secret" {
    override_during = plan
    defaults = {
      versionless_id          = "https://evidencelababc123.vault.azure.net/secrets/example"
      resource_versionless_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/evidencelab/providers/Microsoft.KeyVault/vaults/evidencelababc123/secrets/example"
    }
  }
  mock_resource "azurerm_user_assigned_identity" {
    override_during = plan
    defaults = {
      id           = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/evidencelab/providers/Microsoft.ManagedIdentity/userAssignedIdentities/evidencelab-apps"
      principal_id = "11111111-1111-1111-1111-111111111111"
      client_id    = "22222222-2222-2222-2222-222222222222"
    }
  }
  mock_resource "azurerm_linux_virtual_machine" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/evidencelab/providers/Microsoft.Compute/virtualMachines/evidencelab-qdrant"
    }
  }
  mock_resource "azurerm_logic_app_workflow" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/evidencelab/providers/Microsoft.Logic/workflows/evidencelab-stop"
    }
  }
  mock_resource "azurerm_public_ip" {
    override_during = plan
    defaults = {
      id         = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/evidencelab/providers/Microsoft.Network/publicIPAddresses/evidencelab-nat"
      ip_address = "198.51.100.7"
    }
  }
  mock_resource "azurerm_logic_app_trigger_http_request" {
    override_during = plan
    defaults = {
      callback_url = "https://example.logic.azure.com/workflows/stop/triggers/stop/paths/invoke"
    }
  }
  mock_resource "azurerm_role_definition" {
    override_during = plan
    defaults = {
      role_definition_resource_id = "/subscriptions/00000000-0000-0000-0000-000000000000/providers/Microsoft.Authorization/roleDefinitions/66666666-6666-6666-6666-666666666666"
    }
  }
  mock_resource "azurerm_monitor_action_group" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/evidencelab/providers/Microsoft.Insights/actionGroups/evidencelab"
    }
  }
  mock_resource "azurerm_resource_group" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/evidencelab"
    }
  }
  mock_resource "azurerm_container_app" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/evidencelab/providers/Microsoft.App/containerApps/example"
    }
  }
  mock_resource "azurerm_postgresql_flexible_server" {
    override_during = plan
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/evidencelab/providers/Microsoft.DBforPostgreSQL/flexibleServers/evidencelab-abc123"
    }
  }
  mock_resource "azurerm_network_interface" {
    # Known while planning, so the Qdrant address built from it is too.
    override_during = plan
    defaults = {
      id                 = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/evidencelab/providers/Microsoft.Network/networkInterfaces/evidencelab-qdrant"
      private_ip_address = "10.0.2.4"
    }
  }
  mock_data "azurerm_network_service_tags" {
    defaults = {
      ipv4_cidrs = ["13.107.208.0/24", "4.153.250.0/29"]
      ipv6_cidrs = ["2a01:111:2050::/44"]
    }
  }
  mock_resource "azurerm_cdn_frontdoor_endpoint" {
    # Known while planning, so tests can check the site address built from it.
    override_during = plan
    defaults = {
      id        = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/evidencelab/providers/Microsoft.Cdn/profiles/evidencelab-front-door/afdEndpoints/evidencelab-abc123"
      host_name = "evidencelab-abc123-a1b2c3.z01.azurefd.net"
    }
  }
  mock_data "azurerm_client_config" {
    defaults = {
      tenant_id = "44444444-4444-4444-4444-444444444444"
      object_id = "77777777-7777-7777-7777-777777777777"
    }
  }
}

mock_provider "time" {}

mock_provider "random" {
  mock_resource "random_string" {
    # Known while planning, so the names built from it are too.
    override_during = plan
    defaults = {
      result = "abc123"
    }
  }
}

mock_provider "tls" {}

mock_provider "azuread" {
  mock_data "azuread_client_config" {
    defaults = {
      tenant_id = "44444444-4444-4444-4444-444444444444"
      object_id = "77777777-7777-7777-7777-777777777777"
    }
  }
  mock_resource "azuread_application" {
    # Known while planning, so tests can check the settings built from it.
    override_during = plan
    defaults = {
      id        = "/applications/99999999-9999-9999-9999-999999999999"
      client_id = "88888888-8888-8888-8888-888888888888"
    }
  }
  mock_resource "azuread_application_password" {
    override_during = plan
    defaults = {
      value = "test-client-secret"
    }
  }
}

variables {
  subscription_id     = "00000000-0000-0000-0000-000000000000"
  evidencelab_version = "1.6.5"
  config_json_path    = "tests/fixtures/minimal-config.json"
}

run "the_first_apply_creates_the_jobs_but_no_apps" {
  command = plan

  assert {
    condition     = length(azurerm_container_app.backend) == 0 && length(azurerm_container_app.ui) == 0 && length(azurerm_container_app.embedding) == 0
    error_message = "With services_enabled false, no app should exist yet: the web app image is not pushed."
  }
  assert {
    condition     = toset(keys(azurerm_container_app_job.this)) == toset(["migrate", "pipeline"])
    error_message = "The migrate and pipeline jobs should exist from the first apply."
  }
}

run "only_the_ui_is_reachable_from_the_internet" {
  command = plan

  variables {
    services_enabled = true
  }

  assert {
    condition     = azurerm_container_app.ui[0].ingress[0].external_enabled
    error_message = "The ui should be reachable from the internet."
  }
  assert {
    condition     = alltrue([for app in azurerm_container_app.backend : !app.ingress[0].external_enabled]) && !azurerm_container_app.embedding[0].ingress[0].external_enabled
    error_message = "The api, mcp and embedding apps must be internal."
  }
  assert {
    condition     = azurerm_postgresql_flexible_server.main.public_network_access_enabled == false && azurerm_managed_redis.main.public_network_access == "Disabled"
    error_message = "Postgres and Redis must only be reachable inside the network."
  }
  assert {
    condition     = one(azurerm_storage_account.data.network_rules).default_action == "Deny"
    error_message = "The file share should refuse connections from outside the apps' subnet."
  }
}

run "the_ui_reaches_the_backend_apps_over_tcp" {
  command = plan

  variables {
    services_enabled = true
  }

  # The environment's HTTP routing picks the app by Host header, and nginx
  # passes on the visitor's, so the backend apps must take plain TCP.
  assert {
    condition     = alltrue([for app in azurerm_container_app.backend : app.ingress[0].transport == "tcp"]) && azurerm_container_app.embedding[0].ingress[0].transport == "tcp"
    error_message = "The api, mcp and embedding apps should take plain TCP."
  }
  assert {
    condition     = azurerm_container_app.backend["api"].ingress[0].exposed_port == 8000 && azurerm_container_app.backend["mcp"].ingress[0].exposed_port == 8001
    error_message = "The api and mcp apps should listen on their compose ports."
  }
  assert {
    condition = (
      anytrue([for e in azurerm_container_app.ui[0].template[0].container[0].env : e.name == "API_UPSTREAM" && e.value == "http://api.k8se-apps.svc.cluster.local:8000"]) &&
      anytrue([for e in azurerm_container_app.ui[0].template[0].container[0].env : e.name == "MCP_UPSTREAM" && e.value == "http://mcp.k8se-apps.svc.cluster.local:8001"])
    )
    error_message = "The ui should reach the api and mcp apps by their full names: nginx does not use search domains."
  }
  assert {
    condition = (
      anytrue([for e in azurerm_container_app.ui[0].template[0].container[0].env : e.name == "NGINX_REAL_IP_FROM" && e.value == "100.100.0.0/16"]) &&
      anytrue([for e in azurerm_container_app.backend["api"].template[0].container[0].env : e.name == "FORWARDED_ALLOW_IPS" && e.value == "100.100.0.0/16"])
    )
    error_message = "nginx and the api should take the visitor's address from the environment's proxies."
  }
  assert {
    condition     = anytrue([for e in azurerm_container_app.backend["mcp"].template[0].container[0].env : e.name == "MCP_HOST" && e.value == "0.0.0.0"])
    error_message = "The mcp server has no default address, so the app must listen on all of them for the ui to reach it."
  }
}

run "the_site_is_served_over_https_on_the_environment_domain" {
  command = plan

  assert {
    condition     = output.site_url == "https://ui.example-1234.eastus2.azurecontainerapps.io"
    error_message = "The site should be the ui app's HTTPS address."
  }
  assert {
    condition     = local.app_environment["AUTH_COOKIE_SECURE"] == "true" && local.app_environment["APP_BASE_URL"] == output.site_url
    error_message = "Sign-in cookies should be Secure, and the api should know the site's address."
  }
  assert {
    condition     = local.app_environment["OAUTH_CALLBACK_BASE_URL"] == "https://ui.example-1234.eastus2.azurecontainerapps.io/api"
    error_message = "Google and Microsoft sign-in should send visitors back to the site's /api, not to localhost."
  }
}

run "postgres_connections_verify_the_server_certificate" {
  command = plan

  assert {
    condition     = local.app_environment["PGSSLMODE"] == "verify-full" && local.app_environment["PGSSLROOTCERT"] == "/etc/ssl/certs/ca-certificates.crt"
    error_message = "Postgres connections should verify the server against the image's certificate bundle."
  }
  assert {
    condition     = azurerm_postgresql_flexible_server_configuration.extensions.value == "VECTOR,PG_TRGM"
    error_message = "Azure must allow the extensions the migrations create."
  }
}

run "rate_limits_are_shared_through_redis_over_tls" {
  command = plan

  assert {
    condition     = startswith(nonsensitive(azurerm_key_vault_secret.this["RATELIMIT_STORAGE_URL"].value), "rediss://")
    error_message = "The rate limiter should reach Redis over TLS."
  }
  assert {
    condition     = one(azurerm_managed_redis.main.default_database).clustering_policy == "NoCluster"
    error_message = "The rate limiter's Redis client does not follow cluster redirects."
  }
  assert {
    condition     = local.app_secret_settings["RATELIMIT_STORAGE_URL"] == "ratelimit-storage-url"
    error_message = "The Redis address carries its key, so it must come from a secret."
  }
}

run "the_containers_use_the_deployments_own_foundry_models" {
  command = plan

  assert {
    condition     = local.app_environment["AZURE_FOUNDRY_ENDPOINT"] == "https://evidencelab-abc123.openai.azure.com/"
    error_message = "The containers should call the deployment's own Foundry resource."
  }
  assert {
    condition     = toset(keys(azurerm_cognitive_deployment.this)) == toset(["text-embedding-3-small", "gpt-4.1-mini", "Cohere-rerank-v4.0-fast"])
    error_message = "The models in config.json's Azure Foundry set should be deployed."
  }
}

run "qdrant_runs_on_a_virtual_machine_by_default" {
  command = plan

  assert {
    condition     = length(azurerm_linux_virtual_machine.qdrant) == 1
    error_message = "Without qdrant_url, Qdrant should run on its own virtual machine."
  }
}

run "an_existing_qdrant_replaces_the_virtual_machine" {
  command = plan

  variables {
    qdrant_url = "https://example.cloud.qdrant.io:6333"
  }

  assert {
    condition     = length(azurerm_linux_virtual_machine.qdrant) == 0 && local.app_environment["QDRANT_HOST"] == "https://example.cloud.qdrant.io:6333"
    error_message = "With qdrant_url, the containers should use it and no virtual machine should be created."
  }
}

run "provider_keys_become_secrets" {
  command = plan

  variables {
    services_enabled = true
    provider_secrets = { EXAMPLE_PROVIDER_SETTING = "example-value" }
  }

  assert {
    condition     = nonsensitive(azurerm_key_vault_secret.this["EXAMPLE_PROVIDER_SETTING"].value) == "example-value" && azurerm_key_vault_secret.this["EXAMPLE_PROVIDER_SETTING"].name == "example-provider-setting"
    error_message = "Each provider key should become a secret named after its setting."
  }
}

run "high_availability_can_be_turned_off_for_tests" {
  command = plan

  variables {
    db_high_availability    = false
    redis_high_availability = false
  }

  assert {
    condition     = length(azurerm_postgresql_flexible_server.main.high_availability) == 0 && azurerm_managed_redis.main.high_availability_enabled == false
    error_message = "Turning high availability off should drop the standbys."
  }
}

run "a_name_that_cannot_name_the_resources_is_refused" {
  command = plan

  variables {
    name = "Evidence_Lab"
  }

  expect_failures = [var.name]
}

run "the_apps_and_jobs_read_their_secrets_from_key_vault" {
  command = plan

  variables {
    services_enabled = true
  }

  assert {
    condition = alltrue(flatten([
      for app in azurerm_container_app.backend : [for s in app.secret : s.key_vault_secret_id != null && s.value == null]
    ]))
    error_message = "The api and mcp apps should take every secret from Key Vault, not hold its value."
  }
  assert {
    condition = alltrue(flatten([
      for job in azurerm_container_app_job.this : [for s in job.secret : s.key_vault_secret_id != null && s.value == null]
    ]))
    error_message = "The migrate and pipeline jobs should take every secret from Key Vault."
  }
  assert {
    condition     = azurerm_key_vault.main.rbac_authorization_enabled
    error_message = "Key Vault access should be by Entra ID roles only."
  }
  assert {
    condition     = toset(keys(azurerm_key_vault_secret.this)) == setunion(keys(nonsensitive(local.secret_settings)), local.generated_secret_names)
    error_message = "Every secret setting, generated or not, should be in Key Vault."
  }
}

run "generated_passwords_are_never_in_the_state" {
  command = plan

  # Terraform saves value and administrator_password in the state. It never
  # saves the write-only arguments (value_wo, administrator_password_wo).
  assert {
    condition     = local.generated_secret_names == toset(["API_SECRET_KEY", "AUTH_SECRET_KEY", "KEY_ENCRYPTION_KEY", "POSTGRES_PASSWORD", "QDRANT_API_KEY"])
    error_message = "These five passwords are generated by the template."
  }
  assert {
    condition     = alltrue([for name in local.generated_secret_names : azurerm_key_vault_secret.this[name].value == null && azurerm_key_vault_secret.this[name].value_wo_version == 1])
    error_message = "Generated passwords should go to Key Vault through value_wo, which is not saved in the state."
  }
  assert {
    condition     = azurerm_postgresql_flexible_server.main.administrator_password == null && azurerm_postgresql_flexible_server.main.administrator_password_wo_version == 1
    error_message = "The Postgres password should be set through administrator_password_wo, which is not saved in the state."
  }
}

run "raising_the_version_replaces_every_generated_password" {
  command = plan

  variables {
    generated_secrets_version = 2
  }

  assert {
    condition     = alltrue([for name in local.generated_secret_names : azurerm_key_vault_secret.this[name].value_wo_version == 2]) && azurerm_postgresql_flexible_server.main.administrator_password_wo_version == 2
    error_message = "Key Vault and Postgres should both take the new passwords."
  }
  assert {
    condition     = strcontains(one(azurerm_virtual_machine_run_command.qdrant[0].source).script, "# Key version: 2.")
    error_message = "A new version should change the Qdrant machine's script, so that it runs again and Qdrant takes its new key."
  }
}

run "a_generated_secrets_version_that_is_not_a_whole_number_is_refused" {
  command = plan

  variables {
    generated_secrets_version = 1.5
  }

  expect_failures = [var.generated_secrets_version]
}

run "an_unknown_existing_secret_is_refused" {
  command = plan

  variables {
    existing_secrets = { SOMETHING_ELSE = "example-value" }
  }

  expect_failures = [var.existing_secrets]
}

run "a_qdrant_key_you_supply_is_not_replaced_by_a_generated_one" {
  command = plan

  variables {
    qdrant_url     = "https://example.cloud.qdrant.io:6333"
    qdrant_api_key = "<test-key>"
  }

  assert {
    condition     = !contains(local.generated_secret_names, "QDRANT_API_KEY") && nonsensitive(azurerm_key_vault_secret.this["QDRANT_API_KEY"].value) == "<test-key>"
    error_message = "With qdrant_url, the key you supply should be the one in Key Vault."
  }
}

run "the_ai_models_only_answer_inside_the_network" {
  command = plan

  assert {
    condition     = azurerm_cognitive_account.models.public_network_access_enabled == false && one(azurerm_cognitive_account.models.network_acls).default_action == "Deny"
    error_message = "The AI models must not be reachable from the internet."
  }
  assert {
    condition     = length(one(azurerm_private_endpoint.models.private_dns_zone_group).private_dns_zone_ids) == 3
    error_message = "The private endpoint should register the openai, services.ai and cognitiveservices names."
  }
}

run "every_subnet_has_network_rules" {
  command = plan

  assert {
    condition = anytrue([for r in azurerm_network_security_group.apps.security_rule :
      r.access == "Allow" && r.source_address_prefix == "Internet" && toset(r.destination_port_ranges) == toset(["80", "443"])
    ]) && length(azurerm_network_security_group.apps.security_rule) == 1
    error_message = "The apps' subnet should take only web traffic from the internet."
  }
  assert {
    condition = anytrue([for r in azurerm_network_security_group.postgres.security_rule :
      r.name == "postgres-from-apps" && r.access == "Allow" && r.source_address_prefix == "10.0.0.0/23" && r.destination_port_range == "5432"
    ])
    error_message = "Postgres should take connections from the apps' subnet."
  }
  assert {
    condition = anytrue([for r in azurerm_network_security_group.postgres.security_rule :
      r.access == "Deny" && r.source_address_prefix == "VirtualNetwork" && r.priority > 110
    ])
    error_message = "Postgres should refuse the rest of the network."
  }
}

run "allowed_ip_ranges_limit_who_can_open_the_site" {
  command = plan

  variables {
    services_enabled  = true
    allowed_ip_ranges = ["203.0.113.0/24", "198.51.100.7/32"]
  }

  assert {
    condition = (
      [for r in one(azurerm_container_app.ui[0].ingress).ip_security_restriction : r.ip_address_range] == ["203.0.113.0/24", "198.51.100.7/32"] &&
      alltrue([for r in one(azurerm_container_app.ui[0].ingress).ip_security_restriction : r.action == "Allow"])
    )
    error_message = "Only the allowed ranges should reach the ui."
  }
}

run "the_site_is_open_without_allowed_ip_ranges" {
  command = plan

  variables {
    services_enabled = true
  }

  assert {
    condition     = length(one(azurerm_container_app.ui[0].ingress).ip_security_restriction) == 0 && one(azurerm_container_app.ui[0].ingress).allow_insecure_connections == false
    error_message = "Without allowed_ip_ranges the ui should take anyone, over HTTPS only."
  }
}

run "an_address_range_that_is_not_cidr_is_refused" {
  command = plan

  variables {
    allowed_ip_ranges = ["example.org"]
  }

  expect_failures = [var.allowed_ip_ranges]
}

run "postgres_closes_dead_connections_and_requires_tls" {
  command = plan

  assert {
    condition = (
      azurerm_postgresql_flexible_server_configuration.settings["tcp_keepalives_idle"].value == "60" &&
      azurerm_postgresql_flexible_server_configuration.settings["idle_in_transaction_session_timeout"].value == "600000" &&
      azurerm_postgresql_flexible_server_configuration.settings["require_secure_transport"].value == "on" &&
      azurerm_postgresql_flexible_server_configuration.settings["log_connections"].value == "on"
    )
    error_message = "Postgres should close dead connections, end idle transactions after 10 minutes, require TLS and log connections."
  }
}

run "qdrant_reads_its_key_from_key_vault_at_boot" {
  command = plan

  assert {
    condition     = azurerm_linux_virtual_machine.qdrant[0].custom_data == null
    error_message = "The Qdrant machine's start-up data should not carry the key."
  }
  assert {
    condition = (
      strcontains(one(azurerm_virtual_machine_run_command.qdrant[0].source).script, "https://evidencelababc123.vault.azure.net/secrets/qdrant-api-key") &&
      strcontains(one(azurerm_virtual_machine_run_command.qdrant[0].source).script, "--env-file /var/lib/qdrant/env") &&
      strcontains(one(azurerm_virtual_machine_run_command.qdrant[0].source).script, "'${local.qdrant_image}'")
    )
    error_message = "Qdrant should start from its image with the key read from Key Vault into a root-only file."
  }
  assert {
    condition     = azurerm_linux_virtual_machine.qdrant[0].secure_boot_enabled && azurerm_linux_virtual_machine.qdrant[0].vtpm_enabled && azurerm_linux_virtual_machine.qdrant[0].disable_password_authentication
    error_message = "The Qdrant machine should use Trusted Launch and refuse passwords."
  }
  assert {
    condition     = azurerm_role_assignment.qdrant_key_reader[0].scope == azurerm_key_vault_secret.this["QDRANT_API_KEY"].resource_versionless_id
    error_message = "The Qdrant machine may read only its own key."
  }
}

run "qdrant_image_and_disk_are_settings" {
  command = plan

  variables {
    qdrant_image     = "qdrant/qdrant:v1.16.3"
    qdrant_disk_type = "Premium_LRS"
  }

  assert {
    condition     = strcontains(one(azurerm_virtual_machine_run_command.qdrant[0].source).script, "'qdrant/qdrant:v1.16.3'") && one(azurerm_linux_virtual_machine.qdrant[0].os_disk).storage_account_type == "Premium_LRS"
    error_message = "qdrant_image and qdrant_disk_type should choose Qdrant's image and disk."
  }
}

run "qdrant_disk_controller_can_be_nvme" {
  command = plan

  variables {
    qdrant_vm_size              = "Standard_E2as_v7"
    qdrant_disk_controller_type = "NVMe"
  }

  assert {
    condition     = azurerm_linux_virtual_machine.qdrant[0].disk_controller_type == "NVMe"
    error_message = "qdrant_disk_controller_type should set how the Qdrant machine's disk is attached."
  }
}

run "qdrant_disk_controller_must_be_known" {
  command = plan

  variables {
    qdrant_disk_controller_type = "IDE"
  }

  expect_failures = [var.qdrant_disk_controller_type]
}

run "the_database_storage_alert_emails_at_80_percent" {
  command = plan

  assert {
    condition     = one(azurerm_monitor_metric_alert.db_storage[0].criteria).metric_name == "storage_percent" && one(azurerm_monitor_metric_alert.db_storage[0].criteria).threshold == 80
    error_message = "There should be an email when the database's storage passes 80%."
  }
}

run "the_database_storage_alert_can_be_switched_off" {
  command = plan

  variables {
    db_alert_storage_percent = 0
  }

  assert {
    condition     = length(azurerm_monitor_metric_alert.db_storage) == 0
    error_message = "db_alert_storage_percent = 0 should leave the alert out."
  }
}

run "nothing_is_locked_by_default" {
  command = plan

  assert {
    condition     = length(azurerm_management_lock.main) == 0 && azurerm_key_vault.main.purge_protection_enabled == false
    error_message = "Without deletion_protection, the deployment can be destroyed."
  }
}

run "deletion_protection_locks_the_resource_group" {
  command = plan

  variables {
    deletion_protection = true
  }

  assert {
    condition     = azurerm_management_lock.main[0].lock_level == "CanNotDelete" && azurerm_key_vault.main.purge_protection_enabled && azurerm_key_vault.main.soft_delete_retention_days == 90
    error_message = "deletion_protection should lock the resource group and keep a deleted Key Vault for 90 days."
  }
}

run "the_file_share_keeps_deleted_shares_and_has_a_size_setting" {
  command = plan

  variables {
    data_share_size_gb = 500
  }

  assert {
    condition     = azurerm_storage_share.data.quota == 500 && one(one(azurerm_storage_account.data.share_properties).retention_policy).days == 14
    error_message = "The share should take its size from data_share_size_gb and, with backups on (the default), keep deleted shares for 14 days, as Azure Backup sets."
  }
}

run "without_backups_the_file_share_keeps_deleted_shares_7_days" {
  command = plan

  variables {
    backups_enabled = false
  }

  assert {
    condition     = one(one(azurerm_storage_account.data.share_properties).retention_policy).days == 7
    error_message = "Without backups, deleted shares should be kept for 7 days."
  }
}

run "security_logs_reach_log_analytics" {
  command = plan

  assert {
    condition     = toset(keys(azurerm_monitor_diagnostic_setting.this)) == toset(["models", "postgres", "key_vault", "file_share"])
    error_message = "AI model calls, Postgres, Key Vault and file share changes should be logged."
  }
}

run "the_embedding_app_can_be_left_out" {
  command = plan

  variables {
    services_enabled  = true
    embedding_enabled = false
  }

  assert {
    condition     = length(azurerm_container_app.embedding) == 0 && length(azurerm_container_app.backend) == 2
    error_message = "With embedding_enabled false, only the embedding app should be left out."
  }
}

run "there_is_no_budget_or_ai_limit_by_default" {
  command = plan

  assert {
    condition     = length(azurerm_consumption_budget_resource_group.main) == 0 && length(azurerm_container_app_job.ai_limit) == 0
    error_message = "The budget and the AI limit should be off until set."
  }
}

run "the_stop_logic_app_stops_every_service" {
  command = plan

  variables {
    services_enabled = true
  }

  assert {
    condition = toset(keys(azurerm_logic_app_action_custom.stop)) == toset([
      "stop_app_api", "stop_app_mcp", "stop_app_ui", "stop_app_embedding",
      "deallocate_qdrant", "stop_postgres", "switch_off_models_key",
    ])
    error_message = "The stop should act on every app, the Qdrant machine, Postgres and the models' key."
  }
  assert {
    condition     = jsondecode(azurerm_logic_app_action_custom.stop["switch_off_models_key"].body).inputs.body.properties.disableLocalAuth == true
    error_message = "The stop should switch off the AI models' key."
  }
  assert {
    condition     = alltrue([for a in azurerm_logic_app_action_custom.stop : jsondecode(a.body).inputs.authentication.type == "ManagedServiceIdentity"])
    error_message = "The stop should call Azure with the Logic App's own identity."
  }
  assert {
    condition = alltrue([for a in one(azurerm_role_definition.stop.permissions).actions :
      !strcontains(a, "*") && (endswith(a, "/read") || endswith(a, "/stop/action") || endswith(a, "/deallocate/action") || a == "Microsoft.CognitiveServices/accounts/write")
    ])
    error_message = "The stop role should only read, stop and change the AI models' resource."
  }
}

run "a_budget_emails_then_stops_everything" {
  command = plan

  variables {
    monthly_budget_usd = 100
  }

  assert {
    condition     = azurerm_consumption_budget_resource_group.main[0].amount == 100
    error_message = "The budget should be monthly_budget_usd."
  }
  assert {
    condition = toset([for n in azurerm_consumption_budget_resource_group.main[0].notification : n.threshold]) == toset([50, 80, 100]) && alltrue([
      for n in azurerm_consumption_budget_resource_group.main[0].notification : n.threshold_type == "Actual" && length(n.contact_groups) == 1
    ])
    error_message = "The budget should notify at 50%, 80% and 100% of actual spending."
  }
  assert {
    condition     = one(azurerm_monitor_action_group.stop.logic_app_receiver).resource_id == azurerm_logic_app_workflow.stop.id && length(azurerm_monitor_action_group.notify.logic_app_receiver) == 0
    error_message = "Only the stop action group, used at 100%, should run the stop Logic App."
  }
}

run "an_ai_limit_checks_the_models_use_on_a_schedule" {
  command = plan

  variables {
    ai_daily_limit_usd = 20
  }

  assert {
    condition     = one(azurerm_container_app_job.ai_limit[0].schedule_trigger_config).cron_expression == "*/15 * * * *"
    error_message = "The AI limit job should check every 15 minutes by default."
  }
  assert {
    condition = (
      anytrue([for e in one(one(azurerm_container_app_job.ai_limit[0].template).container).env : e.name == "AI_LIMIT_USD" && e.value == "20"]) &&
      anytrue([for e in one(one(azurerm_container_app_job.ai_limit[0].template).container).env :
        e.name == "AI_LIMIT_PRICES" && jsondecode(e.value)["gpt-4.1-mini"].output_per_million == 1.6 && jsondecode(e.value)["Cohere-rerank-v4.0-fast"].per_thousand_requests == 2
      ])
    )
    error_message = "The AI limit job should get the limit and every model's prices."
  }
  assert {
    condition     = azurerm_role_assignment.ai_limit_stop[0].scope == azurerm_cognitive_account.models.id && azurerm_role_assignment.ai_limit_metrics[0].role_definition_name == "Monitoring Reader"
    error_message = "The AI limit job may read the models' metrics and change only the models' resource."
  }
  assert {
    condition     = toset(keys(azurerm_monitor_scheduled_query_rules_alert_v2.ai_limit)) == toset(["reached", "not_checking"])
    error_message = "There should be emails when the limit is reached and when the job stops checking."
  }
  assert {
    condition = alltrue([for rule in values(azurerm_monitor_scheduled_query_rules_alert_v2.ai_limit) :
      rule.auto_mitigation_enabled && rule.skip_query_validation != true && startswith(one(rule.criteria).query, "union isfuzzy=true ContainerAppConsoleLogs_CL")
    ])
    error_message = "The AI limit alerts should clear by themselves and be checked by Azure, with queries valid before the job's log table exists."
  }
  assert {
    condition = (
      one(one(azurerm_container_app_job.ai_limit[0].template).container).image == "docker.io/library/python:3.13-alpine" &&
      one(one(azurerm_container_app_job.ai_limit[0].template).container).image != local.app_image
    )
    error_message = "The AI limit job pulls its image on every run, so it should use a small Python image, not the 4.3 GB Evidence Lab image."
  }
}

run "a_negative_model_price_is_refused" {
  command = plan

  variables {
    model_deployments = {
      "gpt-4.1-mini" = { format = "OpenAI", model = "gpt-4.1-mini", version = "2025-04-14", sku = "GlobalStandard", capacity = 100, input_price_per_million = -1 }
    }
  }

  expect_failures = [var.model_deployments]
}

run "without_a_branding_folder_the_build_falls_back_to_its_own_choice" {
  command = plan

  assert {
    condition     = output.customize_assets_dir == ""
    error_message = "With no customize_assets_dir, the web app build should keep its existing branding choice."
  }
}

run "a_branding_folder_reaches_the_web_app_build" {
  command = plan

  variables {
    customize_assets_dir = "tests/fixtures/branding"
  }

  assert {
    condition     = output.customize_assets_dir == "tests/fixtures/branding"
    error_message = "The web app build reads the branding folder from this output."
  }
}

run "a_branding_folder_without_files_is_refused" {
  command = plan

  variables {
    customize_assets_dir = "tests/fixtures/no-such-folder"
  }

  expect_failures = [var.customize_assets_dir]
}

run "without_microsoft_sign_in_nothing_is_registered" {
  command = plan

  assert {
    condition     = length(azuread_application.sign_in) == 0 && length(azuread_application_password.sign_in) == 0
    error_message = "Without microsoft_sign_in, no app should be registered in Entra."
  }
  assert {
    condition     = !contains(keys(local.app_environment), "OAUTH_MICROSOFT_CLIENT_ID") && !contains(keys(local.app_secret_settings), "OAUTH_MICROSOFT_CLIENT_SECRET")
    error_message = "Without microsoft_sign_in, the api should get no Microsoft sign-in settings."
  }
}

run "microsoft_sign_in_registers_the_site_for_personal_and_work_accounts" {
  command = plan

  variables {
    microsoft_sign_in = "personal_and_work"
  }

  assert {
    condition     = azuread_application.sign_in[0].sign_in_audience == "AzureADandPersonalMicrosoftAccount"
    error_message = "personal_and_work should accept personal Microsoft accounts as well as work ones."
  }
  assert {
    condition     = toset(azuread_application.sign_in[0].web[0].redirect_uris) == toset(["https://ui.example-1234.eastus2.azurecontainerapps.io/api/auth/microsoft/callback"])
    error_message = "Microsoft should send people back to the site's own callback address."
  }
  assert {
    condition     = azuread_application.sign_in[0].api[0].requested_access_token_version == 2
    error_message = "Personal Microsoft accounts only accept version 2 tokens."
  }
  assert {
    condition     = local.app_environment["OAUTH_MICROSOFT_CLIENT_ID"] == "88888888-8888-8888-8888-888888888888" && local.app_environment["OAUTH_MICROSOFT_TENANT_ID"] == "common"
    error_message = "The api should get the registered app's client ID and the common tenant."
  }
  assert {
    condition     = local.app_secret_settings["OAUTH_MICROSOFT_CLIENT_SECRET"] == "oauth-microsoft-client-secret" && contains(keys(azurerm_key_vault_secret.this), "OAUTH_MICROSOFT_CLIENT_SECRET")
    error_message = "The client secret should reach the api through Key Vault."
  }
  assert {
    condition     = time_rotating.sign_in[0].rotation_days == 180 && output.microsoft_sign_in_client_id == "88888888-8888-8888-8888-888888888888"
    error_message = "The client secret should be replaced every 180 days by default."
  }
}

run "microsoft_sign_in_for_your_organization_uses_your_tenant" {
  command = plan

  variables {
    microsoft_sign_in = "organization"
  }

  assert {
    condition     = azuread_application.sign_in[0].sign_in_audience == "AzureADMyOrg" && local.app_environment["OAUTH_MICROSOFT_TENANT_ID"] == "44444444-4444-4444-4444-444444444444"
    error_message = "organization should accept only accounts in the deploying account's directory."
  }
}

run "microsoft_sign_in_for_any_organization_uses_the_organizations_tenant" {
  command = plan

  variables {
    microsoft_sign_in = "any_organization"
  }

  assert {
    condition     = azuread_application.sign_in[0].sign_in_audience == "AzureADMultipleOrgs" && local.app_environment["OAUTH_MICROSOFT_TENANT_ID"] == "organizations"
    error_message = "any_organization should accept work and school accounts from any directory."
  }
}

run "an_unknown_microsoft_sign_in_choice_is_refused" {
  command = plan

  variables {
    microsoft_sign_in = "everyone"
  }

  expect_failures = [var.microsoft_sign_in]
}

run "microsoft_sign_in_settings_set_by_hand_are_refused" {
  command = plan

  variables {
    microsoft_sign_in = "personal_and_work"
    extra_environment = { OAUTH_MICROSOFT_CLIENT_ID = "00000000-0000-0000-0000-000000000000" }
    provider_secrets  = { OAUTH_MICROSOFT_CLIENT_SECRET = "<set-by-hand>" }
  }

  expect_failures = [var.extra_environment, var.provider_secrets]
}

run "a_client_secret_longer_than_entra_allows_is_refused" {
  command = plan

  variables {
    microsoft_sign_in             = "personal_and_work"
    microsoft_sign_in_secret_days = 400
  }

  expect_failures = [var.microsoft_sign_in_secret_days]
}

# --- Content filter --------------------------------------------------------

run "every_model_uses_the_named_content_filter" {
  command = plan

  assert {
    condition     = alltrue([for d in azurerm_cognitive_deployment.this : d.rai_policy_name == "Microsoft.DefaultV2"])
    error_message = "Every model deployment should name Azure's default content filter, Microsoft.DefaultV2."
  }
}

run "a_custom_content_filter_is_used_for_every_model" {
  command = plan

  variables {
    model_content_filter = "evidencelab-strict"
  }

  assert {
    condition     = alltrue([for d in azurerm_cognitive_deployment.this : d.rai_policy_name == "evidencelab-strict"])
    error_message = "model_content_filter should apply to every model deployment."
  }
}

# --- Health alerts ---------------------------------------------------------

run "health_alerts_watch_every_part_of_the_site_by_default" {
  command = plan

  variables {
    services_enabled = true
  }

  assert {
    condition     = length(azurerm_container_app_job.health_check) == 1 && azurerm_container_app_job.health_check[0].schedule_trigger_config[0].cron_expression == "*/5 * * * *"
    error_message = "A health-check job should run every 5 minutes."
  }
  assert {
    condition = toset([for c in jsondecode(one([
      for e in azurerm_container_app_job.health_check[0].template[0].container[0].env : e.value if e.name == "HEALTH_CHECKS"
    ])) : c.name]) == toset(["api", "mcp", "ui", "qdrant"])
    error_message = "The health check should ask the api, mcp, ui and Qdrant."
  }
  assert {
    condition     = toset(keys(azurerm_monitor_scheduled_query_rules_alert_v2.health)) == toset(["failed", "not_checking"])
    error_message = "There should be alerts for a failed check and for no checks."
  }
  assert {
    condition     = toset(keys(azurerm_monitor_metric_alert.health)) == toset(["db-down", "db-cpu", "qdrant-vm-down", "qdrant-memory"])
    error_message = "The database and the Qdrant machine should each have alerts."
  }
  assert {
    condition = (
      [for c in azurerm_monitor_metric_alert.health["qdrant-memory"].criteria : "${c.metric_name} ${c.aggregation} ${c.operator} ${c.threshold}"] ==
      ["Available Memory Percentage Average LessThan 10", "VmAvailabilityMetric Minimum GreaterThanOrEqual 1"]
    )
    error_message = "The Qdrant memory alert should need low average memory and the machine up all 15 minutes, since Azure records 0% free as the machine starts."
  }
  assert {
    condition     = alltrue([for k, a in azurerm_monitor_metric_alert.health : length(a.criteria) == 1 if k != "qdrant-memory"])
    error_message = "Only the Qdrant memory alert should have a second condition."
  }
  assert {
    condition     = toset(keys(azurerm_monitor_metric_alert.restarts)) == toset(["api", "mcp", "ui", "embedding"])
    error_message = "Every app's restarts should be watched."
  }
  assert {
    condition     = length(azurerm_monitor_metric_alert.server_errors) == 1
    error_message = "Server errors at the site should be watched."
  }
}

run "health_alerts_off_makes_no_health_job_or_alerts" {
  command = plan

  variables {
    services_enabled = true
    health_alerts    = false
  }

  assert {
    condition = (
      length(azurerm_container_app_job.health_check) == 0
      && length(azurerm_monitor_scheduled_query_rules_alert_v2.health) == 0
      && length(azurerm_monitor_metric_alert.health) == 0
      && length(azurerm_monitor_metric_alert.restarts) == 0
      && length(azurerm_monitor_metric_alert.server_errors) == 0
    )
    error_message = "With health_alerts false there should be no health job or alerts."
  }
}

run "with_qdrant_elsewhere_there_are_no_qdrant_machine_alerts" {
  command = plan

  variables {
    services_enabled = true
    qdrant_url       = "https://example.cloud.qdrant.io:6333"
    qdrant_api_key   = "<test-key>"
  }

  assert {
    condition     = toset(keys(azurerm_monitor_metric_alert.health)) == toset(["db-down", "db-cpu"])
    error_message = "Without a Qdrant machine there is nothing to watch on it."
  }
}

run "an_unsupported_health_check_interval_is_refused" {
  command = plan

  variables {
    health_check_minutes = 7
  }

  expect_failures = [var.health_check_minutes]
}

# --- Backups ---------------------------------------------------------------

run "the_qdrant_machine_and_file_share_are_backed_up_daily_by_default" {
  command = plan

  assert {
    condition     = length(azurerm_recovery_services_vault.main) == 1 && azurerm_recovery_services_vault.main[0].immutability == "Disabled"
    error_message = "A backup vault should exist, without immutability when deletion_protection is off."
  }
  assert {
    condition     = length(azurerm_backup_protected_vm.qdrant) == 1 && azurerm_backup_policy_vm.qdrant[0].retention_daily[0].count == 35 && azurerm_backup_policy_vm.qdrant[0].policy_type == "V2"
    error_message = "The Qdrant machine should be backed up daily with the enhanced policy, kept 35 days."
  }
  assert {
    condition     = length(azurerm_backup_protected_file_share.data) == 1 && azurerm_backup_protected_file_share.data[0].source_file_share_name == "data"
    error_message = "The data file share should be backed up."
  }
  assert {
    condition     = length(azurerm_monitor_alert_processing_rule_action_group.backups) == 1
    error_message = "Failed backups should be emailed."
  }
}

run "deletion_protection_makes_backups_immutable" {
  command = plan

  variables {
    deletion_protection = true
  }

  assert {
    condition     = azurerm_recovery_services_vault.main[0].immutability == "Unlocked"
    error_message = "With deletion_protection, backups should not be deletable before they expire."
  }
}

run "file_share_snapshots_keep_at_most_200_days" {
  command = plan

  variables {
    backup_retention_days = 365
  }

  assert {
    condition     = azurerm_backup_policy_vm.qdrant[0].retention_daily[0].count == 365 && azurerm_backup_policy_file_share.data[0].retention_daily[0].count == 200
    error_message = "The machine keeps 365 daily backups; the share keeps its maximum, 200."
  }
}

run "backups_off_makes_no_vault" {
  command = plan

  variables {
    backups_enabled = false
  }

  assert {
    condition     = length(azurerm_recovery_services_vault.main) == 0 && length(azurerm_backup_protected_vm.qdrant) == 0 && length(azurerm_backup_protected_file_share.data) == 0
    error_message = "With backups_enabled false nothing should be backed up."
  }
}

# --- WAF (Front Door) ------------------------------------------------------

run "without_waf_the_site_is_served_by_container_apps_directly" {
  command = plan

  variables {
    services_enabled  = true
    allowed_ip_ranges = ["203.0.113.0/24"]
  }

  assert {
    condition     = length(azurerm_cdn_frontdoor_profile.main) == 0 && output.site_url == "https://ui.example-1234.eastus2.azurecontainerapps.io"
    error_message = "Without waf_enabled there should be no Front Door, and the site is the ui's own address."
  }
  assert {
    condition     = [for r in azurerm_container_app.ui[0].ingress[0].ip_security_restriction : r.ip_address_range] == ["203.0.113.0/24"]
    error_message = "Without the WAF, the ui itself should only accept allowed_ip_ranges."
  }
  assert {
    condition     = one([for e in azurerm_container_app.ui[0].template[0].container[0].env : e.value if e.name == "NGINX_REAL_IP_FROM"]) == "100.100.0.0/16"
    error_message = "Without the WAF, nginx should trust only the environment's own proxies."
  }
  assert {
    condition     = length([for e in azurerm_container_app.ui[0].template[0].container[0].env : e if e.name == "ORIGIN_SECRET"]) == 0
    error_message = "Without the WAF, nginx should not require the secret header."
  }
}

run "with_waf_front_door_and_its_firewall_stand_in_front_of_the_site" {
  command = plan

  variables {
    services_enabled  = true
    waf_enabled       = true
    allowed_ip_ranges = ["203.0.113.0/24"]
  }

  assert {
    condition     = azurerm_cdn_frontdoor_profile.main[0].sku_name == "Standard_AzureFrontDoor" && azurerm_cdn_frontdoor_profile.main[0].response_timeout_seconds == 240
    error_message = "Front Door Standard should be made, with the longest response timeout."
  }
  assert {
    condition     = output.site_url == "https://evidencelab-abc123-a1b2c3.z01.azurefd.net"
    error_message = "Visitors should use Front Door's address."
  }
  assert {
    condition     = one([for e in azurerm_container_app.backend["api"].template[0].container[0].env : e.value if e.name == "APP_BASE_URL"]) == "https://evidencelab-abc123-a1b2c3.z01.azurefd.net"
    error_message = "The app should know its address is Front Door's."
  }
  assert {
    condition = azurerm_cdn_frontdoor_firewall_policy.main[0].mode == "Prevention" && toset([for r in azurerm_cdn_frontdoor_firewall_policy.main[0].custom_rule : "${r.priority} ${r.name}"]) == toset([
      "1 allowedaddresses", "3 unusedmethods", "4 probepaths", "5 longquerystring",
      "6 longcookie", "7 longuseragent", "8 longreferer", "9 signinratelimit", "10 ratelimit",
    ])
    error_message = "By default the WAF should block other addresses, unused methods, scanners' paths, long query strings and headers, and limit sign-in and overall rates, in that order."
  }
  assert {
    condition     = alltrue([for r in azurerm_cdn_frontdoor_firewall_policy.main[0].custom_rule : r.action == "Block" && alltrue([for c in r.match_condition : c.match_variable != "RemoteAddr"])])
    error_message = "Every rule should block, and match addresses on SocketAddr: RemoteAddr comes from X-Forwarded-For, which a visitor can set."
  }
  assert {
    condition = (
      one([for r in azurerm_cdn_frontdoor_firewall_policy.main[0].custom_rule : r if r.name == "signinratelimit"]).rate_limit_threshold == 20 &&
      tolist(one(one([for r in azurerm_cdn_frontdoor_firewall_policy.main[0].custom_rule : r if r.name == "signinratelimit"]).match_condition).match_values) == tolist(["/api/auth/"]) &&
      tolist(one(one([for r in azurerm_cdn_frontdoor_firewall_policy.main[0].custom_rule : r if r.name == "longquerystring"]).match_condition).match_values) == tolist(["3072"]) &&
      tolist(one(one([for r in azurerm_cdn_frontdoor_firewall_policy.main[0].custom_rule : r if r.name == "longcookie"]).match_condition).match_values) == tolist(["8192"]) &&
      toset(one(one([for r in azurerm_cdn_frontdoor_firewall_policy.main[0].custom_rule : r if r.name == "unusedmethods"]).match_condition).match_values) == toset(["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
    )
    error_message = "The rules should use the default limits and allow the methods the app uses."
  }
  assert {
    condition     = length(azurerm_container_app.ui[0].ingress[0].ip_security_restriction) == 0
    error_message = "Behind Front Door the WAF checks the addresses, not the ui."
  }
  assert {
    condition     = one([for e in azurerm_container_app.ui[0].template[0].container[0].env : e.value if e.name == "NGINX_REAL_IP_FROM"]) == "100.100.0.0/16,13.107.208.0/24,2a01:111:2050::/44,4.153.250.0/29"
    error_message = "nginx should trust the environment's proxies and Front Door's ranges."
  }
  assert {
    condition     = length([for e in azurerm_container_app.ui[0].template[0].container[0].env : e if e.name == "ORIGIN_SECRET"]) == 1
    error_message = "nginx should require Front Door's secret header."
  }
  assert {
    condition     = azurerm_cdn_frontdoor_rule.origin_secret[0].actions[0].modify_request_header[0].header_name == "X-Origin-Secret"
    error_message = "Front Door should add the secret header to every request."
  }
}

run "the_probe_path_rule_blocks_scanners_and_not_the_app" {
  command = plan

  variables {
    waf_enabled = true
  }

  # Terraform's regular expressions are RE2, like the pattern Front Door is
  # given; the address is lowercased first, as the rule's transform does.
  assert {
    condition = alltrue([for u in [
      "/.env", "/.env.local", "/.git/config", "/app/.aws/credentials", "/wp-admin/", "/wp-login.php",
      "/index.php", "/index.php?x=1", "/admin.ASPX", "/cgi-bin/test.cgi", "/phpMyAdmin/", "/xmlrpc.php",
      "https://site.example/.git/HEAD", "/actuator/health", "/server-status",
    ] : length(regexall(local.waf_probe_paths, lower(u))) > 0])
    error_message = "Scanners' paths should match the probe-path rule."
  }
  assert {
    condition = alltrue([for u in [
      "/", "/assistant", "/api/search?q=index.php", "/api/search?q=.env", "/api/auth/microsoft/callback?code=abc&state=def",
      "/mcp", "/a2a/", "/assets/index-abc123.js", "/docs/admin/cloud-deployment.md", "/pdfjs/5.4.0/web/viewer.html",
      "/api/file/report.pdf", "/.well-known/oauth-protected-resource", "/brief/d4d5d477-3795-4fec-b895-01adb786525a",
      "https://site.example/api/documents?title=wp-admin",
    ] : length(regexall(local.waf_probe_paths, lower(u))) == 0])
    error_message = "The app's own paths, and search text that mentions such paths, should not match the probe-path rule."
  }
}

run "the_waf_rules_can_each_be_turned_off" {
  command = plan

  variables {
    waf_enabled                       = true
    waf_rate_limit_per_minute         = 0
    waf_sign_in_rate_limit_per_minute = 0
    waf_block_probe_paths             = false
    waf_block_unused_methods          = false
    waf_max_query_string_bytes        = 0
    waf_max_header_bytes              = 0
  }

  assert {
    condition     = length(azurerm_cdn_frontdoor_firewall_policy.main[0].custom_rule) == 0
    error_message = "With every rule turned off, and no allowed ranges or countries, the WAF should have no custom rules."
  }
}

run "waf_countries_allow_or_block_by_country" {
  command = plan

  variables {
    waf_enabled           = true
    waf_allowed_countries = ["US", "CH"]
  }

  assert {
    condition = (
      one([for r in azurerm_cdn_frontdoor_firewall_policy.main[0].custom_rule : r if r.name == "allowedcountries"]).priority == 2 &&
      one(one([for r in azurerm_cdn_frontdoor_firewall_policy.main[0].custom_rule : r if r.name == "allowedcountries"]).match_condition).negation_condition &&
      tolist(one(one([for r in azurerm_cdn_frontdoor_firewall_policy.main[0].custom_rule : r if r.name == "allowedcountries"]).match_condition).match_values) == tolist(["US", "CH", "ZZ"]) &&
      one(one([for r in azurerm_cdn_frontdoor_firewall_policy.main[0].custom_rule : r if r.name == "allowedcountries"]).match_condition).match_variable == "SocketAddr"
    )
    error_message = "An allowed-country list should block every other country, and let through addresses Azure can't place (ZZ)."
  }
}

run "waf_countries_can_be_blocked" {
  command = plan

  variables {
    waf_enabled           = true
    waf_blocked_countries = ["XX"]
  }

  assert {
    condition = (
      !one(one([for r in azurerm_cdn_frontdoor_firewall_policy.main[0].custom_rule : r if r.name == "blockedcountries"]).match_condition).negation_condition &&
      tolist(one(one([for r in azurerm_cdn_frontdoor_firewall_policy.main[0].custom_rule : r if r.name == "blockedcountries"]).match_condition).match_values) == tolist(["XX"])
    )
    error_message = "A blocked-country list should block just those countries."
  }
}

run "allowed_and_blocked_countries_together_are_refused" {
  command = plan

  variables {
    waf_allowed_countries = ["US"]
    waf_blocked_countries = ["XX"]
  }

  expect_failures = [var.waf_blocked_countries]
}

run "country_codes_must_be_two_capital_letters" {
  command = plan

  variables {
    waf_allowed_countries = ["usa"]
  }

  expect_failures = [var.waf_allowed_countries]
}

run "waf_sizes_outside_their_range_are_refused" {
  command = plan

  variables {
    waf_max_query_string_bytes = 8000
    waf_max_header_bytes       = 100
  }

  expect_failures = [var.waf_max_query_string_bytes, var.waf_max_header_bytes]
}

run "an_unknown_waf_mode_is_refused" {
  command = plan

  variables {
    waf_mode = "Block"
  }

  expect_failures = [var.waf_mode]
}


run "the_site_never_sleeps_by_default" {
  command = plan

  variables {
    services_enabled = true
  }

  assert {
    condition     = length(azurerm_container_app.door) == 0 && length(azurerm_container_app_job.sleep) == 0 && length(azurerm_logic_app_workflow.wake) == 0
    error_message = "Without sleep_after_idle_minutes there should be no door, sleep job or wake Logic App."
  }
  assert {
    condition     = azurerm_container_app.ui[0].ingress[0].external_enabled && azurerm_container_app.ui[0].ingress[0].transport == "http"
    error_message = "Without sleep, the ui should stay the site's public app."
  }
  assert {
    condition     = !contains(keys(azurerm_logic_app_action_custom.stop), "mark_stopped") && !contains(one(azurerm_role_definition.stop.permissions).actions, "Microsoft.Resources/tags/write")
    error_message = "Without sleep, the stop should not touch tags."
  }
}

run "sleep_puts_a_door_in_front_of_the_site" {
  command = plan

  variables {
    services_enabled         = true
    sleep_after_idle_minutes = 60
    allowed_ip_ranges        = ["203.0.113.0/24"]
  }

  assert {
    condition     = output.site_url == "https://evidencelab.example-1234.eastus2.azurecontainerapps.io"
    error_message = "With sleep, visitors should use the door's address."
  }
  assert {
    condition = (
      azurerm_container_app.door[0].ingress[0].external_enabled &&
      [for r in azurerm_container_app.door[0].ingress[0].ip_security_restriction : r.ip_address_range] == ["203.0.113.0/24"] &&
      azurerm_container_app.door[0].template[0].min_replicas == 0 &&
      azurerm_container_app.door[0].template[0].container[0].image == "docker.io/library/nginx:1.30.9-alpine-slim"
    )
    error_message = "The door should be public, accept only allowed_ip_ranges, run the pinned nginx image and drop to no copies when unused."
  }
  assert {
    condition = (
      !azurerm_container_app.ui[0].ingress[0].external_enabled &&
      azurerm_container_app.ui[0].ingress[0].transport == "tcp" &&
      azurerm_container_app.ui[0].ingress[0].exposed_port == 8080 &&
      length(azurerm_container_app.ui[0].ingress[0].ip_security_restriction) == 0
    )
    error_message = "Behind the door, the ui should only be reachable inside the environment, over TCP."
  }
  assert {
    condition = (
      length([for e in azurerm_container_app.ui[0].template[0].container[0].env : e if e.name == "ORIGIN_SECRET"]) == 1 &&
      one([for e in azurerm_container_app.ui[0].template[0].container[0].env : e.value if e.name == "NGINX_REAL_IP_FROM"]) == "100.100.0.0/16,10.0.0.0/23"
    )
    error_message = "Behind the door, the ui should require the secret header and trust the door's subnet to report visitors' addresses."
  }
  assert {
    condition = (
      strcontains(base64decode(one([for e in azurerm_container_app.door[0].template[0].container[0].env : e.value if e.name == "NGINX_DOOR_CONF"])), "auth_request /door-awake;") &&
      strcontains(base64decode(one([for e in azurerm_container_app.door[0].template[0].container[0].env : e.value if e.name == "NGINX_DOOR_CONF"])), "proxy_set_header X-Origin-Secret \"$${DOOR_ORIGIN_SECRET}\";") &&
      strcontains(base64decode(one([for e in azurerm_container_app.door[0].template[0].container[0].env : e.value if e.name == "NGINX_DOOR_CONF"])), "proxy_pass_request_headers off;") &&
      one([for e in azurerm_container_app.door[0].template[0].container[0].env : e.secret_name if e.name == "DOOR_START_URL"]) == "wake-url"
    )
    error_message = "The door should check the api, add the secret header, send none of the visitor's headers to the wake Logic App, and keep its address in a secret."
  }
  assert {
    condition     = one([for c in local.health_checks : c.url if c.name == "ui"]) == "http://ui:8080/health"
    error_message = "The health check should reach the ui on its TCP port."
  }
}

run "sleep_stops_the_site_but_never_the_models_key" {
  command = plan

  variables {
    services_enabled         = true
    sleep_after_idle_minutes = 60
  }

  assert {
    condition = alltrue([for a in one(azurerm_role_definition.sleep[0].permissions).actions :
      !strcontains(a, "*") && !startswith(a, "Microsoft.CognitiveServices/") && (
        endswith(a, "/read") || endswith(a, "/stop/action") || endswith(a, "/deallocate/action") || a == "Microsoft.Resources/tags/write"
      )
    ])
    error_message = "The sleep job should only read, stop and set the sleep tag, and never touch the AI models."
  }
  assert {
    condition = (
      one(azurerm_container_app_job.sleep[0].schedule_trigger_config).cron_expression == "*/5 * * * *" &&
      one([for e in azurerm_container_app_job.sleep[0].template[0].container[0].env : e.value if e.name == "SLEEP_AFTER_MINUTES"]) == "60" &&
      toset(jsondecode(one([for e in azurerm_container_app_job.sleep[0].template[0].container[0].env : e.value if e.name == "SLEEP_APP_IDS"]))) == toset(values(local.sleeping_apps))
    )
    error_message = "The sleep job should check every 5 minutes, sleep after sleep_after_idle_minutes, and stop every app but the door."
  }
  assert {
    condition     = !contains(keys(local.sleeping_apps), "door") && length(local.sleeping_apps) == 4
    error_message = "The door must keep running so a visitor can wake the site."
  }
}

run "only_the_door_can_wake_the_site_and_only_from_sleep" {
  command = plan

  variables {
    services_enabled         = true
    sleep_after_idle_minutes = 60
  }

  assert {
    condition     = azurerm_logic_app_workflow.wake[0].access_control[0].trigger[0].allowed_caller_ip_address_range == toset(["198.51.100.7/32"])
    error_message = "Only the deployment's outbound address should be able to call the wake Logic App."
  }
  assert {
    condition = alltrue([for a in one(azurerm_role_definition.wake[0].permissions).actions :
      !strcontains(a, "*") && (endswith(a, "/read") || endswith(a, "/start/action") || a == "Microsoft.Resources/tags/write")
    ])
    error_message = "The wake Logic App should only read, start and set the sleep tag."
  }
  assert {
    condition = (
      jsondecode(azurerm_logic_app_action_custom.wake_decide[0].body).actions.if_asleep.expression.and[0].startsWith[1] == "asleep " &&
      length(keys(jsondecode(azurerm_logic_app_action_custom.wake_decide[0].body).else.actions)) == 1 &&
      contains(keys(jsondecode(azurerm_logic_app_action_custom.wake_decide[0].body).else.actions), "respond_unavailable")
    )
    error_message = "Only an asleep site should be started; any other state should get the not-available page."
  }
  assert {
    condition = (
      jsondecode(azurerm_logic_app_action_custom.wake_decide[0].body).actions.respond_starting.inputs == { statusCode = 503 } &&
      jsondecode(azurerm_logic_app_action_custom.wake_decide[0].body).else.actions.respond_unavailable.inputs == { statusCode = 409 } &&
      jsondecode(azurerm_logic_app_action_custom.wake_state_unreadable[0].body).inputs == { statusCode = 409 }
    )
    error_message = "The wake Logic App should answer with a status code only; the door serves the pages, so none of Azure's headers or text reach visitors."
  }
  assert {
    condition = (
      contains(keys(azurerm_logic_app_action_custom.stop), "mark_stopped") &&
      jsondecode(azurerm_logic_app_action_custom.stop["mark_stopped"].body).inputs.body.properties.tags["evidencelab-sleep"] == "stopped"
    )
    error_message = "The stop (budget or stop.sh) should mark the site stopped, so a visit can't undo it."
  }
  assert {
    condition = alltrue([for name, action in jsondecode(azurerm_logic_app_action_custom.wake_decide[0].body).actions.if_asleep.actions :
      !strcontains(jsonencode(action), "CognitiveServices")
    ])
    error_message = "Waking should never switch the AI models' key back on."
  }
}

run "sleep_quiets_the_alerts_that_a_sleeping_site_would_trip" {
  command = plan

  variables {
    services_enabled         = true
    sleep_after_idle_minutes = 60
  }

  assert {
    condition     = !contains(keys(azurerm_monitor_metric_alert.health), "qdrant-vm-down") && contains(keys(azurerm_monitor_metric_alert.health), "qdrant-memory")
    error_message = "With sleep, the Qdrant machine's down alert should be left out; its memory alert stays."
  }
  assert {
    condition = (
      one([for e in azurerm_container_app_job.health_check[0].template[0].container[0].env : e.value if e.name == "HEALTH_SLEEP_GROUP_ID"]) == azurerm_resource_group.main.id &&
      contains(azurerm_container_app_job.health_check[0].identity[0].identity_ids, azurerm_user_assigned_identity.health[0].id) &&
      tolist(one(azurerm_role_definition.sleep_state_reader[0].permissions).actions) == tolist(["Microsoft.Resources/tags/read"])
    )
    error_message = "The health check should read the sleep state with an identity that may only read tags."
  }
}

run "sleep_behind_waf_checks_front_doors_header_at_the_door" {
  command = plan

  variables {
    services_enabled         = true
    sleep_after_idle_minutes = 60
    waf_enabled              = true
  }

  assert {
    condition     = azurerm_cdn_frontdoor_origin.ui[0].host_name == "evidencelab.example-1234.eastus2.azurecontainerapps.io"
    error_message = "Front Door should send visitors to the door."
  }
  assert {
    condition = (
      strcontains(base64decode(one([for e in azurerm_container_app.door[0].template[0].container[0].env : e.value if e.name == "NGINX_DOOR_CONF"])), "return 403;") &&
      !strcontains(base64decode(one([for e in azurerm_container_app.door[0].template[0].container[0].env : e.value if e.name == "NGINX_DOOR_CONF"])), "proxy_set_header X-Origin-Secret")
    )
    error_message = "Behind Front Door, the door should refuse requests without Front Door's header and pass Front Door's on."
  }
}

run "a_sleep_time_under_15_minutes_is_refused" {
  command = plan

  variables {
    sleep_after_idle_minutes = 5
  }

  expect_failures = [var.sleep_after_idle_minutes]
}

run "qdrant_and_embedding_run_evidence_labs_builds_at_the_python_images_tag" {
  command = plan

  variables {
    evidencelab_version = "sha-1234567@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  }

  assert {
    condition     = local.qdrant_image == "docker.io/astrobagel/evidencelab-qdrant:sha-1234567"
    error_message = "Qdrant should run Evidence Lab's build with the Python image's tag, without its digest."
  }
  assert {
    condition     = local.embedding_image == "docker.io/astrobagel/evidencelab-embedding:sha-1234567"
    error_message = "The embedding server should run Evidence Lab's build with the Python image's tag."
  }
}
