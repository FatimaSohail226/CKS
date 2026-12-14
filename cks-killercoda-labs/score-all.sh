#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python3 - <<'PY'
from pathlib import Path
import json
root=Path('.'); scores=[]; clusters=set()
print('CKS LIVE PRACTICE REPORT (recorded results, not a new live check)\n')
for d in sorted(root.glob('[0-9][0-9]-*')):
    q=d.name[:2]; p=root/'.scores'/f'{q}.json'
    if p.exists():
        x=json.loads(p.read_text());n=x['earned'];scores.append(n);clusters.add(x.get('cluster_uid'));v=f'{n:3}/100'
    else:v='  not attempted'
    print(f'{d.name:33} {v}')
print(f'\nAttempted: {len(scores)}/18')
print(f'Overall: {sum(scores)}/1800 = {sum(scores)/18:.1f}% (unattempted = 0)')
if scores:print(f'Attempted-question average: {sum(scores)/len(scores):.1f}%')
if len(clusters)>1:print('NOTE: Records span multiple cluster UIDs.')
print('Custom equal-weight practice score, not official CKS grading.')
PY
