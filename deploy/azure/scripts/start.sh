#!/usr/bin/env bash
# Start an Azure deployment again after scripts/stop.sh, its budget, or its
# AI daily limit stopped it.
#
# Usage: deploy/azure/scripts/start.sh [--models-only]
#
#   --models-only  Only switch the AI models' key back on, after the AI daily
#                  limit switched it off. Do it once there is room under the
#                  limit (the next UTC day), or raise ai_daily_limit_usd first:
#                  otherwise the limit job switches it off again.
#
# Starts Postgres and the Qdrant machine, then the apps, switches the AI
# models' key on, and checks the site answers. With sleep_after_idle_minutes
# it first marks the site waking; a site the sleep job put to sleep also wakes
# by itself when someone opens it. After a budget stop, raise
# monthly_budget_usd first, or the budget stops everything again.
#
# Needs terraform, the az CLI and curl. Set TERRAFORM to run terraform some
# other way.
set -euo pipefail

models_only=false
case "${1:-}" in
    "") ;;
    --models-only) models_only=true ;;
    *) echo "usage: start.sh [--models-only]" >&2; exit 2 ;;
esac

here="$(cd "$(dirname "$0")/.." && pwd)"
tf="${TERRAFORM:-terraform}"
output() { $tf -chdir="$here" output -raw "$1"; }

subscription="$(output subscription_id)"
group="$(output resource_group)"
models="$(output models_account)"
az_group() { az "$@" --subscription "$subscription" --resource-group "$group"; }

switch_models_key_on() {
    echo "Switching the AI models' key on"
    az_group resource update --name "$models" --resource-type Microsoft.CognitiveServices/accounts \
        --set properties.disableLocalAuth=false --output none
}

if [ "$models_only" = true ]; then
    switch_models_key_on
    exit 0
fi

postgres="$(output postgres_server)"
qdrant_vm="$(output qdrant_vm 2>/dev/null || true)"
apps="$($tf -chdir="$here" output -json apps | python3 -c 'import json, sys; print(" ".join(json.load(sys.stdin)))')"

# With sleep_after_idle_minutes (sleep.tf), mark the site waking first, as a
# visit does: the sleep job would otherwise stop a site marked asleep again,
# and the door shows a site marked stopped as not available. While it is
# waking, visitors see the starting page and the health check waits, instead
# of emailing about apps that are still starting. The sleep job marks it awake
# once the api answers. A deployment last deployed before sleep existed has no
# such output, and no sleep.
sleep_minutes="$($tf -chdir="$here" output -json | python3 -c 'import json, sys; print(json.load(sys.stdin).get("sleep_after_idle_minutes", {"value": 0})["value"])')"
if [ "$sleep_minutes" != 0 ]; then
    echo "Marking the site waking"
    az tag update --resource-id "$(output resource_group_id)" --operation Merge \
        --tags "evidencelab-sleep=waking $(date -u +%Y-%m-%dT%H:%M:%SZ)" --output none
fi

if [ "$(az_group postgres flexible-server show --name "$postgres" --query state --output tsv)" != Ready ]; then
    echo "Starting Postgres"
    az_group postgres flexible-server start --name "$postgres" --output none
fi
if [ -n "$qdrant_vm" ]; then
    echo "Starting the Qdrant machine"
    az_group vm start --name "$qdrant_vm" --output none
fi
switch_models_key_on
# The az CLI has no command that starts a container app, so call Azure's
# start action, the counterpart of the stop action the stop Logic App calls.
for app in $apps; do
    echo "Starting $app"
    app_id="$(az_group containerapp show --name "$app" --query id --output tsv)"
    az rest --method post --url "https://management.azure.com$app_id/start?api-version=2025-01-01" --output none
done

site_url="$(output site_url)"
for attempt in $(seq 1 60); do
    if curl -fsS -o /dev/null "$site_url/api/health"; then
        echo "Evidence Lab is running at $site_url"
        exit 0
    fi
    sleep 10
done
echo "The site did not answer at $site_url within 10 minutes. See an app's logs with:" >&2
echo "  az containerapp logs show --subscription $subscription --resource-group $group --name api --tail 100" >&2
exit 1
