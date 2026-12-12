# With waf_enabled: Azure Front Door (Standard) in front of the site, with a
# web application firewall (WAF) policy. Off by default. An organisation with
# a firewall of its own leaves this off and sets allowed_ip_ranges to that
# firewall's addresses instead.
#
# - Visitors use Front Door's address (the site_url output), on HTTPS.
# - Front Door Standard has no managed rule sets (Microsoft's ready-made rules
#   against common attacks); those need Front Door Premium. The WAF's custom
#   rules, which Standard includes at no extra charge, block in this order:
#   1. with allowed_ip_ranges, every other address
#   2. with waf_allowed_countries or waf_blocked_countries, by country
#   3. request methods the app doesn't use (waf_block_unused_methods)
#   4. paths scanners try that the app never serves (waf_block_probe_paths)
#   5. long query strings and headers (waf_max_query_string_bytes,
#      waf_max_header_bytes)
#   6. too many sign-in requests from one address in a minute
#      (waf_sign_in_rate_limit_per_minute)
#   7. too many requests from one address in a minute
#      (waf_rate_limit_per_minute)
#   Addresses are the ones Front Door sees (SocketAddr), not X-Forwarded-For,
#   which a visitor can set. Counts are kept per Front Door location.
# - Front Door adds a secret header to every request it passes on, and nginx
#   refuses requests without it, so nobody can reach the site around the WAF.
# - nginx trusts Front Door's address ranges to report each visitor's own
#   address, which the app's rate limits use.
# - Front Door ends a response after 240 seconds, so a single request (an
#   MCP stream, for example) can't last longer than that.
# - Front Door's request log and the WAF's log go to the deployment's Log
#   Analytics workspace, without the cookie, authorization or API key headers.

# Front Door exists from the first apply, so site_url (and the sign-in
# address made from it) doesn't change when the apps arrive.
locals {
  ui_fqdn = "ui.${azurerm_container_app_environment.main.default_domain}"

  # Methods the app uses: the web app, the API, CORS preflights, and MCP's
  # GET, POST and DELETE.
  waf_methods = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
  # Paths, before any query string, that scanners try and the app never
  # serves. Matched on the lowercased address. Front Door's log shows that as
  # the full address (https://host:443/path?query); the pattern works on that
  # or on the path alone.
  waf_probe_paths  = "^[^?]*(?:/(?:\\.env|\\.git|\\.aws|\\.ssh|\\.htaccess|\\.ds_store|wp-admin|wp-login|wp-content|wp-includes|phpmyadmin|cgi-bin|xmlrpc|server-status|actuator)|\\.(?:php|asp|aspx|jsp|cgi))(?:[/?.]|$)"
  waf_long_headers = var.waf_max_header_bytes > 0 ? ["Cookie", "User-Agent", "Referer"] : []
  # Geo-filtering: Microsoft advises allowing ZZ, addresses it can't place.
  waf_countries = length(var.waf_allowed_countries) > 0 ? {
    name = "allowedcountries", values = concat(var.waf_allowed_countries, ["ZZ"]), negate = true
    } : length(var.waf_blocked_countries) > 0 ? {
    name = "blockedcountries", values = var.waf_blocked_countries, negate = false
  } : null
  # The web app requires the secret header behind Front Door, and behind the
  # door (sleep.tf), so only they can reach it.
  origin_secret_on = var.waf_enabled || local.sleep_on
}

# Read while planning (it names the region from the settings, not from a
# resource still to be made), so a plan shows nginx's trusted ranges. They
# change from time to time: a deploy picks up the new ones.
data "azurerm_network_service_tags" "front_door" {
  count    = var.waf_enabled ? 1 : 0
  location = var.location
  service  = "AzureFrontDoor.Backend"
}

resource "random_password" "origin_secret" {
  count   = local.origin_secret_on ? 1 : 0
  length  = 48
  special = false
}

resource "azurerm_key_vault_secret" "origin_secret" {
  count        = local.origin_secret_on ? 1 : 0
  name         = "origin-secret"
  value        = random_password.origin_secret[0].result
  key_vault_id = azurerm_key_vault.main.id
  content_type = "Header Front Door or the door adds so nginx knows a request came through it"

  depends_on = [time_sleep.key_vault_roles]
}

resource "azurerm_cdn_frontdoor_profile" "main" {
  count                    = var.waf_enabled ? 1 : 0
  name                     = "${var.name}-front-door"
  resource_group_name      = azurerm_resource_group.main.name
  sku_name                 = "Standard_AzureFrontDoor"
  response_timeout_seconds = 240
  tags                     = local.tags
}

resource "azurerm_cdn_frontdoor_endpoint" "main" {
  count                    = var.waf_enabled ? 1 : 0
  name                     = "${var.name}-${random_string.suffix.result}"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.main[0].id
  tags                     = local.tags
}

# One origin, so no health probes: Front Door sends every request to it.
resource "azurerm_cdn_frontdoor_origin_group" "ui" {
  count                    = var.waf_enabled ? 1 : 0
  name                     = "ui"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.main[0].id
  session_affinity_enabled = false

  load_balancing {}
}

resource "azurerm_cdn_frontdoor_origin" "ui" {
  count                          = var.waf_enabled ? 1 : 0
  name                           = "ui"
  cdn_frontdoor_origin_group_id  = azurerm_cdn_frontdoor_origin_group.ui[0].id
  enabled                        = true
  host_name                      = local.public_fqdn
  origin_host_header             = local.public_fqdn
  https_port                     = 443
  certificate_name_check_enabled = true
  priority                       = 1
  weight                         = 1000
}

resource "azurerm_cdn_frontdoor_rule_set" "origin" {
  count                    = var.waf_enabled ? 1 : 0
  name                     = "origin"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.main[0].id
}

resource "azurerm_cdn_frontdoor_rule" "origin_secret" {
  count                     = var.waf_enabled ? 1 : 0
  name                      = "addsecret"
  cdn_frontdoor_rule_set_id = azurerm_cdn_frontdoor_rule_set.origin[0].id
  order                     = 1

  actions {
    modify_request_header {
      operator     = "Overwrite"
      header_name  = "X-Origin-Secret"
      header_value = random_password.origin_secret[0].result
    }
  }

  depends_on = [azurerm_cdn_frontdoor_origin.ui]
}

# Nothing is cached: every request reaches nginx.
resource "azurerm_cdn_frontdoor_route" "ui" {
  count                         = var.waf_enabled ? 1 : 0
  name                          = "ui"
  cdn_frontdoor_endpoint_id     = azurerm_cdn_frontdoor_endpoint.main[0].id
  cdn_frontdoor_origin_group_id = azurerm_cdn_frontdoor_origin_group.ui[0].id
  cdn_frontdoor_origin_ids      = [azurerm_cdn_frontdoor_origin.ui[0].id]
  cdn_frontdoor_rule_set_ids    = [azurerm_cdn_frontdoor_rule_set.origin[0].id]
  patterns_to_match             = ["/*"]
  supported_protocols           = ["Http", "Https"]
  https_redirect_enabled        = true
  forwarding_protocol           = "HttpsOnly"
  link_to_default_domain        = true
}

resource "azurerm_cdn_frontdoor_firewall_policy" "main" {
  count                      = var.waf_enabled ? 1 : 0
  name                       = "${local.compact_name}waf"
  resource_group_name        = azurerm_resource_group.main.name
  sku_name                   = "Standard_AzureFrontDoor"
  enabled                    = true
  mode                       = var.waf_mode
  request_body_check_enabled = true
  tags                       = local.tags

  dynamic "custom_rule" {
    for_each = length(var.allowed_ip_ranges) > 0 ? [1] : []
    content {
      name     = "allowedaddresses"
      priority = 1
      type     = "MatchRule"
      action   = "Block"

      match_condition {
        match_variable     = "SocketAddr"
        operator           = "IPMatch"
        negation_condition = true
        match_values       = var.allowed_ip_ranges
      }
    }
  }

  dynamic "custom_rule" {
    for_each = local.waf_countries == null ? [] : [local.waf_countries]
    content {
      name     = custom_rule.value.name
      priority = 2
      type     = "MatchRule"
      action   = "Block"

      match_condition {
        match_variable     = "SocketAddr"
        operator           = "GeoMatch"
        negation_condition = custom_rule.value.negate
        match_values       = custom_rule.value.values
      }
    }
  }

  dynamic "custom_rule" {
    for_each = var.waf_block_unused_methods ? [1] : []
    content {
      name     = "unusedmethods"
      priority = 3
      type     = "MatchRule"
      action   = "Block"

      match_condition {
        match_variable     = "RequestMethod"
        operator           = "Equal"
        negation_condition = true
        match_values       = local.waf_methods
      }
    }
  }

  dynamic "custom_rule" {
    for_each = var.waf_block_probe_paths ? [1] : []
    content {
      name     = "probepaths"
      priority = 4
      type     = "MatchRule"
      action   = "Block"

      match_condition {
        match_variable = "RequestUri"
        operator       = "RegEx"
        match_values   = [local.waf_probe_paths]
        transforms     = ["Lowercase"]
      }
    }
  }

  dynamic "custom_rule" {
    for_each = var.waf_max_query_string_bytes > 0 ? [1] : []
    content {
      name     = "longquerystring"
      priority = 5
      type     = "MatchRule"
      action   = "Block"

      match_condition {
        match_variable = "QueryString"
        operator       = "GreaterThan"
        match_values   = [tostring(var.waf_max_query_string_bytes)]
      }
    }
  }

  dynamic "custom_rule" {
    for_each = { for i, h in local.waf_long_headers : h => i }
    content {
      name     = "long${lower(replace(custom_rule.key, "-", ""))}"
      priority = 6 + custom_rule.value
      type     = "MatchRule"
      action   = "Block"

      match_condition {
        match_variable = "RequestHeader"
        selector       = custom_rule.key
        operator       = "GreaterThan"
        match_values   = [tostring(var.waf_max_header_bytes)]
      }
    }
  }

  dynamic "custom_rule" {
    for_each = var.waf_sign_in_rate_limit_per_minute > 0 ? [1] : []
    content {
      name                           = "signinratelimit"
      priority                       = 9
      type                           = "RateLimitRule"
      action                         = "Block"
      rate_limit_duration_in_minutes = 1
      rate_limit_threshold           = var.waf_sign_in_rate_limit_per_minute

      match_condition {
        match_variable = "RequestUri"
        operator       = "Contains"
        match_values   = ["/api/auth/"]
        transforms     = ["Lowercase"]
      }
    }
  }

  dynamic "custom_rule" {
    for_each = var.waf_rate_limit_per_minute > 0 ? [1] : []
    content {
      name                           = "ratelimit"
      priority                       = 10
      type                           = "RateLimitRule"
      action                         = "Block"
      rate_limit_duration_in_minutes = 1
      rate_limit_threshold           = var.waf_rate_limit_per_minute

      # Every address: the limit is counted for each one separately.
      match_condition {
        match_variable = "SocketAddr"
        operator       = "IPMatch"
        match_values   = ["0.0.0.0/0", "::/0"]
      }
    }
  }

  log_scrubbing {
    enabled = true
    dynamic "scrubbing_rule" {
      for_each = ["authorization", "cookie", "x-api-key"]
      content {
        match_variable = "RequestHeaderNames"
        operator       = "Equals"
        selector       = scrubbing_rule.value
      }
    }
  }
}

resource "azurerm_cdn_frontdoor_security_policy" "main" {
  count                    = var.waf_enabled ? 1 : 0
  name                     = "waf"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.main[0].id

  security_policies {
    firewall {
      cdn_frontdoor_firewall_policy_id = azurerm_cdn_frontdoor_firewall_policy.main[0].id

      association {
        patterns_to_match = ["/*"]
        domain {
          cdn_frontdoor_domain_id = azurerm_cdn_frontdoor_endpoint.main[0].id
        }
      }
    }
  }
}

resource "azurerm_monitor_diagnostic_setting" "front_door" {
  count                      = var.waf_enabled ? 1 : 0
  name                       = "security-logs"
  target_resource_id         = azurerm_cdn_frontdoor_profile.main[0].id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id

  enabled_log {
    category = "FrontDoorAccessLog"
  }
  enabled_log {
    category = "FrontDoorWebApplicationFirewallLog"
  }
}
