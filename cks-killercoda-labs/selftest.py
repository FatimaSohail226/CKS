#!/usr/bin/env python3
"""Offline smoke test: fake kubectl, no host or cluster changes."""
import ast, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
base=Path(__file__).resolve().parent
m=ast.parse((base/'score.py').read_text()); weights={}
for n in m.body:
    if isinstance(n,ast.FunctionDef) and n.name in {f'q{i:02}' for i in range(1,19)}:
        weights[n.name]=sum(c.args[0].value for c in ast.walk(n) if isinstance(c,ast.Call) and isinstance(c.func,ast.Name) and c.func.id=='check')
assert len(weights)==18 and set(weights.values())=={100},weights
print('PASS: 18 question rubrics, each totaling 100 points')
for p in base.rglob('*.sh'):subprocess.run(['bash','-n',str(p)],check=True)
print('PASS: all Bash scripts parse')
for p in (base/'score.py',base/'host.py'):compile(p.read_text(),str(p),'exec')
print('PASS: Python sources compile')
with tempfile.TemporaryDirectory() as td:
    t=Path(td);root=t/'repo';shutil.copytree(base,root,ignore=shutil.ignore_patterns('.scores','work','__pycache__'))
    bin=t/'bin';bin.mkdir();kub=bin/'kubectl';kub.write_text('''#!/usr/bin/env python3
import sys,os,json
args=sys.argv[1:]
if 'kube-system' in args and 'jsonpath={.metadata.uid}' in args: print(os.environ.get('MOCK_UID','demo-uid'),end='');sys.exit(0)
if 'get' in args and 'deployment' in args:
    sec={'runAsUser':30000,'readOnlyRootFilesystem':True,'allowPrivilegeEscalation':False} if os.environ.get('MOCK_PASS')=='yes' else {'runAsUser':30000}
    print(json.dumps({'metadata':{'generation':1},'spec':{'replicas':1,'template':{'spec':{'containers':[{'name':'busybox','image':'busybox:1.36','command':['sleep','86400'],'securityContext':sec}]}}},'status':{'observedGeneration':1,'readyReplicas':1,'updatedReplicas':1,'availableReplicas':1}}));sys.exit(0)
if 'exec' in args:sys.exit(0 if os.environ.get('MOCK_PASS')=='yes' else 1)
sys.exit(1)
''');kub.chmod(0o755)
    d=root/'05-container-immutability';w=d/'work';w.mkdir();(w/'.ready').touch();(w/'cluster.uid').write_text('demo-uid');(w/'baseline-deploy.json').write_text(json.dumps({'spec':{'template':{'spec':{'containers':[{'name':'busybox','image':'busybox:1.36','command':['sleep','86400']}]}}}}))
    env=dict(os.environ,PATH=str(bin)+':'+os.environ['PATH'],CKS_LAB_OK='yes',MOCK_PASS='yes')
    r=subprocess.run(['bash','score.sh'],cwd=d,env=env,text=True,capture_output=True);assert r.returncode==0,r.stdout+r.stderr;assert '100/100' in r.stdout
    assert json.loads((root/'.scores/05.json').read_text())['earned']==100
    print('PASS: Q05 full-credit mock and JSON persistence')
    r=subprocess.run(['bash','score.sh'],cwd=d,env=dict(env,MOCK_PASS='no'),text=True,capture_output=True);assert r.returncode==1 and '35/100' in r.stdout,r.stdout+r.stderr
    print('PASS: Q05 partial-credit mock (35/100) and exit status')
    r=subprocess.run(['bash','score.sh'],cwd=d,env=dict(env,MOCK_UID='other'),text=True,capture_output=True);assert r.returncode!=0 and 'different cluster' in r.stderr,r.stdout+r.stderr
    print('PASS: grader refuses a different cluster UID')
    r=subprocess.run(['bash','score-all.sh'],cwd=root,env=env,text=True,capture_output=True);assert 'Attempted: 1/18' in r.stdout and '35/1800' in r.stdout,r.stdout+r.stderr
    print('PASS: aggregate report counts unattempted questions correctly')
    (w/'.ready').unlink();r=subprocess.run(['bash','score.sh'],cwd=d,env=env,text=True,capture_output=True);assert r.returncode!=0 and 'successfully before scoring' in r.stderr
    print('PASS: incomplete setup is not recorded')
print('Offline selftest complete. No live Kubernetes or host changes performed.')
