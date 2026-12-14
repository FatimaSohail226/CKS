#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source ../common.sh
remove_ns cks02
rm -rf -- work
