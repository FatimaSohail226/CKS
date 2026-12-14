#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source ../common.sh
[[ ! -e work/.ready ]] || { echo "Reset first" >&2; exit 1; }
start_mark
k get ingressclass nginx >/dev/null
workload() { kubectl -n "$1" create deployment "$2" --image=busybox:1.36 --dry-run=client -o yaml -- sleep 86400 | kubectl apply -f -; }
web() { kubectl -n "$1" create deployment "$2" --image=nginx:1.27-alpine --dry-run=client -o yaml | kubectl apply -f -; kubectl -n "$1" expose deployment "$2" --port=80 --dry-run=client -o yaml | kubectl apply -f -; }
ns cks08
web cks08 portal
mkdir -p work
openssl req -x509 -newkey rsa:2048 -nodes -days 7 -subj /CN=portal.lab.test -addext 'subjectAltName=DNS:portal.lab.test' -keyout work/tls.key -out work/tls.crt >/dev/null 2>&1
kubectl -n cks08 create secret tls portal-tls --cert=work/tls.crt --key=work/tls.key --dry-run=client -o yaml | kubectl apply -f -
kubectl get ingressclass

ready cks08 portal

finish_mark
