#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source ../common.sh
root_required
python3 ../host.py reset 01
rm -rf -- work
