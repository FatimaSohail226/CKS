#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source ../common.sh
[[ ! -e work/.ready ]] || { echo "Reset first" >&2; exit 1; }
start_mark
k get crd ciliumnetworkpolicies.cilium.io >/dev/null
workload() { kubectl -n "$1" create deployment "$2" --image=busybox:1.36 --dry-run=client -o yaml -- sleep 86400 | kubectl apply -f -; }
web() { kubectl -n "$1" create deployment "$2" --image=nginx:1.27-alpine --dry-run=client -o yaml | kubectl apply -f -; kubectl -n "$1" expose deployment "$2" --port=80 --dry-run=client -o yaml | kubectl apply -f -; }
ns cks14-app
ns cks14-client
ns cks14-other
web cks14-app secure-api
# Place target on local control plane so the host-entity probe can be scored locally.
local_node=$(hostname -s)
if ! k get node "$local_node" >/dev/null 2>&1; then
  local_node=$(k get nodes -l node-role.kubernetes.io/control-plane -o jsonpath='{.items[0].metadata.name}')
fi
k -n cks14-app patch deploy secure-api --type=merge -p "{\"spec\":{\"template\":{\"spec\":{\"nodeName\":\"$local_node\"}}}}"
workload cks14-client client
workload cks14-other client
kubectl get crd ciliumnetworkpolicies.cilium.io

ready cks14-app secure-api
ready cks14-client client
ready cks14-other client

finish_mark
