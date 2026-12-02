---
id: "ph-k8s-04"
title: "ConfigMaps, Secrets, RBAC and storage"
sidebar_label: "4. Config, RBAC, storage"
sidebar_position: 4
description: "ConfigMaps and Secrets, ServiceAccounts, authentication and RBAC, PersistentVolumes, StorageClasses and CSI."
---

# ConfigMaps, Secrets, RBAC and storage

## 5.16 Configuration, secrets and RBAC

### 1. ConfigMaps

![ConfigMaps and Secrets](/img/linux-prelims/78a-k8s-configmaps-secrets.jpg)

*Figure: Creating, consuming and updating ConfigMaps and Secrets.*

A ConfigMap holds non-confidential configuration as key-value pairs. Use `data` for UTF-8 text and `binaryData` for bytes; the total size limit is about 1 MiB (the etcd object limit). Create one from literals, files or directories:

```bash
kubectl create configmap trainer-config --from-literal=LOG_LEVEL=info --from-file=hparams.yaml
kubectl create configmap nccl-env --from-env-file=nccl.env
```

Three ways to consume it: `envFrom` loads every key as an env var, `env` picks one key, and `volumeMounts` places files in the container.

```yaml
spec:
  containers:
    - name: trainer
      envFrom:
        - configMapRef: { name: nccl-env }                   # all keys as env vars
      env:
        - name: LOG_LEVEL
          valueFrom: { configMapKeyRef: { name: trainer-config, key: LOG_LEVEL, optional: true } }
      volumeMounts:
        - { name: cfg, mountPath: /etc/trainer, readOnly: true }
  volumes:
    - name: cfg
      configMap:
        name: trainer-config
        items: [ { key: hparams.yaml, path: hparams.yaml, mode: 0444 } ]
        defaultMode: 0444
```

`optional: true` tolerates a missing key; `defaultMode` sets permissions for every file in the volume, `mode` for one item. A library reading env vars wants `envFrom`/`env`; a program reading a YAML file wants a volume.

Each method behaves differently on change:

- **Env vars** are resolved at container start; updating the ConfigMap does not change running processes (changing `LOG_LEVEL` mid-run has no effect until a new container starts). Names must be valid env var names; keys with dots or dashes cannot be used with `envFrom` without remapping.
- **Volume mounts** update eventually (kubelet sync period plus cache TTL, typically 1–2 minutes) via an atomic symlink swap of the `..data` directory. `subPath` mounts never update. The app must re-read files or be signalled. Automate restarts with a reloader sidecar, or `kubectl rollout restart` triggered by a hash annotation: Helm's `checksum/config`, or Kustomize hashed names from `configMapGenerator`, so a config change rolls the Deployment and appears in Git history.

`immutable: true` makes a ConfigMap or Secret unchangeable, protecting against accidental edits and reducing API server load (kubelets stop watching). To change one, create a new name (`trainer-config-v2`), point the Deployment at it and roll; rollback is switching back to the old name.

Keep ConfigMaps small: every one is stored in etcd, copied to every node that uses it and watched by the control plane. Do not store datasets, models or big blobs, and avoid thousands of per-pod ConfigMaps (etcd and watch load). Use `|` block scalars for multi-line text.

The **downward API** (`fieldRef`, `resourceFieldRef`) exposes pod name, namespace, IP, node name, labels and CPU/memory limits as env vars or files, so the app can derive a rank or size workers without calling the API server.

Three details from *Kubernetes: Up and Running* ch. 13:

1. **Key naming:** an optional leading dot, then a letter or digit, then letters, digits, dots, dashes and underscores; no consecutive `..` and no spaces. `.auth_token`, `Key.pem`, `config_file` are valid; `Token..properties`, `auth file.json`, `_password.txt` are invalid (`validate_configmap_or_secret_key()` in `code/part05/rbac_secrets_validator.py` models this). Check keys before applying.
2. **Substitution:** Kubernetes expands `$(ENV_VAR_NAME)` in `command` and `args` using env vars defined earlier in `spec.containers[].env` (e.g. `command: ["/kuard", "$(EXTRA_PARAM)"]`). This is Kubernetes' form, not the shell's `$VAR`.
3. **Updating a file-backed ConfigMap without `kubectl edit`:**

   `kubectl create configmap my-config --from-file=my-config.txt --dry-run=client -o yaml | kubectl replace -f -`

The diagram ties it together: a Secret moves from an external store (Vault, cloud secret manager) via a controller into a pod's tmpfs volume, while RBAC decides who can read the objects; a subject (user, group, ServiceAccount) reaches a Role through a binding, where a RoleBinding stays inside one namespace and a ClusterRoleBinding covers the cluster. For any config or credential change ask: what has to restart, and who triggers it?

### 2. Secrets

A Secret looks like a ConfigMap but is treated differently: `data` holds base64 values, `stringData` accepts write-only plain text; mounted Secrets sit in tmpfs on the node (never written to disk); RBAC restricts the separate `secrets` resource; and they are eligible for encryption at rest. Types: `Opaque`, `kubernetes.io/tls` (`tls.crt`, `tls.key`), `kubernetes.io/dockerconfigjson` (image pulls), `kubernetes.io/basic-auth`, `kubernetes.io/ssh-auth`, `kubernetes.io/service-account-token` (legacy), `bootstrap.kubernetes.io/token`. The type tells tools which keys to expect; `Opaque` has no required keys.

**Secrets are not encrypted by default.** Base64 is an encoding, not protection. Anyone with `get` or `list` on secrets, `exec` into a pod mounting them, access to etcd or an etcd backup, or `nodes/proxy` can read them. Security rests on five layers:

1. **RBAC with tight `secrets` permissions.** Avoid `list` and `watch` on all secrets (listing reveals contents) and wildcards.
2. **Encryption at rest in etcd.** Configure the API server `EncryptionConfiguration` with a **KMS v2** provider (cloud KMS or Vault transit) for envelope encryption; `aescbc`/`secretbox` with local keys is weaker because the key sits on the control-plane disk. Rotate keys, then re-encrypt with `kubectl get secrets -A -o json | kubectl replace -f -`. Verify with `etcdctl get /registry/secrets/ns/name`: the value should show the `k8s:enc:kms:v2:` prefix. Keep the old key until all secrets are re-encrypted or you lock yourself out (checkpoint 5).
3. **Transport and node protection.** TLS between components; Secrets go only to nodes running pods that need them (Node authorizer), mounted on tmpfs.
4. **Minimise exposure.** Prefer files over env vars: env vars show up in `/proc/<pid>/environ`, crash dumps, child processes, logs and runtime inspect output. Set `defaultMode: 0400`, `readOnly: true`, `fsGroup`, avoid logging, and `automountServiceAccountToken: false` where not needed.
5. **Short-lived credentials** (workload identity, projected tokens, Vault dynamic secrets): a copied credential expires on its own, which is worth more than careful storage of a long-lived password.

```yaml
apiVersion: v1
kind: Secret
metadata: { name: hf-token, namespace: training }
type: Opaque
stringData: { token: "hf_xxx" }                 # example only; never commit real values to Git
immutable: true
---
spec:
  containers:
    - name: trainer
      volumeMounts: [ { name: hf, mountPath: /var/run/secrets/hf, readOnly: true } ]
      env: [ { name: HF_TOKEN_FILE, value: /var/run/secrets/hf/token } ]
  volumes:
    - name: hf
      secret: { secretName: hf-token, defaultMode: 0400 }
```

#### The Secret API, RBAC verbs, and scope

Secret `data` holds base64 values; `stringData` takes plain strings and the API server encodes them on write:

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: mysecret
type: Opaque
data:
  dbuser: aGVwdGlvCg==
  dbkey: YmVhcmNhbm9lCg==
---
apiVersion: v1
kind: Secret
metadata:
  name: mysecret
type: Opaque
stringData:
  dbuser: heptio
  dbkey: bearcanoe
```

Base64 only guarantees binary or odd characters are stored correctly; protection comes from RBAC. Three verbs matter:

- `get`: retrieve a known Secret by name.
- `list`: all Secrets and their data in the namespace.
- `watch`: stream every Secret change, so the caller sees each new value.

Small RBAC mistakes expose a lot: `list` exposes every Secret in a namespace, and an accidental ClusterRoleBinding exposes the cluster. Most people need the application to receive a password, not to read it; the kubelet handles that, and user RBAC does not decide which Secrets a workload uses.

Secrets are namespace-scoped: a Pod can reference only Secrets in its own namespace, but any Pod there can reach any Secret there. An engineer on team B with `get` on secrets in a shared namespace can read team A's secret through the API without starting a Pod, so namespace boundaries work only with tight RBAC behind them.

#### Consumption models: environment variables, volumes, and the client API

**Environment variables** suit apps that already expect them:

```yaml
apiVersion: v1
kind: Pod
metadata:
  name: nginx
spec:
  containers:
  - name: nginx
    image: nginx
    env:
    - name: USER
      valueFrom:
        secretKeyRef:
          name: mysecret
          key: dbuser
    - name: PASS
      valueFrom:
        secretKeyRef:
          name: mysecret
          key: dbkey
```

The app sees `USER` from key `dbuser` in Secret `mysecret`. Downsides: no hot reload (a change reaches the Pod only when it is re-created), and leak paths (runtime inspection, frameworks dumping env in debug or crash logs). If a library insists on env vars, use them with strict logging rules; if you control the code, read the file, which also allows rotation by re-reading.

**Volumes** are the second option:

```yaml
apiVersion: v1
kind: Pod
metadata:
  name: nginx
spec:
  containers:
  - name: nginx
    image: nginx
    volumeMounts:
    - name: creds
      readOnly: true
      mountPath: "/etc/credentials"
  volumes:
  - name: creds
    secret:
      secretName: mysecret
```

Each key becomes a file under `/etc/credentials`. The big advantage is updates: when the Secret changes the kubelet refreshes the files with no restart, and the app only needs to watch the file. On Linux the kubelet uses tmpfs (memory only), which you can confirm in the mount table:

```
# grep 'secret/creds' secret/creds
tmpfs /var/lib/kubelet/pods/e98df9fe-a970-416b-9ddf-bcaff15dff87/volumes/kubernetes.io~secret/creds tmpfs rw,relatime 0 0
```

The mount disappears when the Pod leaves the node. Keep Secrets small (credentials and keys), not a pseudo-database.

**Client API consumption** (the app fetches Secrets from the kube-apiserver, e.g. Spring Cloud Kubernetes) is not a core feature and *Production Kubernetes* discourages it: each app then needs its own ServiceAccount with RBAC, adds an API connection and watch, and is no longer portable to a VM. When the kubelet delivers Secrets, no ServiceAccount is needed and the `default` ServiceAccount can be disabled. The kubelet is the courier; the app just opens the door.

#### Injecting workload metadata with the Downward API

Workloads can learn their namespace, labels or resource limits without calling Kubernetes, via env vars or files. This Pod receives its memory limit in `MEM_LIMIT` so it can size its heap or worker pool:

```yaml
apiVersion: v1
kind: Pod
metadata:
  name: my-app
spec:
  containers:
  - name: my-app
    image: my-app:0.1.0
    command: [ "my-app" ]
    env:
    - name: MEM_LIMIT
      valueFrom:
        resourceFieldRef:
          containerName: my-app
          resource: limits.memory
```

### 3. Projected volumes and ServiceAccount tokens

![Projected volumes, ServiceAccount tokens and RBAC](/img/linux-prelims/78b-k8s-rbac.jpg)

*Figure: ServiceAccount tokens, Roles, bindings and access checks.*

A projected volume combines several sources in one directory: `secret`, `configMap`, `downwardAPI`, `serviceAccountToken` and `clusterTrustBundle` (CA bundles).

```yaml
volumes:
  - name: creds
    projected:
      sources:
        - serviceAccountToken:
            path: sa-token
            audience: vault                 # token valid only for this audience
            expirationSeconds: 3600         # kubelet refreshes before expiry
        - configMap: { name: ca-bundle, items: [ { key: ca.crt, path: ca.crt } ] }
        - downwardAPI: { items: [ { path: labels, fieldRef: { fieldPath: metadata.labels } } ] }
```

The token proves who the pod is (valid only for the `vault` audience, refreshed by the kubelet), the CA bundle lets it trust the server, and the labels describe the pod. The app reads all three from one directory.

#### ServiceAccounts

Every namespace has a `default` ServiceAccount used unless `serviceAccountName` is set. Since 1.22 pods get a **bound** token: a JWT signed by the API server, audience-bound to the API server, time-limited (default about 1 h) and auto-refreshed, bound to the pod, node and Secret object, and invalid once the pod is deleted. It is mounted at `/var/run/secrets/kubernetes.io/serviceaccount/token` through a projected volume. It replaces legacy token Secrets, which never expired and are no longer auto-created since 1.24. Create an explicit `type: kubernetes.io/service-account-token` Secret only when truly needed; for short-lived tokens use `kubectl create token <sa> --duration=...`.

Practices:

- One ServiceAccount per workload with least-privilege RBAC; never use `default` for anything privileged.
- `automountServiceAccountToken: false` on the ServiceAccount or pod if the workload does not call the API.
- For external systems (Vault, cloud federation, SPIFFE-like identities, OIDC discovery) use projected tokens with custom audiences instead of long-lived keys.

**Workload identity federation** maps ServiceAccounts to cloud IAM identities without keys: GKE Workload Identity, EKS IRSA, EKS Pod Identity, Azure Workload Identity. The cluster's OIDC issuer URL is registered with cloud IAM, which trusts tokens for specific `namespace/serviceaccount` subjects, so training pods reach buckets and registries with short-lived credentials (see 4.22 and 5.34). On bare metal, expose the issuer with `--service-account-issuer` and `--service-account-jwks-uri` and trust it from Vault, AWS or GCP.

### 4. Authentication

Authentication answers "who is asking"; authorization decides which rooms that ID opens. The API server supports (basics in 5.5):

- **Client certificates:** CN sets the user, O sets groups. Used by kubelets and the kubeadm admin kubeconfig; avoid long-lived admin certs for humans.
- **Bearer tokens:** including ServiceAccount JWTs; static token files are deprecated.
- **OIDC tokens** from Dex, Keycloak, Okta or Entra: `id_token` claims map to username and groups via `--oidc-*` flags or the structured `AuthenticationConfiguration`.
- **Webhook token authentication** to a cloud IAM authenticator (`aws-iam-authenticator`, `gke-gcloud-auth-plugin`); an **authenticating proxy** using front-proxy headers (used by aggregated APIs).
- **Anonymous:** no credential presented; what it can do depends on RBAC rules for `system:unauthenticated`.

Humans should use OIDC SSO with MFA and short-lived tokens (`kubelogin`, `kubectl oidc-login`), with token groups mapped to RBAC groups; machines use ServiceAccount tokens or federated workload identities. `kubectl auth whoami` shows the identity the API server resolved; check it after any login change before debugging RBAC.

### 5. RBAC

RBAC authorises requests by verbs on resources within namespaces: who can do which verb to which resource, and where.

| Object | Scope | Meaning |
|---|---|---|
| `Role` | Namespace | Set of allowed rules in that namespace |
| `ClusterRole` | Cluster | Rules for cluster-scoped resources (nodes, PVs, CRDs), non-resource URLs (`/healthz`, `/metrics`), or reusable across namespaces |
| `RoleBinding` | Namespace | Grants a Role or ClusterRole's permissions to subjects **within that namespace** |
| `ClusterRoleBinding` | Cluster | Grants a ClusterRole's permissions cluster-wide |

Subjects are a `User`, `Group` or `ServiceAccount`. Each rule names `apiGroups`, `resources` and `verbs`, and may add `resourceNames` (specific objects) or `nonResourceURLs`. Resources include subresources such as `pods/exec`, `pods/log`, `pods/eviction`, `nodes/proxy`, `deployments/scale`. Verbs: `get`, `list`, `watch`, `create`, `update`, `patch`, `delete`, `deletecollection`; special verbs: `impersonate`, `bind`, `escalate`, `approve`, `sign`, `use`.

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata: { name: trainer-runner, namespace: team-a }
rules:
  - apiGroups: [""]
    resources: ["pods", "pods/log"]
    verbs: ["get", "list", "watch"]
  - apiGroups: ["batch"]
    resources: ["jobs"]
    verbs: ["get", "list", "watch", "create", "delete"]
  - apiGroups: ["kubeflow.org"]
    resources: ["pytorchjobs"]
    verbs: ["*"]
  - apiGroups: [""]
    resources: ["configmaps"]
    resourceNames: ["trainer-config"]
    verbs: ["get"]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata: { name: team-a-researchers, namespace: team-a }
subjects:
  - { kind: Group, name: "oidc:team-a-researchers", apiGroup: rbac.authorization.k8s.io }
  - { kind: ServiceAccount, name: ci-runner, namespace: ci }
roleRef: { kind: Role, name: trainer-runner, apiGroup: rbac.authorization.k8s.io }
```

The Role lets the trainer read pods and logs, manage Jobs, fully control PyTorchJobs (`*` = every verb), and read only one named ConfigMap. The binding hands it to an OIDC group and to a CI ServiceAccount from another namespace.

#### Why RBAC matters and how a request is checked

RBAC restricts access to and actions on Kubernetes APIs, and also prevents accidents such as someone in the wrong namespace taking down production. Every API request passes two checks: **authentication** (who is calling: a user, a ServiceAccount, or nothing) and **authorization** (identity + resource path + verb); failure returns HTTP 403.

RBAC decides who can ask, not what the answer does. It is one layer of defense: anyone who can run arbitrary code in the cluster can effectively gain root on it. For hostile multitenant workloads also isolate the Pods themselves (hypervisor-isolated containers or a sandbox).

> **Warning:** by default the API server installs a ClusterRole letting `system:unauthenticated` users reach API discovery. On an internet-facing cluster, set `--anonymous-auth=false`.

#### Verbs and HTTP methods

| Verb | HTTP method | Meaning |
|---|---|---|
| `create` | `POST` | Create a new resource |
| `delete` | `DELETE` | Delete an existing resource |
| `get` | `GET` | Get a resource |
| `list` | `GET` | List a collection of resources |
| `patch` | `PATCH` | Partial modification |
| `update` | `PUT` | Complete-object modification |
| `watch` | `GET` | Watch for streaming updates |
| `proxy` | `GET` | Connect via a streaming WebSocket proxy |

`get`, `list` and `watch` all appear as `GET`, so the HTTP method alone does not show what the caller can see. Start each Role from the smallest verb set (a monitoring agent needs `list` and `watch` on pods, not `create`/`update`/`delete`).

#### Properties

- **Additive only:** no deny rules; permissions are the union of all bindings. To remove access, remove the binding (or use an admission policy).
- A binding's `roleRef` is immutable; delete and recreate to change it.
- **Default roles:** `cluster-admin` (everything); `admin` (namespace admin including RBAC within it); `edit` (read/write most objects, not roles or bindings, but can read secrets and run pods, so effectively reaches namespace ServiceAccount tokens); `view` (read most objects, not secrets). System roles include `system:node`, `system:kube-scheduler`, `system:discovery`, `system:public-info-viewer`, `system:basic-user`.
- The `kube-apiserver` reconciles built-in `ClusterRole` objects on startup, overwriting manual edits unless you set `rbac.authorization.kubernetes.io/autoupdate: "false"` (*Kubernetes: Up and Running* ch. 14).
- **Aggregation:** a ClusterRole with `aggregationRule` collects rules from ClusterRoles carrying a matching label (e.g. `rbac.authorization.k8s.io/aggregate-to-edit: "true"`); CRD authors use this to extend `view/edit/admin` (Kueue, Argo).
- **Built-in groups:** `system:authenticated`, `system:unauthenticated`, `system:serviceaccounts`, `system:serviceaccounts:<ns>`, `system:masters` (unrestricted, bypasses RBAC; avoid in certificates).
- **Escalation prevention:** you cannot create or update a Role or binding granting permissions you lack, unless you hold `escalate` or `bind` on roles. `impersonate` lets you act as someone else.

Effectively-powerful grants: `create` on `pods` (mount any Secret or token in the namespace, reach the node through hostPath or privileged pods, so it is close to owning the namespace); `create` on `pods/exec` (shell in pods); `nodes/proxy` (kubelet API, exec on any pod on the node); `get` on `secrets` (credentials); `create` on `serviceaccounts/token` (mint tokens); `get`/`list` on `secrets` cluster-wide (cluster compromise); updating `validatingwebhookconfigurations`, `mutatingwebhookconfigurations` or CRDs (can disrupt the cluster). Wildcards, and `cluster-admin` bound to groups such as `system:authenticated`, are never appropriate.

#### Testing and auditing RBAC

```bash
kubectl auth can-i create pods -n team-a --as=jane@example.com
kubectl auth can-i '*' '*' --as=system:serviceaccount:ci:ci-runner            # should be no
kubectl auth can-i --list -n team-a --as=system:serviceaccount:team-a:trainer
kubectl auth whoami
kubectl get clusterrolebinding -o json | jq -r '.items[] | select(.subjects[]?.name=="system:authenticated") | .metadata.name'
kubectl get clusterrolebindings,rolebindings -A -o wide | grep -E 'cluster-admin|system:masters'
kubectl who-can get secrets -n team-a            # krew plugin: kubectl-who-can
rbac-tool viz / rbac-tool lookup jane@example.com / rakkess --as jane
```

Audit logging (5.5) records `authorization.k8s.io/decision` and reasons. Alert on `create` of ClusterRoleBindings, `exec` into production pods, secret reads by unusual identities, and token creation.

### 7. Failure modes and troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Pod `CreateContainerConfigError` | Referenced ConfigMap/Secret/key missing | `describe pod`, create object, mark `optional` if appropriate |
| Config change not applied | Env var snapshot; `subPath`; app doesn't reload; kubelet sync delay | Rolling restart with hash annotation; avoid subPath; reload signal |
| `forbidden: User cannot list resource ... in API group` | Missing RBAC | `auth can-i`, add minimal rule; check subresource and group names |
| Operator can't reconcile after upgrade | New RBAC rules in new version not applied (Helm CRD/RBAC drift) | Update ClusterRole from chart; review diffs |
| Secret visible in logs/describe | Printed by app; env dumped | Mount as file, fix logging, rotate |
| Image pull `unauthorized` | Missing/expired pull secret | Check SA `imagePullSecrets`, credential provider, token expiry |
| `Unauthorized` (401) for kubectl | Expired OIDC token / cert / wrong context | Re-login, check `kubectl config view`, clock skew |
| Webhooks/SA tokens fail after clock skew or key rotation | JWT signing key changed, issuer mismatch | Keep issuer/keys stable; roll consumers |
| ServiceAccount token missing | Auto-mount disabled / token Secret not created (1.24+) | Use projected token; `kubectl create token` |
| Overbroad access discovered | Wildcards, `edit` with secrets, exec rights | Tighten roles, remove bindings, rotate secrets |
| etcd compromised concern | Plaintext secrets in etcd/backups | Enable KMS encryption, rotate secrets, secure backups |

### 9. Common mistakes

- Believing Secrets are encrypted; storing real secrets in Git or ConfigMaps; printing env-var secrets into logs.
- Granting `list/watch` on secrets cluster-wide to monitoring or `view` roles.
- `cluster-admin` for CI/CD, operators or developers; binding roles to `system:authenticated`.
- Forgetting `create pods` is roughly equivalent to reading secrets and tokens in the namespace; allowing `pods/exec` in prod.
- The `default` ServiceAccount with extra permissions; token automount left on everywhere.
- Relying on env-var ConfigMap changes to propagate; `subPath` for configs that must reload.
- Long-lived static credentials instead of workload identity; sharing credentials across teams.
- Not rotating secrets or keys; skipping re-encryption after enabling KMS.
- Skipping RBAC audit review, letting roles accumulate wildcards.
- Treating RBAC as sufficient without admission policy for pod security or namespace quotas.

### 10. Interview angles

- "Are Kubernetes Secrets secure? How do you protect them?"
- "ConfigMap env vs volume: update behaviour? What is `immutable`?"
- "Explain Role, ClusterRole, RoleBinding, ClusterRoleBinding; can a RoleBinding reference a ClusterRole?"
- "What ServiceAccount token changed in 1.22/1.24? What is a bound token?"
- "How do pods access cloud storage without keys?" (workload identity.)
- "Name RBAC permissions that are effectively cluster-admin."
- "How would you design access for 20 research teams on a shared GPU cluster?"
- "How do you keep secrets out of Git and rotate them safely?"

### Checkpoint questions (20)

<details>
<summary>1. What are the syntax rules for keys inside a `ConfigMap` or `Secret`, and how do you reference an env var inside a container's `command` or `args`?</summary>

- **Keys:** an optional leading dot, then a letter or digit, then any mix of letters, digits, dots, dashes and underscores. No spaces (`auth file.json`), no double dots (`Token..properties`), and no leading underscore (`_password.txt`).
- **Env vars in `command`/`args`:** Kubernetes's own `$(VAR_NAME)` syntax, not the shell's `$VAR_NAME` or `${VAR_NAME}`: `args: ["--log-level=$(LOG_LEVEL)"]`.
</details>

<details>
<summary>2. Compare what happens when you update a `ConfigMap` or `Secret` consumed via (a) `env`/`envFrom`, (b) a directory `volumeMount`, (c) a `subPath` `volumeMount`.</summary>

1. **`env`/`envFrom`:** injected only at container creation; never updated while running, so the pod needs a rollout or restart.
2. **Directory `volumeMount`:** the kubelet syncs within about 60–120 s with an atomic symlink swap of `..data`, updating files in place without a restart.
3. **`subPath` mount:** bind-mounts the original file inode, so it never receives updates.
</details>

<details>
<summary>3. What are the two benefits of `immutable: true`?</summary>

1. **Safety:** `kube-apiserver` rejects any `PUT`/`PATCH` modifying `data`, `binaryData` or `immutable`; change config by creating a new versioned name (`trainer-config-v2`) and rolling the Deployment.
2. **Scalability:** the `kubelet` closes its watch/poll on immutable objects, cutting `kube-apiserver` watch load across thousands of nodes.
</details>

<details>
<summary>4. Why is a default `Secret` no more confidential in `etcd` than a `ConfigMap`, and what five controls actually protect Secrets?</summary>

`Secret.data` is just base64 (`echo "..." | base64 -d`), persisted in `etcd` as cleartext. Real protection:
1. Encryption at rest with `EncryptionConfiguration` and a KMS v2 provider.
2. Least-privilege RBAC; never cluster-wide `get`/`list`/`watch` on `secrets` for `view` or monitoring roles (`list`/`watch` return full payloads).
3. Read-only file mounts (`defaultMode: 0400`, tmpfs) rather than env vars, which leak into `/proc/<pid>/environ`, crash dumps and child processes.
4. External secret stores (`ESO`, `Secrets Store CSI Driver`, `Vault Agent Injector`) so plaintext never enters Git.
5. Keyless, short-lived identities (Workload Identity, projected tokens) where the target supports OIDC or IAM.
</details>

<details>
<summary>5. How does `EncryptionConfiguration` order providers and keys, and what is the exact procedure to rotate an encryption key without breaking existing Secrets?</summary>

`kube-apiserver` encrypts new writes with the first provider's first key and tries all listed providers and keys, in order, to decrypt. To rotate `secret-key-1` to `secret-key-2` (*Production Kubernetes* ch. 7):
1. Add `secret-key-2` below `secret-key-1` on all API servers, so every server can decrypt it before any starts writing with it.
2. Move `secret-key-2` first, keep `secret-key-1` second so existing Secrets stay readable, and restart the `kube-apiserver` instances.
3. Re-encrypt all Secrets: `kubectl get secrets --all-namespaces -o json | kubectl replace -f -`
4. Remove `secret-key-1`.
</details>

<details>
<summary>6. Compare the `External Secrets Operator` (`ESO`), the `Secrets Store CSI Driver`, and the `Vault Agent Injector`.</summary>

- **ESO:** a controller watches `ExternalSecret` CRs, fetches from AWS/GCP/Azure Secret Manager or Vault, and creates native `Secret` objects (consumed by standard `secretKeyRef` or volumes). The payload is still stored in `etcd`.
- **Secrets Store CSI Driver** (`SecretProviderClass`): a node-level CSI driver fetches from Vault or a cloud KMS and mounts an in-memory volume; no Kubernetes `Secret` in `etcd` unless sync is enabled.
- **Vault Agent Injector:** a mutating webhook adds a `vault-agent-init` init container and `vault-agent` sidecar from `vault.hashicorp.com/agent-inject-*` annotations; the pod authenticates with its ServiceAccount JWT (checked via `TokenReview`), and dynamic or leased templates (e.g. JDBC strings) render into an in-memory `emptyDir` at `/vault/secrets/`, never touching `etcd`.
</details>

<details>
<summary>7. How did `ServiceAccount` tokens change in Kubernetes 1.22 and 1.24?</summary>

- **Legacy (before 1.22; auto-creation removed in 1.24):** a `kubernetes.io/service-account-token` Secret with a static JWT, no expiry (`exp` omitted), no audience restriction, stored permanently in `etcd`; if leaked it stayed valid until the Secret was deleted.
- **Bound tokens (default since 1.22, `TokenRequest` API + `projected` volume):** a short-lived (about 1 h) JWT mounted at `/var/run/secrets/kubernetes.io/serviceaccount/token`, rotated by the kubelet at 80% of lifetime, audience-bound, with the pod's `name` and `uid` in claims, never stored in `etcd`, invalid once the pod is deleted or time expires.
</details>

<details>
<summary>8. How do you generate a short-lived `ServiceAccount` token on the CLI, and mount a token with a custom audience (`vault`) in a Pod?</summary>

- **CLI:** `kubectl create token trainer-sa -n team-a --duration=30m --audience=vault`
- **Pod:**
  ```yaml
  volumes:
    - name: vault-token
      projected:
        sources:
          - serviceAccountToken:
              path: token
              audience: vault
              expirationSeconds: 3600
  ```
</details>

<details>
<summary>9. Explain the four RBAC object types and what happens when a `RoleBinding` references a `ClusterRole`.</summary>

- **`Role`:** rules within one namespace.
- **`ClusterRole`:** rules on cluster-scoped resources (`nodes`, `persistentvolumes`, CRDs), non-resource URLs (`/healthz`, `/metrics`), or reusable namespaced rules.
- **`ClusterRoleBinding`:** binds a `ClusterRole` to subjects across every namespace.
- **`RoleBinding` → `ClusterRole`:** a reuse pattern: a `RoleBinding` in `team-a` binding `edit`, `admin` or a reusable `trainer-runner` ClusterRole grants those permissions only inside `team-a`, avoiding duplicate `Role` definitions across 50 namespaces.
</details>

<details>
<summary>10. What is the difference between built-in `view`, `edit`, `admin` and `cluster-admin` regarding `Secret`s and `RoleBinding`s?</summary>

- **`view`:** read-only on most namespaced resources; excludes `secrets`, `roles` and `rolebindings`.
- **`edit`:** read/write on workloads, services, configmaps, and also `secrets` and `pods/exec`; excludes `roles` and `rolebindings`.
- **`admin`:** `edit` plus read/write on `roles` and `rolebindings` in the namespace (not `ResourceQuota` or the `Namespace` itself).
- **`cluster-admin`:** unrestricted: `verbs`, `resources` and `nonResourceURLs` all `["*"]`.
</details>

<details>
<summary>11. How do Aggregated ClusterRoles (`aggregationRule`) work when you install an Operator like `Kueue` or the `Kubeflow Training Operator`?</summary>

`view`, `edit` and `admin` use `aggregationRule.clusterRoleSelectors` matching labels such as `rbac.authorization.k8s.io/aggregate-to-edit: "true"`. The Training Operator's chart ships a small ClusterRole (`kubeflow-pytorchjobs-edit`) with that label granting `create`, `get`, `list`, `watch`, `delete` on `pytorchjobs`; the controller manager's clusterrole-aggregation controller merges it into `edit` and `admin`, so teams bound to `edit` can submit `PyTorchJob`s without anyone editing the core role.
</details>

<details>
<summary>12. Why do manual edits to a built-in `ClusterRole` disappear when `kube-apiserver` restarts, and what annotation prevents it?</summary>

On startup `kube-apiserver` reconciles built-in `system:*`, `view`, `edit`, `admin` and `cluster-admin` roles and bindings to defaults when `rbac.authorization.kubernetes.io/autoupdate` is `"true"` (default). To keep a customization set **`rbac.authorization.kubernetes.io/autoupdate: "false"`** in the role's annotations, though a separate custom ClusterRole is almost always cleaner.
</details>

<details>
<summary>13. Why is `create` on `pods` practically equivalent to `get` on every `Secret` and `ServiceAccount` token in that namespace?</summary>

Even with no permissions on `secrets`, an engineer who can create Pods in `team-a` can mount any Secret there as a volume, or set `serviceAccountName: privileged-sa`, then print the value to `stdout` (`kubectl logs`) or send it over the network. Treat `create` on `pods` and other workloads as full read access to every secret and ServiceAccount in the namespace; restrict arbitrary Pod creation where sensitive operator credentials live.
</details>

<details>
<summary>14. Name six RBAC permissions that let an attacker escalate to `cluster-admin` if granted at cluster scope.</summary>

1. `get`/`list`/`watch` on `secrets` cluster-wide: reads every controller token and TLS key in `kube-system`.
2. `create`/`patch` on `pods` (or `daemonsets`) in `kube-system`, or on nodes without Pod Security limits: `hostPath: /` and `privileged: true`.
3. `create`/`get` on `nodes/proxy`: direct kubelet API (`:10250/exec`), command execution in any pod without `kube-apiserver` audit logs.
4. `escalate` and `bind` on `clusterroles`/`clusterrolebindings`: bypass the escalation check and bind yourself to `cluster-admin`.
5. `impersonate` on `users`, `groups` (`system:masters`) or `serviceaccounts`.
6. `create` on `serviceaccounts/token` (mint tokens for any ServiceAccount) or `update` on `validatingwebhookconfigurations`/`mutatingwebhookconfigurations` (inject a malicious container into `kube-system` Pods).
</details>

<details>
<summary>15. Why is a client certificate with `O = system:masters` dangerous for daily human administration, and how can you revoke it if leaked?</summary>

`system:masters` is hardcoded in the authentication layer as an unconditional superuser that bypasses the RBAC authorizer entirely; no ClusterRoleBinding deletion or webhook can block it. Kubernetes supports no CRLs or OCSP for client certificates, so the only way to revoke a leaked one (e.g. `/etc/kubernetes/admin.conf`) is to rotate the cluster root CA and re-issue every certificate. Humans should use short-lived OIDC tokens.
</details>

<details>
<summary>16. Walk through the `sudo`-style RBAC Impersonation pattern (*Production Kubernetes* ch. 10).</summary>

Instead of binding `ops-team` to `cluster-admin`, use three bindings:
1. Bind `Group: ops-team` to the read-only `view` ClusterRole, so routine `kubectl` cannot change production.
2. Bind `User: cluster-admin`, a synthetic username no human logs in as, to the `cluster-admin` ClusterRole.
3. Give `ops-team` a ClusterRole `cluster-admin-impersonator` with `verbs: ["impersonate"]`, `resources: ["users"]`, `resourceNames: ["cluster-admin"]`.

On-call engineers needing admin use `kubectl --as=cluster-admin ...`; the audit log records both the real user (`user.username: "john"`) and `impersonatedUser.username: "cluster-admin"`.
</details>

<details>
<summary>17. How do you test RBAC for a subresource or another ServiceAccount with `kubectl auth can-i`, and what does `kubectl auth reconcile` do?</summary>

- `kubectl auth can-i get pods --subresource=logs -n team-a --as=system:serviceaccount:team-a:trainer`
- `kubectl auth can-i create pods --subresource=exec -n team-a --as=jane@example.com`
- `kubectl auth reconcile -f rbac-roles.yaml --dry-run=client` safely synchronizes `Role`, `ClusterRole`, `RoleBinding` and `ClusterRoleBinding` objects declaratively from Git.
</details>

<details>
<summary>18. Why is `roleRef` immutable on bindings?</summary>

So someone who can only `update`/`patch` a binding's `subjects` cannot change `roleRef.name` from `view` to `admin` or `cluster-admin`. To change it, delete and recreate the binding (or `kubectl replace --force -f binding.yaml`).
</details>

<details>
<summary>19. How do you trigger an automatic rolling restart of a `Deployment` whenever its mounted `ConfigMap` or `Secret` changes in GitOps?</summary>

1. **Kustomize `configMapGenerator`/`secretGenerator`:** appends a content hash to the name (`trainer-config-8g2m9k4f`) and rewrites Deployment references, so any change makes a new ConfigMap and a rolling update.
2. **Helm checksum annotation on the Pod template:** `annotations: { checksum/config: {{ include (print $.Template.BasePath "/configmap.yaml") . | sha256sum }} }`
3. **Stakater `Reloader`:** watches `reloader.stakater.com/auto: "true"` on Deployments and rolls them when a referenced ConfigMap or Secret changes.
</details>

<details>
<summary>20. How do RBAC and Admission Policy (`Pod Security Admission`, `Kyverno`, `ValidatingAdmissionPolicy`) complement each other?</summary>

- **RBAC** checks only the request envelope (identity, verb `create`, resource `pods`, namespace); it cannot see the YAML body, so it cannot stop `privileged: true`, `hostNetwork: true` or `hostPath: /`.
- **Admission control** inspects the object's `spec` after RBAC passes and rejects privileged pods, `hostPath`, unauthorized registries or excessive GPUs. Both are mandatory in a multi-tenant AI cluster.
</details>

## 5.17 Storage internals: volumes, PV and PVC, CSI and mounts

### 1. Volume types at a glance

![Volume types and the PV, PVC, StorageClass model](/img/linux-prelims/79a-k8s-volumes-pv-pvc.jpg)

*Figure: Volume types at a glance and how claims bind to storage.*

The volume type decides how long a pod's data lasts; pick the wrong one and data disappears when the pod moves.

| Type | Lifetime | Typical use | Notes |
|---|---|---|---|
| `emptyDir` | Pod | Scratch, caches, sharing between containers; `medium: Memory` for tmpfs | On node disk by default; counts toward ephemeral-storage; lost on pod removal (survives container restarts) |
| `hostPath` | Node | Node agents, device access, logs | Security risk; ties pod to a node; avoid for apps |
| `local` PV | Node-bound PV | Local NVMe for datasets/caches/DBs | Needs node affinity; no dynamic provisioning by default (local-static-provisioner, TopoLVM, OpenEBS LVM/ZFS, Rancher local-path) |
| `configMap` / `secret` / `downwardAPI` / `projected` | Pod | Config and identity (5.16) | tmpfs |
| `persistentVolumeClaim` | Independent of pod | Durable data | Bound to a PV by the control plane |
| Generic `ephemeral` volume | Pod | Per-pod PVC created and deleted with the pod | Any StorageClass; dynamic scratch with quotas/snapshots |
| CSI inline ephemeral | Pod | Secrets Store, cert delivery, special drivers | Driver-defined |
| `image` volume | Pod | Mount an OCI image/artefact (model weights, tools) read-only | Newer; uses runtime image pulling and caching |
| `nfs`, `iscsi`, `cephfs`, `rbd`, cloud disk types | | Legacy in-tree plugins | Largely migrated to CSI |

Lifetimes nest: a container sits in a pod on a node. A pod-lifetime volume survives container restarts but not pod deletion; a node-lifetime volume disappears with the node; only a `persistentVolumeClaim` is independent of both, which is why durable data belongs there.

#### Block, file and object storage

- **File storage** (most common): a file system on a block device; applications write files as on any OS.
- **Block:** the layer under the file system; give an application the raw device to skip file-system write overhead.
- **Object:** no folder hierarchy; each item has a unique ID plus metadata (e.g. Amazon S3, with a web API and access control). Applications usually reach object stores directly with a library, so platforms rarely offer it as a transparent mounted service.

### 2. PersistentVolumes, Claims and StorageClasses

The claim states the need, the PersistentVolume is the storage that satisfies it, and the StorageClass describes how new storage is created.

A **PersistentVolume** is a cluster-scoped record of storage: capacity, access modes, reclaim policy, mount options, node affinity, and a source naming the CSI driver, `volumeHandle` and attributes. An admin can create one by hand (static provisioning) or a provisioner creates it on demand (dynamic provisioning). A **PersistentVolumeClaim** is the namespaced request: size, access modes, volume mode, StorageClass, optionally a selector or `volumeName`. The PV controller binds the claim to a suitable volume (preferring the smallest that meets capacity, class, modes, selector and node affinity); binding is exclusive and one to one. For a claim of 2Ti in class `fast-nvme`, the controller looks for an unbound fit, or a provisioner in that class creates one.

A **StorageClass** names a provisioner and its parameters. The annotation `storageclass.kubernetes.io/is-default-class: "true"` applies that class to claims omitting `storageClassName` (convenient, but a claim can land on a disk type nobody chose). `storageClassName: ""` means no class, so the claim binds only to a static volume.

```yaml
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata: { name: fast-nvme }
provisioner: ebs.csi.aws.com            # or pd.csi.storage.gke.io, rook-ceph.rbd.csi.ceph.com, lustre.csi.hpe.com, csi.vast.com ...
parameters: { type: gp3, iops: "6000", throughput: "500", encrypted: "true" }
reclaimPolicy: Delete                   # Delete | Retain
allowVolumeExpansion: true
volumeBindingMode: WaitForFirstConsumer # Immediate | WaitForFirstConsumer
mountOptions: [noatime]
allowedTopologies:
  - matchLabelExpressions: [ { key: topology.kubernetes.io/zone, values: [us-central1-a, us-central1-b] } ]
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata: { name: checkpoints, namespace: training }
spec:
  accessModes: [ReadWriteOnce]
  storageClassName: fast-nvme
  volumeMode: Filesystem                # Filesystem | Block
  resources: { requests: { storage: 2Ti } }
```

`provisioner` names the driver, `parameters` are its own settings (disk type, IOPS), `reclaimPolicy` says what happens to data later, `allowVolumeExpansion` lets you grow the claim, and `allowedTopologies` limits zones. Look at `volumeBindingMode` and `reclaimPolicy` first, as they change what happens later.

#### Key properties

- **Access modes:** `ReadWriteOnce` (RWO): one node read-write (several pods on that node may use it); `ReadOnlyMany` (ROX): read-only across nodes; `ReadWriteMany` (RWX): read-write across nodes; `ReadWriteOncePod` (RWOP): exactly one pod. The driver declares these; they are a promise about attachment, not a data lock (two pods on one node can both write an RWO volume). Block devices (cloud disks, RBD) are usually RWO; shared filesystems (NFS, CephFS, Lustre, WEKA, FSx, Filestore) usually RWX.
- **Binding mode:** `Immediate` provisions and binds as soon as the claim exists, choosing a zone without knowing where the pod will run (the pod may be unschedulable because that zone has no GPUs). `WaitForFirstConsumer` waits until a pod using the claim is scheduled, then creates the volume in that pod's topology; strongly recommended for zonal block storage and local volumes.
- **Reclaim policy:** `Delete` (default for dynamic volumes) deletes the PV and backend volume with the claim; `Retain` releases the PV and keeps the data for manual recovery or rebinding (admin must clean up and clear its `claimRef`). Use `Retain` or backups/snapshots for checkpoint and dataset volumes; reserve `Delete` for scratch.
- **Expansion** (`allowVolumeExpansion: true`): edit `spec.resources.requests.storage`; the external-resizer expands the backend volume (controller stage), then the node plugin expands the filesystem (online or at next mount, driver-dependent). Shrinking is not supported.
- **Volume modes:** `Filesystem` (default; kubelet and CSI format and mount) and `Block` (raw device at `/dev/xxx` via `volumeDevices`), used by databases, direct I/O and GPUDirect Storage experiments.
- **Topology:** a CSI driver reports the zone/node/rack it can reach, recorded in the PV's `nodeAffinity`; the scheduler's VolumeBinding plugin pins pods to nodes that can reach the volume.
- **Storage protection finalizers** (`kubernetes.io/pvc-protection`, `pv-protection`) stop deletion while a pod uses the volume; a PVC shows `Terminating` until pods stop using it.
- **Snapshots and clones:** `VolumeSnapshot`, `VolumeSnapshotClass`, `VolumeSnapshotContent` (external-snapshotter); a claim's `dataSource` restores from a snapshot or clones a PVC. Snapshots are crash-consistent unless the app quiesces first. Volume populators (`dataSourceRef`) fill a new volume from other sources such as an object store or OCI image (pre-seeding datasets and model weights).
- **Newer features to check against your version:** volume group snapshots, `CSIStorageCapacity`, `VolumeAttributesClass` (change IOPS/throughput without recreating), ephemeral storage limits.
- **StatefulSet claims:** `persistentVolumeClaimRetentionPolicy` controls whether claims are deleted on scale-down or delete (5.7).

Decide with the data owner, before the first claim, which claims must use `Retain`.

### 3. The CSI architecture

![CSI architecture](/img/linux-prelims/79b-k8s-csi-architecture.jpg)

*Figure: Controller and node plugins, sidecars, provisioning and mount flow.*

The Container Storage Interface (CSI) is a gRPC specification between an orchestrator and a storage driver. Kubernetes wraps the driver in sidecar containers, so a driver author implements only the CSI services and the sidecars do the Kubernetes wiring: they take requests from API objects and pass them to the driver, which needs no knowledge of Kubernetes objects. The controller runs as a Deployment on any node; the node service runs as a DaemonSet on every node. To trace a failed volume, follow the steps in order until you find where it stops.

#### Why CSI replaced in-tree plugins

Early Kubernetes shipped storage providers inside its own code (AWS EBS, GlusterFS, GCE PD, Ceph RBD). A provider could not be updated except with a Kubernetes release, and every cluster carried code for providers it never used. FlexVolume tried to move code out and is now in maintenance mode. With CSI, provider code lives in out-of-tree projects managed separately: an AWS cluster carries only the AWS driver, and each driver ships fixes on its own schedule.

#### Lifecycle for a dynamically provisioned volume

1. **PVC created.** The external-provisioner sees an unbound claim for its class. With `WaitForFirstConsumer` it waits until the scheduler selects a node and annotates the PVC with `volume.kubernetes.io/selected-node`. It then calls `CreateVolume` (size, parameters, topology, optional snapshot or clone source) and creates the PV with the CSI `volumeHandle`.
2. **Bind.** The PV controller binds the PVC to the PV.
3. **Attach** (drivers with `attachRequired: true`, typical for block devices): the attach/detach controller creates a `VolumeAttachment`; the external-attacher calls `ControllerPublishVolume`, attaching the disk to the node VM or mapping the LUN; status shows `attached: true`. Shared filesystems (NFS, CephFS, Lustre) usually skip this.
4. **Stage** (if the driver advertises `STAGE_UNSTAGE_VOLUME`): the kubelet calls `NodeStageVolume` once per node per volume; the node formats the device with mkfs if needed and mounts it at the global staging path `/var/lib/kubelet/plugins/kubernetes.io/csi/<driver>/<hash>/globalmount`.
5. **Publish:** for each pod, the kubelet calls `NodePublishVolume`, mounting from staging into `/var/lib/kubelet/pods/<uid>/volumes/kubernetes.io~csi/<pv>/mount` (read-only and fsGroup options applied); the runtime bind-mounts that into the container.
6. **In use:** `NodeGetVolumeStats` feeds `kubelet_volume_stats_*` (capacity, used, inodes).
7. **Teardown** in reverse: `NodeUnpublishVolume` per pod, `NodeUnstageVolume` when the last pod on the node stops, `ControllerUnpublishVolume` detaches the disk, and with the `Delete` reclaim policy `DeleteVolume` runs last.

If a pod is stuck, the event log shows which hand-off failed, so inspect only that component.

**Multi-attach errors** are the most common surprise. An RWO block volume still attached to a failed or unreachable node cannot attach elsewhere; the attach/detach controller waits for a safe detach, and for an unhealthy node a forced detach happens after the 6-minute `maxWaitForUnmountDuration`. The `out-of-service` taint speeds this for non-graceful shutdowns, and some drivers add fencing. The symptom: `Multi-Attach error for volume ... Volume is already exclusively attached to one node`. Find which node holds the attachment before deleting anything; forcing too early risks two nodes writing one volume.

#### fsGroup, permissions and SELinux

`securityContext.fsGroup` makes the kubelet (or the CSI driver via `fsGroupPolicy`) chown and chmod the volume contents on mount; the recursive walk is slow with millions of files. Use `fsGroupChangePolicy: OnRootMismatch` or a driver that applies the group at mount time (see `fsGroupPolicy` on the CSIDriver). SELinux relabeling has the same cost on large trees (`seLinuxChangePolicy` or `-o context=`). For datasets of many small files, mount read-only with ownership already baked in; every pod start pays the walk again.

### 4. Mount mechanics (what the kernel does)

Knowing the kernel steps helps you find a failed mount on the node.

- The kubelet creates directories under `/var/lib/kubelet/pods/<pod-uid>/volumes/<plugin>/<volume>/`, and bind mounts expose them in the container's mount namespace. **Mount propagation** (`None` default, `HostToContainer`, `Bidirectional`) controls whether a mount made inside or outside a namespace is visible on the other side; CSI node plugins and some agents need it.
- **Block-backed volumes:** attach creates a device (`/dev/nvme1n1`, `/dev/sdb`, entries under `/dev/disk/by-id/...`); first use runs `mkfs.ext4/xfs` per the driver's `fsType` (XFS often preferred for large datasets and checkpoints, ext4 is the default); it is mounted at the staging path with options such as `noatime` and `discard`, and each pod gets a bind mount.
- **Network filesystems** mount through kernel clients (`mount -t nfs4`, `lustre`, the `cephfs` kernel or FUSE client, `wekafs`); others use FUSE (S3/GCS FUSE, JuiceFS, gcsfuse). FUSE runs a userspace daemon (in the CSI node plugin or a per-volume pod); if it crashes, running pods' mounts break with `Transport endpoint is not connected`.
- **Inspect on the node:** `findmnt -T /var/lib/kubelet/pods/<uid>/volumes/...`, `mount | grep csi`, `lsblk -f`, `df -h`, `ls -l /dev/disk/by-id`, `cat /proc/self/mountinfo`. In the container: `findmnt`, `df -h /data`, `stat -f /data`. The kernel's view is the one that matters for I/O.
- **Ephemeral storage** lives in several places: writable layers under the runtime root, `emptyDir` under `/var/lib/kubelet/pods/<uid>/volumes/kubernetes.io~empty-dir/`, logs under `/var/log/pods`. All sit on the node's root or image filesystems and are subject to ephemeral-storage requests, limits and eviction (5.9).
- **`volumeMode: Block`:** no filesystem; the kubelet bind-mounts the device node into the container as `devicePath` via `securityContext` and `volumeDevices`.
- **`subPath`** bind-mounts one subdirectory (security fixes constrain symlink handling); **`subPathExpr`** uses env or Downward API values to create per-pod directories on a shared volume (common for per-rank checkpoint directories).
- Set **`readOnly: true`** on dataset mounts; optionally add `nosuid,nodev,noexec` node mount options.

### 6. Operations and failure modes

#### Capacity and monitoring

Watch `kubelet_volume_stats_used_bytes` and `kubelet_volume_stats_capacity_bytes` for space, and `kubelet_volume_stats_inodes_used/_inodes` for inodes; alert at 80% for both. CSI sidecars export `csi_sidecar_operations_seconds`; the kubelet exports `storage_operation_duration_seconds` and `volume_manager_total_volumes`. PV phases (Pending, Bound, Released, Failed) show in `kube_persistentvolumeclaim_status_phase` and `kube_persistentvolume_status_phase`. Backend metrics come from Ceph and the file server.

A `ResourceQuota` limits `requests.storage`, `persistentvolumeclaims` and per-class `<class>.storageclass.storage.k8s.io/requests.storage`; a `LimitRange` sets minimum and maximum PVC size.

#### Troubleshooting

Start with the event log of the claim or pod; it names the stage that failed.

| Symptom | Likely cause | Check/fix |
|---|---|---|
| PVC stays `Pending` | No default class, wrong class, provisioner down, `WaitForFirstConsumer` with no pod, quota, topology unsatisfiable | `kubectl describe pvc` events; `kubectl get sc`; provisioner logs; create a consuming pod |
| Pod `ContainerCreating`: `FailedMount` / `FailedAttachVolume` | Attach/stage failure, wrong zone, driver not registered on node (`CSINode`), mount options, auth | events, `kubectl get volumeattachment`, node plugin logs, `findmnt`, cloud console |
| `Multi-Attach error` | RWO volume attached to another (possibly dead) node | Wait/force detach, delete stuck pod/VolumeAttachment carefully; RWOP/StatefulSet semantics; out-of-service taint |
| `AttachVolume.Attach failed ... limit` | Per-node volume attach limit | Reduce volumes per node, spread pods; CSINode `allocatable.count` |
| `permission denied` in pod | UID/GID mismatch, fsGroup, SELinux, root-squash on NFS | `securityContext`, NFS export options (`no_root_squash` carefully), init chown, `fsGroupChangePolicy` |
| Pod startup slow with big volume | Recursive chown/relabel | `fsGroupChangePolicy: OnRootMismatch`, avoid fsGroup on huge trees |
| `Transport endpoint is not connected` | FUSE daemon died/restarted | Restart pods; fix driver; use drivers with recovery |
| `no space left on device` but df shows free | Inode exhaustion, quota, reserved blocks, overlay upper dir full | `df -i`, quotas, `tune2fs`/xfs quota |
| Slow I/O | Throttled cloud IOPS, noisy neighbour, network, small blocks, metadata-heavy workload | `fio` with matching pattern, `iostat -x`, backend metrics, raise provisioned IOPS/throughput, local cache |
| PVC `Terminating` forever | Pod still using it / finalizer | Delete pods; check `kubernetes.io/pvc-protection`; VolumeAttachment cleanup |
| PV `Released` not reusable | `claimRef` retained | Clear `claimRef` after data check; or re-create PVC with `volumeName` |
| Data lost on pod reschedule | `emptyDir`/`hostPath`/local volume without replication | Use durable volumes; design for node failure |
| Expansion stuck | `FileSystemResizePending`, driver lacks online expand | Restart pod to trigger node expansion; check resizer logs |
| Snapshot fails | Missing snapshot CRDs/controller, driver unsupported, class mismatch | Install external-snapshotter, `VolumeSnapshotClass` driver name |

### 8. Common mistakes

- Putting data that must survive node loss on `emptyDir`, `hostPath` or local volumes.
- `Immediate` binding for zonal storage, creating volumes in zones where pods cannot run.
- Sharing RWO volumes between pods on different nodes; treating access modes as locks.
- Leaving `Delete` reclaim on irreplaceable data.
- Recursive fsGroup chown on a huge dataset; per-pod PVCs in thousands of jobs never cleaned up.
- Synchronous checkpointing to slow storage; many ranks writing one file or volume; no integrity checks or retention.
- Underestimating per-volume throughput/IOPS limits and per-node attach limits.
- Skipping `Retain`, snapshots or backups, never testing restores, treating snapshots as backups.
- FUSE-based drivers for latency-sensitive training without knowing their single-process limits.
- Ignoring inode limits; not monitoring PVC usage.
- Kubelet and container storage on the same small root disk as logs and images.

### 9. Interview angles

- Explain PV, PVC, StorageClass and dynamic provisioning.
- What is CSI? Describe the controller and node services and the call sequence from PVC creation to a mounted volume.
- RWO vs RWX vs RWOP; what do access modes actually guarantee?
- What is `WaitForFirstConsumer` and why does it matter?
- A pod is stuck in ContainerCreating with a Multi-Attach error. Why and how do you fix it?
- How would you design storage for a multi-node LLM training job: dataset reads, checkpoint writes, and fast restart?
- How do you serve a 140 GB model to many inference replicas efficiently?
- How do you back up and restore stateful workloads on Kubernetes?

### Checkpoint questions (20)

<details>
<summary>1. What is the scope of a `PersistentVolume`, a `PersistentVolumeClaim` and a `StorageClass`, and how are a PVC and PV bound?</summary>

PV and StorageClass are cluster-scoped; a PVC is namespaced (a request belonging to one team). The PVC states size, `accessModes`, `storageClassName` and `volumeMode`. PV and PVC bind one to one and exclusively, recorded in `pv.spec.claimRef` and `pvc.spec.volumeName`. A `10Gi` PVC bound to a static `100Gi` PV leaves the other `90Gi` unusable by any other PVC. Several pods in the same namespace can still reference that one PVC.
</details>

<details>
<summary>2. Why should every zonal block `StorageClass` set `volumeBindingMode: WaitForFirstConsumer` instead of `Immediate`?</summary>

With `Immediate`, the provisioner creates the cloud disk as soon as the PVC is applied, before the scheduler knows which pod will use it or where GPUs exist. If it picks `us-central1-a` and your H100 pool is in `us-central1-b`, the pod stays unschedulable: `0/N nodes are available: node(s) had volume node affinity conflict`.

With `WaitForFirstConsumer`, provisioning waits for a pod using the PVC; the scheduler picks a feasible GPU node in `us-central1-b`, annotates the PVC with `volume.kubernetes.io/selected-node`, and the provisioner creates the disk in `us-central1-b`.
</details>

<details>
<summary>3. Compare the four PVC `accessModes`: can two Pods on the SAME node mount a `ReadWriteOnce` volume simultaneously?</summary>

- **`RWO`:** attaches read-write to one node; multiple pods on that node may mount it, so **yes**.
- **`RWOP`:** only one pod in the whole cluster; stops two pods on one node from writing the same SQLite, RocksDB or checkpoint directory.
- **`ROX`:** many nodes read-only.
- **`RWX`:** many nodes read-write; needs a shared clustered filesystem (NFS, CephFS, Lustre, WEKA, VAST, Filestore, FSx).
</details>

<details>
<summary>4. What happens to a PV on `kubectl delete pvc data` under `Delete` vs `Retain`, and why can't a `Released` PV be bound immediately to a new PVC?</summary>

- **`Delete`** (default for dynamic classes): the PV and the physical disk are deleted; data is lost for good.
- **`Retain`:** the PV and disk stay and the PV goes from `Bound` to `Released`.

A `Released` PV still holds the old claim in `pv.spec.claimRef` because it contains the previous user's data. An admin must check or back up the data, then delete `spec.claimRef`; only then does it return to `Available` and become bindable.
</details>

<details>
<summary>5. What prevents a PVC (or PV) from being deleted while a running Pod mounts it?</summary>

The Storage Object in Use Protection controller adds the finalizer `kubernetes.io/pvc-protection` to every PVC and `kubernetes.io/pv-protection` to every PV. Deleting `checkpoints` while `trainer-0` mounts it sets `deletionTimestamp` and shows `Terminating`; once `trainer-0` terminates, the controller removes the finalizer and deletion completes.
</details>

<details>
<summary>6. Name the five standard CSI sidecar containers and what each watches and calls.</summary>

1. **`external-provisioner`:** watches PVCs; calls `CreateVolume`/`DeleteVolume`; creates and deletes PVs.
2. **`external-attacher`:** watches `VolumeAttachment` objects; calls `ControllerPublishVolume`/`ControllerUnpublishVolume` to attach and detach block disks.
3. **`external-resizer`:** watches PVC size increases; calls `ControllerExpandVolume` and sets `FileSystemResizePending` so the kubelet can run `NodeExpandVolume`.
4. **`external-snapshotter`:** watches `VolumeSnapshot`; calls `CreateSnapshot`/`DeleteSnapshot` and manages `VolumeSnapshotContent`.
5. **`node-driver-registrar`:** runs on each node; fetches driver info via `NodeGetInfo` and registers the node plugin's Unix socket with the local `kubelet`.
</details>

<details>
<summary>7. What is the difference between `ControllerPublishVolume`, `NodeStageVolume` and `NodePublishVolume` for an AWS EBS or GCP PD?</summary>

1. **`ControllerPublishVolume`:** control plane, calls the cloud API (EC2 `AttachVolume`, GCP `attachDisk`); the hypervisor attaches the block device (`/dev/nvme1n1`, `/dev/sdb`) to the worker VM.
2. **`NodeStageVolume`:** node plugin, once per volume per node; inspects the device with `blkid`, runs `mkfs.ext4`/`mkfs.xfs` if unformatted, and mounts it at the node-global staging directory `/var/lib/kubelet/plugins/kubernetes.io/csi/.../globalmount`.
3. **`NodePublishVolume`:** node plugin, once per pod; bind-mounts from staging to `/var/lib/kubelet/pods/<pod-uid>/volumes/kubernetes.io~csi/<pv>/mount`.
</details>

<details>
<summary>8. Why must a CSI Node DaemonSet container set `mountPropagation: Bidirectional` on its `/var/lib/kubelet/pods` mount?</summary>

By default (`None`) a mount made in a container's mount namespace stays inside it, invisible to the host. During `NodeStageVolume` and `NodePublishVolume` the node plugin makes bind mounts that must appear on the host, because the kubelet and `runc` need them to pass into workload pods, so the mount of `/var/lib/kubelet` must be `Bidirectional`.
</details>

<details>
<summary>9. What causes `Multi-Attach error ... already exclusively attached to one node`, and how do you resolve it?</summary>

A pod mounting an `RWO` block volume on `node-a` is rescheduled to `node-b` after `node-a` crashes or loses network. The kubelet is unreachable, so nothing confirms the old container unmounted; the `VolumeAttachment` for `node-a` stays, preventing two nodes from writing one `ext4`/`xfs` device.

Resolve by either waiting for the attach/detach controller's 6-minute `maxWaitForUnmountDuration` (force-detach), or fencing or powering off `node-a` via BMC or cloud API and applying the `node.kubernetes.io/out-of-service=nodeshutdown:NoExecute` taint so the volume detaches at once and attaches to `node-b`.
</details>

<details>
<summary>10. How does online PVC expansion (`allowVolumeExpansion: true`) work in two phases?</summary>

Raising a PVC from `200Gi` to `500Gi`:
1. **Controller expansion:** the external-resizer calls `ControllerExpandVolume`, resizing the cloud disk or Ceph RBD image, and sets `FileSystemResizePending` on the PVC.
2. **Node filesystem expansion:** when a pod mounts it (or at next mount) the kubelet calls `NodeExpandVolume`, running `resize2fs` for `ext4` or `xfs_growfs` for `xfs`, growing the filesystem online to fill the device.
</details>

<details>
<summary>11. What is the difference between a CSI `VolumeSnapshot` and a real Disaster-Recovery backup (`Velero`/`Kasten`)?</summary>

A `VolumeSnapshot` asks the array or cloud for a point-in-time snapshot (EBS, GCP PD, Ceph RBD copy-on-write). Many on-prem CSI snapshots live on the same cluster or pool as the primary volume, so a catastrophic failure loses both. It also does not back up Kubernetes manifests (StatefulSets, ConfigMaps, Secrets, Services). Velero or Kasten K10 pair CSI snapshots with replication to an off-cluster object store (S3, GCS) and back up all API resources together.
</details>

<details>
<summary>12. Why do FUSE-based CSI drivers (`gcsfuse`, Mountpoint for S3, `JuiceFS`) sometimes fail with `Transport endpoint is not connected`, and what are their trade-offs?</summary>

A FUSE mount depends on a userspace daemon reading and writing `/dev/fuse`, unlike kernel clients (`nfs`, `lustre`, `wekafs`, `ext4`, `xfs`).
1. **`ENOTCONN`:** if the daemon container crashes, is OOM-killed, or restarts during a CSI DaemonSet upgrade while app pods run, the `/dev/fuse` file descriptor in those pods is orphaned and every file operation fails. Restart the app pod (unless the driver has a pass-through or fd-handover recovery proxy).
2. **Performance:** every read or write that misses the page cache crosses kernel to userspace twice (app, VFS, `/dev/fuse`, daemon, back). Fine for large sequential shards (WebDataset `.tar`) and model weight loads; poor for millions of tiny random `open()`/`stat()` calls.
</details>

<details>
<summary>13. How do `subPath` and `subPathExpr` work on shared `RWX` checkpoint volumes across training ranks?</summary>

64 pods mounting one RWX PVC and writing to the root can collide on filenames. `subPathExpr` builds a per-pod path from a Downward API env var:

```yaml
env:
  - name: RANK_ID
    valueFrom: { fieldRef: { fieldPath: "metadata.annotations['batch.kubernetes.io/job-completion-index']" } }
volumeMounts:
  - name: ckpt
    mountPath: /ckpt/my-rank
    subPathExpr: runs/$(RUN_ID)/rank-$(RANK_ID)
```

Each worker gets an isolated subdirectory (`/ckpt/runs/142/rank-0`, `rank-1`) bind-mounted automatically.
</details>

<details>
<summary>14. Why can a Pod write fail with `No space left on device` when `df -h` shows 40% free on the PVC?</summary>

Inode exhaustion (`df -i` shows `IUse% = 100%`): `ext4` fixes its inode count at format time, so a preprocessing job writing 20 million tiny 4 KB files uses every inode with 40% of bytes still free.

Fixes: pack datasets into large sequential shards (`.tar` for WebDataset, `.parquet`, `.mds`, `.tfrecord`); format large volumes with `xfs` (dynamic inodes); and alert on `kubelet_volume_stats_inodes_used / kubelet_volume_stats_inodes > 0.8`.
</details>

<details>
<summary>15. How does the 3-replica MongoDB `StatefulSet` bootstrap its replica set using a `ConfigMap` and Headless Service (*Kubernetes: Up and Running* ch. 16)?</summary>

1. The headless Service (`name: mongo`, `clusterIP: None`) gives stable DNS names: `mongo-0.mongo.default.svc.cluster.local`, `mongo-1.mongo`, `mongo-2.mongo`.
2. The StatefulSet starts pods in order (`0`, `1`, `2`); the `mongo-init` script checks the hostname:
   - `mongo-0` initialises the set: `rs.initiate({_id: "rs0", members: [{_id: 0, host: "mongo-0.mongo:27017"}]})`.
   - `mongo-1` and `mongo-2` connect to `mongo-0.mongo:27017` and run `rs.add("<hostname>.mongo:27017")`.
3. Each pod stores `/data/db` on its own PVC from `volumeClaimTemplates` (`database-mongo-0..2`) and runs a `livenessProbe` with `mongo --eval "db.serverStatus()"`.
</details>

<details>
<summary>16. Compare four ways to distribute a 140 GB model weight directory to 16 `vLLM` Pods scaling up at once.</summary>

16 pods reading 140 GB each is 2.24 TB; a 2 GB/s NAS or bucket gateway takes 18+ minutes. Better:
1. **Parallel filesystem** (`Lustre`, `WEKA`, `VAST` as `RWX`/`ROX` PVC): 50–200 GB/s aggregate reads.
2. **Pre-populated node-local NVMe cache:** a DaemonSet syncs weights once onto each GPU node's RAID-0 NVMe; pods mount it read-only at 20–40 GB/s (140 / 25 = 5.6 s). Fluid, Alluxio or JuiceFS can manage the cache.
3. **Kubernetes `image` volume with an OCI model artifact and a P2P registry:** mount via `volumes[].image`; nodes share blocks peer to peer and cache layers in `containerd` (Spegel, Dragonfly).
4. **Parallel multipart object-store streaming** into a local NVMe `emptyDir` with `s5cmd`, `hf_transfer`, `tensorizer` or `safetensors` mmap.
</details>

<details>
<summary>17. How do asynchronous two-tier checkpointing and sharded checkpointing (`torch.distributed.checkpoint`) minimize GPU stall?</summary>

A 512-GPU job saving a 1 TB checkpoint every 30 minutes:
- **Synchronous** to a 2 GB/s volume: all GPUs stall 1000 / 2 = 500 s (8.3 min) per checkpoint.
- **Two-tier async + sharded:** (1) each of 64 nodes writes its own 15.6 GB shard (`torch.distributed.checkpoint` or Megatron `dist_ckpt`) to local NVMe (`emptyDir` or local PV) at about 15 GB/s, so the stall is about 1 s; (2) training resumes at once while a background process flushes shards to the durable RWX parallel filesystem or S3/GCS bucket, committing an atomic manifest when all 64 shards succeed.
</details>

<details>
<summary>18. What is a Generic Ephemeral Volume (`volumes[].ephemeral.volumeClaimTemplate`), and when is it better than `emptyDir`?</summary>

`emptyDir` is a node-filesystem directory or RAM `tmpfs`. A generic ephemeral volume gets a real CSI PVC tied to the pod's lifecycle (created at scheduling, deleted with the pod), so scratch space can use any StorageClass: provisioned-IOPS NVMe, TopoLVM thin LVMs with hardware quotas, array-level encryption and snapshots. It also avoids orphaned PVCs after a Job finishes.
</details>

<details>
<summary>19. What is required on a GPU node to use `GPUDirect Storage` (`GDS`/`cuFile`) inside a Pod?</summary>

GDS lets NVMe or RDMA-capable parallel filesystems (WEKA, VAST, Lustre, DDN EXAScaler, IBM Storage Scale) move data to and from GPU HBM via `cuFileRead`/`cuFileWrite` over PCIe, skipping the host page cache. Needed:
1. The `nvidia-fs` (`nvidia_fs.ko`) module on the host with `/dev/nvidia-fs*` exposed to the container (the GPU Operator manages it with `gds.enabled=true`).
2. A kernel-native CSI mount: native `wekafs`, `lustre`, or local NVMe with `xfs`/`ext4` supporting `O_DIRECT`; FUSE mounts cannot do GDS DMA.
3. The `IPC_LOCK` capability and a `cufile.json` inside the container.
</details>

<details>
<summary>20. What does `CSINode` tell you when a Pod fails to schedule with `0/10 nodes are available: 10 node(s) exceed max volume count`?</summary>

Each CSI node plugin registers in the node's `CSINode` object under `spec.drivers[]`, showing whether the driver runs on that node, its `topologyKeys` (e.g. `topology.kubernetes.io/zone`), and `allocatable.count`, the maximum volumes from that driver one node can attach (AWS EBS and GCP PD cap attachments per instance type at 16, 28 or 128). Too many small PVCs on a node makes the scheduler block new pods with `exceed max volume count`.
</details>
