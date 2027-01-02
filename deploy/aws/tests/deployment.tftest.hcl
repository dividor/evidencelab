# Plan-only tests with mocked providers: they check the template's choices
# without an AWS account. Run with: terraform test (in deploy/aws).

mock_provider "aws" {
  mock_data "aws_availability_zones" {
    defaults = {
      names = ["us-east-2a", "us-east-2b", "us-east-2c"]
    }
  }
  mock_data "aws_rds_engine_version" {
    defaults = {
      version_actual         = "17.9"
      parameter_group_family = "postgres17"
    }
  }
  mock_resource "aws_db_parameter_group" {
    # Known while planning, so tests can follow the group to the database.
    # Every computed value is set, so planning and applying agree.
    override_during = plan
    defaults = {
      id     = "evidencelab-20261129000000000000000001"
      name   = "evidencelab-20261129000000000000000001"
      arn    = "arn:aws:rds:us-east-2:123456789012:pg:evidencelab-20261129000000000000000001"
      region = "us-east-2"
    }
  }
  mock_data "aws_ssm_parameter" {
    defaults = {
      value = "ami-0123456789abcdef0"
    }
  }
  mock_data "aws_iam_policy_document" {
    defaults = {
      json = "{}"
    }
  }
  mock_resource "aws_secretsmanager_secret" {
    defaults = {
      arn = "arn:aws:secretsmanager:us-east-2:123456789012:secret:evidencelab-app"
    }
  }
  mock_resource "aws_iam_role" {
    # Known while planning, so tests can compare role ARNs. Every computed
    # value is set, so planning and applying agree when a run applies a role.
    override_during = plan
    defaults = {
      arn         = "arn:aws:iam::123456789012:role/evidencelab-ecs-execution"
      id          = "evidencelab-ecs-execution"
      name_prefix = ""
      create_date = "2026-11-20T00:00:00Z"
      unique_id   = "role-unique-id-for-tests"
    }
  }
  mock_resource "aws_lb" {
    defaults = {
      dns_name = "evidencelab-123.us-east-2.elb.amazonaws.com"
    }
  }
  mock_resource "aws_ecr_repository" {
    defaults = {
      repository_url = "123456789012.dkr.ecr.us-east-2.amazonaws.com/evidencelab/ui"
    }
  }
  mock_data "aws_ec2_managed_prefix_list" {
    defaults = {
      id = "pl-3b927c52"
    }
  }
  mock_resource "aws_s3_bucket" {
    # Known while planning, so tests can follow the bucket into the task.
    override_during = plan
    defaults = {
      bucket = "evidencelab-pipeline-files-20261120"
      arn    = "arn:aws:s3:::evidencelab-pipeline-files-20261120"
    }
  }
  mock_resource "aws_cloudfront_distribution" {
    # Known while planning, so tests can check the site address.
    override_during = plan
    defaults = {
      domain_name    = "d111111abcdef8.cloudfront.net"
      hosted_zone_id = "Z2FDTNDATAQYW2"
    }
  }
}

mock_provider "random" {}

mock_provider "http" {
  mock_data "http" {
    defaults = {
      response_body = "-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----\n"
    }
  }
}

# terraform test also reads deploy/aws/terraform.tfvars, so a deployment's own
# settings would leak into the tests. Every value a run below relies on is set
# here, and these take precedence over terraform.tfvars.
variables {
  evidencelab_version   = "1.6.5"
  config_json_path      = "tests/fixtures/minimal-config.json"
  region                = "us-east-2"
  domain_name           = ""
  route53_zone_id       = ""
  qdrant_url            = ""
  services_enabled      = false
  user_module           = "on_passive"
  anonymous_access      = false
  provider_secret_names = []
  api                   = { cpu = 2048, memory = 8192, count = 2 }

  cloudfront_enabled             = false
  cloudfront_price_class         = "PriceClass_100"
  cloudfront_origin_read_timeout = 60
  waf_allowed_ip_ranges          = []
  waf_rate_limit                 = 2000
  # null takes the template's default (the variable is not nullable), so the
  # runs check the default itself and terraform.tfvars cannot change it.
  waf_core_rules_to_count = null
  waf_count_only          = false

  pipeline_files_dir   = ""
  customize_assets_dir = ""

  backups_enabled       = true
  backup_schedule       = "cron(0 3 ? * SUN *)"
  backup_retention_days = 35

  transfer_retention_days = 30
  db_engine_version       = "17"
  restore_task            = { cpu = 1024, memory = 4096 }

  # null takes the default: the first Saturday of each quarter.
  db_credentials_rotation_schedule = null

  # null takes the defaults: no alerts, the Bedrock call log on for a year.
  alert_emails                    = null
  bedrock_alarms                  = null
  bedrock_call_log                = null
  bedrock_call_log_retention_days = null
  security_logs                   = null
  security_log_retention_days     = null
  bedrock_daily_stop              = null
  extra_environment               = {}

  # null takes the defaults (the variables are not nullable), so the runs check
  # the shipped database size, timeout and alarm levels, not a deployment's.
  db_instance_class                      = null
  db_idle_in_transaction_timeout_minutes = null
  db_alarm_free_memory_mb                = null
  db_alarm_swap_mb                       = null
  db_alarm_connections                   = null
  db_alarm_cpu_percent                   = null
  db_alarm_free_storage_gb               = null
  deletion_protection                    = null

  # null takes the defaults: with alert_emails, the health alerts are on.
  health_alerts             = null
  web_alert_server_errors   = null
  web_alert_slow_seconds    = null
  alert_cpu_percent         = null
  alert_memory_percent      = null
  qdrant_alert_disk_percent = null
  ai_alert_failures         = null
}

run "without_a_domain_serves_plain_http_on_the_load_balancer" {
  command = plan

  assert {
    condition     = aws_lb_listener.http.default_action[0].type == "forward"
    error_message = "Without a domain, port 80 should serve the site."
  }
  assert {
    condition     = length(aws_lb_listener.https) == 0 && length(aws_acm_certificate.site) == 0
    error_message = "Without a domain there should be no certificate or HTTPS listener."
  }
  assert {
    condition     = local.app_environment["AUTH_COOKIE_SECURE"] == "false"
    error_message = "Sign-in cookies cannot be Secure over plain HTTP."
  }
}

run "with_a_domain_serves_https_and_redirects_http" {
  command = plan

  variables {
    domain_name     = "evidencelab.example.org"
    route53_zone_id = "Z0123456789"
  }

  assert {
    condition     = aws_lb_listener.http.default_action[0].type == "redirect"
    error_message = "With a domain, port 80 should redirect to HTTPS."
  }
  assert {
    condition     = length(aws_lb_listener.https) == 1 && length(aws_route53_record.site) == 1
    error_message = "With a domain there should be an HTTPS listener and a DNS record."
  }
  assert {
    condition     = local.site_url == "https://evidencelab.example.org"
    error_message = "The site address should be the HTTPS domain."
  }
  assert {
    condition     = local.app_environment["OAUTH_CALLBACK_BASE_URL"] == "https://evidencelab.example.org/api"
    error_message = "Google and Microsoft sign-in should return visitors to the site's /api, not localhost."
  }
  assert {
    condition     = local.app_environment["AUTH_COOKIE_SECURE"] == "true"
    error_message = "Sign-in cookies should be Secure over HTTPS."
  }
}

run "without_a_qdrant_url_runs_qdrant_on_ec2" {
  command = plan

  assert {
    condition     = length(aws_instance.qdrant) == 1
    error_message = "Qdrant should run on EC2 when no URL is given."
  }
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

run "qdrant_and_embedding_images_can_be_chosen" {
  command = plan

  variables {
    qdrant_image    = "registry.example.org/qdrant:v1.19.2"
    embedding_image = "registry.example.org/embedding:1"
  }

  assert {
    condition     = local.qdrant_image == "registry.example.org/qdrant:v1.19.2"
    error_message = "qdrant_image should replace the default."
  }
  assert {
    condition     = local.embedding_image == "registry.example.org/embedding:1"
    error_message = "embedding_image should replace the default."
  }
}

run "with_a_qdrant_url_uses_it_and_creates_no_instance" {
  command = plan

  variables {
    qdrant_url = "https://cluster.us-east-2-0.aws.cloud.qdrant.io:6333"
  }

  assert {
    condition     = length(aws_instance.qdrant) == 0
    error_message = "No Qdrant instance should be created when a URL is given."
  }
  assert {
    condition     = local.app_environment["QDRANT_HOST"] == "https://cluster.us-east-2-0.aws.cloud.qdrant.io:6333"
    error_message = "The containers should use the given Qdrant URL."
  }
}

run "services_stay_at_zero_until_enabled" {
  command = plan

  assert {
    condition     = aws_ecs_service.backend["api"].desired_count == 0 && aws_ecs_service.ui.desired_count == 0
    error_message = "Services should not start before services_enabled is set."
  }
}

run "enabled_services_run_their_configured_copies" {
  command = plan

  variables {
    services_enabled = true
    api              = { cpu = 2048, memory = 8192, count = 3 }
  }

  assert {
    condition     = aws_ecs_service.backend["api"].desired_count == 3
    error_message = "The api should run the configured number of copies."
  }
  assert {
    condition     = aws_ecs_service.backend["embedding"].desired_count == 1
    error_message = "One embedding copy should always run."
  }
}

run "containers_get_the_load_balancer_settings" {
  command = plan

  assert {
    condition     = local.app_environment["PGSSLMODE"] == "verify-full"
    error_message = "Postgres connections should verify the server certificate."
  }
  assert {
    condition     = startswith(nonsensitive(local.app_secrets["RATELIMIT_STORAGE_URL"]), "rediss://")
    error_message = "Rate-limit counts should be shared through Redis over TLS."
  }
  assert {
    condition     = local.app_containers["api"].env["FORWARDED_ALLOW_IPS"] == "10.0.0.0/16"
    error_message = "The api should trust nginx in the VPC for the visitor's address."
  }
  assert {
    condition     = local.app_containers["mcp"].env["MCP_HOST"] == "0.0.0.0"
    error_message = "The mcp server has no default address, so the task must listen on all of them for ui to reach it."
  }
  assert {
    condition     = local.app_environment["EVIDENCELAB_CONFIG_GZ"] == base64gzip(file("tests/fixtures/minimal-config.json"))
    error_message = "config.json should travel compressed to the containers."
  }
}

run "sign_in_off_is_refused" {
  command = plan

  variables {
    user_module = "off"
  }

  expect_failures = [var.user_module]
}

run "provider_key_names_reach_the_containers_as_secrets" {
  command = plan

  variables {
    provider_secret_names = ["AZURE_FOUNDRY_KEY", "AZURE_FOUNDRY_ENDPOINT"]
  }

  assert {
    condition = alltrue([
      for n in ["AZURE_FOUNDRY_KEY", "AZURE_FOUNDRY_ENDPOINT", "API_SECRET_KEY", "POSTGRES_PASSWORD"] :
      contains([for s in local.app_secrets_refs : s.name], n)
    ])
    error_message = "Provider keys, app keys and the database password should all reach the containers as secrets."
  }
  assert {
    condition     = !contains(keys(local.app_environment), "AZURE_FOUNDRY_KEY")
    error_message = "Provider keys must not be plain container settings."
  }
}

run "the_database_password_changes_on_a_saturday_each_quarter_without_rotating_on_apply" {
  command = plan

  assert {
    condition     = aws_secretsmanager_secret_rotation.db_password.rotation_rules[0].schedule_expression == "cron(0 1 ? 1/3 SAT#1 *)"
    error_message = "RDS's own default changes the password every 7 days; the deployment's default is the first Saturday of each quarter."
  }
  assert {
    condition     = aws_secretsmanager_secret_rotation.db_password.rotation_rules[0].duration == "1h"
    error_message = "The password should change within an hour of the set time, not at any point that day."
  }
  assert {
    condition     = aws_secretsmanager_secret_rotation.db_password.rotate_immediately == false
    error_message = "Setting the schedule must not change the password at once, under running tasks."
  }
}

run "the_app_can_read_a_changed_database_password" {
  command = plan

  override_resource {
    target          = aws_eip.nat
    override_during = plan
    values          = { public_ip = "203.0.113.10" }
  }
  override_resource {
    target          = aws_db_instance.main
    override_during = plan
    values = {
      master_user_secret = [{ secret_arn = format("arn:aws:secretsmanager:us-east-2:%s:secret:rds!db-test", "123456789012") }]
    }
  }

  assert {
    condition = alltrue([
      for name in ["api", "mcp", "pipeline"] :
      local.app_containers[name].env["POSTGRES_PASSWORD_SECRET_ARN"] == aws_db_instance.main.master_user_secret[0].secret_arn
    ])
    error_message = "The containers that stay connected should know where the database password is kept."
  }
  assert {
    condition     = !contains(keys(local.app_containers["restore"].env), "POSTGRES_PASSWORD_SECRET_ARN")
    error_message = "The restore task runs as its own role, which may not read the password."
  }
  assert {
    condition     = aws_iam_role_policy.read_db_password.role == aws_iam_role.task.id
    error_message = "The role the containers run as should be allowed to read the password."
  }
  assert {
    condition = (
      length(data.aws_iam_policy_document.read_db_password.statement) == 1
      && tolist(data.aws_iam_policy_document.read_db_password.statement[0].actions) == tolist(["secretsmanager:GetSecretValue"])
      && tolist(data.aws_iam_policy_document.read_db_password.statement[0].resources) == tolist(["arn:aws:secretsmanager:us-east-2:123456789012:secret:rds!db-test"])
      && one(data.aws_iam_policy_document.read_db_password.statement[0].condition).variable == "aws:SourceIp"
      && tolist(one(data.aws_iam_policy_document.read_db_password.statement[0].condition).values) == tolist(["203.0.113.10/32"])
    )
    error_message = "It should read that one secret only, and only from the deployment's own network."
  }
}

run "a_database_password_change_restarts_the_api_and_mcp" {
  command = plan

  variables {
    alert_emails = ["ops@example.org"]
  }

  assert {
    condition = (
      local.db_password_changed_pattern.source == ["aws.secretsmanager"] &&
      local.db_password_changed_pattern.detail-type == ["Secret Label Updated"] &&
      local.db_password_changed_pattern.detail.labelUpdated == ["AWSCURRENT"]
    )
    error_message = "The restart should start on Secrets Manager's own event for a new current password, which needs no CloudTrail trail."
  }
  assert {
    condition = alltrue([
      for b in local.db_password_restart_definition.States.Restart.Branches :
      b.States[b.StartAt].Resource == "arn:aws:states:::aws-sdk:ecs:updateService" &&
      b.States[b.StartAt].Parameters.ForceNewDeployment == true
    ])
    error_message = "Each branch should force a new deployment of its service."
  }
  assert {
    condition = join(",", sort([
      for b in local.db_password_restart_definition.States.Restart.Branches :
      b.States[b.StartAt].Parameters.Service
    ])) == "api,mcp"
    error_message = "The api and mcp services hold the password from their start and must both restart."
  }
  assert {
    condition     = aws_cloudwatch_event_target.db_password_changed.role_arn == aws_iam_role.db_password_changed.arn
    error_message = "EventBridge needs its own role to start the restart."
  }
  assert {
    condition     = length(aws_cloudwatch_metric_alarm.db_password_restart_failed) == 1
    error_message = "A failed restart should email alert_emails: until it runs, new connections are refused."
  }
}

run "without_alert_emails_there_is_no_restart_alarm" {
  command = plan

  assert {
    condition     = length(aws_cloudwatch_metric_alarm.db_password_restart_failed) == 0
    error_message = "With no one to email there should be no alarm."
  }
}

run "db_credentials_rotation_schedule_is_a_setting" {
  command = plan

  variables {
    db_credentials_rotation_schedule = "cron(0 18 ? * SUN *)"
  }

  assert {
    condition     = aws_secretsmanager_secret_rotation.db_password.rotation_rules[0].schedule_expression == "cron(0 18 ? * SUN *)"
    error_message = "db_credentials_rotation_schedule should set when the password changes."
  }
}

run "a_db_credentials_rotation_schedule_that_is_not_cron_is_refused" {
  command = plan

  variables {
    db_credentials_rotation_schedule = "rate(90 days)"
  }

  expect_failures = [var.db_credentials_rotation_schedule]
}

run "a_db_credentials_rotation_schedule_off_the_hour_is_refused" {
  command = plan

  variables {
    db_credentials_rotation_schedule = "cron(30 1 ? * SAT *)"
  }

  expect_failures = [var.db_credentials_rotation_schedule]
}

run "anonymous_access_is_off_unless_asked_for" {
  command = plan

  assert {
    condition     = output.anonymous_access == false
    error_message = "The web app should not carry the API key unless anonymous_access is set."
  }
}

run "containers_can_call_bedrock_in_their_region" {
  command = plan

  variables {
    config_json_path = "tests/fixtures/bedrock-config.json"
  }

  assert {
    condition     = local.app_environment["AWS_REGION"] == "us-east-2"
    error_message = "The containers should be told the deployment's region."
  }
  assert {
    condition     = aws_ecs_task_definition.app["api"].task_role_arn == aws_iam_role.task.arn
    error_message = "The api should run as the task role that may call Bedrock."
  }
  assert {
    condition     = length(aws_iam_role_policy.bedrock) == 1 && aws_iam_role_policy.bedrock[0].role == aws_iam_role.task.id
    error_message = "The task role should get the Bedrock policy."
  }
}

run "only_the_bedrock_models_config_json_lists_may_be_called" {
  command = plan

  variables {
    config_json_path = "tests/fixtures/bedrock-config.json"
  }

  assert {
    condition = local.bedrock_model_ids == sort([
      "amazon.rerank-v1:0",
      "amazon.titan-embed-text-v2:0",
      "us.amazon.nova-2-lite-v1:0",
      "mistral.mistral-large-2402-v1:0",
    ])
    error_message = "The role should get exactly the config's Bedrock models, and nothing from other providers."
  }
  assert {
    condition     = local.bedrock_profile_arns == tolist(["arn:aws:bedrock:us-east-2:${data.aws_caller_identity.current.account_id}:inference-profile/us.amazon.nova-2-lite-v1:0"])
    error_message = "An inference profile should be allowed in the deployment's region only, where the app calls it."
  }
  assert {
    condition = local.bedrock_direct_model_arns == sort([
      "arn:aws:bedrock:us-west-2::foundation-model/amazon.rerank-v1:0",
      "arn:aws:bedrock:us-east-2::foundation-model/amazon.titan-embed-text-v2:0",
      "arn:aws:bedrock:us-east-2::foundation-model/mistral.mistral-large-2402-v1:0",
    ])
    error_message = "Models called directly should be allowed only in the region the app calls them in: chat and embedding models in the deployment's, rerank in its own."
  }
  assert {
    condition     = local.bedrock_routed_model_arns == tolist(["arn:aws:bedrock:*::foundation-model/amazon.nova-2-lite-v1:0"])
    error_message = "A profile's base model should be allowed in every region it may route to."
  }
}

run "the_bedrock_policy_works_only_from_the_nat_gateway_address" {
  command = plan

  variables {
    config_json_path = "tests/fixtures/bedrock-config.json"
  }

  # The NAT gateway's address, known while planning.
  override_resource {
    target          = aws_eip.nat
    override_during = plan
    values = {
      public_ip = "203.0.113.10"
    }
  }

  assert {
    condition = (
      data.aws_iam_policy_document.bedrock[0].statement[0].sid == "FromTheDeploymentOnly"
      && sort(tolist(data.aws_iam_policy_document.bedrock[0].statement[0].resources)) == sort(concat(local.bedrock_profile_arns, local.bedrock_direct_model_arns))
      && sort(tolist(data.aws_iam_policy_document.bedrock[0].statement[0].actions)) == tolist(["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"])
    )
    error_message = "The profiles and the models called directly should share one statement."
  }
  assert {
    condition = (
      length(data.aws_iam_policy_document.bedrock[0].statement[0].condition) == 1
      && one(data.aws_iam_policy_document.bedrock[0].statement[0].condition).test == "IpAddress"
      && one(data.aws_iam_policy_document.bedrock[0].statement[0].condition).variable == "aws:SourceIp"
      && tolist(one(data.aws_iam_policy_document.bedrock[0].statement[0].condition).values) == tolist(["203.0.113.10/32"])
    )
    error_message = "They should be allowed only from the NAT gateway's address, which every container's calls come from."
  }
}

run "base_models_behind_a_profile_are_allowed_only_through_it" {
  command = plan

  variables {
    config_json_path = "tests/fixtures/bedrock-config.json"
  }

  assert {
    condition = (
      data.aws_iam_policy_document.bedrock[0].statement[1].sid == "ThroughTheProfilesOnly"
      && tolist(data.aws_iam_policy_document.bedrock[0].statement[1].resources) == local.bedrock_routed_model_arns
      && one(data.aws_iam_policy_document.bedrock[0].statement[1].condition).test == "StringLike"
      && one(data.aws_iam_policy_document.bedrock[0].statement[1].condition).variable == "bedrock:InferenceProfileArn"
      && tolist(one(data.aws_iam_policy_document.bedrock[0].statement[1].condition).values) == local.bedrock_profile_arns
    )
    error_message = "A profile's base model should be callable only through one of the config's profiles, so it can't be called directly in a region nobody watches."
  }
}

run "a_config_without_a_profile_has_no_profile_statement" {
  command = plan

  variables {
    config_json_path = "tests/fixtures/bedrock-direct-config.json"
  }

  assert {
    condition     = length(data.aws_iam_policy_document.bedrock[0].statement) == 1 && length(local.bedrock_routed_model_arns) == 0
    error_message = "With no inference profile, only the address-limited statement should be made."
  }
}

run "a_config_without_bedrock_models_gets_no_bedrock_permission" {
  command = plan

  assert {
    condition     = length(local.bedrock_model_ids) == 0 && length(aws_iam_role_policy.bedrock) == 0
    error_message = "With no Bedrock model in config.json the task role should get no Bedrock permission."
  }
}

# --- Alerts -----------------------------------------------------------------

run "without_alert_emails_there_is_no_topic_and_no_alarm" {
  command = plan

  assert {
    condition     = length(aws_sns_topic.alerts) == 0 && length(aws_sns_topic_subscription.alerts) == 0 && length(aws_cloudwatch_metric_alarm.bedrock) == 0
    error_message = "By default no alert topic, subscription or alarm should be made."
  }
  assert {
    condition     = length(aws_cloudwatch_metric_alarm.database) == 0
    error_message = "With no one to email, the database should get no alarms."
  }
  assert {
    condition = (
      length(aws_cloudwatch_metric_alarm.health) == 0
      && length(aws_cloudwatch_event_rule.health) == 0
      && length(aws_cloudwatch_log_metric_filter.database_refused) == 0
      && length(aws_sns_topic_policy.alerts) == 0
      && length(aws_iam_role_policy.qdrant_send_metrics) == 0
    )
    error_message = "With no one to email, there should be no health alerts."
  }
}

# A deployment's 1 GB database ran out of memory and stopped accepting
# connections. The day before, CloudWatch showed 70 MB of free memory and 1 GB
# of swap: the default levels must have fired on those numbers.
run "database_alarms_watch_memory_connections_processor_and_disk_when_alerts_are_on" {
  command = plan

  variables {
    alert_emails = ["ops@example.org"]
  }

  assert {
    condition     = sort(keys(aws_cloudwatch_metric_alarm.database)) == sort(["low on memory", "using swap", "connections near the limit", "processor busy", "low on disk space"])
    error_message = "With alert_emails, the database should get alarms on memory, swap, connections, processor and disk."
  }
  assert {
    condition = alltrue([
      for a in values(aws_cloudwatch_metric_alarm.database) : (
        a.namespace == "AWS/RDS"
        && a.dimensions == tomap({ DBInstanceIdentifier = "evidencelab" })
        && a.statistic == "Average"
        && a.period == 60
        && a.evaluation_periods == a.datapoints_to_alarm
        && startswith(a.alarm_name, "evidencelab database ")
      )
    ])
    error_message = "Each database alarm should watch this deployment's RDS instance, minute by minute, and need every minute of its window."
  }
  assert {
    condition = (
      aws_cloudwatch_metric_alarm.database["low on memory"].metric_name == "FreeableMemory"
      && aws_cloudwatch_metric_alarm.database["low on memory"].comparison_operator == "LessThanThreshold"
      && aws_cloudwatch_metric_alarm.database["low on memory"].threshold == 512 * 1048576
      && aws_cloudwatch_metric_alarm.database["low on memory"].evaluation_periods == 15
      && aws_cloudwatch_metric_alarm.database["low on memory"].threshold > 70 * 1048576
    )
    error_message = "The memory alarm should fire after 15 minutes below 512 MB free, so 70 MB free would have set it off."
  }
  assert {
    condition = (
      aws_cloudwatch_metric_alarm.database["using swap"].metric_name == "SwapUsage"
      && aws_cloudwatch_metric_alarm.database["using swap"].comparison_operator == "GreaterThanThreshold"
      && aws_cloudwatch_metric_alarm.database["using swap"].threshold == 256 * 1048576
      && aws_cloudwatch_metric_alarm.database["using swap"].evaluation_periods == 15
      && aws_cloudwatch_metric_alarm.database["using swap"].threshold < 1024 * 1048576
    )
    error_message = "The swap alarm should fire after 15 minutes above 256 MB of swap, so 1 GB of swap would have set it off."
  }
  assert {
    condition = (
      aws_cloudwatch_metric_alarm.database["connections near the limit"].metric_name == "DatabaseConnections"
      && aws_cloudwatch_metric_alarm.database["connections near the limit"].comparison_operator == "GreaterThanThreshold"
      && aws_cloudwatch_metric_alarm.database["connections near the limit"].threshold == 150
      && aws_cloudwatch_metric_alarm.database["connections near the limit"].evaluation_periods == 5
    )
    error_message = "The connections alarm should fire after 5 minutes above 150 connections."
  }
  assert {
    condition = (
      aws_cloudwatch_metric_alarm.database["processor busy"].metric_name == "CPUUtilization"
      && aws_cloudwatch_metric_alarm.database["processor busy"].comparison_operator == "GreaterThanThreshold"
      && aws_cloudwatch_metric_alarm.database["processor busy"].threshold == 80
      && aws_cloudwatch_metric_alarm.database["low on disk space"].metric_name == "FreeStorageSpace"
      && aws_cloudwatch_metric_alarm.database["low on disk space"].comparison_operator == "LessThanThreshold"
      && aws_cloudwatch_metric_alarm.database["low on disk space"].threshold == 10 * 1073741824
    )
    error_message = "The database should email above 80% of its processor and below 10 GB of free disk."
  }
  assert {
    condition     = strcontains(aws_cloudwatch_metric_alarm.database["low on memory"].alarm_description, "db_alarm_free_memory_mb")
    error_message = "An alarm's email should name the setting that holds its level."
  }
}

run "database_alarm_levels_are_settings" {
  command = plan

  variables {
    alert_emails            = ["ops@example.org"]
    db_alarm_free_memory_mb = 1024
    db_alarm_swap_mb        = 128
    db_alarm_connections    = 400

    db_alarm_cpu_percent     = 95
    db_alarm_free_storage_gb = 25
  }

  assert {
    condition = (
      aws_cloudwatch_metric_alarm.database["low on memory"].threshold == 1024 * 1048576
      && aws_cloudwatch_metric_alarm.database["using swap"].threshold == 128 * 1048576
      && aws_cloudwatch_metric_alarm.database["connections near the limit"].threshold == 400
      && aws_cloudwatch_metric_alarm.database["processor busy"].threshold == 95
      && aws_cloudwatch_metric_alarm.database["low on disk space"].threshold == 25 * 1073741824
    )
    error_message = "The database alarm levels should come from the db_alarm settings."
  }
}

run "a_database_alarm_level_of_zero_is_refused" {
  command = plan

  variables {
    alert_emails         = ["ops@example.org"]
    db_alarm_connections = 0
  }

  expect_failures = [var.db_alarm_connections]
}

run "alert_emails_are_subscribed_to_a_topic_in_the_deployment_region" {
  command = plan

  variables {
    alert_emails = ["ops@example.org", "lead@example.org"]
  }

  assert {
    condition     = length(aws_sns_topic.alerts) == 1 && aws_sns_topic.alerts["us-east-2"].name == "evidencelab-alerts" && aws_sns_topic.alerts["us-east-2"].region == "us-east-2"
    error_message = "Alert addresses should get one topic, in the deployment's region."
  }
  assert {
    condition = (
      length(aws_sns_topic_subscription.alerts) == 2
      && alltrue([for s in values(aws_sns_topic_subscription.alerts) : s.protocol == "email" && s.region == "us-east-2"])
      && sort([for s in values(aws_sns_topic_subscription.alerts) : s.endpoint]) == tolist(["lead@example.org", "ops@example.org"])
    )
    error_message = "Each address should be subscribed by email."
  }
}

# --- Health alerts -----------------------------------------------------------

# Every part is watched on its own, because the containers can run and the pages
# can open while the database refuses new connections and nobody can sign in.
run "health_alerts_watch_every_part_of_a_running_site" {
  command = plan

  variables {
    alert_emails     = ["ops@example.org"]
    services_enabled = true
  }

  assert {
    condition = sort(keys(aws_cloudwatch_metric_alarm.health)) == sort([
      "api not running", "api processor busy", "api low on memory",
      "mcp not running", "mcp processor busy", "mcp low on memory",
      "ui not running", "ui processor busy", "ui low on memory",
      "embedding not running", "embedding processor busy", "embedding low on memory",
      "web app not answering",
      "database refusing connections",
      "Redis processor busy", "Redis low on memory",
      "Qdrant server down", "Qdrant server processor busy", "Qdrant server low on memory", "Qdrant server low on disk space",
    ])
    error_message = "Every service, the load balancer, the database's refusals, Redis and the Qdrant server should be watched."
  }
  assert {
    condition     = alltrue([for k, a in aws_cloudwatch_metric_alarm.health : a.alarm_name == "evidencelab ${k}" && a.datapoints_to_alarm == a.evaluation_periods && startswith(a.alarm_description, "Evidence Lab deployment evidencelab: ")])
    error_message = "Each alarm should be named after the deployment and what is wrong, and need its whole window."
  }
  assert {
    condition = (
      aws_cloudwatch_metric_alarm.health["api not running"].namespace == "AWS/ECS"
      && aws_cloudwatch_metric_alarm.health["api not running"].statistic == "SampleCount"
      && aws_cloudwatch_metric_alarm.health["api not running"].dimensions == tomap({ ClusterName = "evidencelab", ServiceName = "api" })
      && aws_cloudwatch_metric_alarm.health["api not running"].treat_missing_data == "breaching"
      && aws_cloudwatch_metric_alarm.health["Qdrant server down"].treat_missing_data == "breaching"
    )
    error_message = "A stopped service or server sends no readings at all, so missing readings must set the alarm off."
  }
  assert {
    condition = (
      aws_cloudwatch_metric_alarm.health["api low on memory"].threshold == 85
      && aws_cloudwatch_metric_alarm.health["api processor busy"].threshold == 85
      && aws_cloudwatch_metric_alarm.health["Qdrant server low on disk space"].threshold == 80
    )
    error_message = "The default levels should be 85% of processor and memory, and 80% of the Qdrant server's disk."
  }
  assert {
    condition     = strcontains(aws_cloudwatch_metric_alarm.health["api low on memory"].alarm_description, "alert_memory_percent") && strcontains(aws_cloudwatch_metric_alarm.health["Qdrant server low on disk space"].alarm_description, "qdrant_alert_disk_percent")
    error_message = "An alarm's email should name the setting that holds its level."
  }
}

run "the_site_is_checked_from_outside_by_the_pages_that_test_the_database" {
  command = plan

  variables {
    alert_emails       = ["ops@example.org"]
    services_enabled   = true
    cloudfront_enabled = true
  }

  assert {
    condition = (
      aws_route53_health_check.outside["site"].resource_path == "/api/health/ready"
      && aws_route53_health_check.outside["MCP server"].resource_path == "/mcp/health/ready"
      && alltrue([for c in aws_route53_health_check.outside : c.type == "HTTPS" && c.port == 443 && c.fqdn == "d111111abcdef8.cloudfront.net"])
    )
    error_message = "Route 53 should ask the site's own HTTPS address for the pages that reach the database and search, not /health, which answers while they are down."
  }
  assert {
    condition = alltrue([
      for k, a in aws_cloudwatch_metric_alarm.outside :
      a.region == "us-east-1" && a.metric_name == "HealthCheckStatus" && a.statistic == "Minimum" && a.threshold == 1
      && a.comparison_operator == "LessThanThreshold" && a.evaluation_periods == 3 && a.alarm_name == "evidencelab ${k} down"
    ])
    error_message = "Route 53's readings are only in us-east-1, so its alarms must be there too."
  }
  assert {
    condition     = sort(keys(aws_sns_topic.alerts)) == tolist(["us-east-1", "us-east-2"]) && length(aws_sns_topic_subscription.alerts) == 2
    error_message = "An alarm can only email through a topic in its own region, so us-east-1 needs one."
  }
}

run "without_a_domain_or_cloudfront_the_outside_check_uses_plain_http" {
  command = plan

  override_resource {
    target          = aws_lb.main
    override_during = plan
    values = {
      arn        = "arn:aws:elasticloadbalancing:us-east-2:123456789012:loadbalancer/app/evidencelab/123"
      arn_suffix = "app/evidencelab/123"
      dns_name   = "evidencelab-123.us-east-2.elb.amazonaws.com"
    }
  }

  variables {
    alert_emails     = ["ops@example.org"]
    services_enabled = true
  }

  assert {
    condition     = aws_route53_health_check.outside["site"].type == "HTTP" && aws_route53_health_check.outside["site"].port == 80 && aws_route53_health_check.outside["site"].fqdn == "evidencelab-123.us-east-2.elb.amazonaws.com"
    error_message = "A test deployment has only the load balancer's plain HTTP address."
  }
}

run "behind_an_allow_list_there_is_no_outside_check" {
  command = plan

  variables {
    alert_emails          = ["ops@example.org"]
    services_enabled      = true
    cloudfront_enabled    = true
    waf_allowed_ip_ranges = ["203.0.113.0/24"]
  }

  assert {
    condition     = length(aws_route53_health_check.outside) == 0 && length(aws_cloudwatch_metric_alarm.outside) == 0
    error_message = "The firewall refuses Route 53's checkers too, so an outside check would always say the site is down."
  }
  assert {
    condition     = contains(keys(aws_cloudwatch_metric_alarm.health), "web app not answering") && length(aws_cloudwatch_metric_alarm.server_errors) == 1
    error_message = "The alarms inside AWS should still watch the site."
  }
}

run "before_the_services_start_nothing_reports_them_as_down" {
  command = plan

  variables {
    alert_emails = ["ops@example.org"]
  }

  assert {
    condition = (
      length(aws_route53_health_check.outside) == 0
      && length([for k in keys(aws_cloudwatch_metric_alarm.health) : k if strcontains(k, "not running") || strcontains(k, "not answering")]) == 0
      && length(aws_cloudwatch_metric_alarm.server_errors) == 0
    )
    error_message = "A new deployment's first apply runs no services yet, so nobody should be told they are down."
  }
}

run "server_errors_and_slow_answers_email" {
  command = plan

  variables {
    alert_emails     = ["ops@example.org"]
    services_enabled = true
  }

  assert {
    condition = (
      aws_cloudwatch_metric_alarm.server_errors[0].threshold == 5
      && aws_cloudwatch_metric_alarm.server_errors[0].comparison_operator == "GreaterThanOrEqualToThreshold"
      && toset(flatten([for q in aws_cloudwatch_metric_alarm.server_errors[0].metric_query : [for m in q.metric : "${m.metric_name} ${m.period}"]])) == toset(["HTTPCode_Target_5XX_Count 300", "HTTPCode_ELB_5XX_Count 300"])
    )
    error_message = "Errors from the site and from a load balancer with nobody to ask should count together, over 5 minutes."
  }
  assert {
    condition = (
      aws_cloudwatch_metric_alarm.slow[0].threshold == 5
      && contains(flatten([for q in aws_cloudwatch_metric_alarm.slow[0].metric_query : [for m in q.metric : "${m.metric_name} ${m.stat}"]]), "TargetResponseTime p99")
    )
    error_message = "The slowness alarm should look at the slowest 1 in 100 requests."
  }
}

run "failed_bedrock_calls_email_when_the_app_uses_bedrock" {
  command = plan

  variables {
    alert_emails     = ["ops@example.org"]
    config_json_path = "tests/fixtures/bedrock-config.json"
  }

  assert {
    condition = (
      aws_cloudwatch_metric_alarm.ai_failures[0].threshold == 10
      && toset(flatten([for q in aws_cloudwatch_metric_alarm.ai_failures[0].metric_query : [for m in q.metric : m.metric_name]])) == toset(["InvocationClientErrors", "InvocationServerErrors", "InvocationThrottles"])
    )
    error_message = "Refused, failed and throttled model calls should count together."
  }
}

run "without_bedrock_there_is_no_alarm_on_its_calls" {
  command = plan

  variables {
    alert_emails = ["ops@example.org"]
  }

  assert {
    condition     = length(aws_cloudwatch_metric_alarm.ai_failures) == 0
    error_message = "A deployment without Bedrock models has no Bedrock calls to watch."
  }
}

run "refused_database_connections_are_read_from_the_logs" {
  command = plan

  variables {
    alert_emails = ["ops@example.org"]
  }

  assert {
    condition = (
      sort([for f in values(aws_cloudwatch_log_metric_filter.database_refused) : f.log_group_name]) == tolist(["/ecs/evidencelab/api", "/ecs/evidencelab/mcp", "/ecs/evidencelab/pipeline"])
      && alltrue([for f in values(aws_cloudwatch_log_metric_filter.database_refused) : strcontains(f.pattern, "\"password authentication failed\"")])
    )
    error_message = "A password the database refuses should be counted in each log that could show it."
  }
  assert {
    condition = (
      aws_cloudwatch_metric_alarm.health["database refusing connections"].namespace == one(values(aws_cloudwatch_log_metric_filter.database_refused)[0].metric_transformation).namespace
      && aws_cloudwatch_metric_alarm.health["database refusing connections"].metric_name == one(values(aws_cloudwatch_log_metric_filter.database_refused)[0].metric_transformation).name
      && aws_cloudwatch_metric_alarm.health["database refusing connections"].threshold == 0
    )
    error_message = "One refused connection should be enough."
  }
}

run "crashes_failed_deploys_database_events_and_failed_backups_email" {
  command = plan

  variables {
    alert_emails = ["ops@example.org"]
  }

  assert {
    condition     = sort(keys(aws_cloudwatch_event_rule.health)) == tolist(["backup-failed", "container-stopped", "database-event", "deployment-failed"])
    error_message = "Each kind of failure AWS reports as an event should have a rule."
  }
  assert {
    condition     = alltrue([for k, t in aws_cloudwatch_event_target.health : t.rule == "evidencelab-${k}" && startswith(one(t.input_transformer).input_template, "\"Evidence Lab evidencelab") && !strcontains(one(t.input_transformer).input_template, "\\u003c")])
    error_message = "The email should be a readable sentence, with placeholders EventBridge can fill in."
  }
  assert {
    condition = alltrue(flatten([
      for k, t in aws_cloudwatch_event_target.health : [
        for name in flatten(regexall("<([a-z]+)>", one(t.input_transformer).input_template)) :
        contains(keys(one(t.input_transformer).input_paths), name)
      ]
    ]))
    error_message = "Every placeholder in an email should have a value to fill it."
  }
  assert {
    condition = (
      toset(one(data.aws_iam_policy_document.alerts_topic[0].statement).actions) == toset(["sns:Publish"])
      && toset(one(one(data.aws_iam_policy_document.alerts_topic[0].statement).principals).identifiers) == toset(["cloudwatch.amazonaws.com", "events.amazonaws.com"])
      && one(one(data.aws_iam_policy_document.alerts_topic[0].statement).condition).variable == "aws:SourceAccount"
    )
    error_message = "Only this account's alarms and events may publish to the topic. Without the alarms in the policy, no alarm could email."
  }
}

run "without_backups_there_is_no_backup_rule" {
  command = plan

  variables {
    alert_emails    = ["ops@example.org"]
    backups_enabled = false
  }

  assert {
    condition     = !contains(keys(aws_cloudwatch_event_rule.health), "backup-failed")
    error_message = "With backups off there is nothing to fail."
  }
}

run "the_qdrant_server_sends_its_memory_and_disk_readings" {
  command = plan
  # A state of its own: the runs above apply mocked resources to theirs.
  state_key = "network_keys"

  override_resource {
    target          = aws_secretsmanager_secret.qdrant
    override_during = plan
    values          = { arn = "arn:aws:secretsmanager:us-east-2:123456789012:secret:evidencelab/qdrant-AbCdEf" }
  }

  variables {
    alert_emails = ["ops@example.org"]
  }

  assert {
    condition = (
      strcontains(aws_instance.qdrant[0].user_data, "dnf install -y amazon-cloudwatch-agent")
      && strcontains(aws_instance.qdrant[0].user_data, "$${aws:InstanceId}")
      && length(split("docker run -d --name qdrant", split("dnf install -y amazon-cloudwatch-agent", aws_instance.qdrant[0].user_data)[0])) == 2
    )
    error_message = "The agent should be installed after Qdrant has started, so a failed install can't stop search."
  }
  assert {
    condition = (
      jsondecode(local.qdrant_agent_config).metrics.namespace == aws_cloudwatch_metric_alarm.health["Qdrant server low on memory"].namespace
      && aws_cloudwatch_metric_alarm.health["Qdrant server low on memory"].metric_name == "mem_used_percent"
      && aws_cloudwatch_metric_alarm.health["Qdrant server low on disk space"].metric_name == "disk_used_percent"
      && length(aws_cloudwatch_metric_alarm.health["Qdrant server low on memory"].insufficient_data_actions) == 1
    )
    error_message = "The alarms should read what the agent sends, and say when it stops sending."
  }
  assert {
    condition = (
      data.aws_iam_policy_document.qdrant_send_metrics[0].statement[0].actions == toset(["cloudwatch:PutMetricData"])
      && one(data.aws_iam_policy_document.qdrant_send_metrics[0].statement[0].condition).variable == "cloudwatch:namespace"
      && one(data.aws_iam_policy_document.qdrant_send_metrics[0].statement[0].condition).values == tolist(["EvidenceLab/evidencelab"])
    )
    error_message = "The Qdrant server may send readings to this deployment's namespace and no other."
  }
}

run "with_a_qdrant_url_there_is_no_qdrant_server_to_watch" {
  command = plan

  variables {
    alert_emails = ["ops@example.org"]
    qdrant_url   = "https://cluster.us-east-2-0.aws.cloud.qdrant.io:6333"
  }

  assert {
    condition     = length([for k in keys(aws_cloudwatch_metric_alarm.health) : k if startswith(k, "Qdrant")]) == 0
    error_message = "Qdrant Cloud watches its own servers."
  }
}

run "a_certificate_aws_cannot_renew_emails" {
  command = plan

  variables {
    alert_emails       = ["ops@example.org"]
    cloudfront_enabled = true
    domain_name        = "evidencelab.example.org"
    route53_zone_id    = "Z0123456789"
  }

  assert {
    condition     = aws_cloudwatch_metric_alarm.certificate[0].region == "us-east-1" && aws_cloudwatch_metric_alarm.certificate[0].threshold == 30 && contains(keys(aws_sns_topic.alerts), "us-east-1")
    error_message = "CloudFront's certificate is in us-east-1, so its alarm and topic are too."
  }
}

run "health_alert_levels_are_settings" {
  command = plan

  variables {
    alert_emails              = ["ops@example.org"]
    services_enabled          = true
    config_json_path          = "tests/fixtures/bedrock-config.json"
    web_alert_server_errors   = 20
    web_alert_slow_seconds    = 12
    alert_cpu_percent         = 70
    alert_memory_percent      = 75
    qdrant_alert_disk_percent = 60
    ai_alert_failures         = 50
  }

  assert {
    condition = (
      aws_cloudwatch_metric_alarm.server_errors[0].threshold == 20
      && aws_cloudwatch_metric_alarm.slow[0].threshold == 12
      && aws_cloudwatch_metric_alarm.health["mcp processor busy"].threshold == 70
      && aws_cloudwatch_metric_alarm.health["Redis low on memory"].threshold == 75
      && aws_cloudwatch_metric_alarm.health["Qdrant server low on disk space"].threshold == 60
      && aws_cloudwatch_metric_alarm.ai_failures[0].threshold == 50
    )
    error_message = "Each level should come from its setting."
  }
}

run "health_alerts_can_be_turned_off" {
  command = plan

  variables {
    alert_emails     = ["ops@example.org"]
    services_enabled = true
    health_alerts    = false
  }

  assert {
    condition = (
      length(aws_cloudwatch_metric_alarm.health) == 0
      && length(aws_route53_health_check.outside) == 0
      && length(aws_cloudwatch_event_rule.health) == 0
      && length(aws_cloudwatch_metric_alarm.database) == 5
    )
    error_message = "health_alerts = false should leave only the Bedrock and database alarms."
  }
}

run "a_processor_level_of_100_percent_is_refused" {
  command = plan

  variables {
    alert_emails      = ["ops@example.org"]
    alert_cpu_percent = 100
  }

  expect_failures = [var.alert_cpu_percent]
}

run "bedrock_alarms_watch_each_model_and_level_in_its_region" {
  command = plan

  variables {
    alert_emails = ["ops@example.org"]
    bedrock_alarms = {
      "us.amazon.nova-2-lite-v1:0" = { input_tokens_per_hour = 2000000, output_tokens_per_hour = 300000 }
      "amazon.rerank-v1:0"         = { region = "us-west-2", invocations_per_hour = 5000 }
    }
  }

  assert {
    condition     = sort(keys(aws_sns_topic.alerts)) == tolist(["us-east-2", "us-west-2"])
    error_message = "An alarm in another region should get a topic there too."
  }
  assert {
    condition     = length(aws_sns_topic_subscription.alerts) == 2
    error_message = "The address should be subscribed to the topic in each region."
  }
  assert {
    condition = sort(keys(aws_cloudwatch_metric_alarm.bedrock)) == sort([
      "us.amazon.nova-2-lite-v1:0 input tokens",
      "us.amazon.nova-2-lite-v1:0 output tokens",
      "amazon.rerank-v1:0 requests",
    ])
    error_message = "There should be one alarm per model and level set, and none for levels left out."
  }
  assert {
    condition = (
      aws_cloudwatch_metric_alarm.bedrock["us.amazon.nova-2-lite-v1:0 output tokens"].metric_name == "OutputTokenCount"
      && aws_cloudwatch_metric_alarm.bedrock["us.amazon.nova-2-lite-v1:0 output tokens"].namespace == "AWS/Bedrock"
      && aws_cloudwatch_metric_alarm.bedrock["us.amazon.nova-2-lite-v1:0 output tokens"].dimensions == tomap({ ModelId = "us.amazon.nova-2-lite-v1:0" })
      && aws_cloudwatch_metric_alarm.bedrock["us.amazon.nova-2-lite-v1:0 output tokens"].statistic == "Sum"
      && aws_cloudwatch_metric_alarm.bedrock["us.amazon.nova-2-lite-v1:0 output tokens"].period == 3600
      && aws_cloudwatch_metric_alarm.bedrock["us.amazon.nova-2-lite-v1:0 output tokens"].threshold == 300000
      && aws_cloudwatch_metric_alarm.bedrock["us.amazon.nova-2-lite-v1:0 output tokens"].region == "us-east-2"
    )
    error_message = "A token alarm should sum the model's output tokens over an hour against its level, in the deployment's region."
  }
  assert {
    condition = (
      aws_cloudwatch_metric_alarm.bedrock["amazon.rerank-v1:0 requests"].metric_name == "Invocations"
      && aws_cloudwatch_metric_alarm.bedrock["amazon.rerank-v1:0 requests"].region == "us-west-2"
      && aws_cloudwatch_metric_alarm.bedrock["amazon.rerank-v1:0 requests"].treat_missing_data == "notBreaching"
    )
    error_message = "A requests alarm should count invocations in the model's own region, and quiet hours should be normal."
  }
}

run "the_daily_ai_limit_emails_when_it_is_reached" {
  command = plan

  variables {
    alert_emails      = ["ops@example.org"]
    extra_environment = { AI_DAILY_COST_LIMIT_USD = "25" }
  }

  assert {
    condition = (
      sort(keys(aws_cloudwatch_log_metric_filter.ai_daily_limit)) == tolist(["api", "mcp"])
      && aws_cloudwatch_log_metric_filter.ai_daily_limit["api"].log_group_name == "/ecs/evidencelab/api"
      && aws_cloudwatch_log_metric_filter.ai_daily_limit["mcp"].log_group_name == "/ecs/evidencelab/mcp"
      && aws_cloudwatch_log_metric_filter.ai_daily_limit["api"].pattern == "\"AI daily limit reached\""
    )
    error_message = "The api and mcp logs should be watched for the line the daily AI limit writes."
  }
  assert {
    condition = (
      length(aws_cloudwatch_metric_alarm.ai_daily_limit) == 1
      && aws_cloudwatch_metric_alarm.ai_daily_limit[0].metric_name == "AiDailyLimitReached"
      && aws_cloudwatch_metric_alarm.ai_daily_limit[0].namespace == "EvidenceLab/evidencelab"
      && aws_cloudwatch_metric_alarm.ai_daily_limit[0].threshold == 0
    )
    error_message = "One alarm should fire on the first such line."
  }
}

run "without_a_daily_ai_limit_there_is_no_limit_alarm" {
  command = plan

  variables {
    alert_emails = ["ops@example.org"]
  }

  assert {
    condition     = length(aws_cloudwatch_log_metric_filter.ai_daily_limit) == 0 && length(aws_cloudwatch_metric_alarm.ai_daily_limit) == 0
    error_message = "No limit set, so nothing to watch for."
  }
}

run "a_daily_ai_limit_without_alert_emails_has_no_alarm" {
  command = plan

  variables {
    extra_environment = { AI_DAILY_COST_LIMIT_USD = "25" }
  }

  assert {
    condition     = length(aws_cloudwatch_metric_alarm.ai_daily_limit) == 0
    error_message = "With no one to tell, no alarm should be made; the limit itself still applies."
  }
}

run "bedrock_alarms_without_alert_emails_are_refused" {
  command = plan

  variables {
    bedrock_alarms = { "amazon.titan-embed-text-v2:0" = { input_tokens_per_hour = 1000 } }
  }

  expect_failures = [var.bedrock_alarms]
}

run "a_bedrock_alarm_without_a_level_is_refused" {
  command = plan

  variables {
    alert_emails   = ["ops@example.org"]
    bedrock_alarms = { "amazon.titan-embed-text-v2:0" = { region = "us-west-2" } }
  }

  expect_failures = [var.bedrock_alarms]
}

run "an_alert_email_that_is_not_an_address_is_refused" {
  command = plan

  variables {
    alert_emails = ["ops-team"]
  }

  expect_failures = [var.alert_emails]
}

# --- CloudFront and AWS WAF --------------------------------------------------

# --- Bedrock call log -------------------------------------------------------

run "the_bedrock_call_log_is_on_in_each_region_the_app_calls_without_text" {
  command = plan

  variables {
    config_json_path = "tests/fixtures/bedrock-config.json"
  }

  assert {
    condition     = sort(keys(aws_bedrock_model_invocation_logging_configuration.this)) == tolist(["us-east-2", "us-west-2"])
    error_message = "The call log should be on in the deployment's region and in the rerank model's."
  }
  assert {
    condition = alltrue([
      for r, c in aws_bedrock_model_invocation_logging_configuration.this : (
        c.region == r
        && c.logging_config[0].text_data_delivery_enabled == false
        && c.logging_config[0].image_data_delivery_enabled == false
        && c.logging_config[0].embedding_data_delivery_enabled == false
        && c.logging_config[0].video_data_delivery_enabled == false
        && c.logging_config[0].cloudwatch_config[0].log_group_name == "/aws/bedrock/evidencelab/model-invocations"
      )
    ])
    error_message = "Each region's log should hold who called which model and its token counts, never the text, images, embeddings or video."
  }
  assert {
    condition     = alltrue([for g in aws_cloudwatch_log_group.bedrock_calls : g.retention_in_days == 365])
    error_message = "By default the call log should be kept for a year."
  }
  assert {
    condition = (
      one(one(data.aws_iam_policy_document.bedrock_logging_assume[0].statement).principals).identifiers == toset(["bedrock.amazonaws.com"])
      && length(one(data.aws_iam_policy_document.bedrock_logging_assume[0].statement).condition) == 2
    )
    error_message = "Only Bedrock, for this account, should be able to write the log."
  }
}

run "the_bedrock_call_log_can_be_turned_off" {
  command = plan

  variables {
    config_json_path = "tests/fixtures/bedrock-config.json"
    bedrock_call_log = false
  }

  assert {
    condition     = length(aws_bedrock_model_invocation_logging_configuration.this) == 0 && length(aws_iam_role.bedrock_logging) == 0
    error_message = "With the call log off nothing should be made."
  }
}

run "a_config_without_bedrock_models_has_no_call_log" {
  command = plan

  assert {
    condition     = length(aws_bedrock_model_invocation_logging_configuration.this) == 0 && length(aws_cloudwatch_log_group.bedrock_calls) == 0
    error_message = "With no Bedrock model there is nothing to log."
  }
}

run "a_call_log_retention_cloudwatch_does_not_offer_is_refused" {
  command = plan

  variables {
    bedrock_call_log_retention_days = 10
  }

  expect_failures = [var.bedrock_call_log_retention_days]
}

run "without_cloudfront_the_load_balancer_is_public_and_no_cloudfront_is_made" {
  command = plan

  assert {
    condition     = aws_lb.main.internal == false && aws_vpc_security_group_ingress_rule.alb_http.cidr_ipv4 == "0.0.0.0/0"
    error_message = "Without CloudFront the load balancer should be the public entry point."
  }
  assert {
    condition     = length(aws_cloudfront_distribution.site) == 0 && length(aws_wafv2_web_acl.site) == 0 && length(aws_cloudfront_vpc_origin.alb) == 0
    error_message = "Without CloudFront there should be no distribution, VPC origin or web ACL."
  }
}

run "without_cloudfront_the_load_balancer_adds_the_visitors_address" {
  command = plan

  assert {
    condition     = aws_lb.main.xff_header_processing_mode == "append"
    error_message = "Without CloudFront the load balancer should add the address that connected to it to X-Forwarded-For."
  }
}

run "with_cloudfront_the_visitors_address_is_the_one_cloudfront_adds" {
  command = plan

  variables {
    cloudfront_enabled = true
  }

  assert {
    condition     = aws_lb.main.xff_header_processing_mode == "preserve"
    error_message = "Behind CloudFront the load balancer should pass X-Forwarded-For on unchanged, so its last entry is the visitor's address CloudFront added, not CloudFront's own."
  }
  assert {
    condition     = one([for e in local.ui_environment : e.value if e.name == "NGINX_REAL_IP_FROM"]) == "10.0.0.0/16"
    error_message = "nginx should trust X-Forwarded-For only from the load balancer in the VPC."
  }
  assert {
    condition     = local.app_containers["api"].env["FORWARDED_ALLOW_IPS"] == "10.0.0.0/16"
    error_message = "The api should trust X-Forwarded-For only from nginx in the VPC."
  }
}

run "with_cloudfront_only_cloudfront_reaches_the_load_balancer" {
  command = plan

  variables {
    cloudfront_enabled = true
  }

  assert {
    condition     = aws_lb.main.internal == true
    error_message = "With CloudFront the load balancer should have no internet address."
  }
  assert {
    condition     = aws_vpc_security_group_ingress_rule.alb_http.prefix_list_id == "pl-3b927c52" && aws_vpc_security_group_ingress_rule.alb_http.cidr_ipv4 == null
    error_message = "The load balancer should accept only CloudFront's origin-facing servers."
  }
  assert {
    condition     = length(aws_lb_listener.https) == 0 && length(aws_vpc_security_group_ingress_rule.alb_https) == 0
    error_message = "CloudFront serves HTTPS; the load balancer should not."
  }
  assert {
    condition     = one(one(aws_cloudfront_distribution.site[0].origin).vpc_origin_config).origin_read_timeout == 60
    error_message = "CloudFront should reach the load balancer through the VPC origin, waiting cloudfront_origin_read_timeout seconds."
  }
}

run "with_cloudfront_the_site_is_https_on_its_cloudfront_address" {
  command = plan

  variables {
    cloudfront_enabled = true
  }

  assert {
    condition     = local.site_url == "https://d111111abcdef8.cloudfront.net"
    error_message = "Without a domain the site address should be CloudFront's own HTTPS address."
  }
  assert {
    condition     = local.app_environment["AUTH_COOKIE_SECURE"] == "true" && local.app_environment["OAUTH_CALLBACK_BASE_URL"] == "https://d111111abcdef8.cloudfront.net/api"
    error_message = "Sign-in cookies should be Secure, and sign-in should return visitors to CloudFront's address."
  }
  assert {
    condition     = local.app_environment["CORS_ALLOWED_ORIGINS"] == "https://d111111abcdef8.cloudfront.net"
    error_message = "The api should accept browser requests from the CloudFront address."
  }
  assert {
    condition     = one(aws_cloudfront_distribution.site[0].default_cache_behavior).viewer_protocol_policy == "redirect-to-https" && one(aws_cloudfront_distribution.site[0].viewer_certificate).cloudfront_default_certificate == true
    error_message = "CloudFront should redirect HTTP to HTTPS on its own certificate."
  }
  assert {
    condition     = one(aws_cloudfront_distribution.site[0].default_cache_behavior).compress == false
    error_message = "Streamed answers should pass through uncompressed, as they are written."
  }
  assert {
    condition     = [for b in aws_cloudfront_distribution.site[0].ordered_cache_behavior : b.path_pattern] == ["/assets/*"] && one(aws_cloudfront_distribution.site[0].ordered_cache_behavior).compress == true && one(aws_cloudfront_distribution.site[0].ordered_cache_behavior).cache_policy_id == data.aws_cloudfront_cache_policy.optimized[0].id
    error_message = "CloudFront should cache and compress the web app's built files, which Vite writes to /assets/."
  }
}

run "with_cloudfront_and_a_domain_the_certificate_is_in_us_east_1" {
  command = plan

  variables {
    cloudfront_enabled = true
    domain_name        = "evidencelab.example.org"
    route53_zone_id    = "Z0123456789"
  }

  assert {
    condition     = length(aws_acm_certificate.cloudfront) == 1 && aws_acm_certificate.cloudfront[0].region == "us-east-1" && length(aws_acm_certificate.site) == 0
    error_message = "CloudFront's certificate must be in us-east-1, and the load balancer needs none."
  }
  assert {
    condition     = local.site_url == "https://evidencelab.example.org" && aws_cloudfront_distribution.site[0].aliases == toset(["evidencelab.example.org"])
    error_message = "CloudFront should serve the domain."
  }
  assert {
    condition     = one(aws_route53_record.site[0].alias).name == "d111111abcdef8.cloudfront.net" && length(aws_route53_record.site_ipv6) == 1
    error_message = "The domain should point at CloudFront, over IPv4 and IPv6."
  }
}

run "with_a_domain_outside_route53_the_first_apply_only_requests_the_certificate" {
  command = plan

  variables {
    cloudfront_enabled = true
    domain_name        = "evidencelab.example.org"
    route53_zone_id    = ""
  }

  assert {
    condition     = length(aws_acm_certificate.cloudfront) == 1 && length(aws_acm_certificate_validation.cloudfront) == 0
    error_message = "The certificate should be requested without waiting for its validation records."
  }
  assert {
    condition     = length(aws_route53_record.certificate_validation) == 0 && length(aws_route53_record.site) == 0 && length(aws_route53_record.site_ipv6) == 0
    error_message = "Without a Route 53 zone Terraform should make no DNS records."
  }
  assert {
    condition     = local.site_url == "https://d111111abcdef8.cloudfront.net" && length(aws_cloudfront_distribution.site[0].aliases) == 0 && one(aws_cloudfront_distribution.site[0].viewer_certificate).cloudfront_default_certificate == true
    error_message = "Until the certificate is issued the site should stay on CloudFront's own address and certificate."
  }
  assert {
    condition     = output.domain_dns_record == null
    error_message = "The domain should not be pointed at the site before CloudFront serves it."
  }
}

run "with_a_domain_outside_route53_a_validated_certificate_puts_the_domain_on_cloudfront" {
  command = plan

  variables {
    cloudfront_enabled           = true
    domain_name                  = "evidencelab.example.org"
    route53_zone_id              = ""
    domain_certificate_validated = true
  }

  assert {
    condition     = length(aws_acm_certificate_validation.cloudfront) == 1 && length(aws_route53_record.site) == 0
    error_message = "The certificate should be checked as issued, and no Route 53 record made."
  }
  assert {
    condition     = local.site_url == "https://evidencelab.example.org" && aws_cloudfront_distribution.site[0].aliases == toset(["evidencelab.example.org"])
    error_message = "CloudFront should serve the domain."
  }
  assert {
    condition     = output.domain_dns_record == { name = "evidencelab.example.org", type = "CNAME", value = "d111111abcdef8.cloudfront.net" }
    error_message = "The output should give the CNAME that points the domain at CloudFront."
  }
}

run "without_cloudfront_a_domain_outside_route53_stays_on_http_until_its_certificate_is_validated" {
  command = plan

  variables {
    domain_name     = "evidencelab.example.org"
    route53_zone_id = ""
  }

  override_resource {
    target          = aws_lb.main
    override_during = plan
    values = {
      arn        = "arn:aws:elasticloadbalancing:us-east-2:123456789012:loadbalancer/app/evidencelab/0123456789abcdef"
      arn_suffix = "app/evidencelab/0123456789abcdef"
      dns_name   = "evidencelab-123.us-east-2.elb.amazonaws.com"
    }
  }

  assert {
    condition     = length(aws_acm_certificate.site) == 1 && length(aws_acm_certificate_validation.site) == 0
    error_message = "The load balancer's certificate should be requested without waiting for its validation records."
  }
  assert {
    condition     = length(aws_lb_listener.https) == 0 && length(aws_vpc_security_group_ingress_rule.alb_https) == 0 && aws_lb_listener.http.default_action[0].type == "forward"
    error_message = "Until the certificate is issued port 80 should serve the site, with no HTTPS listener."
  }
  assert {
    condition     = length(aws_route53_record.certificate_validation) == 0 && length(aws_route53_record.site) == 0
    error_message = "Without a Route 53 zone Terraform should make no DNS records."
  }
  assert {
    condition     = local.site_url == "http://evidencelab-123.us-east-2.elb.amazonaws.com" && local.app_environment["AUTH_COOKIE_SECURE"] == "false"
    error_message = "Until the certificate is issued the site should stay on the load balancer's own address."
  }
  assert {
    condition     = output.domain_dns_record == null
    error_message = "The domain should not be pointed at the load balancer before it serves HTTPS."
  }
}

run "without_cloudfront_a_validated_certificate_puts_the_domain_on_the_load_balancer" {
  command = plan

  variables {
    domain_name                  = "evidencelab.example.org"
    route53_zone_id              = ""
    domain_certificate_validated = true
  }

  override_resource {
    target          = aws_lb.main
    override_during = plan
    values = {
      arn        = "arn:aws:elasticloadbalancing:us-east-2:123456789012:loadbalancer/app/evidencelab/0123456789abcdef"
      arn_suffix = "app/evidencelab/0123456789abcdef"
      dns_name   = "evidencelab-123.us-east-2.elb.amazonaws.com"
    }
  }

  assert {
    condition     = length(aws_acm_certificate_validation.site) == 1 && length(aws_lb_listener.https) == 1 && aws_lb_listener.http.default_action[0].type == "redirect"
    error_message = "The load balancer should serve HTTPS with the issued certificate and redirect HTTP to it."
  }
  assert {
    condition     = length(aws_route53_record.site) == 0
    error_message = "Without a Route 53 zone Terraform should make no DNS record."
  }
  assert {
    condition     = local.site_url == "https://evidencelab.example.org" && local.app_environment["OAUTH_CALLBACK_BASE_URL"] == "https://evidencelab.example.org/api"
    error_message = "The site address, and sign-in's return address, should be the HTTPS domain."
  }
  assert {
    condition     = output.domain_dns_record == { name = "evidencelab.example.org", type = "CNAME", value = "evidencelab-123.us-east-2.elb.amazonaws.com" }
    error_message = "The output should give the CNAME that points the domain at the load balancer."
  }
}

run "with_cloudfront_the_waf_blocks_and_counts_only_the_core_body_and_query_string_size_rules" {
  command = plan

  variables {
    cloudfront_enabled = true
  }

  assert {
    condition     = aws_wafv2_web_acl.site[0].scope == "CLOUDFRONT" && aws_wafv2_web_acl.site[0].region == "us-east-1"
    error_message = "CloudFront web ACLs must be in us-east-1."
  }
  assert {
    condition = toset([for r in aws_wafv2_web_acl.site[0].rule : r.name]) == toset([
      "rate-limit-per-ip",
      "AWSManagedRulesAmazonIpReputationList",
      "AWSManagedRulesKnownBadInputsRuleSet",
      "AWSManagedRulesCommonRuleSet",
    ])
    error_message = "The web ACL should have the rate limit and the three AWS managed rule groups, and no allow list."
  }
  assert {
    condition = alltrue([
      for r in aws_wafv2_web_acl.site[0].rule :
      length(one(r.override_action).none) == 1 if r.name != "rate-limit-per-ip"
    ])
    error_message = "The managed rule groups should block what they match."
  }
  assert {
    condition = [
      for o in one(one(one([for r in aws_wafv2_web_acl.site[0].rule : r if r.name == "AWSManagedRulesCommonRuleSet"]).statement).managed_rule_group_statement).rule_action_override : o.name
    ] == ["SizeRestrictions_BODY", "SizeRestrictions_QUERYSTRING"]
    error_message = "By default only the core rules that block bodies over 8 KB and query strings over 2,048 bytes (Microsoft sign-in's reply) should count instead of block."
  }
  assert {
    condition = alltrue([
      for o in one(one(one([for r in aws_wafv2_web_acl.site[0].rule : r if r.name == "AWSManagedRulesCommonRuleSet"]).statement).managed_rule_group_statement).rule_action_override :
      length(one(o.action_to_use).count) == 1 && length(one(o.action_to_use).block) == 0
    ])
    error_message = "Each overridden core rule should count, not block."
  }
  assert {
    condition     = one(one(one([for r in aws_wafv2_web_acl.site[0].rule : r if r.name == "rate-limit-per-ip"]).statement).rate_based_statement).limit == 2000
    error_message = "The rate limit should be waf_rate_limit requests per address."
  }
  assert {
    condition     = length(aws_wafv2_ip_set.allowed) == 0
    error_message = "No allow list should be made unless waf_allowed_ip_ranges is set."
  }
  assert {
    condition     = output.waf_allow_list_blocks == false
    error_message = "Without an allow list, check-site.sh should fetch the site over the internet."
  }
}

run "waf_allowed_ip_ranges_block_every_other_address" {
  command = plan

  variables {
    cloudfront_enabled    = true
    waf_allowed_ip_ranges = ["203.0.113.0/24", "2001:db8::/32"]
  }

  assert {
    condition     = aws_wafv2_ip_set.allowed["IPV4"].addresses == toset(["203.0.113.0/24"]) && aws_wafv2_ip_set.allowed["IPV6"].addresses == toset(["2001:db8::/32"])
    error_message = "The ranges should be split into an IPv4 and an IPv6 set."
  }
  assert {
    condition = alltrue([
      for r in aws_wafv2_web_acl.site[0].rule :
      r.priority == 0 && length(one(r.action).block) == 1 if r.name == "allowed-ip-ranges"
    ]) && contains([for r in aws_wafv2_web_acl.site[0].rule : r.name], "allowed-ip-ranges")
    error_message = "The allow list should run first and block everything outside the ranges."
  }
  assert {
    condition     = output.waf_allow_list_blocks == true
    error_message = "With a blocking allow list, check-site.sh should check the site through AWS."
  }
}

run "waf_allow_list_in_count_only_mode_does_not_block" {
  command = plan

  variables {
    cloudfront_enabled    = true
    waf_allowed_ip_ranges = ["203.0.113.0/24"]
    waf_count_only        = true
  }

  assert {
    condition     = output.waf_allow_list_blocks == false
    error_message = "A count-only allow list blocks nobody, so check-site.sh can fetch the site."
  }
}

run "waf_count_only_counts_every_rule" {
  command = plan

  variables {
    cloudfront_enabled    = true
    waf_count_only        = true
    waf_allowed_ip_ranges = ["203.0.113.0/24"]
  }

  assert {
    condition = alltrue([
      for r in aws_wafv2_web_acl.site[0].rule :
      (length(r.action) == 1 ? length(one(r.action).count) == 1 && length(one(r.action).block) == 0 : length(one(r.override_action).count) == 1 && length(one(r.override_action).none) == 0)
    ])
    error_message = "In count mode no rule should block."
  }
}

run "waf_rate_limit_zero_turns_the_rate_rule_off" {
  command = plan

  variables {
    cloudfront_enabled = true
    waf_rate_limit     = 0
  }

  assert {
    condition     = !contains([for r in aws_wafv2_web_acl.site[0].rule : r.name], "rate-limit-per-ip")
    error_message = "waf_rate_limit = 0 should remove the rate limit."
  }
}

run "an_unknown_price_class_is_refused" {
  command = plan

  variables {
    cloudfront_price_class = "PriceClass_Cheapest"
  }

  expect_failures = [var.cloudfront_price_class]
}

run "an_allowed_range_that_is_not_cidr_is_refused" {
  command = plan

  variables {
    waf_allowed_ip_ranges = ["203.0.113.7"]
  }

  expect_failures = [var.waf_allowed_ip_ranges]
}

run "an_origin_read_timeout_out_of_range_is_refused" {
  command = plan

  variables {
    cloudfront_origin_read_timeout = 0
  }

  expect_failures = [var.cloudfront_origin_read_timeout]
}

run "a_rate_limit_below_the_waf_minimum_is_refused" {
  command = plan

  variables {
    waf_rate_limit = 5
  }

  expect_failures = [var.waf_rate_limit]
}

# --- Your own pipeline files and branding -------------------------------------

run "without_pipeline_files_nothing_is_shipped" {
  command = plan

  assert {
    condition = (
      length(aws_s3_bucket.pipeline_files) == 0 &&
      length(aws_s3_object.pipeline_files) == 0 &&
      length(aws_iam_role_policy.pipeline_files) == 0
    )
    error_message = "With no pipeline_files_dir there should be no bucket, files or permission."
  }
  assert {
    condition = (
      !local.app_containers["pipeline"].fetch_pipeline_files &&
      !contains(keys(local.app_containers["pipeline"].env), "PIPELINE_FILES_BUCKET")
    )
    error_message = "With no pipeline_files_dir the pipeline task should start as before."
  }
}

run "pipeline_files_are_uploaded_and_copied_into_the_pipeline_task" {
  command = plan

  variables {
    pipeline_files_dir = "tests/fixtures/pipeline-files"
  }

  assert {
    condition     = toset(keys(aws_s3_object.pipeline_files)) == toset(["downloader.py", "sub/list.csv"])
    error_message = "Every file in the folder, sub-folders included, should be uploaded."
  }
  assert {
    condition     = aws_s3_object.pipeline_files["sub/list.csv"].key == "files/sub/list.csv"
    error_message = "Files should keep their place in the folder, under files/."
  }
  assert {
    condition     = aws_s3_bucket.pipeline_files[0].force_destroy
    error_message = "Teardown should delete the files with the bucket."
  }
  assert {
    condition = (
      aws_s3_bucket_public_access_block.pipeline_files[0].block_public_acls &&
      aws_s3_bucket_public_access_block.pipeline_files[0].block_public_policy &&
      aws_s3_bucket_public_access_block.pipeline_files[0].ignore_public_acls &&
      aws_s3_bucket_public_access_block.pipeline_files[0].restrict_public_buckets
    )
    error_message = "The pipeline files bucket must never be public."
  }
  assert {
    condition = (
      local.app_containers["pipeline"].fetch_pipeline_files &&
      local.app_containers["pipeline"].env["PIPELINE_FILES_BUCKET"] == aws_s3_bucket.pipeline_files[0].bucket
    )
    error_message = "The pipeline task should be told the bucket and copy its files before running."
  }
  assert {
    condition = alltrue([
      for c in ["api", "mcp", "migrate"] :
      !local.app_containers[c].fetch_pipeline_files && !contains(keys(local.app_containers[c].env), "PIPELINE_FILES_BUCKET")
    ])
    error_message = "Only the pipeline task should copy the pipeline files."
  }
  assert {
    condition     = strcontains(local.fetch_pipeline_files, "\"/app/custom\"") && strcontains(local.fetch_pipeline_files, "Prefix=\"files/\"")
    error_message = "The pipeline task should copy the bucket's files/ to /app/custom."
  }
  assert {
    condition = (
      toset(data.aws_iam_policy_document.pipeline_files[0].statement[1].actions) == toset(["s3:GetObject"]) &&
      toset(data.aws_iam_policy_document.pipeline_files[0].statement[1].resources) == toset(["arn:aws:s3:::evidencelab-pipeline-files-20261120/files/*"])
    )
    error_message = "The task role should only read the files, and only under files/."
  }
  assert {
    condition = (
      toset(data.aws_iam_policy_document.pipeline_files[0].statement[0].actions) == toset(["s3:ListBucket"]) &&
      toset(one(data.aws_iam_policy_document.pipeline_files[0].statement[0].condition).values) == toset(["files/*"])
    )
    error_message = "The task role should only list the files/ prefix."
  }
}

run "a_pipeline_files_folder_without_files_is_refused" {
  command = plan

  variables {
    pipeline_files_dir = "tests/fixtures/no-such-folder"
  }

  expect_failures = [var.pipeline_files_dir]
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

run "scheduled_backups_cover_postgres_the_documents_and_qdrant" {
  command = plan

  # Known while planning, so the test can check what the backups cover.
  override_resource {
    target          = aws_efs_file_system.data
    override_during = plan
    values = {
      arn = "arn:aws:elasticfilesystem:us-east-2:123456789012:file-system/fs-0123456789abcdef0"
    }
  }
  override_resource {
    target          = aws_instance.qdrant[0]
    override_during = plan
    values = {
      arn = "arn:aws:ec2:us-east-2:123456789012:instance/i-0123456789abcdef0"
    }
  }

  # The database's ARN is unknown while planning; the file share's and
  # Qdrant's are fixed above, so the list's length and their places show
  # what is backed up.
  assert {
    condition     = length(local.backup_resources) == 3
    error_message = "The backups should cover Postgres, the EFS documents and Qdrant's instance."
  }
  assert {
    condition     = local.backup_resources[1] == "arn:aws:elasticfilesystem:us-east-2:123456789012:file-system/fs-0123456789abcdef0"
    error_message = "The backups should cover the EFS file share."
  }
  assert {
    condition     = local.backup_resources[2] == "arn:aws:ec2:us-east-2:123456789012:instance/i-0123456789abcdef0"
    error_message = "The backups should cover Qdrant's instance."
  }
  assert {
    condition     = length(aws_backup_selection.main) == 1
    error_message = "One backup selection should hold the backed-up resources."
  }
  assert {
    condition     = aws_backup_vault.main[0].force_destroy
    error_message = "Removing the deployment should be able to delete its backup vault."
  }
}

run "with_a_qdrant_url_backups_cover_postgres_and_the_documents_only" {
  command = plan

  override_resource {
    target          = aws_efs_file_system.data
    override_during = plan
    values = {
      arn = "arn:aws:elasticfilesystem:us-east-2:123456789012:file-system/fs-0123456789abcdef0"
    }
  }

  variables {
    qdrant_url = "https://cluster.us-east-2-0.aws.cloud.qdrant.io:6333"
  }

  assert {
    condition     = length(local.backup_resources) == 2
    error_message = "With Qdrant Cloud there is no Qdrant instance to back up."
  }
}

run "backup_schedule_and_retention_are_settings" {
  command = plan

  variables {
    backup_schedule       = "cron(30 1 * * ? *)"
    backup_retention_days = 14
  }

  assert {
    condition     = one(aws_backup_plan.main[0].rule).schedule == "cron(30 1 * * ? *)"
    error_message = "backup_schedule should set when backups run."
  }
  assert {
    condition     = one(one(aws_backup_plan.main[0].rule).lifecycle).delete_after == 14
    error_message = "backup_retention_days should set how long backups are kept."
  }
}

run "backups_can_be_turned_off" {
  command = plan

  variables {
    backups_enabled = false
  }

  assert {
    condition     = length(aws_backup_vault.main) == 0 && length(aws_backup_plan.main) == 0 && length(aws_backup_selection.main) == 0 && length(aws_iam_role.backup) == 0
    error_message = "backups_enabled = false should create no backup vault, plan, selection or role."
  }
}

run "a_backup_schedule_that_is_not_cron_is_refused" {
  command = plan

  variables {
    backup_schedule = "weekly"
  }

  expect_failures = [var.backup_schedule]
}

run "the_transfer_bucket_is_private_https_only_and_deletes_uploads" {
  command = plan

  assert {
    condition = alltrue([
      aws_s3_bucket_public_access_block.transfer.block_public_acls,
      aws_s3_bucket_public_access_block.transfer.block_public_policy,
      aws_s3_bucket_public_access_block.transfer.ignore_public_acls,
      aws_s3_bucket_public_access_block.transfer.restrict_public_buckets,
    ])
    error_message = "The transfer bucket must block every kind of public access."
  }
  assert {
    condition     = one(one(aws_s3_bucket_lifecycle_configuration.transfer.rule).expiration).days == 30
    error_message = "Uploads should be deleted after transfer_retention_days."
  }
  assert {
    condition = anytrue([
      for st in data.aws_iam_policy_document.transfer_bucket.statement :
      st.effect == "Deny" && anytrue([for c in st.condition : c.variable == "aws:SecureTransport" && toset(c.values) == toset(["false"])])
    ])
    error_message = "The transfer bucket should refuse requests that don't use HTTPS."
  }
}

run "only_the_restore_task_can_read_the_transfer_bucket" {
  command = plan

  # The mocks give every role the same ARN; give the restore role its own.
  override_resource {
    target          = aws_iam_role.restore
    override_during = plan
    values = {
      arn = "arn:aws:iam::123456789012:role/evidencelab-ecs-restore"
    }
  }

  assert {
    condition     = aws_ecs_task_definition.app["restore"].task_role_arn == "arn:aws:iam::123456789012:role/evidencelab-ecs-restore"
    error_message = "The restore task should run as its own role."
  }
  assert {
    condition = alltrue([
      for name in ["api", "mcp", "migrate", "pipeline"] :
      aws_ecs_task_definition.app[name].task_role_arn != "arn:aws:iam::123456789012:role/evidencelab-ecs-restore"
    ])
    error_message = "No other task should run as the restore role."
  }
  assert {
    condition = [for st in data.aws_iam_policy_document.restore.statement : st.actions] == [
      toset(["s3:ListBucket"]), toset(["s3:GetObject"]), toset(["s3:PutObject", "s3:AbortMultipartUpload"]),
    ]
    error_message = "The restore role should list and read the transfer bucket, and write nothing but dumps."
  }
  assert {
    condition = alltrue([
      for r in data.aws_iam_policy_document.restore.statement[2].resources : endswith(r, "/dumps/*")
    ])
    error_message = "The restore role may write only under dumps/ in the transfer bucket."
  }
  assert {
    condition = alltrue([
      for name in ["api", "mcp", "migrate", "pipeline"] :
      !contains(keys(local.app_containers[name].env), "TRANSFER_BUCKET")
    ]) && contains(keys(local.app_containers["restore"].env), "TRANSFER_BUCKET")
    error_message = "Only the restore task should be told the transfer bucket's name."
  }
}

run "transfer_retention_days_is_a_setting" {
  command = plan

  variables {
    transfer_retention_days = 7
  }

  assert {
    condition     = one(one(aws_s3_bucket_lifecycle_configuration.transfer.rule).expiration).days == 7
    error_message = "transfer_retention_days should set when uploads are deleted."
  }
}

run "a_transfer_retention_below_one_day_is_refused" {
  command = plan

  variables {
    transfer_retention_days = 0
  }

  expect_failures = [var.transfer_retention_days]
}

run "postgres_is_created_on_the_chosen_major_version" {
  command = plan

  assert {
    condition     = data.aws_rds_engine_version.postgres.version == "17"
    error_message = "A new database should use db_engine_version, 17 by default."
  }
}

run "db_engine_version_is_a_setting" {
  command = plan

  variables {
    db_engine_version = "16"
  }

  assert {
    condition     = data.aws_rds_engine_version.postgres.version == "16"
    error_message = "db_engine_version should choose the major version of a new database."
  }
}

run "a_db_engine_version_with_a_minor_version_is_refused" {
  command = plan

  variables {
    db_engine_version = "17.9"
  }

  expect_failures = [var.db_engine_version]
}

# --- Protection against deletion -------------------------------------------
run "without_deletion_protection_teardown_deletes_everything" {
  command = plan

  variables {
    pipeline_files_dir = "tests/fixtures/pipeline-files"
  }

  assert {
    condition     = aws_db_instance.main.deletion_protection == false
    error_message = "By default the database should not be protected, so teardown can delete it."
  }
  assert {
    condition     = aws_backup_vault.main[0].force_destroy == true && length(aws_backup_vault_lock_configuration.main) == 0
    error_message = "By default the backup vault should have no lock and be deleted with its backups."
  }
  assert {
    condition     = aws_secretsmanager_secret.app.recovery_window_in_days == 0 && aws_secretsmanager_secret.providers.recovery_window_in_days == 0
    error_message = "By default secrets should be deleted straight away, so a new deployment can reuse the names."
  }
  assert {
    condition     = aws_s3_bucket.transfer.force_destroy == true && aws_s3_bucket.pipeline_files[0].force_destroy == true
    error_message = "By default teardown should delete the S3 buckets with their files."
  }
  assert {
    condition     = output.deletion_protection == false
    error_message = "The deletion_protection output should be false by default."
  }
}

run "deletion_protection_protects_each_kind_of_data" {
  command = plan

  variables {
    deletion_protection   = true
    pipeline_files_dir    = "tests/fixtures/pipeline-files"
    backup_retention_days = 90
  }

  assert {
    condition     = aws_db_instance.main.deletion_protection == true
    error_message = "With deletion_protection, AWS should refuse to delete the database."
  }
  assert {
    condition     = aws_db_instance.main.skip_final_snapshot == false && aws_db_instance.main.final_snapshot_identifier != null
    error_message = "With deletion_protection, the final snapshot should still be taken."
  }
  assert {
    condition     = aws_backup_vault.main[0].force_destroy == false
    error_message = "With deletion_protection, the backup vault should not be deleted while it holds backups."
  }
  assert {
    condition     = length(aws_backup_vault_lock_configuration.main) == 1 && aws_backup_vault_lock_configuration.main[0].min_retention_days == 90
    error_message = "With deletion_protection, the vault should be locked for as long as backups are kept."
  }
  assert {
    condition     = aws_backup_vault_lock_configuration.main[0].changeable_for_days == null
    error_message = "The vault lock must stay in governance mode. changeable_for_days would make it a permanent compliance lock."
  }
  assert {
    condition     = aws_secretsmanager_secret.app.recovery_window_in_days == 7 && aws_secretsmanager_secret.providers.recovery_window_in_days == 7
    error_message = "With deletion_protection, a deleted secret should be recoverable for 7 days."
  }
  assert {
    condition     = aws_s3_bucket.transfer.force_destroy == false && aws_s3_bucket.pipeline_files[0].force_destroy == false
    error_message = "With deletion_protection, S3 buckets that hold files should not be deleted."
  }
  assert {
    condition     = output.deletion_protection == true
    error_message = "The deletion_protection output should tell teardown.sh the deployment is protected."
  }
}

run "deletion_protection_without_backups_has_no_vault_lock" {
  command = plan

  variables {
    deletion_protection = true
    backups_enabled     = false
  }

  assert {
    condition     = length(aws_backup_vault_lock_configuration.main) == 0
    error_message = "Without backups there is no vault to lock."
  }
}

# --- Database size and settings ---------------------------------------------

run "the_database_is_db_t4g_medium_by_default" {
  command = plan

  assert {
    condition     = aws_db_instance.main.instance_class == "db.t4g.medium"
    error_message = "The default database should be db.t4g.medium (4 GB)."
  }
}

run "a_db_t4g_small_database_is_accepted" {
  command = plan

  variables {
    db_instance_class = "db.t4g.small"
  }

  assert {
    condition     = aws_db_instance.main.instance_class == "db.t4g.small"
    error_message = "db.t4g.small (2 GB) is the smallest size the template should accept."
  }
}

run "a_db_t4g_micro_database_is_refused" {
  command = plan

  variables {
    db_instance_class = "db.t4g.micro"
  }

  expect_failures = [var.db_instance_class]
}

run "a_db_t3_micro_database_is_refused" {
  command = plan

  variables {
    db_instance_class = "db.t3.micro"
  }

  expect_failures = [var.db_instance_class]
}

run "a_db_t2_micro_database_is_refused" {
  command = plan

  variables {
    db_instance_class = "db.t2.micro"
  }

  expect_failures = [var.db_instance_class]
}

run "a_nano_database_is_refused" {
  command = plan

  variables {
    db_instance_class = "db.t4g.nano"
  }

  expect_failures = [var.db_instance_class]
}

run "the_database_closes_connections_whose_client_has_gone" {
  command = plan

  assert {
    condition     = aws_db_parameter_group.main.family == "postgres17"
    error_message = "The parameter group should be for the database's engine version (postgres17 for PostgreSQL 17)."
  }
  assert {
    condition = tomap({ for p in aws_db_parameter_group.main.parameter : p.name => p.value }) == tomap({
      tcp_keepalives_idle                 = "60"
      tcp_keepalives_interval             = "10"
      tcp_keepalives_count                = "6"
      idle_in_transaction_session_timeout = "600000"
    })
    error_message = "The group should set TCP keepalives (a dead client found within about 2 minutes) and a 10-minute idle-in-transaction limit, and nothing else: no max_connections and no statement_timeout."
  }
  assert {
    condition     = aws_db_instance.main.parameter_group_name == aws_db_parameter_group.main.name
    error_message = "The database should use the deployment's parameter group, not the default one."
  }
}

run "the_idle_transaction_limit_is_a_setting" {
  command = plan

  variables {
    db_idle_in_transaction_timeout_minutes = 15
  }

  assert {
    condition     = one([for p in aws_db_parameter_group.main.parameter : p.value if p.name == "idle_in_transaction_session_timeout"]) == "900000"
    error_message = "db_idle_in_transaction_timeout_minutes should set idle_in_transaction_session_timeout, in milliseconds."
  }
}

run "the_idle_transaction_limit_can_be_turned_off" {
  command = plan

  variables {
    db_idle_in_transaction_timeout_minutes = 0
  }

  assert {
    condition     = one([for p in aws_db_parameter_group.main.parameter : p.value if p.name == "idle_in_transaction_session_timeout"]) == "0"
    error_message = "0 should turn the idle-in-transaction limit off (Postgres reads 0 as no limit)."
  }
}

run "an_idle_transaction_limit_in_part_minutes_is_refused" {
  command = plan

  variables {
    db_idle_in_transaction_timeout_minutes = 2.5
  }

  expect_failures = [var.db_idle_in_transaction_timeout_minutes]
}

run "the_parameter_group_follows_the_engine_major_version" {
  command = plan

  variables {
    db_engine_version = "16"
  }

  override_data {
    target = data.aws_rds_engine_version.postgres
    values = {
      version_actual         = "16.13"
      parameter_group_family = "postgres16"
    }
  }

  assert {
    condition     = aws_db_parameter_group.main.family == "postgres16"
    error_message = "A PostgreSQL 16 database should get a postgres16 parameter group."
  }
}

# S3 traffic from the private subnets skips the NAT gateway, which charges per
# GB: a gateway endpoint in the deployment's region, on the private route table.
run "s3_traffic_goes_through_a_gateway_endpoint" {
  command = plan

  assert {
    condition     = aws_vpc_endpoint.s3.vpc_endpoint_type == "Gateway"
    error_message = "S3 should have a gateway endpoint, which has no charge (an interface endpoint charges by the hour)."
  }
  assert {
    condition     = aws_vpc_endpoint.s3.service_name == "com.amazonaws.us-east-2.s3"
    error_message = "The S3 endpoint should be for S3 in the deployment's own region."
  }
}

# The runs below share state: the first creates the Qdrant instance (mocked) with
# one Amazon Linux image, the second plans after AWS has published a newer
# one. Qdrant's index lives on its instance's disk, so the instance must keep
# its image rather than be replaced.
run "qdrant_instance_is_created" {
  command = apply

  plan_options {
    target = [aws_instance.qdrant]
  }

  assert {
    condition     = nonsensitive(aws_instance.qdrant[0].ami) == "ami-0123456789abcdef0"
    error_message = "Qdrant's instance should start from the Amazon Linux image of the day it is created."
  }
}

run "a_newer_amazon_linux_image_keeps_the_qdrant_instance" {
  command = plan

  plan_options {
    target = [aws_instance.qdrant]
  }

  override_data {
    target = data.aws_ssm_parameter.al2023_arm64[0]
    values = {
      value = "ami-0fedcba9876543210"
    }
  }

  assert {
    condition     = nonsensitive(aws_instance.qdrant[0].ami) == "ami-0123456789abcdef0"
    error_message = "A newer Amazon Linux image must not replace Qdrant's instance: its disk holds the index."
  }
}

# The same for Postgres: created on PostgreSQL 17's default minor version
# (mocked as 17.9), it keeps that version when AWS's default moves on, because
# AWS applies minor upgrades itself and a deploy must not upgrade or restart it.
run "postgres_is_created" {
  command = apply

  plan_options {
    target = [aws_db_instance.main]
  }

  assert {
    condition     = aws_db_instance.main.engine_version == "17.9"
    error_message = "Postgres should start on PostgreSQL 17's default minor version."
  }
}

run "a_newer_default_postgres_version_keeps_the_database_as_it_is" {
  command = plan

  plan_options {
    target = [aws_db_instance.main]
  }

  override_data {
    target = data.aws_rds_engine_version.postgres
    values = {
      version_actual         = "17.10"
      parameter_group_family = "postgres17"
    }
  }

  assert {
    condition     = aws_db_instance.main.engine_version == "17.9"
    error_message = "A newer default PostgreSQL version must not make a deploy upgrade the database."
  }
}

# The same endpoint, applied with mocked values, so its route table can be compared.
run "s3_endpoint_is_on_the_private_route_table" {
  command = apply

  plan_options {
    target = [aws_vpc_endpoint.s3]
  }

  assert {
    condition     = length(aws_vpc_endpoint.s3.route_table_ids) == 1 && contains(aws_vpc_endpoint.s3.route_table_ids, aws_route_table.private.id)
    error_message = "The S3 endpoint should be on the private subnets' route table, where the containers run, and only there."
  }
}

# --- Qdrant's key -----------------------------------------------------------

run "qdrants_key_is_not_in_its_start_up_script" {
  command = plan
  # A state of its own: the runs above apply mocked resources to theirs.
  state_key = "network_keys"

  override_resource {
    target          = random_password.qdrant_api_key
    override_during = plan
    values          = { result = "test-qdrant-key-not-real" }
  }
  override_resource {
    target          = aws_secretsmanager_secret.qdrant
    override_during = plan
    values          = { arn = "arn:aws:secretsmanager:us-east-2:123456789012:secret:evidencelab/qdrant-AbCdEf" }
  }

  assert {
    condition     = !strcontains(aws_instance.qdrant[0].user_data, "test-qdrant-key-not-real")
    error_message = "Qdrant's key must not be written into the instance's start-up script."
  }
  assert {
    condition     = strcontains(aws_instance.qdrant[0].user_data, "secretsmanager get-secret-value") && strcontains(aws_instance.qdrant[0].user_data, "--secret-id 'arn:aws:secretsmanager:us-east-2:123456789012:secret:evidencelab/qdrant-AbCdEf'")
    error_message = "The start-up script should read Qdrant's key from its own secret."
  }
  assert {
    condition     = strcontains(aws_instance.qdrant[0].user_data, "--env-file /var/lib/qdrant/env") && strcontains(aws_instance.qdrant[0].user_data, "chmod 600 /var/lib/qdrant/env")
    error_message = "The key should reach Docker through a file only root can read."
  }
  assert {
    condition     = aws_secretsmanager_secret_version.qdrant[0].secret_string == "test-qdrant-key-not-real"
    error_message = "Qdrant's own secret should hold the key the containers use."
  }
  assert {
    condition     = !strcontains(aws_instance.qdrant[0].user_data, "amazon-cloudwatch-agent")
    error_message = "Without health alerts there should be no monitoring agent."
  }
  assert {
    condition     = strcontains(aws_instance.qdrant[0].user_data, "- [scripts-user, always]")
    error_message = "The start-up script should run at every boot, so a changed script takes effect on the next start."
  }
}

run "changing_qdrants_start_up_script_keeps_the_instance" {
  command = plan
  # A state of its own: the runs above apply mocked resources to theirs.
  state_key = "network_keys"

  assert {
    condition     = aws_instance.qdrant[0].user_data_replace_on_change == false
    error_message = "A new start-up script must not replace the Qdrant instance: its index is on the instance's disk."
  }
}

run "qdrants_instance_may_read_only_its_own_key" {
  command = plan
  # A state of its own: the runs above apply mocked resources to theirs.
  state_key = "network_keys"

  override_resource {
    target          = aws_secretsmanager_secret.qdrant
    override_during = plan
    values          = { arn = "arn:aws:secretsmanager:us-east-2:123456789012:secret:evidencelab/qdrant-AbCdEf" }
  }
  override_resource {
    target          = aws_iam_instance_profile.qdrant
    override_during = plan
    values          = { name = "evidencelab-qdrant" }
  }

  assert {
    condition     = aws_instance.qdrant[0].iam_instance_profile == "evidencelab-qdrant"
    error_message = "The Qdrant instance should run with its own instance profile."
  }
  assert {
    condition = (
      length(data.aws_iam_policy_document.qdrant_read_key[0].statement) == 1
      && data.aws_iam_policy_document.qdrant_read_key[0].statement[0].actions == toset(["secretsmanager:GetSecretValue"])
      && data.aws_iam_policy_document.qdrant_read_key[0].statement[0].resources == toset(["arn:aws:secretsmanager:us-east-2:123456789012:secret:evidencelab/qdrant-AbCdEf"])
    )
    error_message = "The Qdrant instance should be allowed to read its own key and nothing else."
  }
}

run "with_a_qdrant_url_there_is_no_qdrant_role_or_secret" {
  command = plan
  # A state of its own: the runs above apply mocked resources to theirs.
  state_key = "network_keys"

  variables {
    qdrant_url = "https://cluster.us-east-2-0.aws.cloud.qdrant.io:6333"
  }

  assert {
    condition     = length(aws_iam_role.qdrant) == 0 && length(aws_secretsmanager_secret.qdrant) == 0 && length(aws_iam_instance_profile.qdrant) == 0
    error_message = "Without a Qdrant instance there should be no role or secret for one."
  }
}

# --- Redis password ---------------------------------------------------------

run "redis_requires_a_password_that_the_containers_get_as_a_secret" {
  command = plan
  # A state of its own: the runs above apply mocked resources to theirs.
  state_key = "network_keys"

  override_resource {
    target          = random_password.redis_auth_token
    override_during = plan
    values          = { result = "test-redis-password-not-real" }
  }
  override_resource {
    target          = aws_elasticache_replication_group.main
    override_during = plan
    values          = { primary_endpoint_address = "master.evidencelab.abc123.use2.cache.amazonaws.com" }
  }

  assert {
    condition     = aws_elasticache_replication_group.main.auth_token == "test-redis-password-not-real"
    error_message = "Redis should require the generated password."
  }
  assert {
    condition     = random_password.redis_auth_token.special == false && random_password.redis_auth_token.length >= 16
    error_message = "The Redis password should be 16 or more letters and digits: ElastiCache refuses most punctuation."
  }
  assert {
    condition     = local.app_secrets["RATELIMIT_STORAGE_URL"] == "rediss://:test-redis-password-not-real@master.evidencelab.abc123.use2.cache.amazonaws.com:6379/0"
    error_message = "The Redis URL should carry the password, over TLS."
  }
  assert {
    condition     = !contains(keys(local.app_environment), "RATELIMIT_STORAGE_URL")
    error_message = "The Redis URL holds the password, so it must not be a plain container setting."
  }
  assert {
    condition     = contains([for s in local.app_secrets_refs : s.name], "RATELIMIT_STORAGE_URL")
    error_message = "The containers should get the Redis URL from the app secret."
  }
}

run "an_existing_redis_gets_its_password_in_place" {
  command = plan
  # A state of its own: the runs above apply mocked resources to theirs.
  state_key = "network_keys"

  assert {
    condition     = aws_elasticache_replication_group.main.auth_token_update_strategy == "ROTATE"
    error_message = "Adding the password to an existing Redis must use ROTATE, which AWS applies in place while the containers switch over."
  }
}

# --- Security groups --------------------------------------------------------

run "each_container_group_accepts_only_what_it_serves" {
  command = plan
  # A state of its own: the runs above apply mocked resources to theirs.
  state_key = "network_keys"

  override_resource {
    target          = aws_security_group.ui
    override_during = plan
    values          = { id = "sg-ui" }
  }
  override_resource {
    target          = aws_security_group.tasks
    override_during = plan
    values          = { id = "sg-tasks" }
  }
  override_resource {
    target          = aws_security_group.embedding
    override_during = plan
    values          = { id = "sg-embedding" }
  }
  override_resource {
    target          = aws_security_group.alb
    override_during = plan
    values          = { id = "sg-alb" }
  }
  override_resource {
    target          = aws_security_group.data
    override_during = plan
    values          = { id = "sg-data" }
  }

  # Only the load balancer reaches ui, only on port 80.
  assert {
    condition     = aws_vpc_security_group_ingress_rule.ui_from_alb.security_group_id == "sg-ui" && aws_vpc_security_group_ingress_rule.ui_from_alb.referenced_security_group_id == "sg-alb" && aws_vpc_security_group_ingress_rule.ui_from_alb.from_port == 80 && aws_vpc_security_group_ingress_rule.ui_from_alb.to_port == 80
    error_message = "ui should accept port 80 from the load balancer."
  }
  assert {
    condition     = aws_vpc_security_group_egress_rule.alb_to_ui.referenced_security_group_id == "sg-ui"
    error_message = "The load balancer should send to the ui group."
  }
  # The api and mcp accept only ui, on their own ports.
  assert {
    condition = (
      length(aws_vpc_security_group_ingress_rule.tasks_from_ui) == 2
      && alltrue([for r in values(aws_vpc_security_group_ingress_rule.tasks_from_ui) : r.security_group_id == "sg-tasks" && r.referenced_security_group_id == "sg-ui" && r.from_port == r.to_port])
      && sort([for r in values(aws_vpc_security_group_ingress_rule.tasks_from_ui) : tostring(r.from_port)]) == tolist(["8000", "8001"])
    )
    error_message = "The tasks group should accept only ports 8000 (api) and 8001 (mcp), only from ui."
  }
  assert {
    condition     = sort([for r in values(aws_vpc_security_group_egress_rule.ui_to_backend) : "${r.referenced_security_group_id}:${r.from_port}-${r.to_port}"]) == tolist(["sg-tasks:8000-8000", "sg-tasks:8001-8001"])
    error_message = "ui should reach only the api and mcp ports in the tasks group."
  }
  assert {
    condition     = aws_vpc_security_group_egress_rule.ui_https_out.ip_protocol == "tcp" && aws_vpc_security_group_egress_rule.ui_https_out.from_port == 443 && aws_vpc_security_group_egress_rule.ui_https_out.to_port == 443
    error_message = "ui should reach the internet only over HTTPS."
  }
  # Embedding accepts only the tasks group, on 7997, and goes out only on 443.
  assert {
    condition     = aws_vpc_security_group_ingress_rule.embedding_from_tasks.security_group_id == "sg-embedding" && aws_vpc_security_group_ingress_rule.embedding_from_tasks.referenced_security_group_id == "sg-tasks" && aws_vpc_security_group_ingress_rule.embedding_from_tasks.from_port == 7997 && aws_vpc_security_group_ingress_rule.embedding_from_tasks.to_port == 7997
    error_message = "Embedding should accept port 7997 from the tasks group only."
  }
  assert {
    condition     = aws_vpc_security_group_egress_rule.embedding_https_out.ip_protocol == "tcp" && aws_vpc_security_group_egress_rule.embedding_https_out.from_port == 443 && aws_vpc_security_group_egress_rule.embedding_https_out.to_port == 443
    error_message = "Embedding should reach the internet only over HTTPS."
  }
  # Each service is in its own group.
  assert {
    condition = (
      aws_ecs_service.ui.network_configuration[0].security_groups == toset(["sg-ui"])
      && aws_ecs_service.backend["api"].network_configuration[0].security_groups == toset(["sg-tasks"])
      && aws_ecs_service.backend["mcp"].network_configuration[0].security_groups == toset(["sg-tasks"])
      && aws_ecs_service.backend["embedding"].network_configuration[0].security_groups == toset(["sg-embedding"])
    )
    error_message = "ui, api/mcp and embedding should each run in their own security group."
  }
  # The data services still accept the tasks group, Qdrant on 6333 only.
  assert {
    condition     = aws_vpc_security_group_ingress_rule.data_from_tasks["qdrant"].referenced_security_group_id == "sg-tasks" && aws_vpc_security_group_ingress_rule.data_from_tasks["qdrant"].from_port == 6333 && aws_vpc_security_group_ingress_rule.data_from_tasks["qdrant"].to_port == 6333
    error_message = "Qdrant should be reachable from the tasks group (api, mcp, pipeline, restore) on 6333 only."
  }
}

run "the_tasks_group_keeps_its_name_so_it_is_not_replaced" {
  command = plan
  # A state of its own: the runs above apply mocked resources to theirs.
  state_key = "network_keys"

  assert {
    condition     = aws_security_group.tasks.name == "evidencelab-tasks" && aws_security_group.tasks.description == "Evidence Lab containers"
    error_message = "Renaming or redescribing the tasks group would replace it on upgrade."
  }
}

# --- Web app image registry -------------------------------------------------

run "the_web_app_registry_never_overwrites_a_tag_and_scans_each_push" {
  command = plan
  # A state of its own: the runs above apply mocked resources to theirs.
  state_key = "network_keys"

  assert {
    condition     = aws_ecr_repository.ui.image_tag_mutability == "IMMUTABLE"
    error_message = "A web app image tag should never be pushed twice."
  }
  assert {
    condition     = aws_ecr_repository.ui.image_scanning_configuration[0].scan_on_push == true
    error_message = "ECR should scan each web app image when it is pushed."
  }
}

# The tag parameter is created with ui_image_tag and then left to
# scripts/build-ui-image.sh. Here it was created with "first-build"; a later
# plan with another ui_image_tag must keep the recorded tag, not go back to the
# setting.
run "the_image_tag_parameter_is_created" {
  command   = apply
  state_key = "ui_image_tag"

  variables {
    ui_image_tag = "first-build"
  }

  plan_options {
    target = [aws_ssm_parameter.ui_image_tag]
  }
}

run "the_ui_service_runs_the_tag_the_build_recorded" {
  command   = plan
  state_key = "ui_image_tag"

  variables {
    ui_image_tag = "a-later-setting"
  }

  override_resource {
    target          = aws_ecr_repository.ui
    override_during = plan
    values          = { repository_url = "123456789012.dkr.ecr.us-east-2.amazonaws.com/evidencelab/ui" }
  }

  assert {
    condition     = jsondecode(aws_ecs_task_definition.ui.container_definitions)[0].image == "123456789012.dkr.ecr.us-east-2.amazonaws.com/evidencelab/ui:first-build"
    error_message = "The ui task should run the tag recorded in the parameter, not go back to ui_image_tag."
  }
}

run "the_image_tag_parameter_starts_at_ui_image_tag" {
  command = plan
  # A state of its own: the runs above apply mocked resources to theirs.
  state_key = "network_keys"

  assert {
    condition     = aws_ssm_parameter.ui_image_tag.name == "/evidencelab/ui-image-tag" && aws_ssm_parameter.ui_image_tag.insecure_value == "latest"
    error_message = "The tag parameter should start at ui_image_tag, the tag an existing deployment already runs."
  }
}

# --- Security logs (security_logs.tf) ------------------------------------------

# These runs keep a state of their own: the apply runs above leave state
# that a plan here must not start from.

run "security_logs_are_off_by_default" {
  command   = plan
  state_key = "security_logs"

  variables {
    cloudfront_enabled = true
  }

  assert {
    condition = alltrue([
      length(aws_s3_bucket.security_logs) == 0,
      length(aws_s3_bucket.waf_logs) == 0,
      length(aws_flow_log.vpc) == 0,
      length(aws_wafv2_web_acl_logging_configuration.site) == 0,
      length(aws_cloudwatch_log_group.postgres) == 0,
      length(aws_s3_bucket_acl.security_logs) == 0,
    ])
    error_message = "Without security_logs there should be no log buckets, flow log, WAF logging or Postgres log group."
  }
  assert {
    condition     = length(aws_lb.main.access_logs) == 0 || !aws_lb.main.access_logs[0].enabled
    error_message = "Without security_logs the load balancer should not write access logs."
  }
  assert {
    condition     = length(aws_cloudfront_distribution.site[0].logging_config) == 0
    error_message = "Without security_logs CloudFront should not write access logs."
  }
  assert {
    condition     = length(aws_db_instance.main.enabled_cloudwatch_logs_exports) == 0
    error_message = "Without security_logs the database should not send its log to CloudWatch."
  }
}

run "security_logs_without_cloudfront_log_the_load_balancer_network_and_database" {
  command   = plan
  state_key = "security_logs"

  variables {
    security_logs = true
  }

  assert {
    condition     = length(aws_s3_bucket.security_logs) == 1 && aws_s3_bucket.security_logs[0].force_destroy
    error_message = "security_logs should create one logs bucket that teardown can delete."
  }
  assert {
    condition     = aws_lb.main.access_logs[0].enabled && aws_lb.main.access_logs[0].prefix == "alb"
    error_message = "The load balancer should write access logs under alb/ in the logs bucket."
  }
  assert {
    condition     = aws_flow_log.vpc[0].log_destination_type == "s3" && aws_flow_log.vpc[0].traffic_type == "ALL"
    error_message = "VPC flow logs should record all traffic to S3."
  }
  assert {
    condition     = aws_db_instance.main.enabled_cloudwatch_logs_exports == toset(["postgresql"])
    error_message = "The database should send its Postgres log to CloudWatch."
  }
  assert {
    condition     = aws_cloudwatch_log_group.postgres[0].name == "/aws/rds/instance/evidencelab/postgresql"
    error_message = "The Postgres log group should be the one RDS writes to, so its retention applies."
  }
  assert {
    condition     = length(aws_s3_bucket.waf_logs) == 0 && length(aws_wafv2_web_acl_logging_configuration.site) == 0
    error_message = "Without CloudFront there is no web ACL, so there should be no WAF logging."
  }
  assert {
    condition     = length(aws_s3_bucket_acl.security_logs) == 0
    error_message = "Without CloudFront the logs bucket needs no ACL."
  }
}

run "security_logs_buckets_are_private_encrypted_and_https_only" {
  command   = plan
  state_key = "security_logs"

  variables {
    security_logs      = true
    cloudfront_enabled = true
  }

  assert {
    condition = alltrue([for b in aws_s3_bucket_public_access_block.security_logs :
    b.block_public_acls && b.block_public_policy && b.ignore_public_acls && b.restrict_public_buckets])
    error_message = "Both log buckets should block public access."
  }
  assert {
    condition = alltrue([for e in aws_s3_bucket_server_side_encryption_configuration.security_logs :
    one(one(e.rule).apply_server_side_encryption_by_default).sse_algorithm == "AES256"])
    error_message = "Both log buckets should be encrypted with S3-managed keys, the only kind load balancer logs accept."
  }
  assert {
    condition     = length(aws_s3_bucket_policy.security_logs) == 1 && length(aws_s3_bucket_policy.waf_logs) == 1
    error_message = "Both log buckets should have a bucket policy."
  }
  assert {
    condition = alltrue([for d in [data.aws_iam_policy_document.security_logs_bucket[0], data.aws_iam_policy_document.waf_logs_bucket[0]] :
    anytrue([for s in d.statement : s.sid == "HttpsOnly" && s.effect == "Deny" && one(s.condition).variable == "aws:SecureTransport" && contains(one(s.condition).values, "false")])])
    error_message = "Both log buckets should refuse plain HTTP."
  }
  assert {
    condition = anytrue([for s in data.aws_iam_policy_document.security_logs_bucket[0].statement :
    contains(flatten([for p in s.principals : p.identifiers]), "logdelivery.elasticloadbalancing.amazonaws.com")])
    error_message = "The logs bucket should let the load balancer's log delivery service write."
  }
}

run "security_logs_with_cloudfront_log_cloudfront_and_waf" {
  command   = plan
  state_key = "security_logs"

  variables {
    security_logs      = true
    cloudfront_enabled = true
  }

  assert {
    condition     = length(aws_cloudfront_distribution.site[0].logging_config) == 1 && aws_cloudfront_distribution.site[0].logging_config[0].prefix == "cloudfront/" && !aws_cloudfront_distribution.site[0].logging_config[0].include_cookies
    error_message = "CloudFront should write access logs, without cookies, under cloudfront/ in the logs bucket."
  }
  assert {
    condition     = aws_s3_bucket_ownership_controls.security_logs[0].rule[0].object_ownership == "BucketOwnerPreferred" && length(aws_s3_bucket_acl.security_logs) == 1
    error_message = "CloudFront's legacy logs need a bucket with ACLs on and a grant to its log delivery account."
  }
  assert {
    condition     = aws_s3_bucket.waf_logs[0].region == "us-east-1" && startswith(aws_s3_bucket.waf_logs[0].bucket_prefix, "aws-waf-logs-")
    error_message = "The WAF log bucket should be in us-east-1 with the aws-waf-logs- name WAF requires."
  }
  assert {
    condition     = aws_wafv2_web_acl_logging_configuration.site[0].region == "us-east-1"
    error_message = "WAF logging for a CloudFront web ACL is set in us-east-1."
  }
  assert {
    condition     = toset([for f in aws_wafv2_web_acl_logging_configuration.site[0].redacted_fields : f.single_header[0].name]) == toset(["cookie", "authorization", "x-api-key"])
    error_message = "WAF records should leave out the cookie, authorization and x-api-key headers."
  }
}

run "security_logs_keep_logs_for_the_retention_days" {
  command   = plan
  state_key = "security_logs"

  variables {
    security_logs               = true
    cloudfront_enabled          = true
    security_log_retention_days = 30
  }

  assert {
    condition     = aws_cloudwatch_log_group.postgres[0].retention_in_days == 30
    error_message = "The Postgres log group should keep its log for security_log_retention_days."
  }
  assert {
    condition = length(aws_s3_bucket_lifecycle_configuration.security_logs) == 2 && alltrue([for l in aws_s3_bucket_lifecycle_configuration.security_logs :
    one(one(l.rule).expiration).days == 30])
    error_message = "Both log buckets should delete files after security_log_retention_days."
  }
}

run "security_log_retention_defaults_to_90_days" {
  command   = plan
  state_key = "security_logs"

  variables {
    security_logs = true
  }

  assert {
    condition     = aws_cloudwatch_log_group.postgres[0].retention_in_days == 90
    error_message = "The default retention should be 90 days."
  }
}

run "a_security_log_retention_cloudwatch_does_not_offer_is_refused" {
  command   = plan
  state_key = "security_logs"

  variables {
    security_logs               = true
    security_log_retention_days = 45
  }

  expect_failures = [var.security_log_retention_days]
}
