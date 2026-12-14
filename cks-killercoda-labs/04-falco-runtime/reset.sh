#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source ../common.sh
root_required
python3 ../host.py reset 04
remove_ns cks04
rm -rf -- work
