#!/usr/bin/env bash
# Stop every service of an Azure deployment that can be stopped, keeping all
# data, and show what is stopped.
#
# Usage: deploy/azure/scripts/stop.sh
#
# Runs the deployment's stop Logic App, the same one its budget runs at 100%
# (spending.tf): the apps are stopped, the Qdrant machine is deallocated,
# Postgres is stopped and the AI models' key is switched off. Then waits until
# they are. Start everything again with scripts/start.sh.
#
# Still billed while stopped: storage (file share, disks, Postgres storage,
# registry, logs), Redis and the NAT gateway, which Azure can't stop. Azure
# starts a stopped Postgres server again by itself after 7 days.
#
# Needs terraform, the az CLI and curl. Set TERRAFORM to run terraform some
# other way.
set -euo pipefail

here="$(cd "$(dirname "$0")/.." && pwd)"
tf="${TERRAFORM:-terraform}"
output() { $tf -chdir="$here" output -raw "$1"; }

subscription="$(output subscription_id)"
group="$(output resource_group)"
postgres="$(output postgres_server)"
qdrant_vm="$(output qdrant_vm 2>/dev/null || true)"
models="$(output models_account)"
apps="$($tf -chdir="$here" output -json apps | python3 -c 'import json, sys; print(" ".join(json.load(sys.stdin)))')"

echo "Running the stop Logic App for $group"
curl -fsS -X POST -H 'Content-Type: application/json' -d '{}' "$(output stop_url)" -o /dev/null

az_tsv() { az "$@" --subscription "$subscription" --resource-group "$group" --output tsv 2>/dev/null || true; }

for attempt in $(seq 1 60); do
    pending=""
    for app in $apps; do
        state="$(az_tsv containerapp show --name "$app" --query properties.runningStatus)"
        [ "$state" = Stopped ] || pending="$pending app:$app($state)"
    done
    if [ -n "$qdrant_vm" ]; then
        state="$(az_tsv vm get-instance-view --name "$qdrant_vm" --query "instanceView.statuses[?starts_with(code, 'PowerState/')].code | [0]")"
        [ "$state" = PowerState/deallocated ] || pending="$pending qdrant($state)"
    fi
    state="$(az_tsv postgres flexible-server show --name "$postgres" --query state)"
    [ "$state" = Stopped ] || pending="$pending postgres($state)"
    state="$(az_tsv cognitiveservices account show --name "$models" --query properties.disableLocalAuth)"
    [ "$state" = true ] || pending="$pending models-key(on)"

    if [ -z "$pending" ]; then
        echo "Stopped: apps ($apps), ${qdrant_vm:+Qdrant machine, }Postgres; the AI models' key is off."
        exit 0
    fi
    echo "  $(date +%H:%M:%S) waiting for:$pending"
    if [ "$attempt" = 60 ]; then
        echo "Not everything stopped within 20 minutes. See the Logic App's run history in the portal." >&2
        exit 1
    fi
    sleep 20
done
