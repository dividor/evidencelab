# The database password: how often it changes, and the restart that follows.
#
# RDS makes the password and keeps it in Secrets Manager
# (manage_master_user_password, data.tf), and changes it on a schedule: every
# 7 days unless told otherwise. ECS copies it into a container once, when the
# task starts (POSTGRES_PASSWORD, ecs.tf). In December 2026 a change broke
# sign-in on a production deployment for two days, because running tasks kept
# the old password. The app now reads the password again from Secrets Manager
# when the database refuses it (pipeline/db/postgres_password.py).
#
# So the password changes only on db_credentials_rotation_schedule (by default the
# first Saturday of each quarter), and when it has changed, the api and mcp
# services are restarted: an EventBridge rule on Secrets Manager's "Secret
# Label Updated" event for this secret starts a state machine that forces a new
# deployment of each. ECS starts the new task before stopping the old one, so
# the site stays up; until then the old task connects with the new password it
# read itself. So does a pipeline run that spans a change. Migrate tasks are
# short and read the password when they start.
#
# A restart that fails emails alert_emails (alerts.tf), when set.

locals {
  db_password_restart_services = ["api", "mcp"]

  # The state machine: force a new deployment of each service, side by side,
  # retrying a failed call.
  db_password_restart_definition = {
    Comment = "Restart the services that hold the database password, after RDS changed it"
    StartAt = "Restart"
    States = {
      Restart = {
        Type = "Parallel"
        End  = true
        Branches = [for s in local.db_password_restart_services : {
          StartAt = s
          States = {
            (s) = {
              Type     = "Task"
              Resource = "arn:aws:states:::aws-sdk:ecs:updateService"
              Parameters = {
                Cluster            = aws_ecs_cluster.main.arn
                Service            = s
                ForceNewDeployment = true
              }
              Retry = [{
                ErrorEquals     = ["States.ALL"]
                IntervalSeconds = 30
                MaxAttempts     = 5
                BackoffRate     = 2
              }]
              End = true
            }
          }
        }]
      }
    }
  }

  # Secrets Manager's own event when this secret has a new current password.
  # Unlike RotationSucceeded, which reaches EventBridge through CloudTrail, it
  # needs no CloudTrail trail in the account.
  db_password_changed_pattern = {
    source      = ["aws.secretsmanager"]
    detail-type = ["Secret Label Updated"]
    resources   = [aws_db_instance.main.master_user_secret[0].secret_arn]
    detail      = { labelUpdated = ["AWSCURRENT"] }
  }
}

# rotate_immediately = false only sets the schedule: applying this doesn't
# change the password. The schedule is a cron expression because, with a number
# of days, AWS may still make the change that the old schedule had booked. RDS
# changes the password at some point in the hour that starts at the set time.
resource "aws_secretsmanager_secret_rotation" "db_password" {
  secret_id          = aws_db_instance.main.master_user_secret[0].secret_arn
  rotate_immediately = false

  rotation_rules {
    schedule_expression = var.db_credentials_rotation_schedule
    duration            = "1h"
  }
}

# --- Restart after a change ------------------------------------------------

data "aws_iam_policy_document" "states_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["states.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "db_password_restart" {
  name               = "${var.name}-db-password-restart"
  assume_role_policy = data.aws_iam_policy_document.states_assume.json
}

# It may force a new deployment of the api and mcp services and nothing else.
data "aws_iam_policy_document" "db_password_restart" {
  statement {
    actions   = ["ecs:UpdateService"]
    resources = [for s in local.db_password_restart_services : aws_ecs_service.backend[s].id]
  }
}

resource "aws_iam_role_policy" "db_password_restart" {
  name   = "restart-services"
  role   = aws_iam_role.db_password_restart.id
  policy = data.aws_iam_policy_document.db_password_restart.json
}

resource "aws_sfn_state_machine" "db_password_restart" {
  name       = "${var.name}-db-password-restart"
  role_arn   = aws_iam_role.db_password_restart.arn
  definition = jsonencode(local.db_password_restart_definition)
}

resource "aws_cloudwatch_event_rule" "db_password_changed" {
  name          = "${var.name}-db-password-changed"
  description   = "RDS changed the database password of Evidence Lab deployment ${var.name}"
  event_pattern = jsonencode(local.db_password_changed_pattern)
}

data "aws_iam_policy_document" "events_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "db_password_changed" {
  name               = "${var.name}-db-password-changed"
  assume_role_policy = data.aws_iam_policy_document.events_assume.json
}

data "aws_iam_policy_document" "db_password_changed" {
  statement {
    actions   = ["states:StartExecution"]
    resources = [aws_sfn_state_machine.db_password_restart.arn]
  }
}

resource "aws_iam_role_policy" "db_password_changed" {
  name   = "start-restart"
  role   = aws_iam_role.db_password_changed.id
  policy = data.aws_iam_policy_document.db_password_changed.json
}

resource "aws_cloudwatch_event_target" "db_password_changed" {
  rule     = aws_cloudwatch_event_rule.db_password_changed.name
  arn      = aws_sfn_state_machine.db_password_restart.arn
  role_arn = aws_iam_role.db_password_changed.arn
}

resource "aws_cloudwatch_metric_alarm" "db_password_restart_failed" {
  count = length(var.alert_emails) > 0 ? 1 : 0

  alarm_name        = "${var.name} restart after database password change failed"
  alarm_description = "RDS changed the database password of Evidence Lab deployment ${var.name}, and restarting the api and mcp services failed. Until they restart, new database connections are refused: force a new deployment of both by hand."

  namespace           = "AWS/States"
  metric_name         = "ExecutionsFailed"
  dimensions          = { StateMachineArn = aws_sfn_state_machine.db_password_restart.arn }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = 1
  treat_missing_data  = "notBreaching"

  alarm_actions = [aws_sns_topic.alerts[var.region].arn]
}
