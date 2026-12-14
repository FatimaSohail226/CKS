#!/usr/bin/env bash
set -euo pipefail
BASE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
LAB=$(basename "$PWD"); Q=${LAB:0:2}
require_lab() { [[ ${CKS_LAB_OK:-} == yes ]] || { echo 'Set CKS_LAB_OK=yes only on an isolated disposable cluster.' >&2; exit 1; }; }
require_lab
if [[ $EUID == 0 && -z ${KUBECONFIG:-} && -f /etc/kubernetes/admin.conf ]]; then export KUBECONFIG=/etc/kubernetes/admin.conf; fi
k() { kubectl --request-timeout=15s "$@"; }
ns() {
  local label
  if k get ns "$1" >/dev/null 2>&1; then
    label=$(k get ns "$1" -o jsonpath='{.metadata.labels.cks-practice-owner}')
    [[ $label == "lab-$Q" ]] || { echo "Refusing to touch existing namespace $1" >&2; return 1; }
    echo "Namespace $1 already exists; run reset.sh first" >&2; return 1
  fi
  k create ns "$1" --dry-run=client -o json | python3 -c 'import json,sys; x=json.load(sys.stdin);x["metadata"]["labels"]={"cks-practice-owner":"lab-"+sys.argv[1]}; print(json.dumps(x))' "$Q" | k create -f -
}
check_identity() {
  if [[ -f work/cluster.uid ]]; then
    local current; current=$(k get ns kube-system -o jsonpath='{.metadata.uid}')
    [[ $current == "$(cat work/cluster.uid)" ]] || { echo 'Refusing: context differs from setup cluster' >&2; return 1; }
  fi
}
remove_ns() {
  check_identity
  local name label n
  for n in "$@"; do
    name=$(k get ns "$n" --ignore-not-found -o name)
    if [[ -n $name ]]; then
      label=$(k get ns "$n" -o jsonpath='{.metadata.labels.cks-practice-owner}')
      [[ $label == "lab-$Q" ]] || { echo "Refusing to delete unowned namespace $n" >&2; return 1; }
      kubectl delete ns "$n" --wait=true --timeout=120s
    fi
  done
}
ready() { kubectl -n "$1" rollout status deploy/"$2" --timeout=180s; }
root_required() { [[ $EUID == 0 ]] || { echo "Run on the required node: sudo -E bash $0" >&2; exit 1; }; }
start_mark() {
  [[ ! -e work/cluster.uid ]] || { echo 'Prior attempt exists (possibly failed setup); reset first.' >&2; return 1; }
  mkdir -p work
  if [[ ! -d $BASE/.scores ]]; then
    mkdir -m 755 "$BASE/.scores"
    if [[ $EUID == 0 && -n ${SUDO_UID:-} ]]; then chown "$SUDO_UID:${SUDO_GID:-$SUDO_UID}" "$BASE/.scores"; fi
  fi
  k get ns kube-system -o jsonpath='{.metadata.uid}' > work/cluster.uid.tmp
  mv work/cluster.uid.tmp work/cluster.uid
  rm -f "$BASE/.scores/$Q.json"
}
finish_mark() { touch work/.ready; echo "Ready: cat question.txt"; }
