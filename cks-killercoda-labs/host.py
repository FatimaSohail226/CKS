#!/usr/bin/env python3
"""Local kubeadm host changes. Never create backup files in staticPodPath."""
import os, sys, json, shutil, subprocess, tempfile, time, pathlib
import yaml
from pathlib import Path
Q=sys.argv[2]; action=sys.argv[1]
state=Path('/var/lib/cks-live-labs')/Q
lock=state.parent/'active-control-plane'
AP=Path('/etc/kubernetes/manifests/kube-apiserver.yaml'); ET=AP.with_name('etcd.yaml'); KL=Path('/var/lib/kubelet/config.yaml')
AUD=Path('/etc/kubernetes/cks06-audit-policy.yaml'); LOG=Path('/var/log/cks06-audit'); ADM=Path('/etc/kubernetes/cks15-image-policy/admission.yaml'); WH=ADM.with_name('webhook.kubeconfig')
FAL=Path('/etc/falco/falco_rules.local.yaml')
K=['kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=5s']
CP=Q in ('01','06','15','16')
def run(*args, check=True): return subprocess.run(args,check=check,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
def die(s): raise RuntimeError(s)
def yread(p): return yaml.safe_load(p.read_text())
def atomic(p, data, mode=None):
    p=Path(p); p.parent.mkdir(parents=True,exist_ok=True)
    # Create temp file outside the static manifest directory, but on same filesystem.
    dest=p.parent.parent if p.parent==AP.parent else p.parent
    fd,tmp=tempfile.mkstemp(prefix='.cks-',dir=dest)
    try:
        with os.fdopen(fd,'w') as f: f.write(data);f.flush();os.fsync(f.fileno())
        os.chmod(tmp, mode or (p.stat().st_mode & 0o777 if p.exists() else 0o600));os.replace(tmp,p)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
def yw(p,obj): atomic(p,yaml.safe_dump(obj,sort_keys=False))
def wait_api():
    for i in range(75):
        if run(*K,'get','--raw=/readyz',check=False).returncode==0: return
        time.sleep(2)
    die('API not ready; run reset.sh locally to restore')
def wait_change(before):
    # Wait for kubelet to actually replace the static Pod, not the old API to answer.
    for i in range(75):
        r=run(*K,'-n','kube-system','get','pods','-l','component=kube-apiserver','-o','json',check=False)
        if r.returncode==0:
            try:
                pods=json.loads(r.stdout)['items']; hashes={p['metadata'].get('annotations',{}).get('kubernetes.io/config.hash') for p in pods}
                if hashes and None not in hashes and hashes!=before: wait_api(); return
            except (ValueError,KeyError): pass
        time.sleep(2)
    die('New apiserver mirror Pod not observed; reset locally')
def hashes():
    return {x['metadata'].get('annotations',{}).get('kubernetes.io/config.hash') for x in json.loads(run(*K,'-n','kube-system','get','pods','-l','component=kube-apiserver','-o','json').stdout)['items']}
def start(paths):
    if state.exists(): die(f'{state} exists; run reset first')
    state.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    if CP:
        try:
            with lock.open('x') as f:f.write(Q)
        except FileExistsError: die(f'Control-plane lab {lock.read_text()} active; score and reset it first')
    state.mkdir(mode=0o700)
    info=[]
    for i,p in enumerate(paths):
        p=Path(p);exists=p.exists();info.append([str(p),exists,str(i)])
        if exists: shutil.copy2(p,state/str(i))
    (state/'backup.json').write_text(json.dumps(info))
def restore():
    if not state.exists(): print('No active host backup'); return
    info=json.loads((state/'backup.json').read_text())
    if Q=='13':
        user='cks13analyst'
        if run('id',user,check=False).returncode==0: run('userdel',user)
        uid,gid,mode=json.loads((state/'socket.json').read_text()); sock='/var/run/docker.sock'
        if os.path.exists(sock): os.chown(sock,uid,gid);os.chmod(sock,mode)
    for p,exists,i in info:
        p=Path(p)
        if exists: atomic(p,(state/i).read_text(),(state/i).stat().st_mode & 0o777)
        elif p.exists(): p.unlink()
    if Q=='01': run('systemctl','restart','kubelet')
    if Q=='04': run('systemctl','restart',(state/'service').read_text().strip())
    if CP:
        # Allow kubelet to reconcile before testing API readiness.
        time.sleep(25);wait_api()
        if Q=='06' and LOG.exists(): shutil.rmtree(LOG)
        if lock.exists() and lock.read_text()==Q: lock.unlink()
    shutil.rmtree(state)
    print('Original host configuration restored')
def container(obj): return obj['spec']['containers'][0]
def flags(obj): return container(obj)['command']
def getflag(obj,name): return next((a.split('=',1)[1] for a in flags(obj) if a.startswith('--'+name+'=')),None)
def setflag(obj,name,value):
    c=container(obj); c['command']=[a for a in c['command'] if a!=('--'+name) and not a.startswith('--'+name+'=')]
    if value is not None: c['command'].append('--'+name+'='+value)
def cp_preflight():
    if not AP.is_file() or not Path('/etc/kubernetes/admin.conf').is_file(): die('Run locally on a kubeadm control plane, not kind/K3s/managed cluster')
    wait_api()
    if run(*K,'get','ns','kube-system','-o','jsonpath={.metadata.uid}').stdout != Path('work/cluster.uid').read_text():die('Selected kubectl context does not match local kubeadm control plane')
    nodes=json.loads(run(*K,'get','nodes','-o','json').stdout)['items']
    if sum('node-role.kubernetes.io/control-plane' in x['metadata'].get('labels',{}) for x in nodes)!=1: die('Single control plane required')
    if os.environ.get('CKS_HOST_OK')!='yes': die('Set CKS_HOST_OK=yes only on an isolated VM; have console and snapshot')
    if not flags(yread(AP)): die('Expected kubeadm command-style manifest')
def setup():
    if CP: cp_preflight()
    if Q=='01':
        if not ET.is_file() or not KL.is_file(): die('Stacked etcd and kubelet config required')
        kl=yread(KL);et=yread(ET)
        for f in ['trusted-ca-file','cert-file','key-file']:
            if not getflag(et,f): die('etcd TLS baseline required: '+f)
        start([KL,ET]); kl.setdefault('authentication',{}).setdefault('anonymous',{})['enabled']=True
        kl['authentication'].setdefault('webhook',{})['enabled']=False;kl.setdefault('authorization',{})['mode']='AlwaysAllow'
        setflag(et,'client-cert-auth','false');yw(KL,kl);yw(ET,et);run('systemctl','restart','kubelet');time.sleep(25);wait_api()
    elif Q=='06':
        ap=yread(AP)
        if any(getflag(ap,x) is not None for x in ['audit-policy-file','audit-log-path']): die('Use a fresh control plane without existing audit configuration')
        if AUD.exists() or LOG.exists(): die('Lab audit paths already exist; move them first')
        start([AP,AUD]);LOG.mkdir(parents=True,mode=0o700);yw(AUD,{'apiVersion':'audit.k8s.io/v1','kind':'Policy','rules':[{'level':'Metadata','resources':[{'group':'','resources':['secrets']}]},{'level':'Metadata','resources':[{'group':'','resources':['configmaps']}]},{'level':'None'}]})
        # No manifest mutation needed until the candidate configures logging.
    elif Q=='15':
        ap=yread(AP)
        if getflag(ap,'admission-control-config-file') is not None or 'ImagePolicyWebhook' in (getflag(ap,'enable-admission-plugins') or '').split(','): die('Existing admission configuration unsupported; use clean lab')
        if ADM.exists() or WH.exists(): die('Lab admission files exist')
        start([AP,ADM,WH]); yw(ADM,{'apiVersion':'apiserver.config.k8s.io/v1','kind':'AdmissionConfiguration','plugins':[{'name':'ImagePolicyWebhook','configuration':{'imagePolicy':{'kubeConfigFile':str(WH),'allowTTL':0,'denyTTL':0,'retryBackoff':500,'defaultAllow':True}}}]})
        yw(WH,{'apiVersion':'v1','kind':'Config','clusters':[{'name':'offline','cluster':{'server':'https://127.0.0.1:1/image-review'}}],'users':[{'name':'api','user':{}}],'contexts':[{'name':'offline','context':{'cluster':'offline','user':'api'}}],'current-context':'offline'})
    elif Q=='16':
        ap=yread(AP)
        if getflag(ap,'authentication-config') or getflag(ap,'authorization-config'): die('Structured authentication/authorization config not supported in this lab')
        start([AP]);before=hashes();setflag(ap,'anonymous-auth','true');setflag(ap,'authorization-mode','RBAC,Node')
        enabled=[x for x in (getflag(ap,'enable-admission-plugins') or '').split(',') if x and x!='NodeRestriction'];setflag(ap,'enable-admission-plugins',','.join(enabled) or None)
        disabled=[x for x in (getflag(ap,'disable-admission-plugins') or '').split(',') if x and x!='NodeRestriction'];setflag(ap,'disable-admission-plugins',','.join(disabled+['NodeRestriction']))
        yw(AP,ap);wait_change(before)
    elif Q=='13':
        sock=Path('/var/run/docker.sock'); user='cks13analyst'
        if not sock.is_socket() or run('getent','group','docker',check=False).returncode: die('An active Docker daemon with docker group is required')
        if run('id',user,check=False).returncode==0: die('Lab user already exists; refusing')
        start([]);s=sock.stat();(state/'socket.json').write_text(json.dumps([s.st_uid,s.st_gid,s.st_mode & 0o777]))
        run('useradd','--system','--no-create-home','--shell','/usr/sbin/nologin',user);run('usermod','-aG','docker',user)
        import pwd
        os.chown(sock,pwd.getpwnam(user).pw_uid,s.st_gid)
    elif Q=='04':
        svc=os.environ.get('FALCO_SERVICE','')
        if not svc:
            svc=next((x for x in ['falco-modern-bpf','falco-bpf','falco-kmod','falco'] if run('systemctl','is-active','--quiet',x,check=False).returncode==0),'')
        if not svc or run('systemctl','is-active','--quiet',svc,check=False).returncode: die('Active host Falco service required; set FALCO_SERVICE')
        if not Path('/etc/falco/falco.yaml').is_file(): die('Expected standard Falco configuration')
        start([FAL]);(state/'service').write_text(svc);(state/'since').write_text(str(int(time.time())))
        old=yread(FAL) if FAL.exists() else [];old=old or []
        if not isinstance(old,list): die('Unexpected Falco local rules file')
        old.append({'rule':'CKS04 Seed Memory Probe','desc':'Lab-only harmless missing path probe','condition':'container.id != host and evt.type in (open, openat, openat2) and evt.dir=< and (fd.name=/dev/mem or evt.arg.name=/dev/mem) and proc.name=cat','output':'CKS04-SEED pod=%k8s.pod.name ns=%k8s.ns.name container=%container.id file=%fd.name','priority':'WARNING','source':'syscall'})
        yw(FAL,old);run('falco','-c','/etc/falco/falco.yaml','--dry-run');run('systemctl','restart',svc)
    else: die('Unknown host question')
try:
    if os.geteuid()!=0:die('Root required')
    if os.environ.get('CKS_LAB_OK')!='yes' or os.environ.get('CKS_HOST_OK')!='yes':die('Set CKS_LAB_OK=yes and CKS_HOST_OK=yes on isolated disposable VM')
    if action=='setup':setup()
    elif action=='reset':restore()
    else:die('Unknown action')
except Exception as e:
    print('ERROR:',e,file=sys.stderr)
    if isinstance(e,subprocess.CalledProcessError):print(e.stderr,file=sys.stderr)
    print('If a backup exists, run this lab reset.sh locally (even if API is down).',file=sys.stderr);sys.exit(1)
