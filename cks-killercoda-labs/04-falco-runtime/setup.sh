#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source ../common.sh
root_required
[[ ${CKS_HOST_OK:-} == yes ]] || { echo 'Set CKS_HOST_OK=yes on isolated VM'; exit 1; }
[[ ! -e work/.ready ]] || { echo 'Reset first'; exit 1; }
start_mark
node=${CKS_FALCO_NODE:-$(hostname -s)}
k get node "$node" >/dev/null
ns cks04
python3 ../host.py setup 04
# Direct assignment ensures the workload is on the node observed by this Falco process.
# No hostPath, privileges or real memory-device reads. Skip if any /dev/mem exists.
python3 - "$node" <<'PODPY' | k apply -f -
import json,sys
items=[]
for name,cmd in [('telemetry','sleep 86400'),('diagnostic','while true; do if [ ! -e /dev/mem ] && [ ! -L /dev/mem ]; then cat /dev/mem >/dev/null 2>&1 || true; fi; sleep 3; done')]:
    items.append(dict(apiVersion='apps/v1',kind='Deployment',metadata=dict(name=name,namespace='cks04'),spec=dict(replicas=1,selector=dict(matchLabels=dict(app=name)),template=dict(metadata=dict(labels=dict(app=name)),spec=dict(nodeName=sys.argv[1],containers=[dict(name='probe',image='busybox:1.36',command=['sh','-c',cmd],securityContext=dict(runAsUser=65534,runAsNonRoot=True,allowPrivilegeEscalation=False,capabilities=dict(drop=['ALL']),seccompProfile=dict(type='RuntimeDefault')))])))))
print(json.dumps(dict(apiVersion='v1',kind='List',items=items)))
PODPY
ready cks04 telemetry
ready cks04 diagnostic
svc=$(cat /var/lib/cks-live-labs/04/service)
since=$(cat /var/lib/cks-live-labs/04/since)
for i in {1..20}; do
  journalctl -u "$svc" --since "@$since" --no-pager > work/events.log
  if grep -q 'CKS04-SEED' work/events.log; then finish_mark; exit 0; fi
  sleep 3
done
echo 'No real Falco seed alert in journal. Check driver, local rules loading, journal output, /dev/mem absence and Falco event fields; then reset/retry.' >&2
exit 1
