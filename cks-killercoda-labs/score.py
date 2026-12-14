#!/usr/bin/env python3
"""Live, partial-credit grader. Read-only except API dry-run and benign probes."""
import base64, json, os, re, socket, subprocess, sys, time
from pathlib import Path
import yaml
Q=sys.argv[1]; BASE=Path(__file__).resolve().parent; WORK=Path('work'); STATE=Path('/var/lib/cks-live-labs')/Q
AP=Path('/etc/kubernetes/manifests/kube-apiserver.yaml'); ET=AP.with_name('etcd.yaml'); KL=Path('/var/lib/kubelet/config.yaml')
HOST=Q in ('01','04','06','13','15','16')
results=[]
def run(*args, timeout=20):
    return subprocess.run(args,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout)
def out(*args,timeout=20):
    r=run(*args,timeout=timeout)
    if r.returncode: raise RuntimeError((r.stderr or r.stdout).strip()[:220] or 'command failed')
    return r.stdout
K=['kubectl','--request-timeout=10s']
def k(*args):return out(*K,*args)
def obj(kind,name=None,ns=None):return json.loads(k(*(['-n',ns] if ns else []),'get',kind,*([name] if name else []),'-o','json'))
def dep(ns,name):return obj('deployment',name,ns)
def podspec(d):return d['spec']['template']['spec']
def ctr(d):return podspec(d)['containers'][0]
def baseline():return json.loads((WORK/'baseline-deploy.json').read_text())
def read_yaml(p):return yaml.safe_load(Path(p).read_text())
def get(o,*keys,default=None):
    for key in keys:
        if not isinstance(o,dict) or key not in o:return default
        o=o[key]
    return o
def check(points,label,fn):
    try:
        ok=bool(fn());detail='' if ok else 'requirement not met'
    except (Exception,) as e:
        ok=False;detail=str(e).replace('\n',' ')[:200]
    results.append(dict(points=points,earned=points if ok else 0,label=label,detail=detail))
    print(f"{'PASS' if ok else 'FAIL'} [{points if ok else 0:>2}/{points:>2}] {label}"+(f' ({detail})' if detail else ''),flush=True)
def healthy():return k('get','--raw=/readyz').strip()=='ok'
def ready(d):
    n=d['spec'].get('replicas',1);s=d.get('status',{});return n>0 and s.get('observedGeneration',0)>=d['metadata']['generation'] and s.get('readyReplicas',0)==n and s.get('updatedReplicas',0)==n and s.get('availableReplicas',0)==n
def live_ready(ns,name):return ready(dep(ns,name))
def same_image_cmd(d):
    a,b=ctr(d),ctr(baseline());return all(a.get(x)==b.get(x) for x in ('name','image','command','args'))
def exec_ok(ns,d,*command):return run(*K,'-n',ns,'exec','deploy/'+d,'--',*command).returncode==0
def spec_flag(doc,name):
    args=doc['spec']['containers'][0]['command'];prefix='--'+name+'=';v=[a[len(prefix):] for a in args if a.startswith(prefix)]
    return v[0] if len(v)==1 else None
def flags(doc):return {x.split('=',1)[0]:x.split('=',1)[1] if '=' in x else True for x in doc['spec']['containers'][0]['command'] if x.startswith('--')}
def original(path):
    for p,exists,i in json.loads((STATE/'backup.json').read_text()):
        if p==str(path) and exists:return read_yaml(STATE/i)
    raise RuntimeError('Missing original backup')
def preserve_flags(path,except_names):
    before,after=flags(original(path)),flags(read_yaml(path));return all(after.get(k)==v for k,v in before.items() if k.removeprefix('--') not in except_names)
def mounted(doc,host,container,ro=False):
    spec=doc['spec'];c=spec['containers'][0];vols={v['name']:v for v in spec.get('volumes',[])}
    return any(m.get('mountPath')==container and (not ro or m.get('readOnly') is True) and get(vols.get(m['name'],{}),'hostPath','path')==host for m in c.get('volumeMounts',[]))
def mirror(component):
    pods=obj('pods',ns='kube-system')['items']; matches=[p for p in pods if p['metadata'].get('labels',{}).get('component')==component and not p['metadata'].get('deletionTimestamp')]
    if len(matches)!=1:raise RuntimeError(f'Expected one {component} static Pod')
    return matches[0]
def mirror_flag(component,key,val):
    p=mirror(component);return spec_flag({'spec':p['spec']},key)==val and p['status'].get('phase')=='Running' and any(c['type']=='Ready' and c['status']=='True' for c in p['status'].get('conditions',[]))
def running_apiserver_flag(key,val):
    # Fail-closed image policy can prevent new mirror Pod admission; inspect the local runtime if needed.
    try:
        if mirror_flag('kube-apiserver',key,val):return True
    except Exception:pass
    ids=out('crictl','ps','--name','kube-apiserver','-q').split()
    for cid in ids:
        doc=json.loads(out('crictl','inspect',cid))
        args=get(doc,'info','runtimeSpec','process','args',default=[]) or []
        if '--'+key+'='+val in args:return True
    return False

def plugins(doc,key='enable-admission-plugins'):return set((spec_flag(doc,key) or '').split(','))-{''}
def no_other_plugins(path,allowed):
    a,b=original(path),read_yaml(path)
    return all((plugins(a,key)-allowed)==(plugins(b,key)-allowed) for key in ('enable-admission-plugins','disable-admission-plugins'))
def node_ready(n):return any(x['type']=='Ready' and x['status']=='True' for x in n['status']['conditions'])
def cluster_ready():return healthy() and all(node_ready(n) for n in obj('nodes')['items'])
def find_local_node():
    wanted=os.environ.get('CKS_NODE_NAME',socket.gethostname().split('.')[0]); nodes=obj('nodes')['items']
    if any(n['metadata']['name']==wanted for n in nodes):return wanted
    cp=[n['metadata']['name'] for n in nodes if 'node-role.kubernetes.io/control-plane' in n['metadata'].get('labels',{})]
    if len(cp)==1:return cp[0]
    raise RuntimeError('Set CKS_NODE_NAME')
def kubelet_configz():return json.loads(k('get','--raw=/api/v1/nodes/'+find_local_node()+'/proxy/configz'))['kubeletconfig']
def pod_ip(ns,name):
    d=dep(ns,name)
    if not ready(d):raise RuntimeError(f'{ns}/{name} not Ready')
    ps=obj('pods',ns=ns)['items'];selector=d['spec']['selector']['matchLabels']
    for p in ps:
        if not p['metadata'].get('deletionTimestamp') and all(p['metadata'].get('labels',{}).get(k)==v for k,v in selector.items()) and any(c['type']=='Ready' and c['status']=='True' for c in p['status'].get('conditions',[])):
            return p['status']['podIP'],p['spec']['nodeName']
    raise RuntimeError('No Ready pod')
def wget_client(ns,d,target_ns,target,allowed):
    if not live_ready(ns,d):raise RuntimeError('Client not Ready')
    ip,_=pod_ip(target_ns,target);url='http://'+('['+ip+']' if ':' in ip else ip)+':80/'
    r=run(*K,'-n',ns,'exec','deploy/'+d,'--','wget','-T','3','-qO-',url,timeout=15)
    if allowed:return r.returncode==0 and len(r.stdout)>0
    if r.returncode==0:return False
    # Re-run without quiet flag so API/exec failures are not mistaken for a blocked connection.
    r=run(*K,'-n',ns,'exec','deploy/'+d,'--','wget','-T','3','-O','/dev/null',url,timeout=15)
    return r.returncode!=0 and bool(re.search(r'timed out|timeout|connection refused|network is unreachable|no route to host',r.stderr+' '+r.stdout,re.I))
def valid_host(addr):return addr if ':' not in addr or addr.startswith('[') else '['+addr+']'
def http_probe(host,addr,port,tls,redirect):
    orig=443 if tls else 80;url=('https' if tls else 'http')+'://'+host+'/'
    args=['curl','-sS','--max-time','8','--connect-to',f'{host}:{orig}:{valid_host(addr)}:{port}','-o','/dev/null','-w','%{http_code} %{redirect_url}']
    if tls:args+=['-k'] # self-signed training cert only
    r=run(*args,'--noproxy','*',url,timeout=10)
    if r.returncode:raise RuntimeError(r.stderr.strip()[:150])
    code,_,location=r.stdout.partition(' ')
    return (code in ('301','302','307','308') and location.startswith('https://'+host)) if redirect else code=='200'
def ingress_address():
    if os.environ.get('CKS_INGRESS_ADDR'):return os.environ['CKS_INGRESS_ADDR']
    rows=get(obj('ingress','portal','cks08'),'status','loadBalancer','ingress',default=[]) or []
    if not rows:
        if (BASE/'.deps/nginx-owned').exists():return obj('service','cks-ingress-ingress-nginx-controller','cks-ingress-system')['spec']['clusterIP']
        raise RuntimeError('No Ingress address: set CKS_INGRESS_ADDR and optional ports')
    return rows[0].get('ip') or rows[0]['hostname']
def gateway_address():
    if os.environ.get('CKS_GATEWAY_ADDR'):return os.environ['CKS_GATEWAY_ADDR']
    rows=get(obj('gateway','storefront','cks17'),'status','addresses',default=[]) or []
    if not rows:
        if (BASE/'.deps/gateway-owned').exists():
            svcs=json.loads(k('-n','envoy-gateway-system','get','svc','-l','gateway.envoyproxy.io/owning-gateway-name=storefront,gateway.envoyproxy.io/owning-gateway-namespace=cks17','-o','json'))['items']
            if len(svcs)==1:return svcs[0]['spec']['clusterIP']
        raise RuntimeError('No Gateway address: set CKS_GATEWAY_ADDR and optional ports')
    return rows[0]['value']
def env_port(name,default):return int(os.environ.get(name,default))
def hostflag(path,name,val):return spec_flag(read_yaml(path),name)==val
def q01():
    check(15,'Kubelet anonymous authentication disabled',lambda:get(read_yaml(KL),'authentication','anonymous','enabled') is False)
    check(15,'Kubelet token webhook enabled',lambda:get(read_yaml(KL),'authentication','webhook','enabled') is True)
    check(15,'Kubelet authorization Webhook',lambda:get(read_yaml(KL),'authorization','mode')=='Webhook')
    check(20,'etcd client certificate auth enabled',lambda:hostflag(ET,'client-cert-auth','true') and mirror_flag('etcd','client-cert-auth','true'))
    check(10,'Existing etcd TLS flags preserved',lambda:preserve_flags(ET,{'client-cert-auth'}))
    check(15,'Effective running kubelet config is hardened',lambda:(lambda x:get(x,'authentication','anonymous','enabled') is False and get(x,'authentication','webhook','enabled') is True and get(x,'authorization','mode')=='Webhook')(kubelet_configz()))
    check(10,'Kubelet service and cluster healthy',lambda:run('systemctl','is-active','--quiet','kubelet').returncode==0 and cluster_ready())
def q02():
    def secret():return obj('secret','vault-tls','cks02')
    check(20,'Secret exists and is TLS type',lambda:secret()['type']=='kubernetes.io/tls')
    check(25,'Certificate equals supplied certificate',lambda:base64.b64decode(secret()['data']['tls.crt'])==(WORK/'tls.crt').read_bytes())
    check(25,'Private key equals supplied key (not printed)',lambda:base64.b64decode(secret()['data']['tls.key'])==(WORK/'tls.key').read_bytes())
    check(15,'Original Deployment Pod template preserved',lambda:dep('cks02','vault-reader')['spec']['template']==baseline()['spec']['template'])
    check(15,'Deployment Ready with mounted cert/key',lambda:live_ready('cks02','vault-reader') and exec_ok('cks02','vault-reader','sh','-c','test -s /certs/tls.crt && test -s /certs/tls.key'))
def q03():
    d=lambda:dep('cks03','report');sec=lambda:ctr(d()).get('securityContext',{})
    check(20,'Dockerfile final USER nobody',lambda:(lambda x:bool(x) and x[-1]=='nobody')(re.findall(r'^\s*USER\s+(\S+)',(WORK/'Dockerfile').read_text(),re.M|re.I)))
    check(20,'Container UID 65535',lambda:sec().get('runAsUser')==65535)
    check(20,'Read-only root filesystem',lambda:sec().get('readOnlyRootFilesystem') is True)
    check(15,'Explicit privileged=false',lambda:sec().get('privileged') is False)
    check(10,'Original image and command preserved',lambda:same_image_cmd(d()))
    check(15,'Ready; actual effective UID 65535',lambda:ready(d()) and k('-n','cks03','exec','deploy/report','--','id','-u').strip()=='65535')
def q04():
    rules=lambda:read_yaml('/etc/falco/falco_rules.local.yaml') or []
    rule=lambda:next(x for x in rules() if x.get('rule')=='CKS04 Memory Access')
    check(20,'Custom rule targets container open /dev/mem',lambda:(lambda s:'/dev/mem' in s and 'open' in s and 'container' in s)(rule()['condition']))
    check(15,'WARNING and requested output fields',lambda:rule()['priority']=='WARNING' and all(x in rule()['output'] for x in ('%k8s.ns.name','%k8s.pod.name','CKS04-CANDIDATE')))
    def preserved():
        exists=any(p[0]=='/etc/falco/falco_rules.local.yaml' and p[1] for p in json.loads((STATE/'backup.json').read_text()))
        old=(original(Path('/etc/falco/falco_rules.local.yaml')) or []) if exists else []
        return all(x in rules() for x in old) and any(x.get('rule')=='CKS04 Seed Memory Probe' for x in rules())
    check(10,'Original and seed rules preserved',preserved)
    check(15,'Falco config validates and service running',lambda:run('falco','-c','/etc/falco/falco.yaml','--dry-run',timeout=45).returncode==0 and run('systemctl','is-active','--quiet',(STATE/'service').read_text().strip()).returncode==0)
    check(15,'Live candidate event in journal',lambda:'CKS04-CANDIDATE' in out('journalctl','-u',(STATE/'service').read_text().strip(),'--since','@'+(STATE/'since').read_text().strip(),'--no-pager',timeout=30))
    check(15,'Offending Deployment scaled to zero',lambda:dep('cks04','diagnostic')['spec']['replicas']==0 and dep('cks04','diagnostic').get('status',{}).get('replicas',0)==0)
    check(10,'Innocent telemetry remains Ready',lambda:live_ready('cks04','telemetry'))
def q05():
    d=lambda:dep('cks05','ledger');sec=lambda:ctr(d()).get('securityContext',{})
    check(25,'Container UID 30000',lambda:sec().get('runAsUser')==30000)
    check(25,'Read-only root filesystem',lambda:sec().get('readOnlyRootFilesystem') is True)
    check(25,'Privilege escalation disabled',lambda:sec().get('allowPrivilegeEscalation') is False)
    check(10,'Original container and command retained',lambda:same_image_cmd(d()))
    check(15,'Ready; actual UID and read-only mount',lambda:ready(d()) and exec_ok('cks05','ledger','sh','-c','test "$(id -u)" = 30000 && grep " / " /proc/mounts | grep -q " ro[, ]"'))
def q06():
    pol='/etc/kubernetes/cks06-audit-policy.yaml';log='/var/log/cks06-audit/audit.log';parent=str(Path(log).parent)
    check(15,'Audit policy and log path flags',lambda:hostflag(AP,'audit-policy-file',pol) and hostflag(AP,'audit-log-path',log))
    check(10,'Maximum 2 backups',lambda:hostflag(AP,'audit-log-maxbackup','2'))
    check(10,'Maximum age 7 days',lambda:hostflag(AP,'audit-log-maxage','7'))
    check(10,'Maximum file size 100 MB',lambda:hostflag(AP,'audit-log-maxsize','100'))
    check(15,'Read-only policy and writable log host mounts',lambda:mounted(read_yaml(AP),pol,pol,True) and mounted(read_yaml(AP),parent,parent) and not any(m.get('mountPath')==parent and m.get('readOnly') for m in read_yaml(AP)['spec']['containers'][0].get('volumeMounts',[])))
    check(10,'Original unrelated API flags preserved',lambda:preserve_flags(AP,{'audit-policy-file','audit-log-path','audit-log-maxbackup','audit-log-maxage','audit-log-maxsize'}))
    check(10,'API ready with actual audit flags',lambda:healthy() and mirror_flag('kube-apiserver','audit-log-path',log))
    def audit_event():
        # Unique real read request; no sensitive values written or printed.
        name='cks06-grade-'+str(int(time.time()));r=run(*K,'-n','default','get','configmap',name)
        if r.returncode!=0 and 'NotFound' not in r.stderr:return False
        for i in range(8):
            if Path(log).exists():
                with open(log) as f:
                    for line in f:
                        if name not in line:continue
                        try:x=json.loads(line)
                        except ValueError:continue
                        if get(x,'objectRef','name')==name and get(x,'objectRef','resource')=='configmaps' and x.get('level')=='Metadata':return True
            time.sleep(1)
        return False
    check(20,'Real Metadata audit event for grader ConfigMap request',audit_event)
def q07():
    pol=lambda:obj('networkpolicy',ns='cks07-app')['items']
    def deny():return any(x['spec'].get('podSelector')=={} and x['spec'].get('policyTypes')==['Ingress'] and not x['spec'].get('ingress') for x in pol())
    def allow():
        for p in pol():
            s=p['spec']
            if s.get('podSelector')!={'matchLabels':{'app':'frontend'}} or s.get('policyTypes')!=['Ingress']:continue
            ing=s.get('ingress',[])
            if len(ing)!=1:continue
            f=ing[0].get('from',[]);ports=ing[0].get('ports',[])
            if f==[{'namespaceSelector':{'matchLabels':{'kubernetes.io/metadata.name':'cks07-trusted'}}}] and len(ports)==1 and ports[0].get('port')==80 and ports[0].get('protocol','TCP')=='TCP':return True
        return False
    check(25,'Ingress default deny all Pods',deny)
    check(25,'Scoped frontend allow from trusted namespace TCP/80',allow)
    check(10,'No unrelated ingress/egress policies',lambda:len(pol())==2 and all('Egress' not in p['spec'].get('policyTypes',[]) for p in pol()))
    check(20,'Trusted client can reach frontend Pod',lambda:wget_client('cks07-trusted','client','cks07-app','frontend',True))
    check(20,'Untrusted client blocked by policy',lambda:wget_client('cks07-untrusted','client','cks07-app','frontend',False))
def q08():
    ing=lambda:obj('ingress','portal','cks08');s=lambda:ing()['spec']
    check(15,'NGINX class',lambda:s().get('ingressClassName')=='nginx' or get(ing(),'metadata','annotations','kubernetes.io/ingress.class')=='nginx')
    check(20,'Correct TLS host and Secret',lambda:any(t.get('secretName')=='portal-tls' and 'portal.lab.test' in t.get('hosts',[]) for t in s().get('tls',[])))
    check(25,'Correct host/path/Service backend',lambda:any(r.get('host')=='portal.lab.test' and any(p.get('path')=='/' and p.get('pathType')=='Prefix' and get(p,'backend','service','name')=='portal' and get(p,'backend','service','port','number')==80 for p in get(r,'http','paths',default=[])) for r in s().get('rules',[])))
    check(15,'Explicit SSL redirect annotation',lambda:get(ing(),'metadata','annotations','nginx.ingress.kubernetes.io/ssl-redirect')=='true')
    check(10,'Live HTTP redirect',lambda:http_probe('portal.lab.test',ingress_address(),env_port('CKS_INGRESS_HTTP_PORT',80),False,True))
    check(15,'Live HTTPS response',lambda:http_probe('portal.lab.test',ingress_address(),env_port('CKS_INGRESS_HTTPS_PORT',443),True,False))
def q09():
    d=lambda:dep('cks09','worker');s=lambda:podspec(d())
    def projected():return [v['name'] for v in s().get('volumes',[]) if any(get(src,'serviceAccountToken','path')=='token' and get(src,'serviceAccountToken','expirationSeconds')==3600 and get(src,'serviceAccountToken','audience') in (None,'') for src in get(v,'projected','sources',default=[]))]
    check(20,'ServiceAccount disables automatic mounting',lambda:obj('serviceaccount','batch','cks09').get('automountServiceAccountToken') is False)
    check(10,'Deployment uses batch; no automount override true',lambda:s().get('serviceAccountName')=='batch' and s().get('automountServiceAccountToken') is not True)
    check(25,'Projected token path, lifetime and default audience',lambda:bool(projected()))
    check(20,'Correct read-only projected volume mount',lambda:any(m.get('name') in projected() and m.get('mountPath')=='/var/run/lab-token' and m.get('readOnly') is True for m in ctr(d()).get('volumeMounts',[])))
    check(10,'No legacy token Secret',lambda:not any(x.get('type')=='kubernetes.io/service-account-token' for x in obj('secrets',ns='cks09')['items']))
    check(15,'Live token exists; default token absent; Ready',lambda:ready(d()) and exec_ok('cks09','worker','sh','-c','test -s /var/run/lab-token/token && test ! -e /var/run/secrets/kubernetes.io/serviceaccount/token'))
def q10():
    t=json.loads((WORK/'target.json').read_text());n=lambda:obj('node',t['node']);v=t['target'].lstrip('v');dest=os.environ.get('CKS_WORKER_SSH',t['node']);
    def ssh(cmd):return out('ssh','-o','BatchMode=yes','-o','ConnectTimeout=5','--',dest,cmd,timeout=15)
    def pkg(name):return ssh("dpkg-query -W -f='${Version}' "+name).strip().split('-')[0].split(':')[-1]==v
    check(25,'Worker kubelet reports target version',lambda:n()['status']['nodeInfo']['kubeletVersion']==t['target'])
    check(15,'Worker Ready',lambda:node_ready(n()))
    check(15,'Worker schedulable (uncordoned)',lambda:not n()['spec'].get('unschedulable',False))
    check(15,'Actual kubeadm package upgraded over SSH',lambda:pkg('kubeadm'))
    check(10,'Actual kubelet package upgraded over SSH',lambda:pkg('kubelet'))
    check(10,'Actual kubectl package upgraded over SSH',lambda:pkg('kubectl'))
    check(10,'All three package holds restored',lambda:{'kubeadm','kubelet','kubectl'}<=set(ssh('apt-mark showhold').split()))
def q11():
    def sbom():return (WORK/'affected.spdx').read_text()
    affected=(WORK/'affected-containers').read_text().strip();old=podspec(baseline())['containers'];expected=[x for x in old if x['name']!=affected]
    def package():return [p for p in re.split(r'(?=^PackageName:\s*)',sbom(),flags=re.M) if re.match(r'^PackageName:\s*libcrypto3(?:\s|$)',p)]
    check(15,'Valid-looking SPDX tag/value document',lambda:bool(re.search(r'^SPDXVersion:\s*SPDX-2\.',sbom(),re.M)) and bool(re.search(r'^DocumentNamespace:',sbom(),re.M)))
    check(20,'SPDX package libcrypto3 present',lambda:bool(package()))
    check(15,'SPDX package version matches actual image package',lambda:any(any(v.removeprefix('libcrypto3-') in p for v in (WORK/'package-versions').read_text().splitlines() if v.startswith('libcrypto3-')) for p in package()))
    check(35,'Only affected container removed; other image/command intact',lambda:(lambda cs:len(cs)==len(expected) and all(all(x.get(k)==y.get(k) for k in ('name','image','command','args')) for x,y in zip(cs,expected)))(podspec(dep('cks11','inventory'))['containers']))
    check(15,'Remaining Deployment Ready',lambda:live_ready('cks11','inventory'))
def q12():
    d=lambda:dep('cks12','processor');s=lambda:podspec(d());c=lambda:ctr(d()).get('securityContext',{})
    check(20,'Restricted namespace enforcement retained',lambda:get(obj('namespace','cks12'),'metadata','labels','pod-security.kubernetes.io/enforce')=='restricted')
    check(20,'Non-root execution configured',lambda:(c().get('runAsNonRoot',get(s(),'securityContext','runAsNonRoot')) is True and (c().get('runAsUser',get(s(),'securityContext','runAsUser',default=0)) or 0)>0))
    check(15,'RuntimeDefault or Localhost seccomp',lambda:get(c(),'seccompProfile','type',default=get(s(),'securityContext','seccompProfile','type')) in ('RuntimeDefault','Localhost'))
    check(15,'Privilege escalation disabled',lambda:c().get('allowPrivilegeEscalation') is False)
    check(15,'All capabilities dropped',lambda:'ALL' in get(c(),'capabilities','drop',default=[]))
    check(15,'One Ready replica with original workload',lambda:d()['spec']['replicas']==1 and ready(d()) and same_image_cmd(d()))
def q13():
    import grp,pwd,stat
    s=lambda:Path('/var/run/docker.sock').stat();user='cks13analyst'
    check(35,'Dedicated lab user exists and is outside docker group',lambda:'docker' not in out('id','-nG',user).split())
    check(25,'Socket owner root',lambda:s().st_uid==0)
    check(15,'Socket group docker',lambda:s().st_gid==grp.getgrnam('docker').gr_gid)
    check(15,'Socket mode 0660',lambda:stat.S_IMODE(s().st_mode)==0o660)
    check(10,'Actual Docker daemon available',lambda:Path('/var/run/docker.sock').is_socket() and run('docker','info',timeout=15).returncode==0)
def q14():
    policies=lambda:obj('ciliumnetworkpolicies',ns='cks14-app')['items']
    def policy():return next(x['spec'] for x in policies() if get(x,'spec','endpointSelector','matchLabels')=={'app':'secure-api'})
    def ports(rule):return any(str(p.get('port'))=='80' and p.get('protocol','TCP')=='TCP' for tp in rule.get('toPorts',[]) for p in tp.get('ports',[])) and sum(len(tp.get('ports',[])) for tp in rule.get('toPorts',[]))==1
    def client():return any(len(r.get('fromEndpoints',[]))==1 and any(sel.get('matchLabels',{}).get(key)=='cks14-client' for key in ('k8s:io.kubernetes.pod.namespace','io.kubernetes.pod.namespace','any:io.kubernetes.pod.namespace')) and get(r,'authentication','mode')=='required' and ports(r) for r in policy().get('ingress',[]) for sel in r.get('fromEndpoints',[]))
    def host():return any(r.get('fromEntities')==['host'] and get(r,'authentication','mode',default='disabled')=='disabled' and ports(r) for r in policy().get('ingress',[]))
    check(15,'Cilium policy selects secure-api',lambda:bool(policy()))
    check(25,'Only client namespace TCP/80 with required authentication',client)
    check(20,'Local host TCP/80 without authentication',host)
    check(10,'No additional CNP ingress rules',lambda:len(policies())==1 and len(policy().get('ingress',[]))==2)
    check(15,'Allowed client reaches API Pod (requires working SPIRE)',lambda:wget_client('cks14-client','client','cks14-app','secure-api',True))
    check(10,'Other namespace blocked',lambda:wget_client('cks14-other','client','cks14-app','secure-api',False))
    def host_probe():
        ip,node=pod_ip('cks14-app','secure-api');url='http://'+valid_host(ip)+':80/'
        if node in (socket.gethostname(),socket.gethostname().split('.')[0],os.environ.get('CKS_NODE_NAME')):return run('curl','-fsS','--max-time','5',url,timeout=8).returncode==0
        dest=os.environ.get('CKS_CILIUM_HOST_SSH')
        if not dest:raise RuntimeError(f'Set CKS_CILIUM_HOST_SSH to SSH destination for {node}')
        return run('ssh','-o','BatchMode=yes','-o','ConnectTimeout=5','--',dest,'curl -fsS --max-time 5 '+url,timeout=12).returncode==0
    check(5,'Actual local-node access to target Pod',host_probe)
def q15():
    adm='/etc/kubernetes/cks15-image-policy/admission.yaml';directory=str(Path(adm).parent)
    check(20,'ImagePolicyWebhook and NodeRestriction enabled',lambda:{'ImagePolicyWebhook','NodeRestriction'}<=plugins(read_yaml(AP)) and not {'ImagePolicyWebhook','NodeRestriction'}&plugins(read_yaml(AP),'disable-admission-plugins'))
    check(15,'Admission config file flag',lambda:hostflag(AP,'admission-control-config-file',adm))
    check(20,'Fail closed (defaultAllow false)',lambda:next(p for p in read_yaml(adm)['plugins'] if p['name']=='ImagePolicyWebhook')['configuration']['imagePolicy']['defaultAllow'] is False)
    check(15,'Configuration directory mounted read-only',lambda:mounted(read_yaml(AP),directory,directory,True))
    check(10,'Other flags and plugins preserved',lambda:preserve_flags(AP,{'enable-admission-plugins','disable-admission-plugins','admission-control-config-file'}) and no_other_plugins(AP,{'ImagePolicyWebhook','NodeRestriction'}))
    check(10,'API ready with actual admission config',lambda:healthy() and running_apiserver_flag('admission-control-config-file',adm))
    def blocked():
        r=run(*K,'-n','cks15','run','cks15-grade','--image=busybox:1.36','--restart=Never','--dry-run=server','-o','yaml',timeout=20)
        return r.returncode!=0 and bool(re.search(r'image policy|imagepolicy|image-review|127\.0\.0\.1:1|webhook backend',r.stderr,re.I))
    check(10,'Server-side dry-run denied by unavailable image policy backend',blocked)
def q16():
    check(25,'Anonymous authentication false',lambda:hostflag(AP,'anonymous-auth','false'))
    check(25,'Node,RBAC authorization',lambda:hostflag(AP,'authorization-mode','Node,RBAC'))
    check(20,'NodeRestriction enabled, not disabled',lambda:'NodeRestriction' in plugins(read_yaml(AP)) and 'NodeRestriction' not in plugins(read_yaml(AP),'disable-admission-plugins'))
    check(10,'Other flags and admission plugins preserved',lambda:preserve_flags(AP,{'anonymous-auth','authorization-mode','enable-admission-plugins','disable-admission-plugins'}) and no_other_plugins(AP,{'NodeRestriction'}))
    check(10,'API ready with actual auth flags',lambda:healthy() and mirror_flag('kube-apiserver','anonymous-auth','false') and mirror_flag('kube-apiserver','authorization-mode','Node,RBAC'))
    def unauthorized():
        server=k('config','view','--minify','-o','jsonpath={.clusters[0].cluster.server}');r=run('curl','-ksS','--noproxy','*','--max-time','5','-o','/dev/null','-w','%{http_code}',server+'/api/v1/namespaces',timeout=8)
        return r.returncode==0 and r.stdout=='401'
    check(10,'Unauthenticated protected endpoint returns HTTP 401',unauthorized)
def q17():
    g=lambda:obj('gateway','storefront','cks17');listeners=lambda:g()['spec']['listeners'];routes=lambda:obj('httproutes',ns='cks17')['items']
    def listener(proto,port):return next(x for x in listeners() if x['protocol']==proto and x['port']==port and x.get('hostname')=='shop.lab.test')
    def accepted_class():
        cls=obj('gatewayclass',g()['spec']['gatewayClassName']);return any(x['type']=='Accepted' and x['status']=='True' for x in cls['status']['conditions'])
    def route_for(proto,port):
        l=listener(proto,port)['name'];return [r for r in routes() if 'shop.lab.test' in r['spec'].get('hostnames',[]) and any(p['name']=='storefront' and p.get('sectionName')==l and p.get('namespace','cks17')=='cks17' for p in r['spec'].get('parentRefs',[]))]
    def backend():return any(b.get('name')=='storefront' and b.get('port')==80 and b.get('namespace','cks17')=='cks17' for r in route_for('HTTPS',443) for rule in r['spec']['rules'] for b in rule.get('backendRefs',[]))
    def redirect():return any(f.get('type')=='RequestRedirect' and get(f,'requestRedirect','scheme')=='https' for r in route_for('HTTP',80) for rule in r['spec']['rules'] for f in rule.get('filters',[]))
    check(10,'Gateway uses an accepted GatewayClass',accepted_class)
    check(15,'HTTP and HTTPS listeners for shop.lab.test',lambda:bool(listener('HTTP',80)) and bool(listener('HTTPS',443)))
    check(20,'HTTPS terminates TLS with correct Secret',lambda:(lambda tls:tls.get('mode','Terminate')=='Terminate' and any(ref['name']=='storefront-tls' and ref.get('kind','Secret')=='Secret' for ref in tls.get('certificateRefs',[])))(listener('HTTPS',443)['tls']))
    check(15,'HTTPS HTTPRoute attaches to correct listener and backend',backend)
    check(15,'HTTP HTTPRoute redirects to HTTPS',redirect)
    check(10,'Gateway Programmed and routes Accepted/ResolvedRefs',lambda:any(c['type']=='Programmed' and c['status']=='True' and c.get('observedGeneration')==g()['metadata']['generation'] for c in g()['status']['conditions']) and all(any({'Accepted','ResolvedRefs'}<={c['type'] for c in parent.get('conditions',[]) if c['status']=='True' and c.get('observedGeneration')==r['metadata']['generation']} for parent in get(r,'status','parents',default=[])) for r in route_for('HTTP',80)+route_for('HTTPS',443)) and bool(route_for('HTTP',80)) and bool(route_for('HTTPS',443)))
    check(5,'Actual HTTP redirect',lambda:http_probe('shop.lab.test',gateway_address(),env_port('CKS_GATEWAY_HTTP_PORT',80),False,True))
    check(10,'Actual HTTPS response',lambda:http_probe('shop.lab.test',gateway_address(),env_port('CKS_GATEWAY_HTTPS_PORT',443),True,False))
def q18():
    check(25,'Namespace injection enabled',lambda:get(obj('namespace','cks18'),'metadata','labels','istio-injection')=='enabled')
    check(25,'Namespace-wide STRICT PeerAuthentication',lambda:any(get(p,'spec','mtls','mode')=='STRICT' and not get(p,'spec','selector') and not get(p,'spec','portLevelMtls') for p in obj('peerauthentications',ns='cks18')['items']))
    check(20,'Deployment accounts Ready',lambda:live_ready('cks18','accounts'))
    def sidecar():
        pods=[p for p in obj('pods',ns='cks18')['items'] if get(p,'metadata','labels','app')=='accounts' and not get(p,'metadata','deletionTimestamp')]
        return bool(pods) and all(any(c['name']=='istio-proxy' and c.get('ready') for c in get(p,'status','containerStatuses',default=[])) or any(c['name']=='istio-proxy' and c.get('ready') for c in get(p,'status','initContainerStatuses',default=[])) for p in pods)
    check(30,'Replacement Pods have ready istio-proxy sidecars',sidecar)
# A missing or failed setup must not create a misleading attempt record.
if not (WORK/'.ready').exists():sys.exit('Run this question setup.sh successfully before scoring')
try:
    actual=k('get','ns','kube-system','-o','jsonpath={.metadata.uid}')
    if actual!=(WORK/'cluster.uid').read_text():sys.exit('Refusing to score: different cluster from setup')
except Exception as e:
    if not HOST:sys.exit('Cannot contact original cluster: '+str(e))
    print('API inaccessible. Local host checks will still be scored; runtime checks may fail.',file=sys.stderr)
try:globals()['q'+Q]()
except Exception as e:print('Grader prerequisite missing:',str(e),file=sys.stderr)
possible=sum(x['points'] for x in results);earned=sum(x['earned'] for x in results)
if possible!=100:print(f'WARNING: only {possible}/100 checks executed; missing checks count as zero.',file=sys.stderr)
score_dir=BASE/'.scores';score_dir.mkdir(mode=0o755,exist_ok=True)
record=dict(question=Q,earned=earned,possible=100,checks=results,cluster_uid=(WORK/'cluster.uid').read_text(),time=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()))
path=score_dir/(Q+'.json');path.write_text(json.dumps(record,indent=2)+'\n');path.chmod(0o644)
if os.geteuid()==0 and os.environ.get('SUDO_UID'):os.chown(path,int(os.environ['SUDO_UID']),int(os.environ.get('SUDO_GID',os.environ['SUDO_UID'])))
print(f'\nQUESTION {Q}: {earned}/100 points; saved to .scores/{Q}.json')
sys.exit(0 if earned==100 else 1)
