# Email alerts. With alert_emails set, each region that has an alarm gets an
# SNS topic named <name>-alerts (always including the deployment's region),
# and every address is subscribed to it. Each alarm sends to the topic in its
# own region. AWS emails every address once per topic to confirm.
#
# bedrock_alarms: one CloudWatch alarm per model and level, on the total over
# a rolling hour. CloudWatch evaluates them every minute, so an alert arrives
# within minutes of the level being passed. Hours with no use count as normal.
#
# The database alarms (at the end) are made whenever alert_emails is set. The
# alerts on the site itself are in health_alerts.tf.

locals {
  alert_regions = length(var.alert_emails) == 0 ? [] : distinct(concat(
    [var.region],
    [for a in values(var.bedrock_alarms) : coalesce(a.region, var.region)],
    # health_alerts.tf: the checks from outside, and CloudFront's certificate.
    length(local.outside_checks) > 0 ? [local.global_region] : [],
    local.health_alerts && local.domain ? [local.certificate_region] : [],
  ))

  bedrock_alarm_metrics = {
    input_tokens_per_hour  = { metric = "InputTokenCount", what = "input tokens" }
    output_tokens_per_hour = { metric = "OutputTokenCount", what = "output tokens" }
    invocations_per_hour   = { metric = "Invocations", what = "requests" }
  }

  bedrock_alarms = merge(concat([{}], [
    for id, a in var.bedrock_alarms : {
      for setting, m in local.bedrock_alarm_metrics : "${id} ${m.what}" => {
        model_id = id
        region   = coalesce(a.region, var.region)
        metric   = m.metric
        what     = m.what
        limit    = a[setting]
      } if a[setting] != null
    }
  ])...)
}

resource "aws_sns_topic" "alerts" {
  for_each = toset(local.alert_regions)

  region = each.key
  name   = "${var.name}-alerts"
}

resource "aws_sns_topic_subscription" "alerts" {
  for_each = {
    for pair in setproduct(local.alert_regions, var.alert_emails) :
    "${pair[0]} ${pair[1]}" => { region = pair[0], email = pair[1] }
  }

  region    = each.value.region
  topic_arn = aws_sns_topic.alerts[each.value.region].arn
  protocol  = "email"
  endpoint  = each.value.email
}

resource "aws_cloudwatch_metric_alarm" "bedrock" {
  for_each = local.bedrock_alarms

  region            = each.value.region
  alarm_name        = "${var.name} Bedrock ${each.key} per hour"
  alarm_description = "Amazon Bedrock model ${each.value.model_id} had more than ${each.value.limit} ${each.value.what} in an hour in Evidence Lab deployment ${var.name}. Who used it: the admin Token Usage tab. The level is bedrock_alarms in the deployment's settings."

  namespace           = "AWS/Bedrock"
  metric_name         = each.value.metric
  dimensions          = { ModelId = each.value.model_id }
  statistic           = "Sum"
  period              = 3600
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = each.value.limit
  treat_missing_data  = "notBreaching"

  alarm_actions = [aws_sns_topic.alerts[each.value.region].arn]
}

# The daily AI limit (AI_DAILY_COST_LIMIT_USD in extra_environment): the first
# AI request the api or the MCP server refuses each day logs a line starting
# "AI daily limit reached". With alert_emails set, a metric filter counts that
# line in both log groups and an alarm emails the addresses.
locals {
  ai_daily_limit_alarm = length(var.alert_emails) > 0 && contains(keys(var.extra_environment), "AI_DAILY_COST_LIMIT_USD")
}

resource "aws_cloudwatch_log_metric_filter" "ai_daily_limit" {
  for_each = local.ai_daily_limit_alarm ? toset(["api", "mcp"]) : toset([])

  name           = "${var.name}-${each.key}-ai-daily-limit"
  log_group_name = aws_cloudwatch_log_group.this[each.key].name
  pattern        = "\"AI daily limit reached\""

  metric_transformation {
    name      = "AiDailyLimitReached"
    namespace = "EvidenceLab/${var.name}"
    value     = "1"
  }
}

resource "aws_cloudwatch_metric_alarm" "ai_daily_limit" {
  count = local.ai_daily_limit_alarm ? 1 : 0

  alarm_name        = "${var.name} AI daily limit reached"
  alarm_description = "Evidence Lab deployment ${var.name} reached its daily AI limit (AI_DAILY_COST_LIMIT_USD): AI features are paused until 00:00 UTC, search still works. Who used it: the admin Token Usage tab."

  namespace           = "EvidenceLab/${var.name}"
  metric_name         = "AiDailyLimitReached"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0
  treat_missing_data  = "notBreaching"

  alarm_actions = [aws_sns_topic.alerts[var.region].arn]
}

# The database: with alert_emails set, five alarms on the RDS instance warn
# before it runs out of memory, connections, processor or disk. RDS sends these metrics to
# CloudWatch every minute. FreeableMemory and SwapUsage must stay past their
# level for 15 minutes in a row, as in AWS's recommended FreeableMemory alarm,
# so a short burst of work sends no email. DatabaseConnections must stay past
# its level for 5 minutes, as AWS recommends for it. The levels are settings
# (variables.tf), because the right one depends on the instance's memory.
locals {
  database_alarm_definitions = {
    "low on memory" = {
      metric     = "FreeableMemory"
      comparison = "LessThanThreshold"
      threshold  = var.db_alarm_free_memory_mb * 1048576
      minutes    = 15
      what       = "has had less than ${var.db_alarm_free_memory_mb} MB of free memory for 15 minutes. A database short of memory uses its disk as memory, slows down, and can stop accepting connections. Look in pg_stat_activity for heavy or long queries, or choose a bigger db_instance_class. The level is db_alarm_free_memory_mb."
    }
    "using swap" = {
      metric     = "SwapUsage"
      comparison = "GreaterThanThreshold"
      threshold  = var.db_alarm_swap_mb * 1048576
      minutes    = 15
      what       = "has used more than ${var.db_alarm_swap_mb} MB of swap (disk used as memory) for 15 minutes, so it is short of memory and slower. Look in pg_stat_activity for heavy or long queries, or choose a bigger db_instance_class. The level is db_alarm_swap_mb."
    }
    "connections near the limit" = {
      metric     = "DatabaseConnections"
      comparison = "GreaterThanThreshold"
      threshold  = var.db_alarm_connections
      minutes    = 5
      what       = "has had more than ${var.db_alarm_connections} connections for 5 minutes. Beyond max_connections it refuses new ones, and every connection uses memory. See which clients hold them in pg_stat_activity. The level is db_alarm_connections."
    }
    "processor busy" = {
      metric     = "CPUUtilization"
      comparison = "GreaterThanThreshold"
      threshold  = var.db_alarm_cpu_percent
      minutes    = 15
      what       = "has used more than ${var.db_alarm_cpu_percent}% of its processor for 15 minutes, so the site is slow. Look in pg_stat_activity for heavy or long queries, or choose a bigger db_instance_class. The level is db_alarm_cpu_percent."
    }
    "low on disk space" = {
      metric     = "FreeStorageSpace"
      comparison = "LessThanThreshold"
      threshold  = var.db_alarm_free_storage_gb * 1073741824
      minutes    = 15
      what       = "has less than ${var.db_alarm_free_storage_gb} GB of free disk space. A full database stops accepting changes. Raise db_allocated_storage_gb. The level is db_alarm_free_storage_gb."
    }
  }

  database_alarms = { for k, a in local.database_alarm_definitions : k => a if length(var.alert_emails) > 0 }
}

resource "aws_cloudwatch_metric_alarm" "database" {
  for_each = local.database_alarms

  alarm_name        = "${var.name} database ${each.key}"
  alarm_description = "The database of Evidence Lab deployment ${var.name} (RDS instance ${aws_db_instance.main.identifier}) ${each.value.what}"

  namespace           = "AWS/RDS"
  metric_name         = each.value.metric
  dimensions          = { DBInstanceIdentifier = aws_db_instance.main.identifier }
  statistic           = "Average"
  period              = 60
  evaluation_periods  = each.value.minutes
  datapoints_to_alarm = each.value.minutes
  comparison_operator = each.value.comparison
  threshold           = each.value.threshold
  treat_missing_data  = "notBreaching"

  alarm_actions = [aws_sns_topic.alerts[var.region].arn]
}
