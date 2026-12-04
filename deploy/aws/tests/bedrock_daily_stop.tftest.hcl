# Plan-only tests of the daily hard stop on Amazon Bedrock spending
# (bedrock_daily_stop.tf), with mocked providers: no AWS account.
# Run with: terraform test (in deploy/aws).

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "123456789012"
    }
  }
  mock_resource "aws_iam_policy" {
    # Known while planning, so tests can follow the block into the function.
    override_during = plan
    defaults = {
      arn = "arn:aws:iam::123456789012:policy/evidencelab-bedrock-stopped"
    }
  }
  mock_resource "aws_sns_topic" {
    override_during = plan
    defaults = {
      arn = "arn:aws:sns:us-east-2:123456789012:evidencelab-alerts"
    }
  }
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
    # Known while planning, so tests can compare role ARNs.
    override_during = plan
    defaults = {
      arn = "arn:aws:iam::123456789012:role/evidencelab-ecs-execution"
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
  name                  = "evidencelab"
  evidencelab_version   = "1.6.5"
  config_json_path      = "tests/fixtures/bedrock-priced-config.json"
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

  # The stop on, with alerts and the call log it needs.
  alert_emails                    = ["ops@example.org"]
  bedrock_alarms                  = null
  bedrock_call_log                = true
  bedrock_call_log_retention_days = null
  bedrock_daily_stop              = { evidence_lab_limit_usd = 100, other_caller_limit_usd = 20 }
  extra_environment               = {}

  # null takes the defaults (the variables are not nullable), so the runs check
  # the shipped database size, timeout and alarm levels, not a deployment's.
  db_instance_class                      = null
  db_idle_in_transaction_timeout_minutes = null
  db_alarm_free_memory_mb                = null
  db_alarm_swap_mb                       = null
  db_alarm_connections                   = null
}

run "every_bedrock_model_is_priced_from_config_json" {
  command = plan

  assert {
    condition     = length(local.bedrock_stop_unpriced_models) == 0
    error_message = "Every Bedrock model in the fixture's config.json should have a price."
  }
  assert {
    # Nova 2 Lite's input and output (listed twice, counted once), Titan and Rerank.
    condition     = length(local.bedrock_stop_prices) == 4
    error_message = "Each model's metrics should be counted once, and models of other providers not at all."
  }
  assert {
    condition = (
      contains(local.bedrock_stop_prices, { region = "us-west-2", model_id = "amazon.rerank-v1:0", metric = "Invocations", usd_per_million = 1000 })
      && contains(local.bedrock_stop_prices, { region = "us-east-2", model_id = "amazon.titan-embed-text-v2:0", metric = "InputTokenCount", usd_per_million = 0.02 })
      && contains(local.bedrock_stop_prices, { region = "us-east-2", model_id = "us.amazon.nova-2-lite-v1:0", metric = "InputTokenCount", usd_per_million = 1 })
      && contains(local.bedrock_stop_prices, { region = "us-east-2", model_id = "us.amazon.nova-2-lite-v1:0", metric = "OutputTokenCount", usd_per_million = 4 })
    )
    error_message = "Rerank should be counted by calls in its own region, the others by tokens in the deployment's region, and a model listed twice at its higher price."
  }
}

run "the_function_gets_both_caps_the_call_log_and_the_block" {
  command = plan

  assert {
    condition = (
      aws_lambda_function.bedrock_stop[0].environment[0].variables["EVIDENCE_LAB_ROLE"] == "evidencelab-ecs-task"
      && aws_lambda_function.bedrock_stop[0].environment[0].variables["EVIDENCE_LAB_LIMIT_USD"] == "100"
      && aws_lambda_function.bedrock_stop[0].environment[0].variables["OTHER_CALLER_LIMIT_USD"] == "20"
      && aws_lambda_function.bedrock_stop[0].environment[0].variables["CALL_LOG_GROUP"] == "/aws/bedrock/evidencelab/model-invocations"
      && aws_lambda_function.bedrock_stop[0].environment[0].variables["ACCOUNT_ID"] == "123456789012"
      && aws_lambda_function.bedrock_stop[0].environment[0].variables["BLOCK_POLICY_ARN"] == aws_iam_policy.bedrock_stopped[0].arn
      && aws_lambda_function.bedrock_stop[0].environment[0].variables["TOPIC_ARN"] == aws_sns_topic.alerts["us-east-2"].arn
      && jsondecode(aws_lambda_function.bedrock_stop[0].environment[0].variables["PRICES"]) == local.bedrock_stop_prices
      && aws_lambda_function.bedrock_stop[0].handler == "bedrock_daily_stop.handler"
    )
    error_message = "The function should get the app's role and both caps, the call log, the block and the alert topic."
  }
  assert {
    condition     = aws_scheduler_schedule.bedrock_stop[0].schedule_expression == "rate(1 minute)" && aws_scheduler_schedule.bedrock_stop[0].flexible_time_window[0].mode == "OFF"
    error_message = "By default the caps should be checked every minute, on time."
  }
}

run "the_block_denies_only_model_calls" {
  command = plan

  assert {
    condition = (
      length(data.aws_iam_policy_document.bedrock_stopped[0].statement) == 1
      && data.aws_iam_policy_document.bedrock_stopped[0].statement[0].effect == "Deny"
      && sort(tolist(data.aws_iam_policy_document.bedrock_stopped[0].statement[0].actions)) == tolist(["bedrock-mantle:*", "bedrock:CallWithBearerToken", "bedrock:Invoke*"])
      && aws_iam_policy.bedrock_stopped[0].name == "evidencelab-bedrock-stopped"
    )
    error_message = "The block should deny every way of calling a model, and nothing else in Bedrock, so a blocked deploy role can still deploy."
  }
}

run "the_function_may_attach_only_the_block" {
  command = plan

  assert {
    condition = alltrue([
      for s in data.aws_iam_policy_document.bedrock_stop[0].statement : (
        sort(tolist(s.actions)) == tolist(["iam:AttachRolePolicy", "iam:AttachUserPolicy"])
        && sort(tolist(s.resources)) == tolist(["arn:aws:iam::123456789012:role/*", "arn:aws:iam::123456789012:user/*"])
        && one(s.condition).test == "ArnEquals"
        && one(s.condition).variable == "iam:PolicyARN"
        && tolist(one(s.condition).values) == tolist([aws_iam_policy.bedrock_stopped[0].arn])
      ) if s.sid == "AttachOnlyTheBlock"
    ])
    error_message = "The function should be able to attach the block, and no other policy, to whichever role or user is calling."
  }
  assert {
    condition     = sort([for s in data.aws_iam_policy_document.bedrock_stop[0].statement : s.sid]) == sort(["ReadBedrockUse", "ReadCallLog", "SeeWhetherBlocked", "AttachOnlyTheBlock", "Email", "Log"])
    error_message = "The function should get no other permission."
  }
}

run "the_stop_emails_when_it_fails_or_stops_running" {
  command = plan

  assert {
    condition = (
      aws_cloudwatch_metric_alarm.bedrock_stop_errors[0].metric_name == "Errors"
      && aws_cloudwatch_metric_alarm.bedrock_stop_errors[0].threshold == 0
      && tolist(aws_cloudwatch_metric_alarm.bedrock_stop_errors[0].alarm_actions) == tolist([aws_sns_topic.alerts["us-east-2"].arn])
      && aws_cloudwatch_metric_alarm.bedrock_stop_not_running[0].metric_name == "Invocations"
      && aws_cloudwatch_metric_alarm.bedrock_stop_not_running[0].treat_missing_data == "breaching"
    )
    error_message = "A failed run, or an hour without one, should email the alert addresses."
  }
}

run "a_check_every_5_minutes_is_rate_5_minutes" {
  command = plan

  variables {
    bedrock_daily_stop = { evidence_lab_limit_usd = 100, other_caller_limit_usd = 20, check_every_minutes = 5 }
  }

  assert {
    condition     = aws_scheduler_schedule.bedrock_stop[0].schedule_expression == "rate(5 minutes)"
    error_message = "check_every_minutes should set the schedule."
  }
}

run "without_the_setting_there_is_no_stop" {
  command = plan

  variables {
    bedrock_daily_stop = null
  }

  assert {
    condition = (
      length(aws_lambda_function.bedrock_stop) == 0
      && length(aws_iam_policy.bedrock_stopped) == 0
      && length(aws_scheduler_schedule.bedrock_stop) == 0
      && length(aws_cloudwatch_metric_alarm.bedrock_stop_errors) == 0
      && length(aws_iam_role.bedrock_stop) == 0
    )
    error_message = "The stop is off by default: no function, block policy, schedule, alarm or role."
  }
}

run "a_model_without_a_price_is_refused" {
  command = plan

  variables {
    # The template's own fixture, whose Bedrock models have no prices.
    config_json_path = "tests/fixtures/bedrock-config.json"
  }

  expect_failures = [aws_lambda_function.bedrock_stop]
}

run "a_config_without_bedrock_models_is_refused" {
  command = plan

  variables {
    config_json_path = "tests/fixtures/minimal-config.json"
  }

  expect_failures = [aws_lambda_function.bedrock_stop]
}

run "a_cap_of_zero_is_refused" {
  command = plan

  variables {
    bedrock_daily_stop = { evidence_lab_limit_usd = 100, other_caller_limit_usd = 0 }
  }

  expect_failures = [var.bedrock_daily_stop]
}

run "a_check_over_an_hour_is_refused" {
  command = plan

  variables {
    bedrock_daily_stop = { evidence_lab_limit_usd = 100, other_caller_limit_usd = 20, check_every_minutes = 90 }
  }

  expect_failures = [var.bedrock_daily_stop]
}

run "the_stop_needs_alert_emails" {
  command = plan

  variables {
    alert_emails = []
  }

  expect_failures = [var.bedrock_daily_stop]
}

run "the_stop_needs_the_call_log" {
  command = plan

  variables {
    bedrock_call_log = false
  }

  expect_failures = [var.bedrock_daily_stop]
}
