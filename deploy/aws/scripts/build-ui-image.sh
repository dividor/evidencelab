#!/usr/bin/env bash
# Build the web app image with this deployment's settings and push it to the
# deployment's ECR repository.
#
# Usage: deploy/aws/scripts/build-ui-image.sh
#
# The repository refuses to overwrite a tag, so each build gets a tag of its
# own: the checkout's commit and the time, such as 7eabf5f7-20261203T101500Z.
# After the push, the script records the tag in the deployment's
# <name>/ui-image-tag parameter. The next terraform apply points the ui
# service at it (deploy.sh does that straight after).
#
# Run after the first `terraform apply` in deploy/aws. The build fixes the
# sign-in mode and the data sources from config.json into the page, so it
# uses the same config.json and sign-in mode as the deployment, read from the
# Terraform outputs. With anonymous_access, the page also carries the API key
# (read from Secrets Manager), so visitors can use the site without signing
# in, and anyone can read that key from the page.
#
# Needs docker (with buildx), git, the aws CLI and terraform. Set TERRAFORM to run
# terraform some other way, and AWS_PROFILE to pick the AWS account.
#
# Branding comes from the customize_assets_dir setting (relative to
# deploy/aws). When that is empty, CUSTOMIZE_ASSETS points at the branding
# folder, and without it the stock customize/ folder is used.
set -euo pipefail

here="$(cd "$(dirname "$0")/.." && pwd)"
repo_root="$(cd "$here/../.." && pwd)"
tf="${TERRAFORM:-terraform}"

output() { $tf -chdir="$here" output -raw "$1"; }

repo_url="$(output ui_repository_url)"
tag_parameter="$(output ui_image_tag_parameter)"
tag="$(git -C "$repo_root" rev-parse --short=8 HEAD)-$(date -u +%Y%m%dT%H%M%SZ)"
region="$(output region)"
user_module="$(output user_module)"
site_url="$(output site_url)"
config_path="$(output config_json_path)"
anonymous_access="$(output anonymous_access)"
customize_dir="$(output customize_assets_dir)"

if [ -n "$customize_dir" ]; then
    customize="$(cd "$here" && cd "$customize_dir" && pwd)"
else
    customize="${CUSTOMIZE_ASSETS:-$repo_root/customize}"
fi

api_key=""
if [ "$anonymous_access" = true ]; then
    api_key="$(aws secretsmanager get-secret-value --region "$region" \
        --secret-id "$(output app_secret_id)" --query SecretString --output text |
        python3 -c 'import json, sys; print(json.load(sys.stdin)["API_SECRET_KEY"])')"
fi

# The key goes to the build as a secret, not a build argument, and the page is
# always built afresh, so a cached page can't keep an old key (see
# ui/frontend/Dockerfile.prod).
export REACT_APP_API_KEY="$api_key"

# The Dockerfile reads config.json from a build context of its own.
config_dir="$(mktemp -d)"
trap 'rm -rf "$config_dir"' EXIT
(cd "$here" && cp "$config_path" "$config_dir/config.json")

registry="${repo_url%%/*}"

echo "Building $repo_url:$tag (sign-in mode $user_module, anonymous access $anonymous_access, site $site_url, branding $customize)"
docker buildx build \
    --platform linux/arm64 \
    --file "$repo_root/ui/frontend/Dockerfile.prod" \
    --build-context config="$config_dir" \
    --build-context customize="$customize" \
    --build-arg REACT_APP_API_BASE_URL=/api \
    --build-arg REACT_APP_USER_MODULE="$user_module" \
    --secret id=react_app_api_key,env=REACT_APP_API_KEY \
    --no-cache-filter builder \
    --build-arg REACT_APP_SITE_URL="$site_url" \
    --tag "$repo_url:$tag" \
    --load \
    "$repo_root"

# Push separately from the build, signing in again before each attempt: a
# long build can outlast the registry session, and a push can drop mid-way.
for attempt in 1 2 3; do
    aws ecr get-login-password --region "$region" |
        docker login --username AWS --password-stdin "$registry" >/dev/null
    if docker push "$repo_url:$tag"; then
        echo "Pushed $repo_url:$tag"
        aws ssm put-parameter --region "$region" --name "$tag_parameter" \
            --value "$tag" --overwrite >/dev/null
        echo "Recorded $tag in $tag_parameter"
        exit 0
    fi
    echo "Push attempt $attempt failed." >&2
    sleep 10
done
echo "Could not push $repo_url:$tag after 3 attempts." >&2
exit 1
