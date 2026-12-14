#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
usage() { echo 'Usage: ./run.sh list | question N | setup N | score N | reset N | solution N | report'; }
cmd=${1:-}; [[ -n $cmd ]] || { usage; exit 1; }
case $cmd in
list) for d in [0-9][0-9]-*; do printf '%s\n' "$d"; done; exit;;
report) exec ./score-all.sh;;
question|setup|score|reset|solution) ;;
*) usage; exit 1;;
esac
n=${2:-}; [[ $n =~ ^[0-9]{1,2}$ ]] || { usage; exit 1; }
printf -v q '%02d' "$((10#$n))"
shopt -s nullglob; dirs=("$q"-*)
[[ ${#dirs[@]} == 1 ]] || { echo 'Unknown question'; exit 1; }
if [[ $cmd == setup ]]; then
  # A startup session runs one lab at a time; prevent dependency installation during an active exercise.
  for other in [0-9][0-9]-*/work/cluster.uid; do
    [[ -e $other ]] || continue
    echo "Active lab: ${other%%/*}. Score and reset it first." >&2; exit 1
  done
  [[ ${CKS_LAB_OK:-} == yes && ${CKS_HOST_OK:-} == yes ]] || { echo 'Use startup.sh on your disposable cluster.' >&2; exit 1; }
  source ./dependencies.sh
  core
  prepare_question "$q"
fi
cd "${dirs[0]}"
case $cmd in
question|solution) cat "$cmd.txt";;
setup) bash setup.sh; cat question.txt;;
score) exec bash score.sh;;
reset) bash reset.sh
  if [[ $EUID == 0 && -d ../.deps ]]; then
    source ../dependencies.sh
    cluster_check
    release_question "$q"
  fi;;
esac
