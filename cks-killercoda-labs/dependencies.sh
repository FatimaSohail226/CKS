#!/usr/bin/env bash
# Sourced by startup.sh/run.sh. Install only the selected lab's prerequisites.
set -euo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export DEBIAN_FRONTEND=noninteractive
export KUBECONFIG=${KUBECONFIG:-/etc/kubernetes/admin.conf}
DEPS="$ROOT/.deps"; mkdir -p "$DEPS"
log() { printf '\n[dependencies] %s\n' "$*" >&2; }
fail() { log "$*"; return 1; }
kk() { kubectl --request-timeout=20s "$@"; }
apt_safe() { apt-get -q -y --no-remove install "$@"; }
core() {
  [[ $EUID == 0 && -f /etc/kubernetes/manifests/kube-apiserver.yaml && -f /etc/kubernetes/admin.conf ]] || { fail 'Run startup.sh on the disposable kubeadm controlplane node.'; return 1; }
  command -v kubectl >/dev/null || { fail 'Existing kubeadm cluster required.'; return 1; }
  local pkgs=() p
  for p in python3 python3-yaml curl openssl openssh-client ca-certificates gnupg jq; do
    [[ $(dpkg-query -W -f='${Status}' "$p" 2>/dev/null || :) == 'install ok installed' ]] || pkgs+=("$p")
  done
  if ((${#pkgs[@]})); then log "Installing core packages: ${pkgs[*]}"; apt-get -q update; apt_safe "${pkgs[@]}"; fi
  python3 -c 'import yaml'
}
cluster_check() {
  local uid localuid
  uid=$(kk get ns kube-system -o jsonpath='{.metadata.uid}')
  localuid=$(kubectl --kubeconfig=/etc/kubernetes/admin.conf --request-timeout=20s get ns kube-system -o jsonpath='{.metadata.uid}')
  [[ -n $uid && $uid == "$localuid" ]] || { fail 'KUBECONFIG does not point to the local control plane.'; return 1; }
  if [[ -f $DEPS/cluster.uid && $(cat "$DEPS/cluster.uid") != "$uid" ]]; then fail 'This checkout belongs to another cluster; extract a new copy.'; return 1; fi
  kk get nodes -o json | python3 -c 'import json,sys; n=json.load(sys.stdin)["items"]; cp=[x for x in n if any(k in x["metadata"].get("labels",{}) for k in ("node-role.kubernetes.io/control-plane","node-role.kubernetes.io/master"))];sys.exit(0 if len(n)==2 and len(cp)==1 else "Expected exactly two nodes and one control plane (Killercoda).")'
  printf '%s' "$uid" > "$DEPS/cluster.uid"
}
arch() { case $(uname -m) in x86_64) echo amd64;; aarch64) echo arm64;; *) fail 'Unsupported CPU architecture'; return 1;; esac; }
get() { curl --fail --location --silent --show-error --retry 3 --connect-timeout 15 --max-time 300 "$@"; }
helm_install() {
  command -v helm >/dev/null && return 0
  local a version tmp file
  a=$(arch); version=${CKS_HELM_VERSION:-v3.19.0}; tmp=$(mktemp -d); file="helm-$version-linux-$a.tar.gz"
  log "Installing Helm $version"
  get "https://get.helm.sh/$file" -o "$tmp/$file"
  get "https://get.helm.sh/$file.sha256sum" -o "$tmp/$file.sha256sum"
  [[ $(sha256sum "$tmp/$file" | cut -d' ' -f1) == "$(awk 'NR==1 {print $1}' "$tmp/$file.sha256sum")" ]] || { fail "Helm checksum mismatch"; return 1; }
  tar -xzf "$tmp/$file" -C "$tmp"; install -m755 "$tmp/linux-$a/helm" /usr/local/bin/helm; rm -rf "$tmp"
}
minor() { kk version -o json | python3 -c 'import json,re,sys;print(re.match(r"\d+",json.load(sys.stdin)["serverVersion"]["minor"]).group())'; }
install_falco() {
  if ! command -v falco >/dev/null; then
    log 'Installing host Falco (modern eBPF driver)'
    install -d /usr/share/keyrings
    get https://falco.org/repo/falcosecurity-packages.asc | gpg --batch --yes --dearmor -o /usr/share/keyrings/falco-archive-keyring.gpg
    printf '%s\n' 'deb [signed-by=/usr/share/keyrings/falco-archive-keyring.gpg] https://download.falco.org/packages/deb stable main' > /etc/apt/sources.list.d/cks-falco.list
    apt-get -q update
    FALCO_FRONTEND=noninteractive FALCO_DRIVER_CHOICE=modern_ebpf apt_safe falco
    touch "$DEPS/falco-owned"
  fi
  local svc
  for svc in falco-modern-bpf falco-bpf falco-kmod falco; do
    if systemctl is-active --quiet "$svc"; then return 0; fi
  done
  systemctl start falco-modern-bpf
  systemctl is-active --quiet falco-modern-bpf
}
install_bom() {
  command -v bom >/dev/null && return 0
  local a tmp version
  a=$(arch); version=${CKS_BOM_VERSION:-v0.7.1}; tmp=$(mktemp -d)
  log "Installing bom $version"
  # Resolve the architecture-specific asset and verify the published GitHub digest.
  get "https://api.github.com/repos/kubernetes-sigs/bom/releases/tags/$version" -o "$tmp/release.json"
  local url digest
  url=$(jq -er --arg a "$a" '.assets[] | select(.name==("bom-"+$a+"-linux") or .name==("bom-linux-"+$a)) | .browser_download_url' "$tmp/release.json")
  digest=$(jq -er --arg a "$a" '.assets[] | select(.name==("bom-"+$a+"-linux") or .name==("bom-linux-"+$a)) | .digest' "$tmp/release.json")
  get "$url" -o "$tmp/bom"
  [[ "$digest" == "sha256:$(sha256sum "$tmp/bom" | cut -d' ' -f1)" ]] || { fail 'bom checksum mismatch'; return 1; }
  chmod +x "$tmp/bom"; "$tmp/bom" version; install -m755 "$tmp/bom" /usr/local/bin/bom; rm -rf "$tmp"
}
install_docker() {
  if ! command -v docker >/dev/null || ! systemctl cat docker.service >/dev/null 2>&1; then
    log 'Installing Docker without allowing removal of Kubernetes runtime packages'
    apt-get -q update; apt_safe docker.io; touch "$DEPS/docker-owned"
  fi
  if ! systemctl is-active --quiet docker; then systemctl start docker; fi
  docker info >/dev/null
}
install_ingress() {
  # This legacy controller is used for Q08 only; never expose it publicly.
  if kk get ingressclass nginx >/dev/null 2>&1 && [[ ! -f $DEPS/nginx-owned ]]; then
    log 'Using existing nginx IngressClass'; return 0
  fi
  helm_install
  log 'Installing legacy ingress-nginx with an internal ClusterIP Service'
  helm repo add ingress-nginx https://kubernetes.github.io/ingress-nginx --force-update
  helm repo update ingress-nginx
  touch "$DEPS/nginx-owned"
  helm upgrade --install cks-ingress ingress-nginx/ingress-nginx -n cks-ingress-system --create-namespace --version "${CKS_NGINX_VERSION:-4.15.1}" --set controller.service.type=ClusterIP --set controller.replicaCount=1 --wait --timeout 6m
  kk get ingressclass nginx >/dev/null
}
install_gateway() {
  # Existing accepted classes can be reused; own class uses ClusterIP (no cloud LB needed).
  if [[ ! -f $DEPS/gateway-owned ]] && kk get gatewayclass -o json 2>/dev/null | python3 -c 'import json,sys;sys.exit(not any(any(c["type"]=="Accepted" and c["status"]=="True" for c in x.get("status",{}).get("conditions",[])) for x in json.load(sys.stdin)["items"]))' 2>/dev/null; then
    log 'Using existing accepted GatewayClass'; return 0
  fi
  helm_install
  local m ver
  m=$(minor); case $m in 32) ver=v1.8.0;; 33) ver=v1.9.0;; 34|35|36|37) ver=v1.10.1;; *) fail "No bundled Envoy Gateway version for Kubernetes 1.$m"; return 1;; esac
  ver=${CKS_ENVOY_VERSION:-$ver}
  log "Installing Envoy Gateway $ver"
  # Do not overwrite CRDs managed by another controller; require a compatible existing class instead.
  if kk get crd gateways.gateway.networking.k8s.io >/dev/null 2>&1 && [[ ! -f $DEPS/gateway-owned ]]; then fail 'Gateway API CRDs already exist but no accepted class. Use a fresh standard playground or a compatible existing controller.'; return 1; fi
  touch "$DEPS/gateway-owned"
  helm upgrade --install cks-eg oci://docker.io/envoyproxy/gateway-helm --version "$ver" -n envoy-gateway-system --create-namespace --wait --timeout 7m
  kubectl apply -f - <<'YAML'
apiVersion: gateway.envoyproxy.io/v1alpha1
kind: EnvoyProxy
metadata:
  name: cks-eg-proxy
  namespace: envoy-gateway-system
spec:
  provider:
    type: Kubernetes
    kubernetes:
      envoyService:
        type: ClusterIP
---
apiVersion: gateway.networking.k8s.io/v1
kind: GatewayClass
metadata:
  name: cks-envoy
spec:
  controllerName: gateway.envoyproxy.io/gatewayclass-controller
  parametersRef:
    group: gateway.envoyproxy.io
    kind: EnvoyProxy
    name: cks-eg-proxy
    namespace: envoy-gateway-system
YAML
  kubectl wait gatewayclass/cks-envoy --for=condition=Accepted --timeout=180s
}
install_istio() {
  if kk get crd peerauthentications.security.istio.io >/dev/null 2>&1 && [[ ! -f $DEPS/istio-owned ]]; then
    kk get mutatingwebhookconfiguration -o name | grep istio-sidecar-injector >/dev/null || { fail 'Existing Istio has no standard sidecar injector'; return 1; }; return 0
  fi
  helm_install
  local m ver
  m=$(minor); case $m in 31) ver=1.29.0;; 32) ver=1.31.0;; 33|34|35|36|37) ver=1.32.1;; *) fail "No bundled Istio version for Kubernetes 1.$m"; return 1;; esac
  ver=${CKS_ISTIO_VERSION:-$ver}
  log "Installing Istio $ver sidecar control plane (no ingress gateway)"
  helm repo add istio https://istio-release.storage.googleapis.com/charts --force-update; helm repo update istio
  touch "$DEPS/istio-owned"
  helm upgrade --install istio-base istio/base -n istio-system --create-namespace --version "$ver" --set defaultRevision=default --wait --timeout 5m
  helm upgrade --install istiod istio/istiod -n istio-system --version "$ver" --set profile=default --set pilot.autoscaleEnabled=false --set pilot.replicaCount=1 --wait --timeout 6m
  kubectl -n istio-system rollout status deploy/istiod --timeout=180s
}
spire_ready() {
  kk get pods -A -o json | python3 -c 'import json,sys; p=[x for x in json.load(sys.stdin)["items"] if ("spire-server" in x["metadata"]["name"] or "spire-agent" in x["metadata"]["name"]) and not x["metadata"].get("deletionTimestamp")];sys.exit(not(p and any("spire-server" in x["metadata"]["name"] for x in p) and sum("spire-agent" in x["metadata"]["name"] for x in p)>=2 and all(any(c["type"]=="Ready" and c["status"]=="True" for c in x.get("status",{}).get("conditions",[])) for x in p)))'
}
install_cilium_auth() {
  # Never install Cilium on top of Calico/Flannel/another existing CNI.
  if ! kk -n kube-system get ds cilium >/dev/null 2>&1; then
    fail 'Q14 requires Cilium CNI. Use the two-node Cilium playground at https://killercoda.com/course/ckne and run this same startup script there. No automatic CNI migration.'; return 1
  fi
  if kk -n kube-system get cm cilium-config -o jsonpath='{.data.mesh-auth-mutual-enabled}' | grep -qx true && spire_ready; then log 'Existing Cilium authentication infrastructure detected'; return 0; fi
  helm_install
  local rel ns chart version
  rel=$(kk -n kube-system get ds cilium -o jsonpath='{.metadata.annotations.meta\.helm\.sh/release-name}')
  ns=$(kk -n kube-system get ds cilium -o jsonpath='{.metadata.annotations.meta\.helm\.sh/release-namespace}')
  [[ -n $rel && -n $ns ]] || { fail 'Cilium is not Helm-managed; cannot safely upgrade its configuration automatically.'; return 1; }
  chart=$(helm list -n "$ns" -o json | python3 -c 'import json,sys;print(next(x["chart"] for x in json.load(sys.stdin) if x["name"]==sys.argv[1]))' "$rel")
  version=${chart#cilium-}; [[ $version =~ ^1\.(1[5-9]|20)\.[0-9]+$ ]] || { fail "Cilium $version not supported by this mutual-auth lab"; return 1; }
  helm repo add cilium https://helm.cilium.io --force-update; helm repo update cilium
  log "Enabling SPIRE on existing Cilium $version (preserving Helm values)"
  helm upgrade "$rel" cilium/cilium -n "$ns" --version "$version" --reuse-values --set authentication.mutual.spire.enabled=true --set authentication.mutual.spire.install.enabled=true --set authentication.mutual.spire.install.server.dataStorage.enabled=false --atomic --timeout 7m
  kubectl -n kube-system rollout status ds/cilium --timeout=180s
  # Wait for the actual SPIRE workload to become Ready.
  local i
  for i in {1..60}; do
    if spire_ready; then return 0; fi
    sleep 3
  done
  fail 'SPIRE did not become Ready; inspect Cilium and SPIRE pods.'
}
worker_precheck() {
  kk get nodes -o json | python3 -c 'import json,sys,subprocess,re; v=json.loads(subprocess.check_output(["kubectl","version","-o","json"]))["serverVersion"]["gitVersion"]; a=re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)",v); nodes=json.load(sys.stdin)["items"]; candidates=[]
for n in nodes:
 l=n["metadata"].get("labels",{}); b=re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)",n["status"]["nodeInfo"]["kubeletVersion"])
 if a and b and not any(k in l for k in ("node-role.kubernetes.io/control-plane","node-role.kubernetes.io/master")) and a.groups()[:2]==b.groups()[:2] and int(b[3])+1==int(a[3]) and not n["spec"].get("unschedulable") and any(c["type"]=="Ready" and c["status"]=="True" for c in n["status"].get("conditions",[])): candidates.append(n["metadata"]["name"])
if len(candidates)!=1: sys.exit("Q10 needs one Ready worker exactly one patch behind. This playground may have matching node versions. No automatic downgrade.")
print(candidates[0])'
}
prepare_question() {
  local q=$1
  cluster_check
  case $q in
    04) install_falco;;
    08) install_ingress;;
    10) local node; node=$(worker_precheck) || return 1; ssh -o BatchMode=yes -o ConnectTimeout=5 "$node" true || { fail "SSH to $node is unavailable"; return 1; };;
    11) install_bom;;
    13) install_docker;;
    14) install_cilium_auth;;
    17) install_gateway;;
    18) install_istio;;
  esac
}
release_question() {
  # Only remove resources this installer owns. Keep CRDs and packages for fast retries.
  local q=$1
  case $q in
    04) if [[ -f $DEPS/falco-owned ]]; then systemctl stop falco-modern-bpf; fi;;
    13) if [[ -f $DEPS/docker-owned ]]; then systemctl stop docker.socket docker.service; fi;;
    08) if [[ -f $DEPS/nginx-owned ]]; then helm uninstall cks-ingress -n cks-ingress-system --ignore-not-found --wait --timeout 3m; fi;;
    17) if [[ -f $DEPS/gateway-owned ]]; then kk delete gatewayclass cks-envoy --ignore-not-found || return 1; kk -n envoy-gateway-system delete envoyproxy cks-eg-proxy --ignore-not-found || return 1; helm uninstall cks-eg -n envoy-gateway-system --ignore-not-found --wait --timeout 3m; fi;;
    18) if [[ -f $DEPS/istio-owned ]]; then helm uninstall istiod -n istio-system --ignore-not-found --wait --timeout 3m; fi;;
  esac
}
