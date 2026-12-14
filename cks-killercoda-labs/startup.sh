#!/usr/bin/env bash
# Interactive entry point for an isolated Killercoda two-node kubeadm cluster.
set -euo pipefail
cd "$(dirname "$0")"
if [[ $EUID != 0 ]]; then exec sudo bash "$PWD/startup.sh" "$@"; fi
export KUBECONFIG=${KUBECONFIG:-/etc/kubernetes/admin.conf}
export CKS_LAB_OK=yes CKS_HOST_OK=yes
[[ -f /etc/kubernetes/manifests/kube-apiserver.yaml && -f /etc/kubernetes/admin.conf ]] || { echo 'Run on the disposable Killercoda controlplane, not node01 or your laptop.' >&2; exit 1; }
# Recovery is possible even if API is temporarily unavailable.
source ./dependencies.sh
core
if [[ $# -gt 0 ]]; then exec ./run.sh "$@"; fi
printf '\nCKS LIVE LABS v3 | Killercoda\nOnly use this on an isolated disposable cluster. Dependencies install as needed.\n'
if ! kk get nodes -o wide; then echo 'API unavailable. If a previous control-plane exercise failed, select reset in the menu.'; fi
active() { local file; for file in [0-9][0-9]-*/work/cluster.uid; do if [[ -f $file ]]; then printf '%s\n' "${file:0:2}"; fi; done; }
select_q() { local n; read -rp 'Question number (1-18): ' n || return 1; [[ $n =~ ^[0-9]{1,2}$ ]] && ((10#$n >= 1 && 10#$n <=18)) || { echo 'Invalid question.' >&2; return 1; }; printf '%02d' "$((10#$n))"; }
work_shell() {
  local q=$1 d; d=$(printf '%s\n' "$q"-*/)
  echo "Solve the lab in the shell below. Exit (or Ctrl-D) returns to this menu."
  (cd "$d"; export PS1="[CKS $q] \\u@\\h:\\w\\$ "; bash --noprofile --norc -i) || true
}
while true; do
  printf '\nActive lab(s): %s\n' "$(active | paste -sd, - | sed 's/^$/none/')"
  printf '%s\n' '1. List questions' '2. Start a question (install dependencies + setup)' '3. Resume / open practice shell' '4. Score question' '5. Show solution' '6. Reset question and release add-ons' '7. Score report' '8. Diagnostics' '9. Quit'
  read -rp 'Choose: ' choice || break
  case $choice in
    1) ./run.sh list;;
    2) if q=$(select_q); then if ./run.sh setup "$q"; then work_shell "$q"; else echo 'Setup failed. If active state exists, reset it before retrying. If installation failed before setup, fix the stated prerequisite or use another question.'; fi; fi;;
    3) if q=$(select_q); then if compgen -G "$q-*/work/.ready" >/dev/null; then ./run.sh question "$q"; work_shell "$q"; else echo "Start question $q first (or reset a failed attempt)."; fi; fi;;
    4) if q=$(select_q); then ./run.sh score "$q" || echo 'Grader returned nonzero (partial credit or error); inspect output above.'; fi;;
    5) if q=$(select_q); then ./run.sh solution "$q"; fi;;
    6) if q=$(select_q); then ./run.sh reset "$q" || echo 'Reset failed. Inspect output; do not start another lab before recovering.'; fi;;
    7) ./run.sh report;;
    8) ./preflight.sh;;
    9|q|quit|exit) echo 'Scores and active lab state remain in this directory. Run startup.sh again to resume.'; break;;
    *) echo 'Choose 1-9.';;
  esac
done
