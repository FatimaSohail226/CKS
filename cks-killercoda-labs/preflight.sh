#!/usr/bin/env bash
set -u
cd "$(dirname "$0")"
for cmd in kubectl python3 openssl curl ssh bom falco docker kubeadm crictl; do
  if command -v "$cmd" >/dev/null; then printf 'OK      %s\n' "$cmd"; else printf 'MISSING %s (may be optional)\n' "$cmd"; fi
done
python3 -c 'import yaml; print("OK      PyYAML")' || echo 'MISSING python3-yaml'
echo 'Current context and nodes:'
kubectl config current-context; kubectl --request-timeout=8s get nodes -o wide
echo 'Ingress and Gateway classes:'
kubectl --request-timeout=8s get ingressclass; kubectl --request-timeout=8s get gatewayclass
echo 'Cilium and Istio CRDs:'
kubectl --request-timeout=8s get crd ciliumnetworkpolicies.cilium.io peerauthentications.security.istio.io
echo 'Local node files (require root on control plane):'
for path in /etc/kubernetes/manifests/kube-apiserver.yaml /etc/kubernetes/manifests/etcd.yaml /var/lib/kubelet/config.yaml /etc/falco/falco.yaml /var/run/docker.sock; do
  [[ -e $path ]] && printf 'FOUND   %s\n' "$path" || printf 'ABSENT  %s\n' "$path"
done
exit 0
