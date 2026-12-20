#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source ../common.sh
check_identity
if [[ -f work/target.json ]]; then
  node=$(python3 -c 'import json;print(json.load(open("work/target.json"))["node"])')
  k uncordon "$node"
fi
rm -rf -- work
echo 'Worker version was not rolled back. Restore its snapshot to repeat the upgrade.'
