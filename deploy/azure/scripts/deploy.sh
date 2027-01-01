#!/usr/bin/env bash
# Deploy Evidence Lab to Azure Container Apps, end to end.
#
# Usage: deploy/azure/scripts/deploy.sh [--demo DOCS] [--yes]
#
#   --demo DOCS  Also download and process DOCS World Bank demo documents,
#                with the demo data source from scripts/demo/run_demo.py and
#                the deployment's own Azure AI Foundry models. The site is
#                then usable without signing in: the web app is built with
#                the API key (anonymous_access).
#   --yes        Apply Terraform changes without asking first.
#
# Steps:
#   1. terraform apply: resource group, network, database, Redis, file share,
#      Qdrant, image registry, Foundry models, Container Apps environment
#      and jobs
#   2. build the web app image and push it to the registry
#   3. run the migrate job
#   4. create or update the ui, api, mcp and embedding apps
#   5. wait until the apps are running
#   6. with --demo, download and process the demo documents
#   7. check the site answers, and print its address
#
# Run it again to upgrade: it applies changes, builds a new web app image,
# migrates, then moves the apps to new revisions. Reads terraform.tfvars in
# deploy/azure. Terraform's state must be kept in private Azure storage, set up
# once with scripts/create-state-storage.sh, because it holds keys. Needs terraform, docker (with buildx), the az CLI, python3 and
# curl. Set TERRAFORM to run terraform some other way.
set -euo pipefail

demo_docs=""
auto_approve=()
while [ "$#" -gt 0 ]; do
    case "$1" in
        --demo) demo_docs="${2:?--demo needs a number of documents}"; shift 2 ;;
        --yes) auto_approve=(-auto-approve); shift ;;
        *) echo "usage: deploy.sh [--demo DOCS] [--yes]" >&2; exit 2 ;;
    esac
done

here="$(cd "$(dirname "$0")/.." && pwd)"
scripts="$here/scripts"
tf="${TERRAFORM:-terraform}"
output() { $tf -chdir="$here" output -raw "$1"; }
step() { printf '\n==> %s\n' "$*"; }

if [ ! -f "$here/terraform.tfvars" ]; then
    echo "No deploy/azure/terraform.tfvars. Copy terraform.tfvars.example and fill it in." >&2
    exit 1
fi

# The state holds the keys Azure makes, so it may not be a file on this
# computer.
if ! grep -qs 'backend "azurerm"' "$here/backend.tf"; then
    echo "No deploy/azure/backend.tf with an azurerm backend, so Terraform's state, which holds keys, would be a plain file here." >&2
    echo "Run deploy/azure/scripts/create-state-storage.sh first, and save the block it prints." >&2
    exit 1
fi
# Keys do not belong in terraform.tfvars, which is a plain file too.
if grep -Eq '^[[:space:]]*(provider_secrets|qdrant_api_key)[[:space:]]*=' "$here/terraform.tfvars"; then
    echo "terraform.tfvars sets provider_secrets or qdrant_api_key. Remove them from the file, and set the" >&2
    echo "TF_VAR_provider_secrets (as JSON) or TF_VAR_qdrant_api_key environment variable instead." >&2
    exit 1
fi

# With --demo, the deployment runs a config.json with the demo data source and
# the Azure AI Foundry models, written by deploy/demo_config.py.
deploy_vars=()
if [ -n "$demo_docs" ]; then
    step "Writing the demo configuration"
    python3 "$here/../demo_config.py" --provider azure_foundry --out-dir "$here/.demo"
    demo_source="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["data_source"])' "$here/.demo/demo.json")"
    deploy_vars=(-var "config_json_path=.demo/config.json" -var "anonymous_access=true")
fi

$tf -chdir="$here" init -input=false >/dev/null

# init has worked with the state in storage, so a state file left here is an
# old copy, from before the state was moved.
leftovers="$(find "$here" -maxdepth 1 -name 'terraform.tfstate*' -size +0)"
if [ -n "$leftovers" ]; then
    echo "These old copies of Terraform's state hold keys in plain text:" >&2
    while IFS= read -r file; do echo "  $file" >&2; done <<<"$leftovers"
    echo "Check that \"terraform -chdir=deploy/azure state list\" shows your deployment, then delete them." >&2
    exit 1
fi

# Earlier versions of this template kept the generated passwords in the state.
# Hand those values over once, so that upgrading moves them to Key Vault
# without changing them. They pass through this variable only, not a file.
state="$($tf -chdir="$here" state pull)"
existing_secrets="$(printf '%s' "$state" | python3 -c '
import json, sys
# Each setting is named after its Terraform resource, in capitals.
resources = ["api_secret_key", "auth_secret_key", "key_encryption_key", "postgres", "qdrant_api_key"]
names = {r: "POSTGRES_PASSWORD" if r == "postgres" else r.upper() for r in resources}
state = sys.stdin.read()
found = {}
# A new deployment has no state yet.
for resource in json.loads(state)["resources"] if state else []:
    if resource["type"] in ("random_password", "random_bytes") and resource["name"] in names:
        values = resource["instances"][0]["attributes"]
        value = values["result"] if resource["type"] == "random_password" else values["base64"].replace("+", "-").replace("/", "_")
        found[names[resource["name"]]] = value
missing = set(names.values()) - set(found)
if found and missing:
    sys.exit("The state does not hold these passwords: " + ", ".join(sorted(missing)))
if found:
    print(json.dumps(found))
')"
if [ -n "$existing_secrets" ]; then
    export TF_VAR_existing_secrets="$existing_secrets"
    echo "Moving the generated passwords from Terraform's state to Key Vault, unchanged."
fi

# Keep the apps as they are on this first apply: running the current web app
# image for an upgrade, not created yet for a new or torn-down deployment,
# whose state has no outputs.
services_now=false
ui_tag_now=latest
if [ "$(output services_enabled 2>/dev/null)" = true ]; then
    services_now=true
    ui_tag_now="$(output ui_image_tag)"
fi

step "1/7 Creating or updating the infrastructure"
$tf -chdir="$here" apply -input=false ${auto_approve[@]+"${auto_approve[@]}"} \
    ${deploy_vars[@]+"${deploy_vars[@]}"} \
    -var "services_enabled=$services_now" -var "ui_image_tag=$ui_tag_now"

subscription="$(output subscription_id)"
group="$(output resource_group)"

step "2/7 Building and pushing the web app image"
ui_tag="$(date -u +%Y%m%d%H%M%S)"
"$scripts/build-ui-image.sh" "$ui_tag"

step "3/7 Running the database migrations"
"$scripts/run-job.sh" migrate

step "4/7 Creating or updating the apps"
$tf -chdir="$here" apply -input=false ${auto_approve[@]+"${auto_approve[@]}"} \
    ${deploy_vars[@]+"${deploy_vars[@]}"} \
    -var "services_enabled=true" -var "ui_image_tag=$ui_tag"

step "5/7 Waiting for the apps"
apps="$($tf -chdir="$here" output -json apps | python3 -c 'import json, sys; print(" ".join(json.load(sys.stdin)))')"
for attempt in $(seq 1 90); do
    pending=""
    for app in $apps; do
        ready="$(az containerapp show --subscription "$subscription" --resource-group "$group" --name "$app" \
            --query "properties.latestRevisionName == properties.latestReadyRevisionName && properties.runningStatus == 'Running'" \
            --output tsv 2>/dev/null)"
        if [ "$ready" != true ]; then
            pending="$pending $app"
        fi
    done
    if [ -z "$pending" ]; then
        echo "  all apps running"
        break
    fi
    echo "  $(date +%H:%M:%S) waiting for:$pending"
    if [ "$attempt" = 90 ]; then
        echo "The apps did not all start within 30 minutes. See an app's logs with:" >&2
        echo "  az containerapp logs show --subscription $subscription --resource-group $group --name <app> --tail 100" >&2
        exit 1
    fi
    sleep 20
done

if [ -n "$demo_docs" ]; then
    step "6/7 Downloading and processing $demo_docs demo documents"
    "$scripts/run-job.sh" pipeline python scripts/demo/download.py \
        --limit "$demo_docs" --data-dir "/app/data/$demo_source"
    "$scripts/run-job.sh" pipeline python -m pipeline.orchestrator \
        --data-source "$demo_source" --num-records "$demo_docs" --skip-download
else
    step "6/7 No demo documents requested"
fi

step "7/7 Checking the site"
site_url="$(output site_url)"
for attempt in $(seq 1 30); do
    if curl -fsS -o /dev/null "$site_url/" && curl -fsS -o /dev/null "$site_url/api/health"; then
        break
    fi
    if [ "$attempt" = 30 ]; then
        echo "The site did not answer at $site_url" >&2
        exit 1
    fi
    sleep 10
done
echo
echo "Evidence Lab is running at $site_url"
if [ -n "$demo_docs" ]; then
    echo "Choose the dataset 'Demo Data from World Bank' to search the demo documents."
fi
echo "Remove everything with: deploy/azure/scripts/teardown.sh"
