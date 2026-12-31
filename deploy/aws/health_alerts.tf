# Email alerts when the site is down, failing, slow or running out of room.
#
# On with health_alerts (the default) once alert_emails is set. They use the
# topics in alerts.tf, which also holds the alarms on the database's memory,
# connections, processor and disk. What each one means and what to do about it:
# docs/admin/cloud-deployment.md, "Alerts on AWS".
#
# The alarms on a service start with services_enabled, so a new deployment's
# first apply, which runs no services yet, doesn't report them as down.
#
# Alarms marked recovers also email when they go back to normal. CloudWatch
# sends that email once when such an alarm is made, too.

locals {
  health_alerts  = var.health_alerts && length(var.alert_emails) > 0
  service_alerts = local.health_alerts && var.services_enabled
  qdrant_alerts  = local.health_alerts && local.qdrant_on_ec2

  # Route 53 and CloudFront keep their metrics in us-east-1, and an alarm must
  # be in the same region as its metric and its topic.
  global_region = "us-east-1"

  certificate_region = local.cloudfront ? local.global_region : var.region

  # The addresses watched from outside the deployment. Each opens a new
  # database connection and asks Qdrant (ui/backend/services/readiness.py).
  # With a blocking allow list the firewall refuses the checkers as it refuses
  # everyone else, so there is nothing to watch from outside.
  outside_checks = local.service_alerts && !(local.cloudfront && local.waf_allow_list && !var.waf_count_only) ? {
    "site"       = "/api/health/ready"
    "MCP server" = "/mcp/health/ready"
  } : {}

  service_names = toset(["api", "mcp", "ui", "embedding"])
  metrics_space = "EvidenceLab/${var.name}"
}

# --- From outside: is the site up? -------------------------------------------

# Route 53 asks each address every 30 seconds from several places in each of
# three regions, the fewest it allows. An answer other than 2xx or 3xx, or none
# within 2 seconds of connecting, is a failure. A place calls the address down
# after 3 in a row, and the check fails when at least 82% of places do.
resource "aws_route53_health_check" "outside" {
  for_each = local.outside_checks

  type              = local.site_https ? "HTTPS" : "HTTP"
  fqdn              = split("://", local.site_url)[1]
  port              = local.site_https ? 443 : 80
  resource_path     = each.value
  request_interval  = 30
  failure_threshold = 3
  regions           = ["us-east-1", "eu-west-1", "ap-southeast-1"]

  tags = { Name = "${var.name} ${each.key}" }
}

resource "aws_cloudwatch_metric_alarm" "outside" {
  for_each = local.outside_checks

  region            = local.global_region
  alarm_name        = "${var.name} ${each.key} down"
  alarm_description = "Evidence Lab deployment ${var.name}: ${local.site_url}${each.value} has failed for 3 minutes when asked from outside the deployment. Open that address: it says whether the database or search failed. If it doesn't open at all, look at the ui service and CloudFront. The reason is in the log group ${aws_cloudwatch_log_group.this[each.key == "site" ? "api" : "mcp"].name}, on the lines starting \"Readiness check failed\"."

  namespace           = "AWS/Route53"
  metric_name         = "HealthCheckStatus"
  dimensions          = { HealthCheckId = aws_route53_health_check.outside[each.key].id }
  statistic           = "Minimum"
  period              = 60
  evaluation_periods  = 3
  datapoints_to_alarm = 3
  comparison_operator = "LessThanThreshold"
  threshold           = 1

  alarm_actions = [aws_sns_topic.alerts[local.global_region].arn]
  ok_actions    = [aws_sns_topic.alerts[local.global_region].arn]
}

# --- Alarms on one metric ----------------------------------------------------

locals {
  health_alarms = merge(
    # ECS reports a service's processor use once a minute for each running
    # copy, so the number of readings is the number of copies.
    { for s in local.service_names : "${s} not running" => {
      namespace  = "AWS/ECS"
      metric     = "CPUUtilization"
      dimensions = { ClusterName = aws_ecs_cluster.main.name, ServiceName = s }
      statistic  = "SampleCount"
      comparison = "LessThanThreshold"
      threshold  = 1
      minutes    = 1
      times      = 10
      missing    = "breaching"
      recovers   = true
      what       = "No copy of the ${s} service has run for 10 minutes. Its events in ECS say why, and its log is ${aws_cloudwatch_log_group.this[s].name}."
    } if local.service_alerts },

    { for s in local.service_names : "${s} processor busy" => {
      namespace  = "AWS/ECS"
      metric     = "CPUUtilization"
      dimensions = { ClusterName = aws_ecs_cluster.main.name, ServiceName = s }
      statistic  = "Average"
      comparison = "GreaterThanThreshold"
      threshold  = var.alert_cpu_percent
      minutes    = 5
      times      = 3
      missing    = "notBreaching"
      recovers   = false
      what       = "The ${s} service has used more than ${var.alert_cpu_percent}% of its processor for 15 minutes, so it answers slowly. Give it more cpu (the ${s} setting). The level is alert_cpu_percent."
    } if local.service_alerts },

    { for s in local.service_names : "${s} low on memory" => {
      namespace  = "AWS/ECS"
      metric     = "MemoryUtilization"
      dimensions = { ClusterName = aws_ecs_cluster.main.name, ServiceName = s }
      statistic  = "Maximum"
      comparison = "GreaterThanThreshold"
      threshold  = var.alert_memory_percent
      minutes    = 5
      times      = 2
      missing    = "notBreaching"
      recovers   = false
      what       = "A copy of the ${s} service has used more than ${var.alert_memory_percent}% of its memory for 10 minutes. At 100% AWS stops it and starts another. Give it more memory (the ${s} setting). The level is alert_memory_percent."
    } if local.service_alerts },

    { for k in ["web app not answering"] : k => {
      namespace  = "AWS/ApplicationELB"
      metric     = "HealthyHostCount"
      dimensions = { LoadBalancer = aws_lb.main.arn_suffix, TargetGroup = aws_lb_target_group.ui.arn_suffix }
      statistic  = "Minimum"
      comparison = "LessThanThreshold"
      threshold  = 1
      minutes    = 1
      times      = 3
      missing    = "notBreaching"
      recovers   = true
      what       = "No copy of the web app (the ui service) has answered the load balancer for 3 minutes, so nobody can open the site. Its log is ${aws_cloudwatch_log_group.this["ui"].name}."
    } if local.service_alerts },

    { for k in ["database refusing connections"] : k => {
      namespace  = local.metrics_space
      metric     = "DatabaseRefusedConnection"
      dimensions = {}
      statistic  = "Sum"
      comparison = "GreaterThanThreshold"
      threshold  = 0
      minutes    = 5
      times      = 1
      missing    = "notBreaching"
      recovers   = false
      what       = "The database refused a connection from the api, the MCP server or a pipeline run: a wrong password, or too many connections. People may be unable to sign in, even while pages still open. If the log says \"password authentication failed\", the password changed and the service still has the old one: force a new deployment of the api and mcp services."
    } if local.health_alerts },

    { for k in ["Redis processor busy"] : k => {
      namespace  = "AWS/ElastiCache"
      metric     = "CPUUtilization"
      dimensions = { CacheClusterId = "${aws_elasticache_replication_group.main.replication_group_id}-001" }
      statistic  = "Average"
      comparison = "GreaterThanThreshold"
      threshold  = var.alert_cpu_percent
      minutes    = 5
      times      = 3
      missing    = "notBreaching"
      recovers   = false
      what       = "Redis, which holds the rate-limit counts, has used more than ${var.alert_cpu_percent}% of its processor for 15 minutes. Choose a bigger redis_node_type. The level is alert_cpu_percent."
    } if local.health_alerts },

    { for k in ["Redis low on memory"] : k => {
      namespace  = "AWS/ElastiCache"
      metric     = "DatabaseMemoryUsagePercentage"
      dimensions = { CacheClusterId = "${aws_elasticache_replication_group.main.replication_group_id}-001" }
      statistic  = "Maximum"
      comparison = "GreaterThanThreshold"
      threshold  = var.alert_memory_percent
      minutes    = 5
      times      = 3
      missing    = "notBreaching"
      recovers   = false
      what       = "Redis, which holds the rate-limit counts, has used more than ${var.alert_memory_percent}% of its memory for 15 minutes. Choose a bigger redis_node_type. The level is alert_memory_percent."
    } if local.health_alerts },

    { for k in ["Qdrant server down"] : k => {
      namespace  = "AWS/EC2"
      metric     = "StatusCheckFailed"
      dimensions = { InstanceId = one(aws_instance.qdrant[*].id) }
      statistic  = "Maximum"
      comparison = "GreaterThanThreshold"
      threshold  = 0
      minutes    = 1
      times      = 10
      missing    = "breaching"
      recovers   = true
      what       = "The Qdrant server has been stopped, or has failed AWS's checks, for 10 minutes. Search doesn't work without it. Start it, or restart it, in the EC2 console: the index is on its disk."
    } if local.qdrant_alerts },

    { for k in ["Qdrant server processor busy"] : k => {
      namespace  = "AWS/EC2"
      metric     = "CPUUtilization"
      dimensions = { InstanceId = one(aws_instance.qdrant[*].id) }
      statistic  = "Average"
      comparison = "GreaterThanThreshold"
      threshold  = var.alert_cpu_percent
      minutes    = 5
      times      = 3
      missing    = "notBreaching"
      recovers   = false
      what       = "The Qdrant server has used more than ${var.alert_cpu_percent}% of its processor for 15 minutes, so searches are slow. Choose a bigger qdrant_instance_type. The level is alert_cpu_percent."
    } if local.qdrant_alerts },

    { for k in ["Qdrant server low on memory"] : k => {
      namespace  = local.metrics_space
      metric     = "mem_used_percent"
      dimensions = { InstanceId = one(aws_instance.qdrant[*].id) }
      statistic  = "Average"
      comparison = "GreaterThanThreshold"
      threshold  = var.alert_memory_percent
      minutes    = 5
      times      = 3
      missing    = "missing"
      recovers   = false
      what       = "The Qdrant server has used more than ${var.alert_memory_percent}% of its memory for 15 minutes. Searches slow down, and Qdrant can be stopped, when it runs out. Choose a bigger qdrant_instance_type. The level is alert_memory_percent. INSUFFICIENT_DATA means the server has stopped sending its memory and disk readings: look at the amazon-cloudwatch-agent service on it."
    } if local.qdrant_alerts },

    { for k in ["Qdrant server low on disk space"] : k => {
      namespace  = local.metrics_space
      metric     = "disk_used_percent"
      dimensions = { InstanceId = one(aws_instance.qdrant[*].id), path = "/", fstype = "xfs" }
      statistic  = "Maximum"
      comparison = "GreaterThanThreshold"
      threshold  = var.qdrant_alert_disk_percent
      minutes    = 5
      times      = 3
      missing    = "missing"
      recovers   = false
      what       = "The Qdrant server's disk is more than ${var.qdrant_alert_disk_percent}% full. When it is full, Qdrant can't save new documents. Raise qdrant_volume_gb. The level is qdrant_alert_disk_percent."
    } if local.qdrant_alerts },
  )
}

resource "aws_cloudwatch_metric_alarm" "health" {
  for_each = local.health_alarms

  alarm_name        = "${var.name} ${each.key}"
  alarm_description = "Evidence Lab deployment ${var.name}: ${each.value.what}"

  namespace           = each.value.namespace
  metric_name         = each.value.metric
  dimensions          = each.value.dimensions
  statistic           = each.value.statistic
  period              = each.value.minutes * 60
  evaluation_periods  = each.value.times
  datapoints_to_alarm = each.value.times
  comparison_operator = each.value.comparison
  threshold           = each.value.threshold
  treat_missing_data  = each.value.missing

  alarm_actions = [aws_sns_topic.alerts[var.region].arn]
  ok_actions    = each.value.recovers ? [aws_sns_topic.alerts[var.region].arn] : []

  # The one alarm that also says when its readings stop, so a monitoring agent
  # that has died on the Qdrant server is noticed.
  insufficient_data_actions = each.key == "Qdrant server low on memory" ? [aws_sns_topic.alerts[var.region].arn] : []
}

# --- Alarms that combine metrics ---------------------------------------------

# Requests that failed on the site's side: the web app, the api or the MCP
# server answered 5xx, or the load balancer could not get an answer.
resource "aws_cloudwatch_metric_alarm" "server_errors" {
  count = local.service_alerts ? 1 : 0

  alarm_name          = "${var.name} server errors"
  alarm_description   = "Evidence Lab deployment ${var.name} answered ${var.web_alert_server_errors} or more requests with a server error (HTTP 5xx) in 5 minutes. The reason is in the log group ${aws_cloudwatch_log_group.this["api"].name} or ${aws_cloudwatch_log_group.this["mcp"].name}. The level is web_alert_server_errors."
  evaluation_periods  = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = var.web_alert_server_errors
  treat_missing_data  = "notBreaching"

  metric_query {
    id          = "errors"
    expression  = "FILL(answered, 0) + FILL(unanswered, 0)"
    label       = "Server errors"
    return_data = true
  }

  dynamic "metric_query" {
    for_each = { answered = "HTTPCode_Target_5XX_Count", unanswered = "HTTPCode_ELB_5XX_Count" }

    content {
      id = metric_query.key
      metric {
        namespace   = "AWS/ApplicationELB"
        metric_name = metric_query.value
        dimensions  = { LoadBalancer = aws_lb.main.arn_suffix }
        stat        = "Sum"
        period      = 300
      }
    }
  }

  alarm_actions = [aws_sns_topic.alerts[var.region].arn]
  ok_actions    = [aws_sns_topic.alerts[var.region].arn]
}

# The time until an answer starts, so a long streamed answer doesn't count as
# slow. Below 100 requests in the 15 minutes, 1 in 100 is a single request,
# which says nothing about the site. The outside checks count as requests too:
# on a quiet site they make up most of them, so one slow page sends no email.
resource "aws_cloudwatch_metric_alarm" "slow" {
  count = local.service_alerts ? 1 : 0

  alarm_name          = "${var.name} slow"
  alarm_description   = "Evidence Lab deployment ${var.name}: over 15 minutes, at least 1 in 100 requests waited more than ${var.web_alert_slow_seconds} seconds for an answer to start. Look at the processor and memory of the api, the database and the Qdrant server. The level is web_alert_slow_seconds."
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = var.web_alert_slow_seconds
  treat_missing_data  = "notBreaching"

  metric_query {
    id          = "slow"
    expression  = "IF(requests >= 100, seconds, 0)"
    label       = "Seconds the slowest 1 in 100 requests waited"
    return_data = true
  }

  metric_query {
    id = "seconds"
    metric {
      namespace   = "AWS/ApplicationELB"
      metric_name = "TargetResponseTime"
      dimensions  = { LoadBalancer = aws_lb.main.arn_suffix }
      stat        = "p99"
      period      = 900
    }
  }

  metric_query {
    id = "requests"
    metric {
      namespace   = "AWS/ApplicationELB"
      metric_name = "RequestCount"
      dimensions  = { LoadBalancer = aws_lb.main.arn_suffix }
      stat        = "Sum"
      period      = 900
    }
  }

  alarm_actions = [aws_sns_topic.alerts[var.region].arn]
}

# Amazon Bedrock's own totals for the region: they count every caller in the
# account, not only this deployment.
resource "aws_cloudwatch_metric_alarm" "ai_failures" {
  count = local.health_alerts && contains(local.bedrock_regions, var.region) ? 1 : 0

  alarm_name          = "${var.name} AI model calls failing"
  alarm_description   = "Amazon Bedrock refused or failed ${var.ai_alert_failures} or more model calls in 15 minutes in ${var.region}, where Evidence Lab deployment ${var.name} calls it. Answers, summaries and briefs may fail. Every caller in the AWS account counts. The log group ${aws_cloudwatch_log_group.this["api"].name} has the error. The level is ai_alert_failures."
  evaluation_periods  = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = var.ai_alert_failures
  treat_missing_data  = "notBreaching"

  metric_query {
    id          = "failures"
    expression  = "FILL(refused, 0) + FILL(failed, 0) + FILL(throttled, 0)"
    label       = "Failed model calls"
    return_data = true
  }

  dynamic "metric_query" {
    for_each = { refused = "InvocationClientErrors", failed = "InvocationServerErrors", throttled = "InvocationThrottles" }

    content {
      id = metric_query.key
      metric {
        namespace   = "AWS/Bedrock"
        metric_name = metric_query.value
        stat        = "Sum"
        period      = 900
      }
    }
  }

  alarm_actions = [aws_sns_topic.alerts[var.region].arn]
}

# --- The domain's certificate ------------------------------------------------

# AWS renews it by itself from 60 days before it expires. Under 30 days, that
# has been failing for a month. The outside checks don't notice an expired one.
resource "aws_cloudwatch_metric_alarm" "certificate" {
  count = local.health_alerts && local.domain ? 1 : 0

  region            = local.certificate_region
  alarm_name        = "${var.name} certificate about to expire"
  alarm_description = "The HTTPS certificate for ${var.domain_name} (Evidence Lab deployment ${var.name}) expires in less than 30 days, and AWS has not renewed it. After that browsers refuse to open the site. Check that its validation record is still in the domain's DNS."

  namespace           = "AWS/CertificateManager"
  metric_name         = "DaysToExpiry"
  dimensions          = { CertificateArn = local.certificate.arn }
  statistic           = "Minimum"
  period              = 86400
  evaluation_periods  = 1
  comparison_operator = "LessThanThreshold"
  threshold           = 30
  treat_missing_data  = "notBreaching"

  alarm_actions = [aws_sns_topic.alerts[local.certificate_region].arn]
}

# --- Refused database connections, from the logs -----------------------------

resource "aws_cloudwatch_log_metric_filter" "database_refused" {
  for_each = local.health_alerts ? toset(["api", "mcp", "pipeline"]) : toset([])

  name           = "${var.name}-${each.key}-database-refused"
  log_group_name = aws_cloudwatch_log_group.this[each.key].name
  # Postgres's own words: a wrong password, and the two ways it says it is full.
  pattern = "?\"password authentication failed\" ?\"too many clients already\" ?\"remaining connection slots\""

  metric_transformation {
    name      = "DatabaseRefusedConnection"
    namespace = local.metrics_space
    value     = "1"
  }
}

# --- Events: something crashed, or a deploy or backup failed -----------------

locals {
  health_events = {
    for k, event in {
      # A container that ended with an error or never started. Copies that a
      # deploy replaces, and one-off tasks that finish normally, don't match.
      "container-stopped" = {
        what = "A container of Evidence Lab deployment ${var.name} crashed or could not start"
        pattern = {
          source      = ["aws.ecs"]
          detail-type = ["ECS Task State Change"]
          detail = {
            clusterArn = [aws_ecs_cluster.main.arn]
            lastStatus = ["STOPPED"]
            "$or" = [
              { stopCode = ["TaskFailedToStart"] },
              { stopCode = ["EssentialContainerExited"], containers = { exitCode = [{ anything-but = [0] }] } },
            ]
          }
        }
        fields  = { group = "$.detail.group", reason = "$.detail.stoppedReason", code = "$.detail.containers[0].exitCode", detail = "$.detail.containers[0].reason", at = "$.detail.stoppedAt" }
        message = "Evidence Lab ${var.name}: <group> stopped at <at>. <reason> <detail> Exit code: <code> (137 usually means it ran out of memory). ECS starts a service again by itself. A pipeline or migrate task has to be run again. Its log is in CloudWatch under /ecs/${var.name}/."
      }

      "deployment-failed" = {
        what = "ECS could not deploy a service of Evidence Lab deployment ${var.name}"
        pattern = {
          source      = ["aws.ecs"]
          detail-type = ["ECS Deployment State Change"]
          resources   = [{ prefix = "${replace(aws_ecs_cluster.main.arn, ":cluster/", ":service/")}/" }]
          detail      = { eventName = ["SERVICE_DEPLOYMENT_FAILED"] }
        }
        fields  = { service = "$.resources[0]", reason = "$.detail.reason" }
        message = "Evidence Lab ${var.name}: a new version of a service did not start, and ECS went back to the one before. Service: <service>. <reason>"
      }

      # RDS's own messages: a restart, a switch to the standby, a failure, or a
      # disk that is nearly full. Backups and maintenance notices don't match.
      "database-event" = {
        what = "RDS reported a problem or a restart of the database of Evidence Lab deployment ${var.name}"
        pattern = {
          source      = ["aws.rds"]
          detail-type = ["RDS DB Instance Event"]
          detail = {
            SourceArn       = [aws_db_instance.main.arn]
            EventCategories = ["availability", "failover", "failure", "low storage"]
          }
        }
        fields  = { message = "$.detail.Message", at = "$.detail.Date" }
        message = "Evidence Lab ${var.name}, database: <message> (<at>)"
      }

      "backup-failed" = {
        what = "A backup of Evidence Lab deployment ${var.name} failed"
        pattern = {
          source      = ["aws.backup"]
          detail-type = ["Backup Job State Change"]
          detail = {
            backupVaultName = aws_backup_vault.main[*].name
            state           = ["FAILED", "ABORTED", "EXPIRED", "PARTIAL"]
          }
        }
        fields  = { what = "$.detail.resourceArn", state = "$.detail.state", reason = "$.detail.statusMessage" }
        message = "Evidence Lab ${var.name}: a scheduled backup ended as <state>. What: <what>. <reason> Start it again from the AWS Backup console."
      }
    } : k => event
    if local.health_alerts && (k != "backup-failed" || var.backups_enabled)
  }
}

resource "aws_cloudwatch_event_rule" "health" {
  for_each = local.health_events

  name          = "${var.name}-${each.key}"
  description   = each.value.what
  event_pattern = jsonencode(each.value.pattern)
}

resource "aws_cloudwatch_event_target" "health" {
  for_each = local.health_events

  rule = aws_cloudwatch_event_rule.health[each.key].name
  arn  = aws_sns_topic.alerts[var.region].arn

  input_transformer {
    input_paths = each.value.fields
    # One JSON string. jsonencode would turn < and > into escapes, and
    # EventBridge would no longer see its placeholders.
    input_template = "\"${each.value.message}\""
  }

  depends_on = [aws_sns_topic_policy.alerts]
}

# EventBridge may publish to the topic only with the topic's own permission.
# Setting a policy replaces the one AWS gives every topic, which is what lets
# the account's alarms publish, so this one names both services. The
# deployment's own functions publish with their roles' permissions.
data "aws_iam_policy_document" "alerts_topic" {
  count = local.health_alerts ? 1 : 0

  statement {
    sid       = "AlarmsAndEventsOfThisAccount"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.alerts[var.region].arn]

    principals {
      type        = "Service"
      identifiers = ["cloudwatch.amazonaws.com", "events.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_sns_topic_policy" "alerts" {
  count = local.health_alerts ? 1 : 0

  arn    = aws_sns_topic.alerts[var.region].arn
  policy = data.aws_iam_policy_document.alerts_topic[0].json
}

# --- The Qdrant server's memory and disk -------------------------------------

# AWS measures a server's processor from outside, but not its memory or disk.
# The start-up script (qdrant-start.sh.tftpl) installs Amazon's CloudWatch
# agent, which sends both once a minute with the server's own role.
locals {
  qdrant_agent_config = jsonencode({
    agent = { region = var.region, metrics_collection_interval = 60, omit_hostname = true }
    metrics = {
      namespace         = local.metrics_space
      append_dimensions = { InstanceId = "$${aws:InstanceId}" }
      metrics_collected = {
        mem  = { measurement = ["mem_used_percent"] }
        disk = { measurement = ["used_percent"], resources = ["/"], drop_device = true }
      }
    }
  })
}

data "aws_iam_policy_document" "qdrant_send_metrics" {
  count = local.qdrant_alerts ? 1 : 0

  # PutMetricData can't be limited to a resource, only to a namespace.
  statement {
    actions   = ["cloudwatch:PutMetricData"]
    resources = ["*"]

    condition {
      test     = "StringEquals"
      variable = "cloudwatch:namespace"
      values   = [local.metrics_space]
    }
  }
}

resource "aws_iam_role_policy" "qdrant_send_metrics" {
  count = local.qdrant_alerts ? 1 : 0

  name   = "send-memory-and-disk-readings"
  role   = aws_iam_role.qdrant[0].id
  policy = data.aws_iam_policy_document.qdrant_send_metrics[0].json
}
