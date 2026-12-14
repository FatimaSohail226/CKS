#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source ../common.sh
remove_ns cks07-app cks07-trusted cks07-untrusted
rm -rf -- work
