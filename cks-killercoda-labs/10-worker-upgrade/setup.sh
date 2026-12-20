#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source ../common.sh
[[ ! -e work/.ready ]] || { echo 'Reset first'; exit 1; }
start_mark
python3 - <<'UPPY'
import json,os,re,subprocess,pathlib
k=lambda *args:json.loads(subprocess.check_output(['kubectl','--request-timeout=15s',*args,'-o','json'],text=True))
v=json.loads(subprocess.check_output(['kubectl','version','-o','json'],text=True))['serverVersion']['gitVersion']
def version(s):
    m=re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)',s)
    return tuple(map(int,m.groups())) if m else None
ver=version(v)
if not ver: raise SystemExit('Requires upstream kubeadm Kubernetes version (not K3s/Tanzu)')
choice=os.environ.get('CKS_WORKER'); candidates=[]
for n in k('get','nodes')['items']:
    name=n['metadata']['name'];labels=n['metadata'].get('labels',{});old=version(n['status']['nodeInfo']['kubeletVersion'])
    if 'node-role.kubernetes.io/control-plane' in labels or 'node-role.kubernetes.io/master' in labels:continue
    if choice and name!=choice:continue
    if old and old[:2]==ver[:2] and old[2]+1==ver[2] and not n['spec'].get('unschedulable') and any(x['type']=='Ready' and x['status']=='True' for x in n['status'].get('conditions',[])):
        candidates.append((name,n['status']['nodeInfo']['kubeletVersion']))
if len(candidates)!=1:raise SystemExit('Need one Ready worker exactly one patch behind API; set CKS_WORKER=node if multiple. No automatic downgrade.')
node,old=candidates[0]
pathlib.Path('work/target.json').write_text(json.dumps(dict(node=node,old=old,target=v)))
print(f'Upgrade {node}: {old} -> {v}')
UPPY
finish_mark
