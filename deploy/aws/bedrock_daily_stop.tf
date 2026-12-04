# The daily hard stop on Amazon Bedrock spending (bedrock_daily_stop). Off
# unless bedrock_daily_stop is set.
#
# Every check_every_minutes a small Lambda function (lambda/bedrock_daily_stop.py)
# adds up the day's (UTC) use of every Bedrock model config.json lists, from
# the AWS/Bedrock CloudWatch metrics in each region the app calls Bedrock in,
# at the model's config.json price. Once the total passes the smaller cap, it
# reads the Bedrock call log (bedrock_logging.tf) for what each caller used
# today, and attaches a policy denying Bedrock model calls to the IAM role or
# user of each caller past its own cap: evidence_lab_limit_usd for the app's
# own task role (the site and its pipeline runs, all users together),
# other_caller_limit_usd for any other role or user. Callers under their cap
# are never blocked. It emails alert_emails about each one it blocks. A block
# stays until a person removes it; a deploy leaves it in place.
#
# The function may attach only that one policy. Misused, it could only block
# Bedrock model calls.

locals {
  bedrock_stop_enabled = var.bedrock_daily_stop != null
  bedrock_stop_count   = local.bedrock_stop_enabled ? 1 : 0

  # What each Bedrock model's use costs, from config.json, keyed by
  # "<region> <model ID> <metric>". Chat models are priced by input and output
  # tokens (price_per_million), embedding models by input tokens
  # (price_per_million.input) and rerank models by calls
  # (price_per_thousand_calls). The app calls chat and embedding models in
  # the deployment's region and a rerank model in its own "region". A model
  # listed twice keeps its higher price.
  bedrock_stop_price_list = concat(
    flatten([
      for key, m in try(local.deploy_config.supported_llms, {}) : [
        { key = key, region = var.region, model_id = m.model, metric = "InputTokenCount", usd_per_million = try(m.price_per_million.input, null) },
        { key = key, region = var.region, model_id = m.model, metric = "OutputTokenCount", usd_per_million = try(m.price_per_million.output, null) },
      ] if try(m.provider, null) == "aws_bedrock"
    ]),
    [
      for key, m in try(local.deploy_config.supported_embedding_models, {}) :
      { key = key, region = var.region, model_id = m.model_id, metric = "InputTokenCount", usd_per_million = try(m.price_per_million.input, null) }
      if try(m.source, null) == "aws_bedrock"
    ],
    [
      for key, m in try(local.deploy_config.supported_rerank_models, {}) :
      { key = key, region = coalesce(try(m.region, null), var.region), model_id = m.model_id, metric = "Invocations", usd_per_million = try(m.price_per_thousand_calls * 1000, null) }
      if try(m.provider, null) == "aws_bedrock"
    ],
  )

  bedrock_stop_unpriced_models = sort(distinct([for p in local.bedrock_stop_price_list : p.key if p.usd_per_million == null]))

  bedrock_stop_prices_by_metric = {
    for p in local.bedrock_stop_price_list : "${p.region} ${p.model_id} ${p.metric}" => p... if p.usd_per_million != null
  }
  bedrock_stop_prices = [
    for k in sort(keys(local.bedrock_stop_prices_by_metric)) : {
      region          = local.bedrock_stop_prices_by_metric[k][0].region
      model_id        = local.bedrock_stop_prices_by_metric[k][0].model_id
      metric          = local.bedrock_stop_prices_by_metric[k][0].metric
      usd_per_million = max([for p in local.bedrock_stop_prices_by_metric[k] : p.usd_per_million]...)
    }
  ]

  bedrock_stop_minutes = try(var.bedrock_daily_stop.check_every_minutes, 1)

  # The alert topic in the deployment's region. It exists whenever
  # alert_emails is set, which bedrock_daily_stop requires; without it the
  # plan stops on that requirement's own message instead of an index error.
  bedrock_stop_topic_arn = try(aws_sns_topic.alerts[var.region].arn, null)

  # Any role or user in the account may turn out to be the caller.
  bedrock_stop_principals = [
    "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/*",
    "arn:aws:iam::${data.aws_caller_identity.current.account_id}:user/*",
  ]
}

# The block: every way of calling a Bedrock model (InvokeModel, its streaming
# form and Converse, which share those permissions), calls made with a Bedrock
# API key (CallWithBearerToken), and Bedrock's OpenAI-compatible endpoint
# (bedrock-mantle). The rest of Bedrock stays open, so a blocked deploy role
# can still deploy and a person can still look at the console.
data "aws_iam_policy_document" "bedrock_stopped" {
  count = local.bedrock_stop_count

  statement {
    sid       = "BedrockModelCallsStopped"
    effect    = "Deny"
    actions   = ["bedrock:Invoke*", "bedrock:CallWithBearerToken", "bedrock-mantle:*"]
    resources = ["*"]
  }
}

resource "aws_iam_policy" "bedrock_stopped" {
  count = local.bedrock_stop_count

  name        = "${var.name}-bedrock-stopped"
  description = "Attached by the daily hard stop to a role or user past its own Amazon Bedrock cap for the day. Detach it to remove the block."
  policy      = data.aws_iam_policy_document.bedrock_stopped[0].json
}

# --- The function -------------------------------------------------------------

data "archive_file" "bedrock_stop" {
  count = local.bedrock_stop_count

  type        = "zip"
  source_file = "${path.module}/lambda/bedrock_daily_stop.py"
  output_path = "${path.module}/.terraform/build/bedrock_daily_stop.zip"
}

data "aws_iam_policy_document" "bedrock_stop_assume" {
  count = local.bedrock_stop_count

  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "bedrock_stop" {
  count = local.bedrock_stop_count

  name               = "${var.name}-bedrock-stop"
  assume_role_policy = data.aws_iam_policy_document.bedrock_stop_assume[0].json
}

data "aws_iam_policy_document" "bedrock_stop" {
  count = local.bedrock_stop_count

  # CloudWatch's GetMetricData can't be limited to particular metrics.
  statement {
    sid       = "ReadBedrockUse"
    actions   = ["cloudwatch:GetMetricData"]
    resources = ["*"]
  }

  # Who called: Logs Insights queries on the call log in each region.
  statement {
    sid       = "ReadCallLog"
    actions   = ["logs:StartQuery", "logs:GetQueryResults"]
    resources = [for g in aws_cloudwatch_log_group.bedrock_calls : "${g.arn}:*"]
  }

  statement {
    sid       = "SeeWhetherBlocked"
    actions   = ["iam:ListAttachedRolePolicies", "iam:ListAttachedUserPolicies"]
    resources = local.bedrock_stop_principals
  }

  statement {
    sid       = "AttachOnlyTheBlock"
    actions   = ["iam:AttachRolePolicy", "iam:AttachUserPolicy"]
    resources = local.bedrock_stop_principals

    condition {
      test     = "ArnEquals"
      variable = "iam:PolicyARN"
      values   = [aws_iam_policy.bedrock_stopped[0].arn]
    }
  }

  statement {
    sid       = "Email"
    actions   = ["sns:Publish"]
    resources = [local.bedrock_stop_topic_arn]
  }

  statement {
    sid       = "Log"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.bedrock_stop[0].arn}:*"]
  }
}

resource "aws_iam_role_policy" "bedrock_stop" {
  count = local.bedrock_stop_count

  name   = "bedrock-stop"
  role   = aws_iam_role.bedrock_stop[0].id
  policy = data.aws_iam_policy_document.bedrock_stop[0].json
}

resource "aws_cloudwatch_log_group" "bedrock_stop" {
  count = local.bedrock_stop_count

  name              = "/aws/lambda/${var.name}-bedrock-daily-stop"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "bedrock_stop" {
  count = local.bedrock_stop_count

  function_name    = "${var.name}-bedrock-daily-stop"
  description      = "The daily hard stop on Amazon Bedrock spending: blocks Bedrock model calls for each role or user past its own cap for the day (bedrock_daily_stop)."
  role             = aws_iam_role.bedrock_stop[0].arn
  runtime          = "python3.13"
  handler          = "bedrock_daily_stop.handler"
  filename         = data.archive_file.bedrock_stop[0].output_path
  source_code_hash = data.archive_file.bedrock_stop[0].output_base64sha256
  timeout          = 120
  memory_size      = 128

  environment {
    variables = {
      EVIDENCE_LAB_ROLE      = aws_iam_role.task.name
      EVIDENCE_LAB_LIMIT_USD = tostring(var.bedrock_daily_stop.evidence_lab_limit_usd)
      OTHER_CALLER_LIMIT_USD = tostring(var.bedrock_daily_stop.other_caller_limit_usd)
      PRICES                 = jsonencode(local.bedrock_stop_prices)
      CALL_LOG_GROUP         = "/aws/bedrock/${var.name}/model-invocations"
      ACCOUNT_ID             = data.aws_caller_identity.current.account_id
      BLOCK_POLICY_ARN       = aws_iam_policy.bedrock_stopped[0].arn
      TOPIC_ARN              = local.bedrock_stop_topic_arn
      DEPLOYMENT             = var.name
    }
  }

  depends_on = [aws_iam_role_policy.bedrock_stop, aws_cloudwatch_log_group.bedrock_stop]

  lifecycle {
    precondition {
      condition     = length(local.bedrock_stop_price_list) > 0
      error_message = "bedrock_daily_stop is set, but config.json lists no Amazon Bedrock model to watch."
    }
    precondition {
      condition     = length(local.bedrock_stop_unpriced_models) == 0
      error_message = "bedrock_daily_stop needs a price for every Amazon Bedrock model in config.json, and these have none: ${join(", ", local.bedrock_stop_unpriced_models)}. Chat models need price_per_million {input, output}, embedding models price_per_million {input} and rerank models price_per_thousand_calls (US dollars)."
    }
  }
}

# --- The schedule -------------------------------------------------------------

data "aws_iam_policy_document" "bedrock_stop_schedule_assume" {
  count = local.bedrock_stop_count

  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["scheduler.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_iam_role" "bedrock_stop_schedule" {
  count = local.bedrock_stop_count

  name               = "${var.name}-bedrock-stop-schedule"
  assume_role_policy = data.aws_iam_policy_document.bedrock_stop_schedule_assume[0].json
}

data "aws_iam_policy_document" "bedrock_stop_schedule" {
  count = local.bedrock_stop_count

  statement {
    actions   = ["lambda:InvokeFunction"]
    resources = [aws_lambda_function.bedrock_stop[0].arn]
  }
}

resource "aws_iam_role_policy" "bedrock_stop_schedule" {
  count = local.bedrock_stop_count

  name   = "invoke-bedrock-stop"
  role   = aws_iam_role.bedrock_stop_schedule[0].id
  policy = data.aws_iam_policy_document.bedrock_stop_schedule[0].json
}

resource "aws_scheduler_schedule" "bedrock_stop" {
  count = local.bedrock_stop_count

  name                = "${var.name}-bedrock-daily-stop"
  description         = "Runs the daily hard stop on Amazon Bedrock spending."
  schedule_expression = "rate(${local.bedrock_stop_minutes} ${local.bedrock_stop_minutes == 1 ? "minute" : "minutes"})"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.bedrock_stop[0].arn
    role_arn = aws_iam_role.bedrock_stop_schedule[0].arn
  }
}

# --- Telling someone when the stop itself fails ------------------------------

# Every failed run, such as the call log unreadable, or a caller past its cap
# that could not be blocked (which fails every run until it is stopped by hand).
resource "aws_cloudwatch_metric_alarm" "bedrock_stop_errors" {
  count = local.bedrock_stop_count

  alarm_name        = "${var.name} Bedrock daily stop failed"
  alarm_description = "The daily hard stop on Amazon Bedrock spending (${aws_lambda_function.bedrock_stop[0].function_name}) failed a run: a caller past its cap may not be blocked. Its log group ${aws_cloudwatch_log_group.bedrock_stop[0].name} says which caller and why."

  namespace           = "AWS/Lambda"
  metric_name         = "Errors"
  dimensions          = { FunctionName = aws_lambda_function.bedrock_stop[0].function_name }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0
  treat_missing_data  = "notBreaching"

  alarm_actions = [local.bedrock_stop_topic_arn]
}

# No run at all in an hour: the schedule or the function is broken.
resource "aws_cloudwatch_metric_alarm" "bedrock_stop_not_running" {
  count = local.bedrock_stop_count

  alarm_name        = "${var.name} Bedrock daily stop not running"
  alarm_description = "The daily hard stop on Amazon Bedrock spending (${aws_lambda_function.bedrock_stop[0].function_name}) did not run in the last hour, so nothing stops Bedrock spending. Check its schedule ${aws_scheduler_schedule.bedrock_stop[0].name}."

  namespace           = "AWS/Lambda"
  metric_name         = "Invocations"
  dimensions          = { FunctionName = aws_lambda_function.bedrock_stop[0].function_name }
  statistic           = "Sum"
  period              = 3600
  evaluation_periods  = 1
  comparison_operator = "LessThanThreshold"
  threshold           = 1
  treat_missing_data  = "breaching"

  alarm_actions = [local.bedrock_stop_topic_arn]
}
