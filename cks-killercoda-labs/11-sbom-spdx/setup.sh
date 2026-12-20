#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source ../common.sh
[[ ! -e work/.ready ]] || { echo "Reset first" >&2; exit 1; }
start_mark
command -v bom >/dev/null || { echo "Install bom first" >&2; exit 1; }
workload() { kubectl -n "$1" create deployment "$2" --image=busybox:1.36 --dry-run=client -o yaml -- sleep 86400 | kubectl apply -f -; }
web() { kubectl -n "$1" create deployment "$2" --image=nginx:1.27-alpine --dry-run=client -o yaml | kubectl apply -f -; kubectl -n "$1" expose deployment "$2" --port=80 --dry-run=client -o yaml | kubectl apply -f -; }
ns cks11
mkdir -p work
kubectl apply -f deployment.yaml

ready cks11 inventory
# Determine actual package membership inside the running images rather than trusting tags.
touch work/affected-containers.tmp work/package-versions.tmp
for c in older newer; do
  if k -n cks11 exec deploy/inventory -c "$c" -- apk info -e libcrypto3 >/dev/null 2>&1; then
    printf '%s\n' "$c" >> work/affected-containers.tmp
    k -n cks11 exec deploy/inventory -c "$c" -- apk info -v libcrypto3 >> work/package-versions.tmp
  fi
done
[[ $(wc -l < work/affected-containers.tmp 2>/dev/null || echo 0) == 1 ]] || { echo 'Expected exactly one affected image; inspect images or use compatible tags.' >&2; exit 1; }
mv work/affected-containers.tmp work/affected-containers
mv work/package-versions.tmp work/package-versions

k -n cks11 get deploy inventory -o json > work/baseline-deploy.json

finish_mark
