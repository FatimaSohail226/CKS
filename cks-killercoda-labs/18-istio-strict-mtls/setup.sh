#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source ../common.sh
[[ ! -e work/.ready ]] || { echo "Reset first" >&2; exit 1; }
start_mark
k get crd peerauthentications.security.istio.io >/dev/null
workload() { kubectl -n "$1" create deployment "$2" --image=busybox:1.36 --dry-run=client -o yaml -- sleep 86400 | kubectl apply -f -; }
web() { kubectl -n "$1" create deployment "$2" --image=nginx:1.27-alpine --dry-run=client -o yaml | kubectl apply -f -; kubectl -n "$1" expose deployment "$2" --port=80 --dry-run=client -o yaml | kubectl apply -f -; }
ns cks18
kubectl label ns cks18 istio-injection=disabled --overwrite
web cks18 accounts
kubectl -n cks18 rollout status deploy/accounts --timeout=120s
kubectl get crd peerauthentications.security.istio.io

finish_mark
