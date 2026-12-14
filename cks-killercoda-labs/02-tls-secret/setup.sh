#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source ../common.sh
[[ ! -e work/.ready ]] || { echo "Reset first" >&2; exit 1; }
start_mark
workload() { kubectl -n "$1" create deployment "$2" --image=busybox:1.36 --dry-run=client -o yaml -- sleep 86400 | kubectl apply -f -; }
web() { kubectl -n "$1" create deployment "$2" --image=nginx:1.27-alpine --dry-run=client -o yaml | kubectl apply -f -; kubectl -n "$1" expose deployment "$2" --port=80 --dry-run=client -o yaml | kubectl apply -f -; }
ns cks02
mkdir -p work
openssl req -x509 -newkey rsa:2048 -nodes -days 7 -subj /CN=vault.lab.test -addext 'subjectAltName=DNS:vault.lab.test' -keyout work/tls.key -out work/tls.crt >/dev/null 2>&1
kubectl apply -f deployment.yaml

k -n cks02 get deploy vault-reader -o json > work/baseline-deploy.json

finish_mark
