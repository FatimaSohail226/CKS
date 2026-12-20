#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source ../common.sh
remove_ns cks14-app cks14-client cks14-other
rm -rf -- work
