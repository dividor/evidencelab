# Security logs (security_logs): records of who reached the site and what the
# network and database did, kept for security_log_retention_days. Off by
# default, so test deployments cost nothing extra. When on:
#
# - The load balancer writes one line per request to the logs bucket, under
#   alb/.
# - VPC flow logs, a record of every network connection in and out of the
#   VPC (addresses, ports, bytes, accepted or rejected), go to the logs
#   bucket, under vpc-flow-logs/.
# - With cloudfront_enabled, CloudFront writes one line per request to the
#   logs bucket, under cloudfront/, and AWS WAF writes one record per request
#   it checked, with the rule that matched, to its own bucket in us-east-1.
#   WAF requires that bucket's name to start with aws-waf-logs-. The cookie,
#   authorization and x-api-key headers are left out of the WAF records, so
#   sign-in tokens and API keys never reach the log.
# - Postgres's own log (connections, errors, slow statements if configured)
#   goes to the CloudWatch log group /aws/rds/instance/<name>/postgresql.
#
# Both buckets block public access, encrypt what they store, refuse plain
# HTTP and delete files older than the retention. Teardown deletes them with
# everything in them.

locals {
  security_logs = var.security_logs
  waf_logs      = local.security_logs && local.cloudfront

  # The buckets that exist, and the region each is in. The keys are known
  # before apply, so the shared settings below can loop over them.
  security_log_buckets = merge(
    local.security_logs ? { site = { region = var.region } } : {},
    local.waf_logs ? { waf = { region = "us-east-1" } } : {},
  )
  security_log_bucket = {
    site = one(aws_s3_bucket.security_logs)
    waf  = one(aws_s3_bucket.waf_logs)
  }

  # Where each service writes in the logs bucket.
  alb_log_prefix        = "alb"
  cloudfront_log_prefix = "cloudfront/"
  flow_log_prefix       = "vpc-flow-logs"
}

# --- Buckets ----------------------------------------------------------------

resource "aws_s3_bucket" "security_logs" {
  count         = local.security_logs ? 1 : 0
  bucket_prefix = "${var.name}-security-logs-"
  force_destroy = true
}

resource "aws_s3_bucket" "waf_logs" {
  count         = local.waf_logs ? 1 : 0
  region        = "us-east-1"
  bucket_prefix = "aws-waf-logs-${var.name}-"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "security_logs" {
  for_each                = local.security_log_buckets
  region                  = each.value.region
  bucket                  = local.security_log_bucket[each.key].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# S3-managed keys (SSE-S3): the only encryption load balancer logs accept.
resource "aws_s3_bucket_server_side_encryption_configuration" "security_logs" {
  for_each = local.security_log_buckets
  region   = each.value.region
  bucket   = local.security_log_bucket[each.key].id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "security_logs" {
  for_each = local.security_log_buckets
  region   = each.value.region
  bucket   = local.security_log_bucket[each.key].id

  rule {
    id     = "delete-old-logs"
    status = "Enabled"
    filter {}

    expiration {
      days = var.security_log_retention_days
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
}

# --- CloudFront's access to the logs bucket ----------------------------------

# CloudFront's standard (legacy) logs are written through a bucket ACL (access
# control list), the older way S3 grants access. The bucket must allow ACLs,
# and the ACL must give AWS's log delivery account (awslogsdelivery) full
# control. Terraform sets that ACL itself, so CloudFront has nothing to add
# and later plans show no change.
resource "aws_s3_bucket_ownership_controls" "security_logs" {
  count  = local.waf_logs ? 1 : 0
  bucket = aws_s3_bucket.security_logs[0].id

  rule {
    object_ownership = "BucketOwnerPreferred"
  }
}

data "aws_canonical_user_id" "current" {
  count = local.waf_logs ? 1 : 0
}

data "aws_cloudfront_log_delivery_canonical_user_id" "current" {
  count = local.waf_logs ? 1 : 0
}

resource "aws_s3_bucket_acl" "security_logs" {
  count  = local.waf_logs ? 1 : 0
  bucket = aws_s3_bucket.security_logs[0].id

  access_control_policy {
    owner {
      id = data.aws_canonical_user_id.current[0].id
    }

    grant {
      permission = "FULL_CONTROL"
      grantee {
        type = "CanonicalUser"
        id   = data.aws_canonical_user_id.current[0].id
      }
    }

    grant {
      permission = "FULL_CONTROL"
      grantee {
        type = "CanonicalUser"
        id   = data.aws_cloudfront_log_delivery_canonical_user_id.current[0].id
      }
    }
  }

  depends_on = [aws_s3_bucket_ownership_controls.security_logs]
}

# --- Bucket policies ----------------------------------------------------------

locals {
  account_id = data.aws_caller_identity.current.account_id
}

data "aws_iam_policy_document" "security_logs_bucket" {
  count = local.security_logs ? 1 : 0

  # Every request must use HTTPS.
  statement {
    sid       = "HttpsOnly"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.security_logs[0].arn, "${aws_s3_bucket.security_logs[0].arn}/*"]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }

  # The load balancer's log delivery service, as AWS's current instructions
  # give it.
  statement {
    sid       = "LoadBalancerLogs"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.security_logs[0].arn}/${local.alb_log_prefix}/AWSLogs/${local.account_id}/*"]
    principals {
      type        = "Service"
      identifiers = ["logdelivery.elasticloadbalancing.amazonaws.com"]
    }
  }

  # VPC flow logs, delivered by the CloudWatch Logs delivery service, only for
  # this account.
  statement {
    sid       = "FlowLogsWrite"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.security_logs[0].arn}/${local.flow_log_prefix}/AWSLogs/${local.account_id}/*"]
    principals {
      type        = "Service"
      identifiers = ["delivery.logs.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "s3:x-amz-acl"
      values   = ["bucket-owner-full-control"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }

  statement {
    sid       = "FlowLogsCheck"
    actions   = ["s3:GetBucketAcl", "s3:ListBucket"]
    resources = [aws_s3_bucket.security_logs[0].arn]
    principals {
      type        = "Service"
      identifiers = ["delivery.logs.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
}

data "aws_iam_policy_document" "waf_logs_bucket" {
  count = local.waf_logs ? 1 : 0

  statement {
    sid       = "HttpsOnly"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.waf_logs[0].arn, "${aws_s3_bucket.waf_logs[0].arn}/*"]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }

  # WAF's logs, delivered by the CloudWatch Logs delivery service, only for
  # this account.
  statement {
    sid       = "WafLogsWrite"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.waf_logs[0].arn}/AWSLogs/${local.account_id}/*"]
    principals {
      type        = "Service"
      identifiers = ["delivery.logs.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "s3:x-amz-acl"
      values   = ["bucket-owner-full-control"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }

  statement {
    sid       = "WafLogsCheck"
    actions   = ["s3:GetBucketAcl", "s3:ListBucket"]
    resources = [aws_s3_bucket.waf_logs[0].arn]
    principals {
      type        = "Service"
      identifiers = ["delivery.logs.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
}

resource "aws_s3_bucket_policy" "security_logs" {
  count  = local.security_logs ? 1 : 0
  bucket = aws_s3_bucket.security_logs[0].id
  policy = data.aws_iam_policy_document.security_logs_bucket[0].json
  # The public access block must exist first, or AWS may refuse the policy.
  depends_on = [aws_s3_bucket_public_access_block.security_logs]
}

resource "aws_s3_bucket_policy" "waf_logs" {
  count      = local.waf_logs ? 1 : 0
  region     = "us-east-1"
  bucket     = aws_s3_bucket.waf_logs[0].id
  policy     = data.aws_iam_policy_document.waf_logs_bucket[0].json
  depends_on = [aws_s3_bucket_public_access_block.security_logs]
}

# --- What writes to them ------------------------------------------------------

resource "aws_flow_log" "vpc" {
  count                    = local.security_logs ? 1 : 0
  vpc_id                   = aws_vpc.main.id
  traffic_type             = "ALL"
  log_destination_type     = "s3"
  log_destination          = "${aws_s3_bucket.security_logs[0].arn}/${local.flow_log_prefix}/"
  max_aggregation_interval = 600

  depends_on = [aws_s3_bucket_policy.security_logs]
}

resource "aws_wafv2_web_acl_logging_configuration" "site" {
  count                   = local.waf_logs ? 1 : 0
  region                  = "us-east-1"
  resource_arn            = aws_wafv2_web_acl.site[0].arn
  log_destination_configs = [aws_s3_bucket.waf_logs[0].arn]

  # Sign-in cookies and API keys stay out of the log.
  redacted_fields {
    single_header {
      name = "cookie"
    }
  }
  redacted_fields {
    single_header {
      name = "authorization"
    }
  }
  redacted_fields {
    single_header {
      name = "x-api-key"
    }
  }

  depends_on = [aws_s3_bucket_policy.waf_logs]
}

# RDS creates this group itself if it is missing, with no retention. Creating
# it first (aws_db_instance depends on it) keeps the retention in Terraform.
resource "aws_cloudwatch_log_group" "postgres" {
  count             = local.security_logs ? 1 : 0
  name              = "/aws/rds/instance/${var.name}/postgresql"
  retention_in_days = var.security_log_retention_days
}
