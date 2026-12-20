#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source ../common.sh
root_required
[[ ${CKS_HOST_OK:-} == yes ]] || { echo "Set CKS_HOST_OK=yes on isolated VM"; exit 1; }
[[ ! -e work/.ready ]] || { echo "Reset first"; exit 1; }
start_mark
python3 ../host.py setup 16
finish_mark
