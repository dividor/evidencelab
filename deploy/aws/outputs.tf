output "site_url" {
  description = "Where the site is served."
  value       = local.site_url
}

output "name" {
  value = var.name
}

output "region" {
  value = var.region
}

output "services_enabled" {
  value = var.services_enabled
}

output "providers_secret_id" {
  description = "Secret the model provider keys go in (scripts/deploy.sh fills it)."
  value       = aws_secretsmanager_secret.providers.id
}

output "provider_secret_names" {
  value = var.provider_secret_names
}

output "cluster" {
  description = "ECS cluster name."
  value       = aws_ecs_cluster.main.name
}

output "ui_repository_url" {
  description = "ECR repository the web app image is pushed to."
  value       = aws_ecr_repository.ui.repository_url
}

output "ui_image_tag" {
  description = "Tag of the web app image the ui service runs."
  value       = aws_ssm_parameter.ui_image_tag.insecure_value
}

output "ui_image_tag_parameter" {
  description = "SSM parameter scripts/build-ui-image.sh records each new web app image tag in."
  value       = aws_ssm_parameter.ui_image_tag.name
}

output "redis_replication_group_id" {
  description = "ElastiCache replication group; the upgrade notes make its password required with it."
  value       = aws_elasticache_replication_group.main.replication_group_id
}

output "redis_auth_token" {
  description = "Redis password, for the one-off command in the upgrade notes that makes it required."
  value       = random_password.redis_auth_token.result
  sensitive   = true
}

output "anonymous_access" {
  description = "Whether the web app image is built with the API key (scripts/build-ui-image.sh reads this)."
  value       = var.anonymous_access
}

output "app_secret_id" {
  description = "Secret holding the generated app keys, including API_SECRET_KEY."
  value       = aws_secretsmanager_secret.app.id
}

output "user_module" {
  description = "Sign-in mode; the web app image must be built with the same value."
  value       = var.user_module
}

output "private_subnet_ids" {
  description = "Subnets the migrate and pipeline tasks run in."
  value       = aws_subnet.private[*].id
}

output "tasks_security_group_id" {
  value = aws_security_group.tasks.id
}

output "migrate_task_definition" {
  value = aws_ecs_task_definition.app["migrate"].family
}

output "pipeline_task_definition" {
  value = aws_ecs_task_definition.app["pipeline"].family
}

output "restore_task_definition" {
  value = aws_ecs_task_definition.app["restore"].family
}

output "database_name" {
  description = "The Postgres database the app uses; scripts/restore-data.sh replaces it."
  value       = aws_db_instance.main.db_name
}

output "transfer_bucket" {
  description = "S3 bucket to upload a Postgres export and a data archive to, for scripts/restore-data.sh."
  value       = aws_s3_bucket.transfer.bucket
}

output "log_groups" {
  description = "CloudWatch log group of each service and task."
  value       = { for k, g in aws_cloudwatch_log_group.this : k => g.name }
}

output "cloudfront_distribution_id" {
  description = "CloudFront distribution in front of the site (null without cloudfront_enabled)."
  value       = one(aws_cloudfront_distribution.site[*].id)
}

output "waf_allow_list_blocks" {
  description = "Whether the WAF lets in only waf_allowed_ip_ranges: a list is set and waf_count_only is false. scripts/check-site.sh then checks the site through AWS, because the machine running it may not be on the list."
  value       = local.cloudfront && local.waf_allow_list && !var.waf_count_only
}

output "ui_target_group_arn" {
  description = "The load balancer's target group for the web app (ui)."
  value       = aws_lb_target_group.ui.arn
}

output "waf_web_acl_name" {
  description = "AWS WAF web ACL on the CloudFront distribution, in us-east-1 (null without cloudfront_enabled)."
  value       = one(aws_wafv2_web_acl.site[*].name)
}

output "config_json_path" {
  description = "config.json the deployment runs with; the web app image is built from the same file."
  value       = var.config_json_path
}

output "customize_assets_dir" {
  description = "Branding folder the web app image is built with (empty: CUSTOMIZE_ASSETS or the stock customize/ folder)."
  value       = var.customize_assets_dir
}

output "deletion_protection" {
  description = "Whether the deployment's data is protected against deletion; teardown.sh refuses to run while it is true."
  value       = var.deletion_protection
}

output "certificate_validation_records" {
  description = "Without a route53_zone_id: the records to add to the domain's DNS so ACM issues the certificate (empty without a domain_name, or with Route 53, which gets them from Terraform). Leave them in place: ACM renews the certificate with them."
  value = local.domain && !local.route53 ? [
    for o in local.certificate.domain_validation_options : {
      name  = o.resource_record_name
      type  = o.resource_record_type
      value = o.resource_record_value
    }
  ] : []
}

output "certificate_status" {
  description = "The domain's ACM certificate status, for example PENDING_VALIDATION or ISSUED (null without a domain_name)."
  value       = local.domain ? local.certificate.status : null
}

output "domain_dns_record" {
  description = "Without a route53_zone_id: the record that points the domain at the site, to add to the domain's DNS once domain_certificate_validated is true and applied (null otherwise). A CNAME cannot sit at a zone's apex: there the zone has to move to Route 53."
  value = local.domain_ready && !local.route53 ? {
    name  = var.domain_name
    type  = "CNAME"
    value = local.cloudfront ? aws_cloudfront_distribution.site[0].domain_name : aws_lb.main.dns_name
  } : null
}
