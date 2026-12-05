#!/usr/bin/env bash
# Create an S3 bucket to keep Terraform's state in, and set it up safely.
#
# Usage: deploy/aws/scripts/create-state-bucket.sh BUCKET [REGION]
#
#   BUCKET  Name of the bucket. Bucket names are global across AWS, so pick
#           one nobody else will have.
#   REGION  AWS region for the bucket. Defaults to AWS_REGION, then
#           AWS_DEFAULT_REGION, then us-east-1.
#
# The state holds every key and password Terraform generates, in plain text.
# This script creates the bucket if it does not exist, then always:
#   - blocks all public access
#   - turns on versioning, so an earlier state can be recovered
#   - encrypts new objects by default (SSE-S3 with a bucket key)
#   - refuses any request that does not use HTTPS
# It is safe to run again. Afterwards it prints the backend block to save as
# deploy/aws/backend.tf, and the command that moves an existing local state
# into the bucket.
# Needs the aws CLI. Set AWS_PROFILE to pick the AWS account.
set -euo pipefail

usage="usage: create-state-bucket.sh BUCKET [REGION]"
if [ "$#" -lt 1 ] || [ "$#" -gt 2 ] || [ -z "$1" ]; then
    echo "$usage" >&2
    exit 2
fi
bucket="$1"
region="${2:-${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}}"

# S3 bucket names: 3 to 63 lowercase letters, digits, dots and hyphens,
# starting and ending with a letter or digit.
if ! [[ "$bucket" =~ ^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$ ]]; then
    echo "\"$bucket\" is not a valid S3 bucket name. Use 3 to 63 lowercase letters, digits, dots and hyphens." >&2
    exit 2
fi
if ! [[ "$region" =~ ^[a-z]{2}(-[a-z]+)+-[0-9]+$ ]]; then
    echo "\"$region\" does not look like an AWS region, such as eu-west-1." >&2
    exit 2
fi

account="$(aws sts get-caller-identity --query Account --output text)"
echo "Using AWS account $account, region $region."

if aws s3api head-bucket --bucket "$bucket" --region "$region" >/dev/null 2>&1; then
    echo "Bucket $bucket already exists. Checking its settings."
else
    echo "Creating bucket $bucket."
    # us-east-1 is the default location and refuses a LocationConstraint.
    if [ "$region" = us-east-1 ]; then
        aws s3api create-bucket --bucket "$bucket" --region "$region" >/dev/null
    else
        aws s3api create-bucket --bucket "$bucket" --region "$region" \
            --create-bucket-configuration "LocationConstraint=$region" >/dev/null
    fi
fi

echo "Blocking all public access."
aws s3api put-public-access-block --bucket "$bucket" --region "$region" \
    --public-access-block-configuration \
    "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true"

echo "Turning on versioning."
aws s3api put-bucket-versioning --bucket "$bucket" --region "$region" \
    --versioning-configuration Status=Enabled

echo "Turning on default encryption."
aws s3api put-bucket-encryption --bucket "$bucket" --region "$region" \
    --server-side-encryption-configuration \
    '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"},"BucketKeyEnabled":true}]}'

echo "Refusing requests that do not use HTTPS."
policy="$(
    cat <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "HttpsOnly",
      "Effect": "Deny",
      "Principal": "*",
      "Action": "s3:*",
      "Resource": ["arn:aws:s3:::$bucket", "arn:aws:s3:::$bucket/*"],
      "Condition": {"Bool": {"aws:SecureTransport": "false"}}
    }
  ]
}
EOF
)"
aws s3api put-bucket-policy --bucket "$bucket" --region "$region" --policy "$policy"

cat <<EOF

The bucket is ready. Save this as deploy/aws/backend.tf (git ignores it):

terraform {
  backend "s3" {
    bucket       = "$bucket"
    key          = "evidencelab/terraform.tfstate"
    region       = "$region"
    encrypt      = true
    use_lockfile = true
  }
}

Then move the existing local state into the bucket, if there is one:

  terraform -chdir=deploy/aws init -migrate-state

After that, deploy.sh and teardown.sh use the state in the bucket.
EOF
