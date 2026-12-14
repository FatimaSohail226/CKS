# Killercoda one-command startup

On a fresh disposable two-node kubeadm playground, copy the standalone `startup.sh` file to the controlplane and run `bash startup.sh`. It extracts this directory and launches the menu. If using the ZIP instead, extract it and run `bash startup.sh` inside this directory. No manual apt commands or environment exports are needed. Root elevation uses sudo if necessary. Review scripts before running them. No real cluster access was available during development.

The menu installs Python/PyYAML and basic tools once; when a question starts, it installs only that question's optional tools. It opens a Bash shell in the question directory; solve the task, then `exit` to return to the menu. Select Score, then Reset. One active question at a time keeps memory usage lower. The scores persist for this session. Menu option 8 runs diagnostics. You may also use `bash startup.sh setup 2`, `bash startup.sh score 2`, `bash startup.sh reset 2`, or `bash startup.sh report` directly.

| Question | Automatic preparation |
|---|---|
| 04 | Host Falco via signed apt repository, modern eBPF |
| 08 | Helm, legacy ingress-nginx, internal ClusterIP only |
| 11 | bom pinned release, architecture and published checksum checked |
| 13 | Docker via distro packages, with package removals prohibited |
| 14 | SPIRE on existing compatible Helm-managed Cilium; no automatic migration from another CNI |
| 17 | Helm, Envoy Gateway, accepted internal ClusterIP GatewayClass |
| 18 | Helm, Istio base and sidecar-mode istiod (no ingress gateway) |

Question 10 requires an actual worker exactly one patch behind, SSH access and suitable apt package versions. Identical node versions are not automatically downgraded. Question 14 on a non-Cilium cluster requires a fresh Cilium playground (https://killercoda.com/course/ckne); use the same startup there. If existing Cilium is not Helm-managed and SPIRE is not already functional, setup stops instead of changing the CNI blindly. Gateway installation also refuses to overwrite unrelated Gateway API CRDs. Existing controllers may need custom reachability variables as noted below. Legacy ingress-nginx is training-only; do not expose it publicly. Q07 needs a NetworkPolicy-capable CNI. A failed install, unsupported version, network restriction, lack of kernel BPF support or insufficient memory can prevent a lab from starting. No live cluster integration tests have been run.

Reset restores the question's actual files and removes its lab namespaces. It also stops installer-owned Falco/Docker or uninstalls installer-owned ingress/Envoy/istiod. Packages, base CRDs and Cilium/SPIRE remain for reuse. Do not delete recovery state. If a controller fails to install before an exercise begins, retry the question or select Reset for that question to clean up the owned add-on (where possible). Never start this on a work or production cluster.

Official installation references: https://falco.org/docs/setup/packages/ ; https://github.com/kubernetes-sigs/bom/releases ; https://kubernetes.github.io/ingress-nginx/ ; https://gateway.envoyproxy.io/docs/install/install-helm/ ; https://istio.io/latest/docs/setup/install/helm/ ; https://docs.cilium.io/en/stable/network/servicemesh/mutual-authentication/mutual-authentication/ .

---

# CKS Live Practice Labs v3: advanced reference

18 original practice scenarios, revised from the previous CKS practice ZIP. All setups now use real Kubernetes objects, real node configuration or real host services. No fabricated cluster configs, node versions or Falco logs. The tasks use the existing cluster; v3 startup installs core and selected add-on dependencies automatically. They are original practice tasks, not a claim about live exam contents.

## Read before running

Use an **isolated disposable kubeadm VM cluster**, with console access and a VM snapshot (including etcd data if possible). Do not expose it to public or shared networks. Questions 01 and 16 intentionally weaken authentication during setup. Questions 01, 06, 15, 16 require a single kubeadm control plane; question 01 requires stacked etcd. These are not K3s, kind, managed EKS or Tanzu host layouts. Do not use a production/work cluster. Q15 fail-closed image admission blocks new Pod creation cluster-wide; reset immediately after scoring. Q13 changes a real Docker socket and creates a dedicated lab user. Q04 requires host Falco and uses only a missing-path open attempt inside a nonprivileged container, never real physical memory. Do not manually access or mount the device. Snapshot before Q10; the upgrade is intentionally not automatically undone.

The startup script installs core tools automatically. For advanced manual setup, the core requirements on Linux are: kubectl with admin access, Bash, Python 3.9+ with PyYAML, OpenSSL, curl, SSH client. Ubuntu example:

```bash
sudo apt-get update
sudo apt-get install -y python3 python3-yaml openssl curl openssh-client
```

Run from an actual control-plane VM for the control-plane questions. If running a host task with sudo, keep the same checkout and kubectl cluster. By default root uses `/etc/kubernetes/admin.conf` when `KUBECONFIG` is unset. For Docker/Falco hosts, configure access to the same disposable cluster before setup. Run `./preflight.sh` to inspect tools, node files and controllers; this is informational, not a complete compatibility test.

## Advanced manual runner (startup.sh is preferred)

```bash
unzip CKS-Killercoda-Labs-v3.zip
cd cks-killercoda-labs
export CKS_LAB_OK=yes CKS_HOST_OK=yes
./preflight.sh
./run.sh list
./run.sh setup 2
# Solve the displayed question, wait for any rollout to complete.
./run.sh score 2
./run.sh solution 2    # reveal only when needed
./run.sh reset 2       # saves the recorded score
./run.sh report
```

Or use the same per-question structure:

```bash
cd 02-tls-secret
bash setup.sh
cat question.txt
# Solve independently.
bash score.sh
cat solution.txt
bash reset.sh
```

### Actual host questions (01, 04, 06, 13, 15, 16)

Run locally on the required host, not from your laptop. Explicitly acknowledge host changes:

```bash
export CKS_LAB_OK=yes CKS_HOST_OK=yes
sudo -E ./run.sh setup 1
# Edit real node files using sudo/root shell, then allow static Pods to reconcile.
sudo -E ./run.sh score 1
sudo -E ./run.sh reset 1
```

Only one control-plane lab (01/06/15/16) can be active on a host at once. `host.py` backs up affected files in `/var/lib/cks-live-labs/<question>` (outside manifests), uses atomic replacement for setup, and restores original files on reset. Reset does not require a working API initially. If a setup fails midway, run reset from the same directory and host. Never delete the backup directory or lock to bypass recovery. If restoration fails, inspect kubelet logs (`journalctl -u kubelet`), container runtime (`crictl ps -a`), and restore your VM snapshot. Do not put copies of manifests in `/etc/kubernetes/manifests`.

For Q04 run on a node with systemd Falco (standard `/etc/falco/falco.yaml` and local rules, syscall driver and journal output). If hostname differs from the Kubernetes node name: `export CKS_FALCO_NODE=...`; if auto-detection cannot find Falco's active unit: `export FALCO_SERVICE=falco-modern-bpf` or your unit. Setup fails rather than fabricating an alert. Older/newer Falco event fields and metadata enrichment differ by version. A working journal event is a prerequisite.

For Q10 the setup selects a Ready, schedulable non-control-plane worker that is exactly one upstream patch behind the API. Set `CKS_WORKER=worker-name` if multiple qualify. You need an Ubuntu/Debian kubeadm worker and apt repository with the target patch available. Configure key-based SSH from the scoring host (`CKS_WORKER_SSH=user@host` if needed); the grader reads actual dpkg versions and holds. It cannot prove historical drain/upgrade command execution. Reset only uncordons the selected worker and removes local state; restore a snapshot to repeat the upgrade. No downgrades are performed.

## Scoring

Each question includes `score.sh`, which calls a common Python grader with question-specific tests. It prints PASS/FAIL for individual requirements and partial credit out of 100. It returns exit status 0 only for full credit, 1 otherwise. If runtime checks fail, wait for reconciliation and rerun. No candidate token or private key contents are printed. `score-all.sh`/`run.sh report` aggregates last recorded results in `.scores/`, not a fresh scan, so score **before** resetting. Setting up a question again removes its prior record. Unattempted questions count as zero in overall percentage, and the attempted-only average is also displayed. All 18 are equal weight, total 1800 points; not official exam weights. Runtime checks require functioning infrastructure; a missing controller or unreachable address can cost points even for a correct manifest. Grade scripts evaluate specified common solutions and may not recognize every equivalent valid configuration. The grader does not prove all historical actions or audit-log rotation over seven real days. Use `cat solution.txt` for manual comparison.

### Controller / runtime requirements

| Q | Requirements beyond core tools |
|---|---|
| 01 | Single kubeadm control plane with stacked etcd and kubelet config |
| 02, 03, 05, 09, 12 | Normal disposable Kubernetes cluster, pull access to BusyBox |
| 04 | Host-installed running Falco, standard local rules, working journal output |
| 06, 15, 16 | Single kubeadm control plane, no conflicting custom audit/admission/auth configuration |
| 07 | Working NetworkPolicy-capable CNI |
| 08 | Existing nginx IngressClass and ingress-nginx controller (legacy lab) |
| 10 | Actual one-patch-behind Debian/Ubuntu kubeadm worker, apt, SSH |
| 11 | bom CLI, registry access, actual Alpine packages |
| 13 | Active Docker daemon and docker group; root on Docker host |
| 14 | Cilium with mutual authentication and SPIRE enabled |
| 17 | Gateway API CRDs, functioning controller and accepted GatewayClass |
| 18 | Istio default sidecar-mode injection (not ambient or revision-only install) |

Runtime HTTP grading for Q08/17 uses the controller-published address by default. If your lab uses NodePorts or an address not reachable from the scoring machine, set e.g.:

```bash
export CKS_INGRESS_ADDR=192.168.56.10
export CKS_INGRESS_HTTP_PORT=30080 CKS_INGRESS_HTTPS_PORT=30443
export CKS_GATEWAY_ADDR=192.168.56.10
export CKS_GATEWAY_HTTP_PORT=31080 CKS_GATEWAY_HTTPS_PORT=31443
```

Use actual reachable values; defaults are ports 80 and 443. The grader uses curl with hostname/SNI and accepts the self-signed training certificate. Q14 uses real cross-Pod TCP probes; for the host probe run grading on the target Pod's node or set `CKS_CILIUM_HOST_SSH=user@node` (SSH key access). A working Cilium/SPIRE setup is required for full credit, and connectivity alone does not independently prove a cryptographic handshake. Q11 uses actual APK package membership and explicit `bom generate --format tag-value` to make scoring independent of changing CLI defaults.

## Original-scenario mapping

Read `QUESTIONS.txt` to see every task. Control-plane recovery is local, workload reset only deletes namespaces created with the lab's ownership label. Namespace names are unchanged from v1. Do not share the work directories or the backup directory; they may contain lab credentials or sensitive config. All Bash and Python sources were syntax-checked; all 18 rubric totals were checked. Q05 was exercised using mocked kubectl responses for full and partial credit, cluster identity refusal and aggregate report. See VALIDATION.txt and rerun python3 selftest.py. No live Kubernetes cluster integration tests were performed. The user's cluster is not accessible from the authoring environment. Inspect each setup before running it, and use a VM snapshot.
