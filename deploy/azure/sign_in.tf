# Microsoft sign-in, when microsoft_sign_in is set.
#
# Terraform registers the site as an app in the deploying account's Microsoft
# Entra directory, with the site's own callback address, and makes the app's
# client secret. The secret goes into Key Vault with the other app secrets,
# and the client ID and tenant reach the api as settings, so nothing is
# registered or copied by hand.

locals {
  microsoft_sign_in_enabled = var.microsoft_sign_in != ""

  # Who can sign in, as Entra's sign-in audience and the tenant the api asks
  # Microsoft to sign people in through.
  microsoft_sign_in_audience = {
    organization      = "AzureADMyOrg"
    any_organization  = "AzureADMultipleOrgs"
    personal_and_work = "AzureADandPersonalMicrosoftAccount"
  }
  microsoft_sign_in_tenant = local.microsoft_sign_in_enabled ? {
    organization      = data.azuread_client_config.current[0].tenant_id
    any_organization  = "organizations"
    personal_and_work = "common"
  }[var.microsoft_sign_in] : ""

  microsoft_sign_in_environment = local.microsoft_sign_in_enabled ? {
    OAUTH_MICROSOFT_CLIENT_ID = azuread_application.sign_in[0].client_id
    OAUTH_MICROSOFT_TENANT_ID = local.microsoft_sign_in_tenant
  } : {}
  microsoft_sign_in_secret = local.microsoft_sign_in_enabled ? {
    OAUTH_MICROSOFT_CLIENT_SECRET = azuread_application_password.sign_in[0].value
  } : {}

  # Microsoft Graph, and its User.Read permission: the api reads the signed-in
  # person's name and email address.
  microsoft_graph_app_id    = "00000003-0000-0000-c000-000000000000"
  microsoft_graph_user_read = "e1fe6dd8-ba31-4d61-89e7-88639da4683d"
}

data "azuread_client_config" "current" {
  count = local.microsoft_sign_in_enabled ? 1 : 0
}

resource "azuread_application" "sign_in" {
  count            = local.microsoft_sign_in_enabled ? 1 : 0
  display_name     = "${var.name} Evidence Lab sign-in"
  sign_in_audience = local.microsoft_sign_in_audience[var.microsoft_sign_in]
  owners           = [data.azuread_client_config.current[0].object_id]

  web {
    redirect_uris = ["${local.site_url}/api/auth/microsoft/callback"]
  }

  # Personal Microsoft accounts only accept version 2 tokens.
  api {
    requested_access_token_version = 2
  }

  required_resource_access {
    resource_app_id = local.microsoft_graph_app_id
    resource_access {
      id   = local.microsoft_graph_user_read
      type = "Scope"
    }
  }
}

# A new secret replaces the old one at the first apply after
# microsoft_sign_in_secret_days have passed. Each secret lasts twice that long,
# so sign-in keeps working if the apply comes late.
resource "time_rotating" "sign_in" {
  count         = local.microsoft_sign_in_enabled ? 1 : 0
  rotation_days = var.microsoft_sign_in_secret_days
}

resource "azuread_application_password" "sign_in" {
  count          = local.microsoft_sign_in_enabled ? 1 : 0
  application_id = azuread_application.sign_in[0].id
  display_name   = "Evidence Lab site"
  end_date       = timeadd(time_rotating.sign_in[0].rfc3339, "${var.microsoft_sign_in_secret_days * 2 * 24}h")

  rotate_when_changed = {
    rotation = time_rotating.sign_in[0].id
  }
}
