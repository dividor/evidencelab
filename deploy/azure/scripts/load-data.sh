#!/usr/bin/env bash
# Move existing data into an Azure deployment: a Postgres dump, Qdrant
# snapshots and the documents folder.
#
# Usage: deploy/azure/scripts/load-data.sh COMMAND [ARGS]
#
#   upload-url NAME             Print a link that uploads one file, NAME, to
#                               the transfer container (transfer.tf), valid
#                               for 24 hours. Upload with azcopy from the
#                               machine that has the file:
#                                 azcopy copy dump.pgdump "<link>"
#   restore-postgres NAME       Restore the custom-format pg_dump NAME from
#                               the transfer container into the deployment's
#                               database, from inside its network. Run the
#                               migrate job first, so the database exists.
#                               Each table in the dump replaces the table of
#                               the same name, rows and all: the api creates
#                               a data source's tables, empty, when it first
#                               uses the data source.
#   restore-qdrant COLLECTION NAME
#                               Restore the Qdrant snapshot NAME from the
#                               transfer container as COLLECTION. Qdrant only
#                               restores a snapshot made by its own version
#                               (qdrant_image). An empty collection of that
#                               name, which the api creates when it first uses
#                               the data source, is deleted first. A collection
#                               that holds points is left alone, and the
#                               restore stops if its settings differ from the
#                               snapshot's: delete it yourself to replace it.
#   share-url IP                Let IP reach the file share, and print a link
#                               that writes to it, valid for 24 hours. Copy a
#                               folder from another Azure file share, server
#                               to server; it lands at the top of the share
#                               under its own name, which must be the data
#                               source's data_subdir (for example uneg):
#                                 azcopy copy "<source folder link>" "<link>" --recursive
#   close-share IP              Take IP off the file share's allowed list.
#
# Links are made with your Azure sign-in and say only what they allow; a
# restore's link is read-only, for one file, and lasts 6 hours. Uploads are
# deleted after transfer_retention_days.
#
# Needs terraform, the az CLI and python3. Set TERRAFORM to run terraform some
# other way.
set -euo pipefail

here="$(cd "$(dirname "$0")/.." && pwd)"
scripts="$here/scripts"
tf="${TERRAFORM:-terraform}"
output() { $tf -chdir="$here" output -raw "$1"; }
usage() { sed -n '2,44p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }

expiry() { python3 -c 'import datetime, sys; print((datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=int(sys.argv[1]))).strftime("%Y-%m-%dT%H:%MZ"))' "$1"; }

subscription="$(output subscription_id)"
group="$(output resource_group)"

blob_url() {
    local name="$1" permissions="$2" hours="$3"
    az storage blob generate-sas --subscription "$subscription" \
        --account-name "$(output transfer_storage_account)" --container-name transfer --name "$name" \
        --permissions "$permissions" --expiry "$(expiry "$hours")" --https-only \
        --auth-mode login --as-user --full-uri --output tsv
}

command="${1:-}"
[ -n "$command" ] || usage
shift
case "$command" in
    upload-url)
        [ "$#" = 1 ] || usage
        blob_url "$1" cw 24
        ;;
    restore-postgres)
        [ "$#" = 1 ] || usage
        url="$(blob_url "$1" r 6)"
        # The dump streams from the container through pg_restore into psql,
        # so it needs no room on the job's disk. The image's pg_restore is
        # version 17, and it starts its SQL with "SET transaction_timeout",
        # which the template's Postgres 16 refuses; that one line is dropped.
        # --clean replaces the dump's tables if they exist. It all runs as one
        # transaction: a failure changes nothing, and the running site, which
        # creates a data source's tables and indexes when they are missing,
        # waits for the restore instead of creating them half-way through.
        "$scripts/run-job.sh" pipeline bash -c '
set -euo pipefail
python -c "import shutil, sys, urllib.request; shutil.copyfileobj(urllib.request.urlopen(sys.argv[1]), sys.stdout.buffer, 1 << 20)" "$0" |
    pg_restore --clean --if-exists --no-owner --no-privileges --file - |
    sed "/^SET transaction_timeout = 0;\$/d" |
    PGPASSWORD="$POSTGRES_PASSWORD" psql --host "$POSTGRES_HOST" --username "$POSTGRES_USER" \
        --dbname "$POSTGRES_DB" --set ON_ERROR_STOP=1 --single-transaction --quiet --output /dev/null
echo "Restore finished."' "$url"
        ;;
    restore-qdrant)
        [ "$#" = 2 ] || usage
        collection="$1"
        url="$(blob_url "$2" r 6)"
        # Qdrant downloads the snapshot itself and answers once the
        # collection is restored, which takes many minutes for a large one.
        # The connection is silent meanwhile. Without TCP keep-alive packets
        # it was dropped after 4 minutes; with one every minute it stayed
        # open for an hour.
        "$scripts/run-job.sh" pipeline python -c '
import os, socket, sys, requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection

class KeepAlive(HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        kwargs["socket_options"] = HTTPConnection.default_socket_options + [
            (socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1),
            (socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 60),
            (socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 30),
        ]
        super().init_poolmanager(*args, **kwargs)

session = requests.Session()
session.mount("http://", KeepAlive())
session.mount("https://", KeepAlive())
collection, location = sys.argv[1:3]
host = os.environ["QDRANT_HOST"]
headers = {"api-key": os.environ["QDRANT_API_KEY"]}
existing = session.get(f"{host}/collections/{collection}", headers=headers, timeout=60)
if existing.status_code == 200 and existing.json()["result"]["points_count"] == 0:
    print(f"Deleting the empty collection {collection} before the restore.")
    session.delete(f"{host}/collections/{collection}", headers=headers, timeout=60).raise_for_status()
elif existing.status_code != 404:
    existing.raise_for_status()
response = session.put(
    f"{host}/collections/{collection}/snapshots/recover",
    params={"wait": "true"},
    headers=headers,
    json={"location": location, "priority": "snapshot"},
    timeout=None,
)
print(response.status_code, response.text)
response.raise_for_status()
info = session.get(f"{host}/collections/{collection}", headers=headers, timeout=60).json()["result"]
print(collection, info["points_count"], "points, status", info["status"])
' "$collection" "$url"
        ;;
    share-url)
        [ "$#" = 1 ] || usage
        ip="$1"
        account="$(output data_storage_account)"
        az storage account network-rule add --subscription "$subscription" --resource-group "$group" \
            --account-name "$account" --ip-address "$ip" --output none
        echo "$ip may reach the file share in a minute or so (azcopy gets 403 until then); take it off with: load-data.sh close-share $ip" >&2
        key="$(az storage account keys list --subscription "$subscription" --resource-group "$group" \
            --account-name "$account" --query '[0].value' --output tsv)"
        sas="$(az storage share generate-sas --account-name "$account" --account-key "$key" --name data \
            --permissions rcwl --expiry "$(expiry 24)" --https-only --output tsv)"
        echo "https://$account.file.core.windows.net/data?$sas"
        ;;
    close-share)
        [ "$#" = 1 ] || usage
        az storage account network-rule remove --subscription "$subscription" --resource-group "$group" \
            --account-name "$(output data_storage_account)" --ip-address "$1" --output none
        echo "$1 can no longer reach the file share."
        ;;
    *) usage ;;
esac
