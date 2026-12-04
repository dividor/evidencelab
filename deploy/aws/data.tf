# Postgres, Redis, the shared file share, Qdrant and the keys the containers use.

# --- Postgres ---------------------------------------------------------------

data "aws_rds_engine_version" "postgres" {
  engine       = "postgres"
  version      = var.db_engine_version
  default_only = true
}

resource "aws_db_subnet_group" "main" {
  name       = var.name
  subnet_ids = aws_subnet.private[*].id
}

# Server settings that stop connections nobody uses from piling up.
#
# A container that is stopped or loses its network can leave its connections
# open on the server, each holding memory, until the server notices. With TCP
# keepalives the server checks a connection that has been silent for 60
# seconds, every 10 seconds, and closes it after 6 checks go unanswered: about
# 2 minutes after its client went away.
#
# idle_in_transaction_session_timeout ends a session that opened a transaction
# and then sent nothing for db_idle_in_transaction_timeout_minutes, so a client
# stuck part-way through can't hold a connection for good. Postgres counts the
# time from the session's last statement, so long migrations and restores,
# which keep sending statements, are not affected.
#
# max_connections is left to RDS, which sets it from the instance's memory.
# There is no server-wide statement_timeout, because migrations and restores
# run statements that take a long time.
#
# All four settings are dynamic: AWS's RDS for PostgreSQL parameter list marks
# the keepalives Dynamic, and PostgreSQL lets any session change
# idle_in_transaction_session_timeout, so none needs a restart when its value
# changes. Switching a database to this group is different: AWS applies a newly
# associated group's settings, dynamic ones included, only after the next
# reboot. A new database starts with the group. An existing one shows the group
# as "pending-reboot" until it is restarted once (docs/admin/cloud-deployment.md).
# https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Appendix.PostgreSQL.CommonDBATasks.Parameters.html
# https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_WorkingWithParamGroups.Associating.html
#
# The family follows db_engine_version (postgres17 for 17). After upgrading an
# existing database to a new major version, set db_engine_version to match, so
# the group's family matches the database. A name prefix and
# create_before_destroy let Terraform make the new family's group and move the
# database to it before deleting the old one.
resource "aws_db_parameter_group" "main" {
  name_prefix = "${var.name}-"
  family      = data.aws_rds_engine_version.postgres.parameter_group_family
  description = "Evidence Lab: close connections whose client has gone"

  parameter {
    name  = "tcp_keepalives_idle"
    value = "60"
  }
  parameter {
    name  = "tcp_keepalives_interval"
    value = "10"
  }
  parameter {
    name  = "tcp_keepalives_count"
    value = "6"
  }
  # In milliseconds; 0 turns it off.
  parameter {
    name  = "idle_in_transaction_session_timeout"
    value = tostring(var.db_idle_in_transaction_timeout_minutes * 60000)
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_db_instance" "main" {
  identifier           = var.name
  engine               = "postgres"
  engine_version       = data.aws_rds_engine_version.postgres.version_actual
  instance_class       = var.db_instance_class
  parameter_group_name = aws_db_parameter_group.main.name

  db_name  = "evidencelab"
  username = "evidencelab"
  # RDS creates the password and keeps it in Secrets Manager, so it never
  # passes through Terraform.
  manage_master_user_password = true

  allocated_storage      = var.db_allocated_storage_gb
  storage_type           = "gp3"
  storage_encrypted      = true
  multi_az               = var.db_multi_az
  db_subnet_group_name   = aws_db_subnet_group.main.name
  vpc_security_group_ids = [aws_security_group.data.id]
  publicly_accessible    = false

  backup_retention_period    = var.db_backup_retention_days
  deletion_protection        = var.deletion_protection
  skip_final_snapshot        = var.db_skip_final_snapshot
  final_snapshot_identifier  = var.db_skip_final_snapshot ? null : "${var.name}-final"
  auto_minor_version_upgrade = true
  apply_immediately          = true

  # With security_logs, Postgres's log goes to CloudWatch (security_logs.tf).
  enabled_cloudwatch_logs_exports = local.security_logs ? ["postgresql"] : []

  # The version is db_engine_version's default minor version when the database
  # is created; after that AWS applies minor upgrades itself in the maintenance
  # window. Following the default on every run would make a deploy upgrade
  # (and restart) the database, or try to undo an upgrade AWS already made. So
  # changing db_engine_version only affects a new database: an existing one
  # moves to a new major version by an RDS upgrade, or by being recreated.
  lifecycle {
    ignore_changes = [engine_version]
  }

  depends_on = [aws_cloudwatch_log_group.postgres]
}

# The certificate authorities RDS signs its server certificates with, so the
# containers can check the database's certificate (PGSSLMODE=verify-full).
data "http" "rds_ca_bundle" {
  url = "https://truststore.pki.rds.amazonaws.com/${var.region}/${var.region}-bundle.pem"
}

# --- Redis (shared rate-limit counts) ---------------------------------------

resource "aws_elasticache_subnet_group" "main" {
  name       = var.name
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_elasticache_replication_group" "main" {
  replication_group_id       = var.name
  description                = "Evidence Lab rate-limit counts"
  engine                     = "valkey"
  node_type                  = var.redis_node_type
  num_cache_clusters         = 1
  port                       = 6379
  subnet_group_name          = aws_elasticache_subnet_group.main.name
  security_group_ids         = [aws_security_group.data.id]
  transit_encryption_enabled = true
  at_rest_encryption_enabled = true
  apply_immediately          = true
}

# --- Shared file share (/app/data) ------------------------------------------

resource "aws_efs_file_system" "data" {
  creation_token   = "${var.name}-data"
  encrypted        = true
  performance_mode = "generalPurpose"
  throughput_mode  = "elastic"

  tags = { Name = "${var.name}-data" }
}

resource "aws_efs_mount_target" "data" {
  count           = 2
  file_system_id  = aws_efs_file_system.data.id
  subnet_id       = aws_subnet.private[count.index].id
  security_groups = [aws_security_group.data.id]
}

# --- Qdrant -----------------------------------------------------------------

locals {
  qdrant_on_ec2 = var.qdrant_url == ""
  qdrant_url    = local.qdrant_on_ec2 ? "http://${aws_instance.qdrant[0].private_ip}:6333" : var.qdrant_url
  qdrant_key    = local.qdrant_on_ec2 ? random_password.qdrant_api_key.result : var.qdrant_api_key
  qdrant_image  = "qdrant/qdrant:v1.18.3"
}

resource "random_password" "qdrant_api_key" {
  length  = 40
  special = false
}

data "aws_ssm_parameter" "al2023_arm64" {
  count = local.qdrant_on_ec2 ? 1 : 0
  name  = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64"
}

resource "aws_instance" "qdrant" {
  count                  = local.qdrant_on_ec2 ? 1 : 0
  ami                    = data.aws_ssm_parameter.al2023_arm64[0].value
  instance_type          = var.qdrant_instance_type
  subnet_id              = aws_subnet.private[0].id
  vpc_security_group_ids = [aws_security_group.data.id]

  metadata_options {
    http_tokens = "required"
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = var.qdrant_volume_gb
    encrypted   = true
  }

  # Docker runs Qdrant with its storage on the instance's disk, restarting it
  # with the instance. Changing the key or image replaces the instance, and
  # with it the index on its disk.
  user_data_replace_on_change = true
  user_data                   = <<-EOT
    #!/bin/bash
    set -euo pipefail
    dnf install -y docker
    systemctl enable --now docker
    mkdir -p /var/lib/qdrant/storage
    docker run -d --name qdrant --restart always -p 6333:6333 \
      -v /var/lib/qdrant/storage:/qdrant/storage \
      -e QDRANT__SERVICE__API_KEY='${random_password.qdrant_api_key.result}' \
      ${local.qdrant_image}
  EOT

  tags = { Name = "${var.name}-qdrant" }

  # The image is Amazon Linux's newest when the instance is created. AWS
  # publishes new ones every few weeks; following them would replace the
  # instance on the next deploy and delete Qdrant's index with its disk.
  lifecycle {
    ignore_changes = [ami]
  }

  depends_on = [aws_nat_gateway.main, aws_route_table_association.private]
}

# --- Keys -------------------------------------------------------------------

resource "random_password" "api_secret_key" {
  length  = 64
  special = false
}

resource "random_password" "auth_secret_key" {
  length  = 64
  special = false
}

# KEY_ENCRYPTION_KEY must be a Fernet key: 32 random bytes in URL-safe base64.
resource "random_bytes" "key_encryption_key" {
  length = 32
}

locals {
  app_secrets = {
    API_SECRET_KEY     = random_password.api_secret_key.result
    AUTH_SECRET_KEY    = random_password.auth_secret_key.result
    KEY_ENCRYPTION_KEY = replace(replace(random_bytes.key_encryption_key.base64, "+", "-"), "/", "_")
    QDRANT_API_KEY     = local.qdrant_key
  }
}

locals {
  secret_recovery_window_days = var.deletion_protection ? 7 : 0
}

resource "aws_secretsmanager_secret" "app" {
  name = "${var.name}/app"
  # Delete straight away on destroy, so a new deployment can reuse the name.
  # With deletion_protection, a deleted secret can be recovered for 7 days.
  recovery_window_in_days = local.secret_recovery_window_days
}

resource "aws_secretsmanager_secret_version" "app" {
  secret_id     = aws_secretsmanager_secret.app.id
  secret_string = jsonencode(local.app_secrets)
}

# Model provider keys. Terraform creates the secret but never its value:
# scripts/deploy.sh puts the values in from your environment, so they stay out
# of the Terraform state. Containers fail to start if a named key is missing.
resource "aws_secretsmanager_secret" "providers" {
  name                    = "${var.name}/providers"
  recovery_window_in_days = local.secret_recovery_window_days
}

# --- Web app image registry -------------------------------------------------

resource "aws_ecr_repository" "ui" {
  name                 = "${var.name}/ui"
  image_tag_mutability = "MUTABLE"
  force_delete         = true
}
