---
id: "tr-k8s-04"
title: "ConfigMaps, Secrets, RBAC and storage"
sidebar_label: "4. Config, RBAC, storage"
sidebar_position: 4
description: "ConfigMaps and Secrets, ServiceAccounts, authentication and RBAC, Pod security, admission webhooks, volumes, PersistentVolumes, StorageClasses and CSI, with console troubleshooting cases."
---

# ConfigMaps, Secrets, RBAC and storage

Most pods need three things from the cluster besides their image: settings, credentials and disks. This chapter covers how each one reaches the pod, who is allowed to read or change it, and what goes wrong when it does not arrive. A pod that will not start because a Secret is missing, a request that returns `forbidden`, and a claim that stays `Pending` are three of the most common calls on an on-call shift. Each part starts with plain definitions, then the theory, then the depth that an interview round asks for.

## 5.16 Configuration, secrets and RBAC

### Basics before you start

In simple words, configuration is the set of settings an app reads when it starts, such as a log level, a file path or a batch size. A secret is a setting that must stay private, such as a password or an API token. Kubernetes keeps both as objects inside the cluster, so you can change a setting without rebuilding the container image.

Access control answers one question: which identity may do which action to which kind of object. Kubernetes calls this RBAC, which stands for role-based access control. A ServiceAccount is an identity that a pod uses to call the API. A token is a signed text string that proves an identity. A certificate does the same job for a human or a machine.

A few more terms come up in this part.

- ConfigMap. A named set of plain key-value settings stored in the cluster.
- Secret. A named set of private values stored in the cluster. Its values are written in base64, which is an encoding and not encryption.
- Base64. A way to write bytes as letters and digits. Anyone can decode it, so it hides nothing.
- Environment variable. A named value that a process receives when it starts. A running process does not see later changes to it.
- Mounted volume. A folder inside the container that holds one file for each key. The kubelet can refresh these files while the pod runs.
- Role and ClusterRole. A list of allowed verbs on resources. A Role works inside one namespace. A ClusterRole works across the whole cluster.
- Binding. The link that gives a Role or ClusterRole to a user, a group or a ServiceAccount.
- Verb. The action: `get`, `list`, `watch`, `create`, `update`, `patch` or `delete`.
- Admission. The step after authentication and authorization, where the API server checks or changes a new object before saving it.
- securityContext. The pod or container settings for user ID, privilege and filesystem rules.

A tiny example makes the difference clear. A trainer pod reads `HF_TOKEN` from a Secret. The kubelet delivers that value without asking RBAC anything, so the pod works. A CI job that runs `kubectl get secret hf-token` gets `forbidden`, because RBAC controls API calls made by people and workloads, not the kubelet's delivery of a Secret to a pod.

### 1. ConfigMaps

#### Basics before you start

In simple words, a ConfigMap is a box of plain settings that you keep in the cluster. A pod can read the box as environment variables, or as files in a folder. You can change a setting without building a new image.

- Key. The name of one setting inside the ConfigMap, such as `LOG_LEVEL`.
- Environment variable. A value read once, when the container starts.
- Volume mount. A folder with one file per key, which the kubelet can refresh.

A tiny example: `LOG_LEVEL=info` is a key with a value. A pod that reads it as an environment variable keeps `info` until it restarts, even after you change the ConfigMap to `debug`.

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

`optional: true` tolerates a missing key. `defaultMode` sets permissions for every file in the volume, and `mode` sets them for one item. A library reading env vars wants `envFrom` or `env`. A program reading a YAML file wants a volume.

Each method behaves differently when the object changes:

- **Env vars** are resolved at container start. Updating the ConfigMap does not change running processes, so changing `LOG_LEVEL` mid-run has no effect until a new container starts. Names must be valid env var names, and keys with dots or dashes cannot be used with `envFrom` without remapping.
- **Volume mounts** update eventually. The kubelet sync period and its cache time add up to about 1 to 2 minutes. The kubelet swaps a symlink named `..data` atomically, so the files change in one step. `subPath` mounts never update. The app must re-read the files or receive a signal. To restart automatically, use a reloader sidecar, or `kubectl rollout restart` triggered by a hash annotation. Helm's `checksum/config` annotation and Kustomize hashed names from `configMapGenerator` both work: a config change rolls the Deployment, and the change appears in Git history.

`immutable: true` makes a ConfigMap or Secret unchangeable. This protects against accidental edits and reduces API server load, because kubelets stop watching the object. To change one, create a new name (`trainer-config-v2`), point the Deployment at it and roll out. Rollback is switching back to the old name.

Keep ConfigMaps small. Every one is stored in etcd, copied to every node that uses it and watched by the control plane. Do not store datasets, models or large blobs, and avoid thousands of per-pod ConfigMaps, which add etcd and watch load. Use `|` block scalars for multi-line text.

The **downward API** (`fieldRef`, `resourceFieldRef`) exposes the pod name, namespace, IP, node name, labels and CPU or memory limits as env vars or files. The app can then derive its rank or size its worker pool without calling the API server.

Three details from *Kubernetes: Up and Running* (the configuration chapter):

1. **Key naming:** an optional leading dot, then a letter or digit, then letters, digits, dots, dashes and underscores. No consecutive `..` and no spaces. `.auth_token`, `Key.pem` and `config_file` are valid. `Token..properties`, `auth file.json` and `_password.txt` are invalid. Write a small validator for these rules and run it before applying, so a bad key fails in review and not in a pod.
2. **Substitution:** Kubernetes expands `$(ENV_VAR_NAME)` in `command` and `args` using env vars defined earlier in `spec.containers[].env`, for example `command: ["/kuard", "$(EXTRA_PARAM)"]`. This is Kubernetes' own form, not the shell's `$VAR`.
3. **Updating a file-backed ConfigMap without `kubectl edit`:**

   `kubectl create configmap my-config --from-file=my-config.txt --dry-run=client -o yaml | kubectl replace -f -`

Put together, a Secret moves from an external store (Vault or a cloud secret manager) through a controller into a pod's tmpfs volume. RBAC decides who can read the objects. A subject (user, group or ServiceAccount) reaches a Role through a binding. A RoleBinding stays inside one namespace, and a ClusterRoleBinding covers the whole cluster. For any config or credential change, ask two questions: what has to restart, and who triggers the restart?

### 2. Secrets

#### Basics before you start

In simple words, a Secret is a ConfigMap for private values, such as passwords and tokens. It is stored in the cluster and given to pods in much the same way. Its values are written in base64, which is a way to write bytes as text. Anyone can decode base64, so the encoding hides nothing. Protection comes from RBAC, encryption at rest and careful delivery.

A tiny example: `printf 'hf_xxx' | base64` prints text that looks random, and `base64 -d` turns it back into the token at once.

A Secret looks like a ConfigMap, but the cluster treats it differently. `data` holds base64 values, and `stringData` accepts write-only plain text. Mounted Secrets sit in tmpfs on the node, so they are never written to disk. RBAC restricts the separate `secrets` resource, and Secrets are eligible for encryption at rest. Types include `Opaque`, `kubernetes.io/tls` (`tls.crt` and `tls.key`), `kubernetes.io/dockerconfigjson` (image pulls), `kubernetes.io/basic-auth`, `kubernetes.io/ssh-auth`, `kubernetes.io/service-account-token` (legacy) and `bootstrap.kubernetes.io/token`. The type tells tools which keys to expect. `Opaque` has no required keys.

Secrets are not encrypted by default. Base64 is an encoding, not protection. Anyone with `get` or `list` on secrets, `exec` into a pod that mounts them, access to etcd or an etcd backup, or `nodes/proxy` can read them. Security rests on five layers:

1. **RBAC with tight `secrets` permissions.** Avoid `list` and `watch` on all secrets, because listing reveals contents, and avoid wildcards.
2. **Encryption at rest in etcd.** Configure the API server `EncryptionConfiguration` with a **KMS v2** provider (a cloud KMS or Vault transit) for envelope encryption. `aescbc` or `secretbox` with local keys is weaker, because the key sits on the control-plane disk. Rotate keys, then re-encrypt with `kubectl get secrets -A -o json | kubectl replace -f -`. Verify with `etcdctl get /registry/secrets/ns/name`: the value should show the `k8s:enc:kms:v2:` prefix. Keep the old key until all secrets are re-encrypted, or you lock yourself out (see the key rotation question below).
3. **Transport and node protection.** TLS runs between components. Secrets go only to nodes that run pods needing them (the Node authorizer), and they are mounted on tmpfs.
4. **Minimise exposure.** Prefer files over env vars. Env vars show up in `/proc/<pid>/environ`, crash dumps, child processes, logs and runtime inspect output. Set `defaultMode: 0400`, `readOnly: true` and `fsGroup`, avoid logging the values, and set `automountServiceAccountToken: false` where the pod does not need it.
5. **Short-lived credentials.** Workload identity, projected tokens and Vault dynamic secrets expire on their own. A copied credential that expires is worth more than careful storage of a long-lived password.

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

Secret `data` holds base64 values. `stringData` takes plain strings, and the API server encodes them on write:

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

Base64 only guarantees that binary or unusual characters are stored correctly. Protection comes from RBAC. Three verbs matter:

- `get`: retrieve a known Secret by name.
- `list`: all Secrets and their data in the namespace.
- `watch`: stream every Secret change, so the caller sees each new value.

Small RBAC mistakes expose a lot. `list` exposes every Secret in a namespace, and an accidental ClusterRoleBinding exposes the cluster. Most people need the application to receive a password, not to read it. The kubelet handles delivery, and user RBAC does not decide which Secrets a workload uses.

Secrets are namespace-scoped. A Pod can reference only Secrets in its own namespace, but any Pod in that namespace can reach any Secret there. An engineer on team B with `get` on secrets in a shared namespace can read team A's secret through the API without starting a Pod. Namespace boundaries work only with tight RBAC behind them.

#### Consumption models: environment variables, volumes, and the client API

Environment variables suit apps that already expect them:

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

The app sees `USER` from key `dbuser` in Secret `mysecret`. The downsides are no hot reload (a change reaches the Pod only when it is re-created) and leak paths, such as runtime inspection and frameworks that dump the environment into debug or crash logs. If a library insists on env vars, use them with strict logging rules. If you control the code, read the file instead. Reading the file also allows rotation by re-reading.

Volumes are the second option:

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

Each key becomes a file under `/etc/credentials`. The big advantage is updates. When the Secret changes, the kubelet refreshes the files with no restart, and the app only needs to watch the file. On Linux the kubelet uses tmpfs (memory only), which you can confirm in the mount table:

```
# grep 'secret/creds' secret/creds
tmpfs /var/lib/kubelet/pods/e98df9fe-a970-416b-9ddf-bcaff15dff87/volumes/kubernetes.io~secret/creds tmpfs rw,relatime 0 0
```

The mount disappears when the Pod leaves the node. Keep Secrets small (credentials and keys), not a pseudo-database.

Client API consumption means the app fetches Secrets from the kube-apiserver, for example with Spring Cloud Kubernetes. It is not a core feature, and *Production Kubernetes* discourages it. Each app then needs its own ServiceAccount with RBAC, adds an API connection and watch, and is no longer portable to a VM. When the kubelet delivers Secrets, no ServiceAccount is needed, and the `default` ServiceAccount can be disabled. The kubelet is the courier, and the app just opens the door.

#### Injecting workload metadata with the Downward API

Workloads can learn their namespace, labels or resource limits without calling Kubernetes, through env vars or files. This Pod receives its memory limit in `MEM_LIMIT`, so it can size its heap or worker pool:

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

#### Basics before you start

In simple words, a projected volume is one folder that holds several sources at once, such as a token, a CA certificate and the pod's labels. A projected token is a short-lived proof of identity. The kubelet writes it into that folder and refreshes it before it expires.

A tiny example: one folder holds `sa-token`, `ca.crt` and `labels`. The app reads all three files from one place.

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

The token proves who the pod is. It is valid only for the `vault` audience and refreshed by the kubelet. The CA bundle lets the app trust the server, and the labels describe the pod. The app reads all three from one directory.

#### ServiceAccounts

Every namespace has a `default` ServiceAccount, which pods use unless `serviceAccountName` is set. Since 1.22, pods get a **bound** token. It is a JWT signed by the API server, bound to the API server's audience, limited in time (default about 1 hour) and refreshed automatically. It is bound to the pod, the node and the Secret object, and it becomes invalid once the pod is deleted. The token is mounted at `/var/run/secrets/kubernetes.io/serviceaccount/token` through a projected volume. It replaces legacy token Secrets, which never expired and have not been auto-created since 1.24. Create an explicit `type: kubernetes.io/service-account-token` Secret only when it is truly needed. For short-lived tokens, use `kubectl create token <sa> --duration=...`.

Practices:

- One ServiceAccount per workload, with least-privilege RBAC. Never use `default` for anything privileged.
- Set `automountServiceAccountToken: false` on the ServiceAccount or pod if the workload does not call the API.
- For external systems (Vault, cloud federation, SPIFFE-like identities, OIDC discovery), use projected tokens with custom audiences instead of long-lived keys.

Workload identity federation maps ServiceAccounts to cloud IAM identities without keys: GKE Workload Identity, EKS IRSA, EKS Pod Identity and Azure Workload Identity. The cluster's OIDC issuer URL is registered with cloud IAM. IAM then trusts tokens for specific `namespace/serviceaccount` subjects, so training pods reach buckets and registries with short-lived credentials. The cloud IAM side is a topic of its own. On bare metal, expose the issuer with `--service-account-issuer` and `--service-account-jwks-uri`, and trust it from Vault, AWS or GCP.

### 4. Authentication

#### Basics before you start

In simple words, authentication answers the question of who is calling. The API server accepts several kinds of proof: a certificate, a token, or an OIDC login from a company identity provider. Each proof maps to a username and some groups. Authorization, in the next part, decides what that identity may do.

A tiny example: a person logs in through company single sign-on. The API server sees the user `jane@example.com` and the group `team-a-researchers`, and RBAC uses those names.

Authentication answers "who is asking". Authorization decides which requests that identity may make. The API server supports these ways to authenticate. The basics come first in the control-plane topic.

- **Client certificates:** the certificate's CN sets the user, and its O sets the groups. Kubelets and the kubeadm admin kubeconfig use them. Avoid long-lived admin certificates for humans.
- **Bearer tokens:** these include ServiceAccount JWTs. Static token files are deprecated.
- **OIDC tokens** from Dex, Keycloak, Okta or Entra: the `id_token` claims map to a username and groups through `--oidc-*` flags or the structured `AuthenticationConfiguration`.
- **Webhook token authentication** to a cloud IAM authenticator (`aws-iam-authenticator`, `gke-gcloud-auth-plugin`), and an **authenticating proxy** that uses front-proxy headers (used by aggregated APIs).
- **Anonymous:** no credential is presented. What it can do depends on RBAC rules for `system:unauthenticated`.

Humans should use OIDC single sign-on with MFA and short-lived tokens (`kubelogin` or `kubectl oidc-login`), with token groups mapped to RBAC groups. Machines use ServiceAccount tokens or federated workload identities. `kubectl auth whoami` shows the identity the API server resolved. Check it after any login change, before you debug RBAC.

### 5. RBAC

#### Basics before you start

In simple words, a Role is a list of allowed actions on one kind of object, in one namespace. A RoleBinding gives that list to a person, a group or a ServiceAccount. A ClusterRole and a ClusterRoleBinding do the same across the whole cluster. A verb is an action, such as `get`, which reads one object, or `list`, which reads all objects of a kind. A namespace is a named area that splits one cluster into separate parts, such as `team-a` and `team-b`.

A tiny example: a RoleBinding in `team-a` gives the group `team-a-researchers` the right to `list` pods. The same group gets no rights in `team-b`.

RBAC authorises requests by verbs on resources within namespaces. It answers who can do which verb to which resource, and where.

| Object | Scope | Meaning |
|---|---|---|
| `Role` | Namespace | Set of allowed rules in that namespace |
| `ClusterRole` | Cluster | Rules for cluster-scoped resources (nodes, PVs, CRDs), non-resource URLs (`/healthz`, `/metrics`), or rules reusable across namespaces |
| `RoleBinding` | Namespace | Grants a Role or ClusterRole's permissions to subjects **within that namespace** |
| `ClusterRoleBinding` | Cluster | Grants a ClusterRole's permissions cluster-wide |

Subjects are a `User`, `Group` or `ServiceAccount`. Each rule names `apiGroups`, `resources` and `verbs`, and may add `resourceNames` (specific objects) or `nonResourceURLs`. Resources include subresources such as `pods/exec`, `pods/log`, `pods/eviction`, `nodes/proxy` and `deployments/scale`. Verbs are `get`, `list`, `watch`, `create`, `update`, `patch`, `delete` and `deletecollection`. Special verbs are `impersonate`, `bind`, `escalate`, `approve`, `sign` and `use`.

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

The Role lets the trainer read pods and logs, manage Jobs, fully control PyTorchJobs (`*` means every verb), and read only one named ConfigMap. The binding hands it to an OIDC group and to a CI ServiceAccount from another namespace.

#### Why RBAC matters and how a request is checked

RBAC restricts access to the Kubernetes APIs and the actions taken on them. It also prevents accidents, such as someone working in the wrong namespace and taking down production. Every API request passes two checks. **Authentication** asks who is calling: a user, a ServiceAccount, or nothing. **Authorization** asks whether that identity, with its resource path and verb, is allowed. A failed check returns HTTP 403.

RBAC decides who can ask, not what the answer does. It is one layer of defense. Anyone who can run arbitrary code in the cluster can effectively gain root on it. For hostile multitenant workloads, also isolate the Pods themselves, with hypervisor-isolated containers or a sandbox.

> Warning: by default the API server installs a ClusterRole that lets `system:unauthenticated` users reach API discovery. On an internet-facing cluster, set `--anonymous-auth=false`.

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

`get`, `list` and `watch` all appear as `GET`, so the HTTP method alone does not show what the caller can see. Start each Role from the smallest verb set. A monitoring agent needs `list` and `watch` on pods, not `create`, `update` or `delete`.

#### Properties

- **Additive only.** There are no deny rules. Permissions are the union of all bindings. To remove access, remove the binding, or use an admission policy.
- A binding's `roleRef` is immutable. Delete and recreate the binding to change it.
- **Default roles:** `cluster-admin` (everything), `admin` (namespace admin, including RBAC within the namespace), `edit` (read and write most objects but not roles or bindings; it can read secrets and run pods, so it effectively reaches namespace ServiceAccount tokens) and `view` (reads most objects but not secrets). System roles include `system:node`, `system:kube-scheduler`, `system:discovery`, `system:public-info-viewer` and `system:basic-user`.
- The `kube-apiserver` reconciles built-in `ClusterRole` objects on startup. It overwrites manual edits unless you set `rbac.authorization.kubernetes.io/autoupdate: "false"` (*Kubernetes: Up and Running*, the RBAC chapter).
- **Aggregation:** a ClusterRole with `aggregationRule` collects rules from ClusterRoles that carry a matching label, such as `rbac.authorization.k8s.io/aggregate-to-edit: "true"`. CRD authors use this to extend `view`, `edit` and `admin`, as Kueue and Argo do.
- **Built-in groups:** `system:authenticated`, `system:unauthenticated`, `system:serviceaccounts`, `system:serviceaccounts:<ns>`, and `system:masters`. The last is unrestricted and bypasses RBAC, so avoid it in certificates.
- **Escalation prevention:** you cannot create or update a Role or binding that grants permissions you lack, unless you hold `escalate` or `bind` on roles. `impersonate` lets you act as someone else.

Some grants are effectively powerful. `create` on `pods` can mount any Secret or token in the namespace, and it can reach the node through hostPath or privileged pods, so it is close to owning the namespace. `create` on `pods/exec` gives a shell in pods. `nodes/proxy` reaches the kubelet API and can exec into any pod on the node. `get` on `secrets` exposes credentials. `create` on `serviceaccounts/token` mints tokens. `get` or `list` on `secrets` cluster-wide means cluster compromise. Updating `validatingwebhookconfigurations`, `mutatingwebhookconfigurations` or CRDs can disrupt the whole cluster. Wildcards, and `cluster-admin` bound to groups such as `system:authenticated`, are never appropriate.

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

Audit logging records `authorization.k8s.io/decision` and the reasons behind it. Alert on `create` of ClusterRoleBindings, `exec` into production pods, secret reads by unusual identities, and token creation.

#### Debugging a forbidden error step by step

A `forbidden` error has the same shape every time: `Error from server (Forbidden): pods is forbidden: User "jane@example.com" cannot list resource "pods" in API group "" in the namespace "team-a"`. Read the message in four parts: who (the user), what verb (`list`), which resource and API group (`pods`, core group), and where (namespace `team-a`). Then work through these checks in order.

1. Confirm the identity. Run `kubectl auth whoami`. If it shows `system:anonymous`, or a user you did not expect, the problem is login or kubeconfig context, not RBAC.
2. Repeat the failing call as a test, for example `kubectl auth can-i list pods -n team-a`. A `no` answer confirms a missing rule.
3. Test the exact identity that failed, with `--as` and, for groups, `--as-group`. For example: `kubectl auth can-i list pods -n team-a --as=jane@example.com --as-group=oidc:team-a-researchers`.
4. Find the bindings that name the subject: `kubectl get rolebindings,clusterrolebindings -A -o wide | grep -i jane`. Check the group name exactly, including any OIDC prefix.
5. Read the role the binding points at: `kubectl describe role trainer-runner -n team-a`. Look for the resource, the subresource (`pods/log` needs its own entry), the apiGroup (`""` is the core group, `batch` is Jobs) and the verb.
6. Add the smallest rule that fixes the request, then run `kubectl auth can-i` again. Stop when the answer is yes for the one request and no for the rest.

### 6. Pod Security Standards, securityContext and admission webhooks

#### Basics before you start

In simple words, a pod security standard is a named set of rules about what a pod may ask the host for. A securityContext is the block in the pod spec where you set those rules for a pod or a container, such as the user ID, whether the process can gain privileges, and whether the root filesystem is writable. An admission webhook is an extra check that the API server calls before it saves a new object. The webhook can approve, reject or change the object.

Kubernetes defines three standard levels. Privileged has no limits. Baseline blocks the best-known ways to escape a container, such as host namespaces, privileged containers and hostPath volumes. Restricted adds more rules, such as running as non-root, dropping Linux capabilities and using the RuntimeDefault seccomp profile.

A tiny example: a namespace is labelled to enforce the restricted level. Someone applies a pod with `privileged: true`. The API server rejects the pod with a message that names the rule, before any container starts.

#### Pod Security Standards in a namespace

The standard is enforced by a namespace label. Three modes exist. `enforce` rejects a non-compliant pod. `audit` records a violation in the audit log. `warn` shows a warning to the person who applied it.

```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: team-a
  labels:
    pod-security.kubernetes.io/enforce: restricted
    pod-security.kubernetes.io/enforce-version: latest
    pod-security.kubernetes.io/warn: restricted
    pod-security.kubernetes.io/audit: restricted
```

Start with `warn` and `audit` on a namespace that already runs pods, read the warnings, fix the manifests, and only then turn on `enforce`. Turning on `enforce` first breaks rollouts that are already running.

#### securityContext basics

The pod-level securityContext applies to every container in the pod. The container-level securityContext applies to one container and can override the pod-level value.

| Field | Level | What it does | Typical setting |
|---|---|---|---|
| `runAsNonRoot` | Pod or container | The kubelet refuses to start a container whose image runs as UID 0 | `true` |
| `runAsUser`, `runAsGroup` | Pod or container | The UID and GID the process runs with | `10001` |
| `fsGroup` | Pod | The group that owns mounted volumes, so the process can write them | Set for volumes the app writes |
| `allowPrivilegeEscalation` | Container | Blocks `setuid` binaries from gaining more rights | `false` |
| `capabilities.drop` | Container | Removes Linux capabilities the app does not need | `[ALL]` |
| `readOnlyRootFilesystem` | Container | Makes the image filesystem read-only; write to volumes only | `true`, with an `emptyDir` for `/tmp` |
| `seccompProfile` | Pod or container | Filters system calls | `{ type: RuntimeDefault }` |
| `privileged` | Container | Gives the container most host rights | Avoid |

GPU pods usually run as non-root. The device plugin passes the GPU device files in, and the image needs read access to them. If a GPU pod fails with a permission error on a device file, check the device's group and mode on the node before you give the pod root.

#### Admission webhooks

Admission runs after authentication and authorization, and before an object is saved. It has two stages. **Mutating** webhooks run first and may change the object, for example by adding a sidecar or a default label. **Validating** webhooks run second and may only accept or reject. The built-in **ValidatingAdmissionPolicy** does validation with CEL expressions and needs no webhook server.

Each webhook is a `MutatingWebhookConfiguration` or `ValidatingWebhookConfiguration`. Four fields decide how much damage a broken webhook can do:

- `failurePolicy`: `Fail` rejects the request if the webhook cannot be reached, and `Ignore` lets it through.
- `timeoutSeconds`: how long the API server waits for the webhook.
- `namespaceSelector` and `objectSelector`: which namespaces and objects the webhook sees.
- The webhook's own namespace must be excluded, or a broken webhook can block its own pods from starting.

Typical errors look like this: `Internal error occurred: failed calling webhook "pod-policy.example.com": ... context deadline exceeded` (slow or missing backend) or `x509: certificate signed by unknown authority` (the CA bundle is stale). Check the webhook's Service and its endpoints first, then the CA bundle. Use `failurePolicy: Ignore` only for webhooks that are not needed for safety.

```bash
kubectl get validatingwebhookconfigurations,mutatingwebhookconfigurations
kubectl describe validatingwebhookconfiguration pod-policy
kubectl get endpoints -n policy-system pod-policy
kubectl get events -n policy-system --sort-by=.lastTimestamp
```

### 7. Failure modes and troubleshooting

#### Basics before you start

In simple words, this table lists common symptoms, the likely cause behind each one and the first fix to try. Read the symptom first, then match it to a cause. Most entries name a command that confirms the cause before you change anything.

A tiny example: a pod that will not start, with a message about a missing key, usually needs the object created or corrected. It does not need the node restarted.

| Symptom | Likely cause | Fix |
|---|---|---|
| Pod `CreateContainerConfigError` | Referenced ConfigMap, Secret or key missing | `describe pod`, create object, mark `optional` if appropriate |
| Config change not applied | Env var snapshot; `subPath`; app doesn't reload; kubelet sync delay | Rolling restart with hash annotation; avoid subPath; reload signal |
| `forbidden: User cannot list resource ... in API group` | Missing RBAC | `auth can-i`, add minimal rule; check subresource and group names |
| Operator can't reconcile after upgrade | New RBAC rules in new version not applied (Helm CRD/RBAC drift) | Update ClusterRole from chart; review diffs |
| Secret visible in logs or `describe` | Printed by app; env dumped | Mount as file, fix logging, rotate |
| Image pull `unauthorized` | Missing or expired pull secret | Check SA `imagePullSecrets`, credential provider, token expiry |
| `Unauthorized` (401) for kubectl | Expired OIDC token, certificate or wrong context | Re-login, check `kubectl config view`, clock skew |
| Webhooks or SA tokens fail after clock skew or key rotation | JWT signing key changed, issuer mismatch | Keep issuer and keys stable; roll consumers |
| ServiceAccount token missing | Auto-mount disabled, or token Secret not created (1.24+) | Use projected token; `kubectl create token` |
| Overbroad access discovered | Wildcards, `edit` with secrets, exec rights | Tighten roles, remove bindings, rotate secrets |
| etcd compromised concern | Plaintext secrets in etcd or backups | Enable KMS encryption, rotate secrets, secure backups |

### 8. ServiceAccount tokens in practice

#### Basics before you start

In simple words, a ServiceAccount is the identity that a pod uses when it calls the Kubernetes API. A token is the proof of that identity, a signed text string. The kubelet puts the token in a file inside the pod. The app reads the file and sends the token with each API call, or with a call to another system such as Vault.

A token has a few fields that matter when it fails. `exp` is the expiry time. `aud` is the audience, the system the token is meant for. The `kubernetes.io` claims name the ServiceAccount and the pod. A token whose audience does not match the receiver is refused, even when it is not expired.

A tiny example: Vault only accepts tokens with audience `vault`. The pod mounts the default token, which has the Kubernetes API audience. Vault answers with `401`. The fix is a projected token with `audience: vault`, not a new password.

#### Where the token lives and how to check it

```bash
kubectl get pod trainer-0 -n team-a -o jsonpath='{.spec.serviceAccountName}{"\n"}'
kubectl get pod trainer-0 -n team-a -o jsonpath='{.spec.automountServiceAccountToken}{"\n"}'
kubectl get serviceaccount trainer -n team-a -o yaml
kubectl exec -n team-a trainer-0 -- ls -l /var/run/secrets/kubernetes.io/serviceaccount/
```

An empty `serviceAccountName` means the pod uses `default`. An empty token directory means automount is off, which is correct for a pod that does not call the API. If the app expects a token and the directory is empty, check the pod spec for `automountServiceAccountToken: false` on the pod or on the ServiceAccount.

To check what the token says, decode its middle part locally. The payload is base64url text. Read `exp`, `aud` and the ServiceAccount name from it. Do not paste a live token into a website.

To check a token before the app uses it, create one with the audience and lifetime you need, and try the call with it:

```bash
kubectl create token trainer -n team-a --duration=30m --audience=vault
kubectl auth can-i --list -n team-a --as=system:serviceaccount:team-a:trainer
```

#### Expired tokens and app caching

The kubelet refreshes the projected token before it expires. The app is the usual failure. An app that reads the token once at start, then caches it, keeps sending an expired token after about an hour. The symptom is a `401` that starts after a long run, while the pod still shows `Running`. Read the file on each request, or re-read it when a call returns `401`. Many client libraries do this for you when you pass the file path instead of the token text.

#### Legacy token Secrets

Since 1.24 the cluster no longer creates a long-lived token Secret for each ServiceAccount. Old manifests that read a token from a Secret named after the ServiceAccount will find nothing. Replace them with a projected token, or with `kubectl create token` for a short-lived test. Create an explicit token Secret only when a tool truly needs one, and rotate and delete it on a schedule.

#### How it fails

In simple words, these are the ServiceAccount and token failures seen most often. Each item gives the symptom, the cause and the first check.

1. **The app gets `401` after an hour of running.** The app cached the token at start. Check whether it re-reads the file, and check the token `exp` in the pod.
2. **Vault or a cloud API returns `401` for a valid-looking token.** The audience is wrong. Check `aud`, then add a projected token with the audience the receiver expects.
3. **Calls use the wrong identity.** `serviceAccountName` is missing, so the pod uses `default`, which may have extra rights. Set a named ServiceAccount with its own rules.
4. **The token directory is empty.** Automount is disabled on the pod or the ServiceAccount. This is correct for pods that do not call the API. Enable it only where the app needs it.
5. **A script that read a Secret for the token gets nothing.** The legacy token Secret is no longer created. Use a projected token or `kubectl create token`.
6. **A `forbidden` error after a token change.** The token is valid, but the ServiceAccount has no RBAC rule. Run `kubectl auth can-i ... --as=system:serviceaccount:<ns>:<sa>`.
7. **Every token fails after a clock change on a node.** Clock skew makes `exp` look past or future. Check node time sync before you blame the token.
8. **A deleted pod's token still appears to work in a cached client.** Bound tokens stop working once the pod is deleted, so the cached copy will fail on the next real call. Restart the client and check its token cache.

### 9. Common mistakes

#### Basics before you start

In simple words, these are the habits that cause most configuration, secret and access problems. Each one looks harmless on day one, and each one costs time or exposure later. Use the list as a checklist when you review a manifest.

- Believing Secrets are encrypted. Storing real secrets in Git or ConfigMaps. Printing env-var secrets into logs.
- Granting `list` or `watch` on secrets cluster-wide to monitoring or `view` roles.
- Giving `cluster-admin` to CI/CD, operators or developers. Binding roles to `system:authenticated`.
- Forgetting that `create` on pods is roughly equivalent to reading secrets and tokens in the namespace. Allowing `pods/exec` in production.
- Using the `default` ServiceAccount with extra permissions. Leaving token automount on everywhere.
- Relying on env-var ConfigMap changes to propagate. Using `subPath` for configs that must reload.
- Using long-lived static credentials instead of workload identity. Sharing credentials across teams.
- Not rotating secrets or keys. Skipping re-encryption after enabling KMS.
- Skipping RBAC audit review, and letting roles accumulate wildcards.
- Treating RBAC as enough, with no admission policy for pod security or namespace quotas.

### 10. Interview angles

#### Basics before you start

In simple words, these questions test whether you can explain the ideas and reason about them under pressure. Answer each one in two or three sentences. Start in plain words, then add the object names.

- "Are Kubernetes Secrets secure? How do you protect them?"
- "ConfigMap env vs volume: what happens on update? What is `immutable`?"
- "Explain Role, ClusterRole, RoleBinding and ClusterRoleBinding. Can a RoleBinding reference a ClusterRole?"
- "What ServiceAccount token changed in 1.22 and 1.24? What is a bound token?"
- "How do pods access cloud storage without keys?" (Workload identity.)
- "Name the RBAC permissions that are effectively cluster-admin."
- "A user gets `forbidden`. Walk me through how you find out why."
- "What do Pod Security Standards check, and how do you roll them out without breaking workloads?"
- "How would you design access for 20 research teams on a shared GPU cluster?"
- "How do you keep secrets out of Git and rotate them safely?"

### How it fails

In simple words, these are the configuration, secret and RBAC failures seen most often. Each item gives the symptom, the cause and the first check.

1. **A pod stays in `CreateContainerConfigError`.** A referenced ConfigMap, Secret or key is missing. Read `describe pod`, create the object or key with the exact name, or mark the reference `optional` when the app can run without it.
2. **A config change does nothing.** The value was an env var, which is read only at start, or the file was mounted with `subPath`, which never updates. Roll the Deployment with a hash annotation, and avoid `subPath` for config that must reload.
3. **A pod is `forbidden` from the API.** The identity has no rule for that verb, resource or namespace. Run `auth whoami`, then `auth can-i` with `--as`, and add the smallest rule.
4. **A Secret value shows up in logs.** The app printed its environment or its config at start. Mount the Secret as a file, change the logging, and rotate the value.
5. **A user with `edit` can read Secrets.** `edit` includes read access to secrets. Use a custom role without secrets if the user should not read them.
6. **kubectl returns `Unauthorized` after working yesterday.** The OIDC token or certificate expired, or the kubeconfig context points at another cluster. Log in again and check `kubectl config current-context`.
7. **A webhook blocks every pod create.** The webhook service is down and its `failurePolicy` is `Fail`. Check its endpoints, then exclude the webhook's own namespace.
8. **Pods pull with the wrong identity.** A pod uses `default`, which has extra rights. Set a named ServiceAccount with its own rules.
9. **An app loses access after an hour.** The projected token expired and the app cached it. Read the token file again on each call.
10. **A Helm upgrade leaves an operator unable to reconcile.** The chart added RBAC rules that the cluster does not have. Compare the chart's ClusterRole with the live one, and apply the update.

### Checkpoint questions (20)

<details>
<summary>1. What are the syntax rules for keys inside a `ConfigMap` or `Secret`, and how do you reference an env var inside a container's `command` or `args`?</summary>

- **Keys:** an optional leading dot, then a letter or digit, then any mix of letters, digits, dots, dashes and underscores. No spaces (`auth file.json`), no double dots (`Token..properties`), and no leading underscore (`_password.txt`).
- **Env vars in `command` or `args`:** Kubernetes's own `$(VAR_NAME)` syntax, not the shell's `$VAR_NAME` or `${VAR_NAME}`, for example `args: ["--log-level=$(LOG_LEVEL)"]`.
</details>

<details>
<summary>2. Compare what happens when you update a `ConfigMap` or `Secret` consumed via (a) `env`/`envFrom`, (b) a directory `volumeMount`, (c) a `subPath` `volumeMount`.</summary>

1. **`env`/`envFrom`:** injected only at container creation. It is never updated while the container runs, so the pod needs a rollout or restart.
2. **Directory `volumeMount`:** the kubelet syncs within about 60 to 120 seconds, with an atomic symlink swap of `..data`, and updates the files in place without a restart.
3. **`subPath` mount:** bind-mounts the original file, so it never receives updates.
</details>

<details>
<summary>3. What are the two benefits of `immutable: true`?</summary>

1. **Safety:** `kube-apiserver` rejects any `PUT` or `PATCH` that modifies `data`, `binaryData` or `immutable`. Change config by creating a new versioned name (`trainer-config-v2`) and rolling the Deployment.
2. **Scalability:** the `kubelet` closes its watch or poll on immutable objects, which cuts `kube-apiserver` watch load across thousands of nodes.
</details>

<details>
<summary>4. Why is a default `Secret` no more confidential in `etcd` than a `ConfigMap`, and what five controls actually protect Secrets?</summary>

`Secret.data` is just base64 (`echo "..." | base64 -d`), and it is persisted in `etcd` as cleartext. The real protection is:
1. Encryption at rest with `EncryptionConfiguration` and a KMS v2 provider.
2. Least-privilege RBAC. Never give `view` roles or monitoring roles cluster-wide `get`, `list` or `watch` on `secrets`, because `list` and `watch` return full payloads.
3. Read-only file mounts (`defaultMode: 0400`, tmpfs) rather than env vars, which leak into `/proc/<pid>/environ`, crash dumps and child processes.
4. External secret stores (`ESO`, `Secrets Store CSI Driver`, `Vault Agent Injector`), so plaintext never enters Git.
5. Keyless, short-lived identities (Workload Identity, projected tokens) where the target supports OIDC or IAM.
</details>

<details>
<summary>5. How does `EncryptionConfiguration` order providers and keys, and what is the exact procedure to rotate an encryption key without breaking existing Secrets?</summary>

`kube-apiserver` encrypts new writes with the first provider's first key. It tries all listed providers and keys, in order, to decrypt. To rotate `secret-key-1` to `secret-key-2`:
1. Add `secret-key-2` below `secret-key-1` on all API servers, so every server can decrypt it before any server starts writing with it.
2. Move `secret-key-2` first, keep `secret-key-1` second so existing Secrets stay readable, and restart the `kube-apiserver` instances.
3. Re-encrypt all Secrets: `kubectl get secrets --all-namespaces -o json | kubectl replace -f -`
4. Remove `secret-key-1`.
</details>

<details>
<summary>6. Compare the `External Secrets Operator` (`ESO`), the `Secrets Store CSI Driver`, and the `Vault Agent Injector`.</summary>

- **ESO:** a controller watches `ExternalSecret` custom resources, fetches values from AWS, GCP or Azure Secret Manager, or from Vault, and creates native `Secret` objects. Those are consumed by standard `secretKeyRef` or volumes. The payload is still stored in `etcd`.
- **Secrets Store CSI Driver** (`SecretProviderClass`): a node-level CSI driver fetches from Vault or a cloud KMS and mounts an in-memory volume. There is no Kubernetes `Secret` in `etcd` unless sync is enabled.
- **Vault Agent Injector:** a mutating webhook adds a `vault-agent-init` init container and a `vault-agent` sidecar, based on `vault.hashicorp.com/agent-inject-*` annotations. The pod authenticates with its ServiceAccount JWT, which Vault checks through `TokenReview`. Dynamic or leased templates, such as JDBC strings, render into an in-memory `emptyDir` at `/vault/secrets/` and never touch `etcd`.
</details>

<details>
<summary>7. How did `ServiceAccount` tokens change in Kubernetes 1.22 and 1.24?</summary>

- **Legacy (before 1.22; auto-creation removed in 1.24):** a `kubernetes.io/service-account-token` Secret with a static JWT. It had no expiry (`exp` omitted) and no audience restriction, and it was stored permanently in `etcd`. If it leaked, it stayed valid until the Secret was deleted.
- **Bound tokens (default since 1.22, `TokenRequest` API plus a `projected` volume):** a short-lived JWT, about 1 hour, mounted at `/var/run/secrets/kubernetes.io/serviceaccount/token`. The kubelet rotates it at 80% of its lifetime. It is audience-bound, and the pod's `name` and `uid` are in its claims. It is never stored in `etcd`, and it becomes invalid once the pod is deleted or its time runs out.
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
- **`ClusterRole`:** rules on cluster-scoped resources (`nodes`, `persistentvolumes`, CRDs), non-resource URLs (`/healthz`, `/metrics`), or namespaced rules that can be reused.
- **`ClusterRoleBinding`:** binds a `ClusterRole` to subjects across every namespace.
- **`RoleBinding` to `ClusterRole`:** a reuse pattern. A `RoleBinding` in `team-a` that binds `edit`, `admin` or a reusable `trainer-runner` ClusterRole grants those permissions only inside `team-a`. This avoids duplicate `Role` definitions across 50 namespaces.
</details>

<details>
<summary>10. What is the difference between built-in `view`, `edit`, `admin` and `cluster-admin` regarding `Secret`s and `RoleBinding`s?</summary>

- **`view`:** read-only on most namespaced resources. It excludes `secrets`, `roles` and `rolebindings`.
- **`edit`:** read and write on workloads, services and configmaps, and also on `secrets` and `pods/exec`. It excludes `roles` and `rolebindings`.
- **`admin`:** `edit`, plus read and write on `roles` and `rolebindings` in the namespace. It does not include `ResourceQuota` or the `Namespace` itself.
- **`cluster-admin`:** unrestricted. `verbs`, `resources` and `nonResourceURLs` are all `["*"]`.
</details>

<details>
<summary>11. How do Aggregated ClusterRoles (`aggregationRule`) work when you install an Operator like `Kueue` or the `Kubeflow Training Operator`?</summary>

`view`, `edit` and `admin` use `aggregationRule.clusterRoleSelectors`, which match labels such as `rbac.authorization.k8s.io/aggregate-to-edit: "true"`. The Training Operator's chart ships a small ClusterRole (`kubeflow-pytorchjobs-edit`) with that label. It grants `create`, `get`, `list`, `watch` and `delete` on `pytorchjobs`. The controller manager's clusterrole-aggregation controller merges it into `edit` and `admin`, so teams bound to `edit` can submit `PyTorchJob`s without anyone editing the core role.
</details>

<details>
<summary>12. Why do manual edits to a built-in `ClusterRole` disappear when `kube-apiserver` restarts, and what annotation prevents it?</summary>

On startup, `kube-apiserver` reconciles the built-in `system:*`, `view`, `edit`, `admin` and `cluster-admin` roles and bindings to their defaults, when `rbac.authorization.kubernetes.io/autoupdate` is `"true"` (the default). To keep a customization, set **`rbac.authorization.kubernetes.io/autoupdate: "false"`** in the role's annotations. A separate custom ClusterRole is almost always cleaner.
</details>

<details>
<summary>13. Why is `create` on `pods` practically equivalent to `get` on every `Secret` and `ServiceAccount` token in that namespace?</summary>

Even with no permissions on `secrets`, an engineer who can create Pods in `team-a` can mount any Secret there as a volume. They can also set `serviceAccountName: privileged-sa`, then print the value to `stdout` (`kubectl logs`) or send it over the network. Treat `create` on `pods` and other workloads as full read access to every secret and ServiceAccount in the namespace. Restrict arbitrary Pod creation where sensitive operator credentials live.
</details>

<details>
<summary>14. Name six RBAC permissions that let an attacker escalate to `cluster-admin` if granted at cluster scope.</summary>

1. `get`, `list` or `watch` on `secrets` cluster-wide. This reads every controller token and TLS key in `kube-system`.
2. `create` or `patch` on `pods` (or `daemonsets`) in `kube-system`, or on nodes without Pod Security limits, with `hostPath: /` and `privileged: true`.
3. `create` or `get` on `nodes/proxy`. This gives direct kubelet API access (`:10250/exec`) and command execution in any pod, without `kube-apiserver` audit logs.
4. `escalate` and `bind` on `clusterroles` or `clusterrolebindings`. These bypass the escalation check, so you can bind yourself to `cluster-admin`.
5. `impersonate` on `users`, `groups` (`system:masters`) or `serviceaccounts`.
6. `create` on `serviceaccounts/token` (to mint tokens for any ServiceAccount), or `update` on `validatingwebhookconfigurations` or `mutatingwebhookconfigurations` (to inject a malicious container into `kube-system` Pods).
</details>

<details>
<summary>15. Why is a client certificate with `O = system:masters` dangerous for daily human administration, and how can you revoke it if leaked?</summary>

`system:masters` is hardcoded in the authentication layer as an unconditional superuser. It bypasses the RBAC authorizer entirely, and no ClusterRoleBinding deletion or webhook can block it. Kubernetes supports no CRLs or OCSP for client certificates, so the only way to revoke a leaked one (for example `/etc/kubernetes/admin.conf`) is to rotate the cluster root CA and re-issue every certificate. Humans should use short-lived OIDC tokens.
</details>

<details>
<summary>16. Walk through the `sudo`-style RBAC impersonation pattern.</summary>

Instead of binding `ops-team` to `cluster-admin`, use three bindings:
1. Bind `Group: ops-team` to the read-only `view` ClusterRole, so routine `kubectl` cannot change production.
2. Bind `User: cluster-admin`, a synthetic username that no human logs in as, to the `cluster-admin` ClusterRole.
3. Give `ops-team` a ClusterRole `cluster-admin-impersonator` with `verbs: ["impersonate"]`, `resources: ["users"]` and `resourceNames: ["cluster-admin"]`.

On-call engineers who need admin use `kubectl --as=cluster-admin ...`. The audit log records both the real user (`user.username: "john"`) and `impersonatedUser.username: "cluster-admin"`.
</details>

<details>
<summary>17. How do you test RBAC for a subresource or another ServiceAccount with `kubectl auth can-i`, and what does `kubectl auth reconcile` do?</summary>

- `kubectl auth can-i get pods --subresource=logs -n team-a --as=system:serviceaccount:team-a:trainer`
- `kubectl auth can-i create pods --subresource=exec -n team-a --as=jane@example.com`
- `kubectl auth reconcile -f rbac-roles.yaml --dry-run=client` safely synchronizes `Role`, `ClusterRole`, `RoleBinding` and `ClusterRoleBinding` objects declaratively from Git.
</details>

<details>
<summary>18. Why is `roleRef` immutable on bindings?</summary>

So that someone who can only `update` or `patch` a binding's `subjects` cannot change `roleRef.name` from `view` to `admin` or `cluster-admin`. To change it, delete and recreate the binding, or use `kubectl replace --force -f binding.yaml`.
</details>

<details>
<summary>19. How do you trigger an automatic rolling restart of a `Deployment` whenever its mounted `ConfigMap` or `Secret` changes in GitOps?</summary>

1. **Kustomize `configMapGenerator` or `secretGenerator`:** appends a content hash to the name (`trainer-config-8g2m9k4f`) and rewrites the Deployment references. Any change makes a new ConfigMap and a rolling update.
2. **Helm checksum annotation on the Pod template:** `annotations: { checksum/config: {{ include (print $.Template.BasePath "/configmap.yaml") . | sha256sum }} }`
3. **Stakater `Reloader`:** watches `reloader.stakater.com/auto: "true"` on Deployments and rolls them when a referenced ConfigMap or Secret changes.
</details>

<details>
<summary>20. How do RBAC and Admission Policy (`Pod Security Admission`, `Kyverno`, `ValidatingAdmissionPolicy`) complement each other?</summary>

- **RBAC** checks only the request envelope: identity, verb `create`, resource `pods` and namespace. It cannot see the YAML body, so it cannot stop `privileged: true`, `hostNetwork: true` or `hostPath: /`.
- **Admission control** inspects the object's `spec` after RBAC passes. It rejects privileged pods, `hostPath`, unauthorized registries and excessive GPUs. Both are mandatory in a multi-tenant AI cluster.
</details>

## 5.17 Storage internals: volumes, PV and PVC, CSI and mounts

### Basics before you start

In simple words, a volume is a folder that a pod can see. Storage in Kubernetes answers one question: where does the data live after a container restarts, after a pod is deleted, and after a node dies? The answer depends on the kind of volume.

A few terms come up in this part.

- PersistentVolume (PV). A piece of real storage that the cluster knows about, such as a cloud disk, a file share or a local NVMe disk.
- PersistentVolumeClaim (PVC). A request from an app for storage of a given size and access type. The pod refers to the claim, not to the disk.
- StorageClass. A recipe that tells the cluster how to create new storage when a claim needs it, including the driver and the disk type.
- CSI driver. The plug-in that talks to the real storage system. The Container Storage Interface (CSI) is the standard that drivers follow.
- Dynamic provisioning. The cluster creates the PV automatically when a PVC asks for it.
- Access mode. How many nodes may mount the volume at once, and whether they may write.
- Reclaim policy. What happens to the PV and its data after the claim is deleted.
- Attach. The step that connects a disk to a node.
- Mount. The step that makes the disk's file system visible in a folder on the node, and then in the pod.
- Snapshot. A point-in-time copy of a volume, used for backup or for creating a new volume.

A tiny example: a PVC asks for 100 GiB in the class `fast-nvme` with access mode `ReadWriteOnce`. The CSI driver creates a disk. The disk is attached to the node that runs the pod, formatted if it is new and mounted. The pod then sees the disk as `/ckpt`.

### 1. Volume types at a glance

#### Basics before you start

In simple words, a pod can use several kinds of volume. Some volumes die with the pod, some die with the node, and only a claim outlives both. Choose the type by asking how long the data must live.

A tiny example: a scratch cache in `emptyDir` is fine to lose. A training checkpoint on `emptyDir` is not, because the pod can move to another node and the data is gone.

The volume type decides how long a pod's data lasts. Pick the wrong one and data disappears when the pod moves.

| Type | Lifetime | Typical use | Notes |
|---|---|---|---|
| `emptyDir` | Pod | Scratch, caches, sharing between containers; `medium: Memory` for tmpfs | On node disk by default; counts toward ephemeral-storage; lost on pod removal (survives container restarts) |
| `hostPath` | Node | Node agents, device access, logs | Security risk; ties pod to a node; avoid for apps |
| `local` PV | Node-bound PV | Local NVMe for datasets, caches and databases | Needs node affinity; no dynamic provisioning by default (local-static-provisioner, TopoLVM, OpenEBS LVM/ZFS, Rancher local-path) |
| `configMap` / `secret` / `downwardAPI` / `projected` | Pod | Config and identity (covered in the configuration part) | tmpfs |
| `persistentVolumeClaim` | Independent of pod | Durable data | Bound to a PV by the control plane |
| Generic `ephemeral` volume | Pod | Per-pod PVC created and deleted with the pod | Any StorageClass; dynamic scratch with quotas and snapshots |
| CSI inline ephemeral | Pod | Secrets Store, cert delivery, special drivers | Driver-defined |
| `image` volume | Pod | Mount an OCI image or artefact (model weights, tools) read-only | Newer; uses runtime image pulling and caching |
| `nfs`, `iscsi`, `cephfs`, `rbd`, cloud disk types | | Legacy in-tree plugins | Largely migrated to CSI |

Lifetimes nest. A container sits in a pod, and a pod sits on a node. A pod-lifetime volume survives container restarts but not pod deletion. A node-lifetime volume disappears with the node. Only a `persistentVolumeClaim` is independent of both, which is why durable data belongs there.

#### Block, file and object storage

- **File storage** (most common): a file system on a block device. Applications write files as on any OS.
- **Block:** the layer under the file system. Giving an application the raw device skips the file-system write overhead.
- **Object:** no folder hierarchy. Each item has a unique ID plus metadata, as in Amazon S3, which has a web API and access control. Applications usually reach object stores directly with a library, so platforms rarely offer them as a transparent mounted service.

### 2. PersistentVolumes, Claims and StorageClasses

#### Basics before you start

In simple words, the claim asks for storage, the PV is the storage that answers the request, and the StorageClass tells the cluster how to make new storage when no PV fits. Binding is the match between a claim and a PV. The reclaim policy decides what happens to the data after the claim is deleted.

A tiny example: a claim asks for 100 GiB in class `fast-nvme`. The class creates a new 100 GiB disk, binds it to the claim, and the pod mounts it.

The claim states the need. The PersistentVolume is the storage that satisfies it. The StorageClass describes how new storage is created.

A **PersistentVolume** is a cluster-scoped record of storage. It holds the capacity, access modes, reclaim policy, mount options, node affinity, and a source that names the CSI driver, the `volumeHandle` and its attributes. An admin can create one by hand (static provisioning), or a provisioner can create it on demand (dynamic provisioning). A **PersistentVolumeClaim** is the namespaced request. It holds the size, access modes, volume mode and StorageClass, and optionally a selector or a `volumeName`. The PV controller binds the claim to a suitable volume. It prefers the smallest volume that meets the capacity, class, modes, selector and node affinity. Binding is exclusive and one to one. For a claim of 2Ti in class `fast-nvme`, the controller looks for an unbound volume that fits. If none exists, a provisioner in that class creates one.

A **StorageClass** names a provisioner and its parameters. The annotation `storageclass.kubernetes.io/is-default-class: "true"` applies that class to claims that omit `storageClassName`. That is convenient, but a claim can then land on a disk type that nobody chose. `storageClassName: ""` means no class, so the claim binds only to a static volume.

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

`provisioner` names the driver. `parameters` are the driver's own settings, such as disk type and IOPS. `reclaimPolicy` says what happens to the data later. `allowVolumeExpansion` lets you grow the claim, and `allowedTopologies` limits the zones. Look at `volumeBindingMode` and `reclaimPolicy` first, because they change what happens later.

#### Key properties

- **Access modes:** `ReadWriteOnce` (RWO) means one node reads and writes, and several pods on that node may use it. `ReadOnlyMany` (ROX) means read-only across nodes. `ReadWriteMany` (RWX) means read and write across nodes. `ReadWriteOncePod` (RWOP) means exactly one pod. The driver declares these, and they are a promise about attachment, not a data lock. Two pods on one node can both write an RWO volume. Block devices (cloud disks, RBD) are usually RWO. Shared filesystems (NFS, CephFS, Lustre, WEKA, FSx, Filestore) are usually RWX.
- **Binding mode:** `Immediate` provisions and binds as soon as the claim exists. It chooses a zone without knowing where the pod will run, so the pod may be unschedulable because that zone has no GPUs. `WaitForFirstConsumer` waits until a pod that uses the claim is scheduled, then creates the volume in that pod's topology. It is strongly recommended for zonal block storage and local volumes.
- **Reclaim policy:** `Delete` (the default for dynamic volumes) deletes the PV and the backend volume together with the claim. `Retain` releases the PV and keeps the data for manual recovery or rebinding. An admin must then clean up and clear the PV's `claimRef`. Use `Retain`, or backups and snapshots, for checkpoint and dataset volumes. Reserve `Delete` for scratch.
- **Expansion** (`allowVolumeExpansion: true`): edit `spec.resources.requests.storage`. The external-resizer expands the backend volume (controller stage), then the node plugin expands the filesystem, either online or at the next mount, depending on the driver. Shrinking is not supported.
- **Volume modes:** `Filesystem` is the default, and the kubelet and CSI driver format and mount it. `Block` gives a raw device at `/dev/xxx` through `volumeDevices`. Databases, direct I/O and GPUDirect Storage experiments use it.
- **Topology:** a CSI driver reports the zone, node or rack it can reach, and that is recorded in the PV's `nodeAffinity`. The scheduler's VolumeBinding plugin pins pods to nodes that can reach the volume.
- **Storage protection finalizers** (`kubernetes.io/pvc-protection` and `kubernetes.io/pv-protection`) stop deletion while a pod uses the volume. A PVC shows `Terminating` until the pods stop using it.
- **Snapshots and clones:** `VolumeSnapshot`, `VolumeSnapshotClass` and `VolumeSnapshotContent` come from the external-snapshotter. A claim's `dataSource` restores from a snapshot or clones a PVC. Snapshots are crash-consistent unless the app quiesces first. Volume populators (`dataSourceRef`) fill a new volume from other sources, such as an object store or an OCI image, which is useful for pre-seeding datasets and model weights.
- **Newer features to check against your version:** volume group snapshots, `CSIStorageCapacity`, `VolumeAttributesClass` (changes IOPS and throughput without recreating the volume) and ephemeral storage limits.
- **StatefulSet claims:** `persistentVolumeClaimRetentionPolicy` controls whether claims are deleted on scale-down or on delete (covered in the workloads part).

Decide with the data owner, before the first claim is created, which claims must use `Retain`.

### 3. The CSI architecture

#### Basics before you start

In simple words, a CSI driver is the plug-in that lets a storage system work with Kubernetes. A controller part runs once for the cluster and talks to the storage backend. A node part runs on every node and mounts the disk for the pod. Sidecar containers translate Kubernetes objects into driver calls.

A tiny example: when a pod needs a cloud disk, the controller part creates or attaches the disk, and the node part formats it and mounts it for that pod.

The Container Storage Interface (CSI) is a gRPC specification between an orchestrator and a storage driver. Kubernetes wraps the driver in sidecar containers. A driver author implements only the CSI services, and the sidecars do the Kubernetes wiring: they take requests from API objects and pass them to the driver, which needs no knowledge of Kubernetes objects. The controller runs as a Deployment on any node. The node service runs as a DaemonSet on every node. To trace a failed volume, follow the steps in order until you find where the chain stops.

#### Why CSI replaced in-tree plugins

Early Kubernetes shipped storage providers inside its own code, such as AWS EBS, GlusterFS, GCE PD and Ceph RBD. A provider could not be updated except with a Kubernetes release, and every cluster carried code for providers it never used. FlexVolume tried to move code out and is now in maintenance mode. With CSI, provider code lives in out-of-tree projects that are managed separately. An AWS cluster carries only the AWS driver, and each driver ships fixes on its own schedule.

#### Lifecycle for a dynamically provisioned volume

1. **PVC created.** The external-provisioner sees an unbound claim for its class. With `WaitForFirstConsumer` it waits until the scheduler selects a node and annotates the PVC with `volume.kubernetes.io/selected-node`. It then calls `CreateVolume` (size, parameters, topology and an optional snapshot or clone source), and creates the PV with the CSI `volumeHandle`.
2. **Bind.** The PV controller binds the PVC to the PV.
3. **Attach** (drivers with `attachRequired: true`, typical for block devices): the attach/detach controller creates a `VolumeAttachment`. The external-attacher calls `ControllerPublishVolume`, which attaches the disk to the node VM or maps the LUN. The status shows `attached: true`. Shared filesystems (NFS, CephFS, Lustre) usually skip this step.
4. **Stage** (if the driver advertises `STAGE_UNSTAGE_VOLUME`): the kubelet calls `NodeStageVolume` once per node per volume. The node formats the device with mkfs if needed, and mounts it at the global staging path `/var/lib/kubelet/plugins/kubernetes.io/csi/<driver>/<hash>/globalmount`.
5. **Publish:** for each pod, the kubelet calls `NodePublishVolume`. It mounts from staging into `/var/lib/kubelet/pods/<uid>/volumes/kubernetes.io~csi/<pv>/mount`, with read-only and fsGroup options applied. The runtime bind-mounts that into the container.
6. **In use:** `NodeGetVolumeStats` feeds `kubelet_volume_stats_*` (capacity, used, inodes).
7. **Teardown** in reverse order: `NodeUnpublishVolume` for each pod, `NodeUnstageVolume` when the last pod on the node stops, and `ControllerUnpublishVolume` to detach the disk. With the `Delete` reclaim policy, `DeleteVolume` runs last.

If a pod is stuck, the event log shows which hand-off failed. Inspect only that component.

Multi-attach errors are the most common surprise. An RWO block volume that is still attached to a failed or unreachable node cannot attach elsewhere. The attach/detach controller waits for a safe detach. For an unhealthy node, a forced detach happens after the 6-minute `maxWaitForUnmountDuration`. The `out-of-service` taint speeds this up for non-graceful shutdowns, and some drivers add fencing. The symptom is `Multi-Attach error for volume ... Volume is already exclusively attached to one node`. Find which node holds the attachment before you delete anything. Forcing the detach too early risks two nodes writing one volume.

#### fsGroup, permissions and SELinux

`securityContext.fsGroup` makes the kubelet, or the CSI driver through `fsGroupPolicy`, chown and chmod the volume contents on mount. The recursive walk is slow with millions of files. Use `fsGroupChangePolicy: OnRootMismatch`, or a driver that applies the group at mount time (see `fsGroupPolicy` on the CSIDriver). SELinux relabeling has the same cost on large trees (`seLinuxChangePolicy` or `-o context=`). For datasets of many small files, mount read-only with ownership already set. Otherwise every pod start pays the walk again.

### 4. Mount mechanics (what the kernel does)

#### Basics before you start

In simple words, a mount makes a disk's file system appear in a folder. Attach means the disk is connected to a machine. Mount means the file system on that disk is made visible in a folder. A bind mount makes the same folder appear in a second place, such as inside a container.

A tiny example: a disk is attached to node `gpu-node-a` and mounted under the kubelet's pod directory. The container then sees the same files at `/data` through a bind mount.

Knowing the kernel steps helps you find a failed mount on the node.

- The kubelet creates directories under `/var/lib/kubelet/pods/<pod-uid>/volumes/<plugin>/<volume>/`, and bind mounts expose them in the container's mount namespace. **Mount propagation** (`None` is the default, plus `HostToContainer` and `Bidirectional`) controls whether a mount made inside or outside a namespace is visible on the other side. CSI node plugins and some agents need it.
- **Block-backed volumes:** attach creates a device, such as `/dev/nvme1n1` or `/dev/sdb`, with entries under `/dev/disk/by-id/...`. The first use runs `mkfs.ext4` or `mkfs.xfs` according to the driver's `fsType`. XFS is often preferred for large datasets and checkpoints, and ext4 is the default. The device is mounted at the staging path with options such as `noatime` and `discard`, and each pod gets a bind mount.
- **Network filesystems** mount through kernel clients (`mount -t nfs4`, `lustre`, the `cephfs` kernel client, `wekafs`). Others use FUSE, such as S3 or GCS FUSE and JuiceFS. FUSE runs a userspace daemon, either in the CSI node plugin or in a per-volume pod. If the daemon crashes, running pods' mounts break with `Transport endpoint is not connected`.
- **Inspect on the node:** `findmnt -T /var/lib/kubelet/pods/<uid>/volumes/...`, `mount | grep csi`, `lsblk -f`, `df -h`, `ls -l /dev/disk/by-id`, and `cat /proc/self/mountinfo`. In the container, use `findmnt`, `df -h /data` and `stat -f /data`. The kernel's view is the one that matters for I/O.
- **Ephemeral storage** lives in several places. Writable layers sit under the runtime root, `emptyDir` sits under `/var/lib/kubelet/pods/<uid>/volumes/kubernetes.io~empty-dir/`, and logs sit under `/var/log/pods`. All of them sit on the node's root or image filesystems, and they follow ephemeral-storage requests, limits and eviction (covered in the node topic).
- **`volumeMode: Block`** has no filesystem. The kubelet bind-mounts the device node into the container as `devicePath`, through `securityContext` and `volumeDevices`.
- **`subPath`** bind-mounts one subdirectory. Security fixes constrain how it handles symlinks. **`subPathExpr`** uses env or Downward API values to create per-pod directories on a shared volume, which is common for per-rank checkpoint directories.
- Set **`readOnly: true`** on dataset mounts. Optionally add `nosuid,nodev,noexec` node mount options.

### 5. Local NVMe, shared filesystems and checkpoints on GPU clusters

#### Basics before you start

In simple words, GPU nodes often have fast local disks, called NVMe. The cluster can also attach shared storage that every node sees. Local NVMe is very fast, but its data stays on one node. Shared storage is slower for each client, but it survives a node loss and many pods can read it. The training data is called the dataset. A checkpoint is a saved copy of the model and optimizer state, written so that a run can resume after a failure.

A tiny example: a 512-GPU job saves a checkpoint every 30 minutes. Writing to the local NVMe on each node is quick. Copying those shards to shared storage then happens in the background, so the GPUs do not wait for the slow copy.

#### Local NVMe on GPU nodes

- Expose local disks as a local PV, through a local static provisioner, or through a local-storage CSI driver such as TopoLVM or OpenEBS LVM for dynamic claims. Each local PV carries node affinity, so a pod that uses it must run on that node.
- Format and mount large volumes as XFS, which handles large files well. RAID-0 across several NVMe disks gives throughput but no redundancy. Data is lost if the node is lost, so treat local NVMe as cache or scratch, not as the only copy of anything you need.
- Check the disks on the node with `lsblk -f`. Check the local PVs with `kubectl get pv -o wide`, and check the node's ephemeral storage with `kubectl describe node`. To see where a local PV is pinned, run `kubectl get pv <pv> -o jsonpath='{.spec.nodeAffinity}'`.
- A pod stays Pending with a volume node affinity conflict when the pinned node is full or cordoned. The data is gone after a node is replaced, so plan for that in the job design.

#### Shared filesystems for datasets and checkpoints

- **Datasets:** mount them read-only (ROX or RWX). Store them as large shards, such as WebDataset tar files or Parquet, instead of millions of small files. Many small files cause a storm of metadata requests on a shared file system.
- **Checkpoints:** use an RWX volume with a per-rank directory (`subPathExpr`, covered in the checkpoint questions below). Write to a temporary directory, then rename it into place, and write the manifest last. A reader then never sees a half-written checkpoint. Set a retention policy, such as keeping the last N checkpoints.
- **Permissions:** keep the UID and GID the same across pods. On NFS with root squash, a root process is mapped to `nobody`, so writes fail with `permission denied`. Fix the UID or the export options, not the file mode.
- **Checks:** from inside the pod, run `df -h /ckpt` and `findmnt /ckpt`. To test writes as the pod's user, run `kubectl exec -n training trainer-0 -- sh -c 'touch /ckpt/.probe && rm /ckpt/.probe'`. A failure here, with a healthy mount, points to permissions.

### 6. Operations and failure modes

#### Basics before you start

In simple words, operating storage means watching how full each volume is, knowing which step failed when a claim is stuck, and fixing the cause without losing data. Watch both bytes and inodes. An inode is the record that tracks one file. A volume can run out of inodes while bytes remain free.

A tiny example: a volume with 40% of its bytes free returns `No space left on device`, because millions of small files used up every inode.

#### Capacity and monitoring

Watch `kubelet_volume_stats_used_bytes` and `kubelet_volume_stats_capacity_bytes` for space. Watch `kubelet_volume_stats_inodes_used` and `kubelet_volume_stats_inodes` for inodes. Alert at 80% for both. CSI sidecars export `csi_sidecar_operations_seconds`. The kubelet exports `storage_operation_duration_seconds` and `volume_manager_total_volumes`. PV phases (Pending, Bound, Released, Failed) show in `kube_persistentvolumeclaim_status_phase` and `kube_persistentvolume_status_phase`. Backend metrics come from Ceph and the file server.

A `ResourceQuota` limits `requests.storage`, `persistentvolumeclaims` and the per-class `<class>.storageclass.storage.k8s.io/requests.storage`. A `LimitRange` sets the minimum and maximum PVC size.

#### Troubleshooting

Start with the event log of the claim or the pod. It names the stage that failed.

| Symptom | Likely cause | Check or fix |
|---|---|---|
| PVC stays `Pending` | No default class, wrong class, provisioner down, `WaitForFirstConsumer` with no pod, quota, topology that cannot be satisfied | `kubectl describe pvc` events; `kubectl get sc`; provisioner logs; create a consuming pod |
| Pod `ContainerCreating`: `FailedMount` or `FailedAttachVolume` | Attach or stage failure, wrong zone, driver not registered on the node (`CSINode`), mount options, auth | Events, `kubectl get volumeattachment`, node plugin logs, `findmnt`, cloud console |
| `Multi-Attach error` | RWO volume attached to another (possibly dead) node | Wait or force detach; delete a stuck pod or VolumeAttachment carefully; RWOP and StatefulSet semantics; out-of-service taint |
| `AttachVolume.Attach failed ... limit` | Per-node volume attach limit reached | Reduce volumes per node, spread pods; check CSINode `allocatable.count` |
| `permission denied` in pod | UID or GID mismatch, fsGroup, SELinux, root squash on NFS | `securityContext`, NFS export options (`no_root_squash` only with care), init chown, `fsGroupChangePolicy` |
| Pod startup slow with a big volume | Recursive chown or relabel | `fsGroupChangePolicy: OnRootMismatch`; avoid fsGroup on huge trees |
| `Transport endpoint is not connected` | FUSE daemon died or restarted | Restart pods; fix the driver; use drivers with recovery |
| `no space left on device` while `df` shows free space | Inode exhaustion, quota, reserved blocks, overlay upper directory full | `df -i`, quotas, `tune2fs` or XFS quota settings |
| Slow I/O | Throttled cloud IOPS, noisy neighbour, network, small blocks, metadata-heavy workload | `fio` with a matching pattern, `iostat -x`, backend metrics, raise provisioned IOPS or throughput, local cache |
| PVC `Terminating` forever | Pod still using it, or a finalizer | Delete the pods; check `kubernetes.io/pvc-protection`; clean up the VolumeAttachment |
| PV `Released` and not reusable | `claimRef` retained | Clear `claimRef` after a data check, or re-create the PVC with `volumeName` |
| Data lost on pod reschedule | `emptyDir`, `hostPath` or local volume without replication | Use durable volumes; design for node failure |
| Expansion stuck | `FileSystemResizePending`, driver lacks online expansion | Restart the pod to trigger node expansion; check resizer logs |
| Snapshot fails | Missing snapshot CRDs or controller, driver unsupported, class mismatch | Install external-snapshotter; check the `VolumeSnapshotClass` driver name |


### 7. Expansion, snapshots and StatefulSet volumes

#### Basics before you start

In simple words, volume expansion makes an existing claim bigger without copying the data to a new disk. A snapshot is a saved point-in-time copy of a volume. A StatefulSet is a workload whose pods keep a stable name and their own disk. When a StatefulSet pod is recreated, it gets back the same claim.

A tiny example: a checkpoint claim is 200 GiB and is nearly full. You edit the claim to ask for 500 GiB. The disk grows, and then the filesystem grows, while the pod keeps running on most drivers.

#### Expansion, step by step

Expansion has two phases. The controller phase grows the backend disk or image. The node phase grows the filesystem inside it. Both must finish.

1. Check that the StorageClass allows it: `kubectl get storageclass fast-nvme -o jsonpath='{.allowVolumeExpansion}{"\n"}'`.
2. Patch the claim: `kubectl patch pvc checkpoints -n training -p '{"spec":{"resources":{"requests":{"storage":"500Gi"}}}}'`.
3. Watch the claim conditions: `kubectl get pvc checkpoints -n training -o jsonpath='{.status.conditions}{"\n"}{.status.capacity.storage}{"\n"}'`. A condition of `FileSystemResizePending` means the backend grew, and the filesystem is waiting for the node phase.
4. If the filesystem has not grown after the controller phase, restart the pod that mounts the claim, or wait for the driver to run the online resize.

Expansion only grows a volume. Shrinking is not supported, so ask for the smaller size from the start, or copy the data to a new claim.

#### Snapshots and restores

A `VolumeSnapshotClass` names the driver and the deletion policy. A `VolumeSnapshot` asks for a copy of a claim. A new claim can then start from that snapshot.

```yaml
apiVersion: snapshot.storage.k8s.io/v1
kind: VolumeSnapshotClass
metadata: { name: csi-snapclass }
driver: ebs.csi.aws.com
deletionPolicy: Retain                  # Retain keeps the backend snapshot if the object is deleted
---
apiVersion: snapshot.storage.k8s.io/v1
kind: VolumeSnapshot
metadata: { name: checkpoints-snap-0701, namespace: training }
spec:
  volumeSnapshotClassName: csi-snapclass
  source: { persistentVolumeClaimName: checkpoints }
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata: { name: checkpoints-restore, namespace: training }
spec:
  accessModes: [ReadWriteOnce]
  storageClassName: fast-nvme
  dataSource: { name: checkpoints-snap-0701, kind: VolumeSnapshot, apiGroup: snapshot.storage.k8s.io }
  resources: { requests: { storage: 500Gi } }
```

A snapshot is crash-consistent by default. The app may have files half-written at that moment. For a database, or for a checkpoint that is being written, pause the writer or flush the data first. Snapshots that stay on the same storage pool are not a full backup. See the backup question in the interview angles below.

#### StatefulSet volumes

A StatefulSet uses `volumeClaimTemplates` to create one claim per pod. The claim name follows the pattern `<template>-<statefulset>-<ordinal>`, so `checkpoints-trainer-0` belongs to `trainer-0` for its whole life. When the pod is rescheduled to another node, the claim follows it, subject to the zone and access mode.

```yaml
apiVersion: apps/v1
kind: StatefulSet
metadata: { name: trainer, namespace: training }
spec:
  serviceName: trainer
  replicas: 3
  selector: { matchLabels: { app: trainer } }
  persistentVolumeClaimRetentionPolicy:
    whenDeleted: Retain                 # keep claims when the StatefulSet is deleted
    whenScaled: Retain                  # keep claims when the replica count goes down
  template:
    metadata: { labels: { app: trainer } }
    spec:
      containers:
        - name: trainer
          image: registry.example.com/ml/trainer:1.4
          volumeMounts: [ { name: state, mountPath: /state } ]
  volumeClaimTemplates:
    - metadata: { name: state }
      spec:
        accessModes: [ReadWriteOnce]
        storageClassName: fast-nvme
        resources: { requests: { storage: 1Ti } }
```

Check the claim names before you delete anything: `kubectl get pvc -n training -l app=trainer`. A scale-down with the default policy leaves the old claims behind, and they still cost money. A scale-down with `whenScaled: Delete` deletes the data. Choose the policy with the data owner.

### 8. Common mistakes

#### Basics before you start

In simple words, these are the storage choices that look fine until the first node fails, the first zone runs out of GPUs, or the first restore is needed. Read the list before you choose a volume type or a reclaim policy.

- Putting data that must survive node loss on `emptyDir`, `hostPath` or local volumes.
- Using `Immediate` binding for zonal storage, which creates volumes in zones where pods cannot run.
- Sharing RWO volumes between pods on different nodes. Treating access modes as locks.
- Leaving the `Delete` reclaim policy on irreplaceable data.
- Running a recursive fsGroup chown on a huge dataset. Leaving per-pod PVCs in thousands of jobs that are never cleaned up.
- Writing checkpoints synchronously to slow storage. Having many ranks write one file or volume. Skipping integrity checks or retention.
- Underestimating per-volume throughput and IOPS limits, and per-node attach limits.
- Skipping `Retain`, snapshots or backups. Never testing restores. Treating snapshots as backups.
- Using FUSE-based drivers for latency-sensitive training without knowing their single-process limits.
- Ignoring inode limits. Not monitoring PVC usage.
- Keeping kubelet and container storage on the same small root disk as logs and images.

### 9. Interview angles

#### Basics before you start

In simple words, these questions test whether you can trace a claim from request to mounted disk, and whether you can plan storage for a training job. Use the names of the objects in your answer, and say which step can fail.

- Explain PV, PVC, StorageClass and dynamic provisioning.
- What is CSI? Describe the controller and node services, and the call sequence from PVC creation to a mounted volume.
- RWO vs RWX vs RWOP. What do access modes actually guarantee?
- What is `WaitForFirstConsumer`, and why does it matter?
- A pod is stuck in ContainerCreating with a Multi-Attach error. Why does it happen, and how do you fix it?
- How would you design storage for a multi-node LLM training job: dataset reads, checkpoint writes and fast restart?
- How do you serve a 140 GB model to many inference replicas efficiently?
- How do you back up and restore stateful workloads on Kubernetes?

### How it fails

In simple words, these are the storage failures seen most often. Each item gives the symptom, the cause and the first check.

1. **A PVC stays Pending.** No default class is set, the claim names a class that does not exist, or the provisioner is not installed. Read the claim's events. Then check `kubectl get storageclass`.
2. **A pod stays in ContainerCreating with `FailedMount`.** The volume is not attached or not staged on this node. Read the events, then check the VolumeAttachment and the node plugin logs.
3. **`Multi-Attach error` on a pod that moved nodes.** The RWO disk is still attached to the old, unreachable node. Confirm the old node is really down before any forced detach.
4. **The pod is Pending with `volume node affinity conflict`.** The disk was created in a zone where the free GPUs are not. Use `WaitForFirstConsumer`, or restore the data into a claim in the right zone.
5. **Writes fail with `No space left on device` while `df -h` shows space.** The inodes are full. Check `df -i`, then pack small files into larger shards.
6. **Writes fail with `No space left on device` and `df -h` shows 100%.** The claim is full. Check the usage by directory, apply the retention policy after sign-off, or expand the claim if the class allows it.
7. **A claim stays `FileSystemResizePending`.** The backend grew but the filesystem did not. Restart the pod that mounts it, and check the resizer logs.
8. **A pod writes to a shared volume and gets `permission denied`.** The UID differs from the owner, or NFS root squash maps root to `nobody`. Check the pod's UID and the export options.
9. **A FUSE-mounted path returns `Transport endpoint is not connected`.** The FUSE daemon restarted under the running pod. Restart the pod, and check the driver's restart behaviour.
10. **A deleted claim leaves a PV in `Released` that cannot be reused.** The `claimRef` still points at the old claim. Check the data, then clear the `claimRef` on the PV.
11. **After a scale-down, storage cost keeps climbing.** The StatefulSet kept its claims under the default policy. List the claims by label, and remove them only after the data owner signs off.

### Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means and a fix. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, get evidence, then fix the smallest thing you can, and finally check that the symptom is gone.

These six cases use the commands and ideas from this chapter. Read each output, and decide what the next command should be.

#### Case 1: Pod stuck in ContainerCreating on a missing ConfigMap or Secret

Situation: a training pod `trainer-0` in namespace `team-a` has been in `ContainerCreating` for ten minutes. The node is healthy, and other pods on it run fine.

What you check first:

1. `kubectl get pod trainer-0 -n team-a -o wide` to see the state and the node.
2. `kubectl describe pod trainer-0 -n team-a` and read the events from the bottom up.
3. `kubectl get pod trainer-0 -n team-a -o jsonpath='{.spec.volumes[*].configMap.name}{"\n"}{.spec.volumes[*].secret.secretName}{"\n"}'` to see which ConfigMaps and Secrets the pod expects.
4. `kubectl get configmap,secret -n team-a | grep -E 'trainer|hf'` to see which objects exist.

What the output tells you: an event such as `MountVolume.SetUp failed for volume "cfg": configmap "trainer-config" not found` means the object is missing. The name in the event is the one to create. If the same pod used the object through `env` or `envFrom` instead, the state would be `CreateContainerConfigError`, with the same kind of message. A ContainerCreating state with a `FailedMount` event is a volume problem, so the object name is the clue. A healthy event list with no `FailedMount` points to the image pull or the runtime instead.

The fix: create the ConfigMap or Secret with the exact name, in the same namespace as the pod, and with the exact key. The kubelet retries the mount on its own, so you do not need to delete the pod. If the app can run without the object, mark the volume source or key reference `optional: true`. Commit the object in Git, rather than creating it by hand on the live cluster.

#### Case 2: `forbidden` from RBAC

Situation: an engineer, `jane@example.com`, runs `kubectl get pods -n team-a` and gets a 403 error. A teammate in the same group can run the same command.

What you check first:

1. `kubectl auth whoami` to see the identity the API server resolved for her session.
2. `kubectl auth can-i list pods -n team-a` to test her own rights.
3. `kubectl auth can-i list pods -n team-a --as=jane@example.com --as-group=oidc:team-a-researchers` to test the group the teammate uses.
4. `kubectl get rolebindings -n team-a -o wide | grep -i researchers` and then `kubectl describe rolebinding team-a-researchers -n team-a`.

What the output tells you: if `whoami` shows a different user, or `system:anonymous`, the login is wrong, and RBAC is not the problem. If `whoami` is correct and `can-i` answers `no` for her but `yes` for the group, her group membership is missing from the token. If both answer `no`, the binding does not name the group, or the group name has a typo or a missing OIDC prefix. A `yes` for the group with a `no` for the user means the binding is right and the user is not in the group.

The fix: correct the group name in the binding, or add her to the group in the identity provider, and log in again so the token refreshes. If she needs a new permission, add the smallest rule to the Role, such as `pods/log` for logs, and check with `kubectl auth can-i get pods --subresource=log -n team-a`. Do not bind `cluster-admin` to fix a single request.

#### Case 3: PVC stuck in Pending

Situation: the checkpoint claim `checkpoints` in namespace `training` shows `Pending` for 20 minutes. The trainer pod that uses it is also Pending.

What you check first:

1. `kubectl get pvc checkpoints -n training` for the status.
2. `kubectl describe pvc checkpoints -n training` and read the events at the bottom.
3. `kubectl get pvc checkpoints -n training -o jsonpath='{.spec.storageClassName}{"\n"}'` to see whether the claim names a class.
4. `kubectl get storageclass` to see which classes exist and which one is the default.
5. `kubectl get pods -A | grep -i csi` to check that the driver's controller pod is running.

What the output tells you: the event `no storage class is set` means the claim names no class, and no default class exists. The event `storageclass.storage.k8s.io "fast-nvme" not found` means the name is wrong. The message `waiting for a volume to be created, either by external provisioner "ebs.csi.aws.com" or manually created by system administrator` means the driver is not installed or its controller is down. The message `waiting for first consumer to be created before binding` is normal when the class uses `WaitForFirstConsumer`. The pod has to exist first, so this is not an error. A message about quota or a provisioning error from the driver means the cloud or the backend refused the request.

The fix: set the correct `storageClassName` on the claim, or mark the intended class as the default. Install or repair the driver, and check its controller logs for the external-provisioner container. For `WaitForFirstConsumer`, create the consuming pod, and the claim binds once the pod is scheduled. Raise the quota if the event names one.

#### Case 4: Pod cannot mount a volume (Multi-Attach or node affinity)

Situation: a trainer pod `trainer-0` was running on `gpu-node-a`. Node A stopped responding. Kubernetes started a new `trainer-0` on `gpu-node-b`, and the new pod stays in `ContainerCreating` with an event about multi-attach. A second pod on the same cluster stays `Pending` with a volume affinity message.

What you check first:

1. `kubectl describe pod trainer-0 -n training` and read the events for `Multi-Attach error` or `volume node affinity conflict`.
2. `kubectl get pod trainer-0 -n training -o wide` to see the node the pod was given.
3. `kubectl get volumeattachment | grep <pv-name>` to see which node still holds the disk.
4. `kubectl get node gpu-node-a` to see whether the old node is Ready, NotReady or missing.
5. `kubectl get pv <pv-name> -o jsonpath='{.spec.nodeAffinity}{"\n"}'` to see which zone or node the disk is pinned to.

What the output tells you: a VolumeAttachment that says `attached: true` for `gpu-node-a`, while that node is NotReady, is the multi-attach case. The disk is still held by the dead node, so the new node must wait. A `volume node affinity conflict` means the PV's zone does not match any node with free GPUs. That is the case where the scheduler cannot place the pod at all.

The fix: for multi-attach, confirm the old node is really down. Check with the cloud console or the BMC, and fence it before you force anything. Then either wait for the detach timeout or apply the `node.kubernetes.io/out-of-service` taint, so the disk detaches at once. Do not delete the VolumeAttachment while the old node may still write, because two nodes can then write one volume. For the affinity case, schedule the pod on a node in the disk's zone, or restore the data from a snapshot into a new claim in the right zone. Use `WaitForFirstConsumer` so the next disk lands in the zone where the pod runs.

#### Case 5: Disk full on a PV

Situation: the training job logs `OSError: [Errno 28] No space left on device` while it writes a checkpoint. The checkpoint claim is 2 TiB, and the team believes it has room.

What you check first:

1. `kubectl exec -n training trainer-0 -- df -h /ckpt` for the bytes used and free.
2. `kubectl exec -n training trainer-0 -- df -i /ckpt` for the inodes used and free.
3. `kubectl get pvc checkpoints -n training -o jsonpath='{.status.capacity.storage}{"\n"}'` to confirm the size the cluster sees.
4. `kubectl exec -n training trainer-0 -- sh -c 'du -sh /ckpt/* | sort -h | tail -n 10'` to see the largest directories.
5. Check the `kubelet_volume_stats_used_bytes` metric for the claim in your monitoring.

What the output tells you: `df -h` at 100% means the bytes are used up. The old checkpoints are the usual cause, and retention has failed. `df -i` at 100% with bytes still free means the inodes are used up. That happens when a preprocessing job wrote millions of tiny files. A capacity that is smaller than you asked for, with a `FileSystemResizePending` condition, means expansion is half done.

The fix: confirm the retention rule, then delete or move the oldest checkpoints. Get sign-off from the data owner before deleting anything that might be needed. If the class allows expansion, raise the claim size, and restart the pod if the filesystem does not grow. For inode exhaustion, repack the small files into large shards, and use XFS for new volumes, which has dynamic inodes. Add an alert at 80% for both bytes and inodes, so this is caught before the job fails.

#### Case 6: Expired or wrong ServiceAccount token

Situation: the trainer calls Vault to read a key. It works for the first hour of a run, then every call returns `401 Unauthorized`. Restarting the pod fixes it for another hour. A second team reports `401` on a fresh pod.

What you check first:

1. `kubectl get pod trainer-0 -n team-a -o jsonpath='{.spec.serviceAccountName}{"\n"}'` to see which ServiceAccount the pod uses.
2. `kubectl get pod trainer-0 -n team-a -o jsonpath='{.spec.volumes}{"\n"}'` to see whether a projected token with a custom audience is mounted.
3. `kubectl exec -n team-a trainer-0 -- ls -l /var/run/secrets/kubernetes.io/serviceaccount/` and the projected token path, to see that the file exists and is recent.
4. Decode the middle part of the token locally, and read `exp`, `aud` and the ServiceAccount name.
5. `kubectl create token trainer -n team-a --duration=30m --audience=vault` to create a known-good token for a test call.

What the output tells you: an `exp` value in the past means the token expired. The kubelet rotated the file, so the app is reading an old copy. This is the usual sign of a cached token. An `aud` that does not match the receiver, such as `kubernetes.io/api` where Vault expects `vault`, means the pod mounts the default token and not the projected one. A `serviceAccountName` of `default`, or an empty value, means the pod has the wrong identity. A fresh pod that also fails points to the audience or the ServiceAccount, not to caching.

The fix: have the app read the token file on each call, or re-read it when a call returns `401`. Set the projected token's `audience` and `expirationSeconds` to match the receiver. Set the pod's `serviceAccountName` to a named ServiceAccount with its own rules, and check its permissions with `kubectl auth can-i --list --as=system:serviceaccount:team-a:trainer`. Confirm the fix by running a test call from inside the pod and reading the response code.

### Checkpoint questions (20)

<details>
<summary>1. What is the scope of a `PersistentVolume`, a `PersistentVolumeClaim` and a `StorageClass`, and how are a PVC and PV bound?</summary>

PV and StorageClass are cluster-scoped. A PVC is namespaced, because it is a request that belongs to one team. The PVC states the size, `accessModes`, `storageClassName` and `volumeMode`. A PV and a PVC bind one to one and exclusively, and the binding is recorded in `pv.spec.claimRef` and `pvc.spec.volumeName`. A `10Gi` PVC bound to a static `100Gi` PV leaves the other `90Gi` unusable by any other PVC. Several pods in the same namespace can still reference that one PVC.
</details>

<details>
<summary>2. Why should every zonal block `StorageClass` set `volumeBindingMode: WaitForFirstConsumer` instead of `Immediate`?</summary>

With `Immediate`, the provisioner creates the cloud disk as soon as the PVC is applied. That happens before the scheduler knows which pod will use it or where the GPUs are. If it picks `us-central1-a` and your H100 pool is in `us-central1-b`, the pod stays unschedulable with `0/N nodes are available: node(s) had volume node affinity conflict`.

With `WaitForFirstConsumer`, provisioning waits for a pod that uses the PVC. The scheduler picks a feasible GPU node in `us-central1-b`, annotates the PVC with `volume.kubernetes.io/selected-node`, and the provisioner creates the disk in `us-central1-b`.
</details>

<details>
<summary>3. Compare the four PVC `accessModes`: can two Pods on the SAME node mount a `ReadWriteOnce` volume simultaneously?</summary>

- **`RWO`:** attaches read-write to one node. Multiple pods on that node may mount it, so the answer is **yes**.
- **`RWOP`:** only one pod in the whole cluster. It stops two pods on one node from writing the same SQLite, RocksDB or checkpoint directory.
- **`ROX`:** many nodes, read-only.
- **`RWX`:** many nodes, read-write. It needs a shared clustered filesystem, such as NFS, CephFS, Lustre, WEKA, VAST, Filestore or FSx.
</details>

<details>
<summary>4. What happens to a PV on `kubectl delete pvc data` under `Delete` vs `Retain`, and why can't a `Released` PV be bound immediately to a new PVC?</summary>

- **`Delete`** (the default for dynamic classes): the PV and the physical disk are deleted, and the data is lost for good.
- **`Retain`:** the PV and the disk stay, and the PV moves from `Bound` to `Released`.

A `Released` PV still holds the old claim in `pv.spec.claimRef`, because it contains the previous user's data. An admin must check or back up the data, then delete `spec.claimRef`. Only then does the PV return to `Available` and become bindable.
</details>

<details>
<summary>5. What prevents a PVC (or PV) from being deleted while a running Pod mounts it?</summary>

The Storage Object in Use Protection controller adds the finalizer `kubernetes.io/pvc-protection` to every PVC, and `kubernetes.io/pv-protection` to every PV. Deleting `checkpoints` while `trainer-0` mounts it sets `deletionTimestamp` and shows `Terminating`. Once `trainer-0` terminates, the controller removes the finalizer and the deletion completes.
</details>

<details>
<summary>6. Name the five standard CSI sidecar containers and what each watches and calls.</summary>

1. **`external-provisioner`:** watches PVCs and calls `CreateVolume` and `DeleteVolume`, and creates and deletes PVs.
2. **`external-attacher`:** watches `VolumeAttachment` objects and calls `ControllerPublishVolume` and `ControllerUnpublishVolume` to attach and detach block disks.
3. **`external-resizer`:** watches PVC size increases, calls `ControllerExpandVolume`, and sets `FileSystemResizePending` so the kubelet can run `NodeExpandVolume`.
4. **`external-snapshotter`:** watches `VolumeSnapshot` objects, calls `CreateSnapshot` and `DeleteSnapshot`, and manages `VolumeSnapshotContent`.
5. **`node-driver-registrar`:** runs on each node. It fetches driver info through `NodeGetInfo` and registers the node plugin's Unix socket with the local `kubelet`.
</details>

<details>
<summary>7. What is the difference between `ControllerPublishVolume`, `NodeStageVolume` and `NodePublishVolume` for an AWS EBS or GCP PD?</summary>

1. **`ControllerPublishVolume`:** runs on the control plane and calls the cloud API (EC2 `AttachVolume`, or GCP `attachDisk`). The hypervisor attaches the block device (`/dev/nvme1n1`, `/dev/sdb`) to the worker VM.
2. **`NodeStageVolume`:** runs in the node plugin, once per volume per node. It inspects the device with `blkid`, runs `mkfs.ext4` or `mkfs.xfs` if the device is unformatted, and mounts it at the node-global staging directory `/var/lib/kubelet/plugins/kubernetes.io/csi/.../globalmount`.
3. **`NodePublishVolume`:** runs in the node plugin, once per pod. It bind-mounts from staging to `/var/lib/kubelet/pods/<pod-uid>/volumes/kubernetes.io~csi/<pv>/mount`.
</details>

<details>
<summary>8. Why must a CSI Node DaemonSet container set `mountPropagation: Bidirectional` on its `/var/lib/kubelet/pods` mount?</summary>

By default (`None`), a mount made in a container's mount namespace stays inside it, and the host cannot see it. During `NodeStageVolume` and `NodePublishVolume`, the node plugin makes bind mounts that must appear on the host, because the kubelet and `runc` need them to pass into workload pods. So the mount of `/var/lib/kubelet` must be `Bidirectional`.
</details>

<details>
<summary>9. What causes `Multi-Attach error ... already exclusively attached to one node`, and how do you resolve it?</summary>

A pod mounting an `RWO` block volume on `node-a` is rescheduled to `node-b` after `node-a` crashes or loses its network. The kubelet on `node-a` is unreachable, so nothing confirms that the old container unmounted. The `VolumeAttachment` for `node-a` stays in place, which prevents two nodes from writing one `ext4` or `xfs` device.

Resolve it by either waiting for the attach/detach controller's 6-minute `maxWaitForUnmountDuration` (force-detach), or by fencing or powering off `node-a` through the BMC or cloud API and applying the `node.kubernetes.io/out-of-service=nodeshutdown:NoExecute` taint. The volume then detaches at once and attaches to `node-b`.
</details>

<details>
<summary>10. How does online PVC expansion (`allowVolumeExpansion: true`) work in two phases?</summary>

Take a PVC raised from `200Gi` to `500Gi`:
1. **Controller expansion:** the external-resizer calls `ControllerExpandVolume`, which resizes the cloud disk or Ceph RBD image, and sets `FileSystemResizePending` on the PVC.
2. **Node filesystem expansion:** when a pod mounts the volume, or at the next mount, the kubelet calls `NodeExpandVolume`. It runs `resize2fs` for `ext4` or `xfs_growfs` for `xfs`, which grows the filesystem online to fill the device.
</details>

<details>
<summary>11. What is the difference between a CSI `VolumeSnapshot` and a real disaster-recovery backup (`Velero` or `Kasten`)?</summary>

A `VolumeSnapshot` asks the array or cloud for a point-in-time snapshot, such as an EBS snapshot, a GCP PD snapshot, or a Ceph RBD copy-on-write image. Many on-prem CSI snapshots live on the same cluster or pool as the primary volume, so a catastrophic failure loses both. A snapshot also does not back up Kubernetes manifests, such as StatefulSets, ConfigMaps, Secrets and Services. Velero or Kasten K10 pair CSI snapshots with replication to an off-cluster object store (S3 or GCS), and they back up all the API resources together.
</details>

<details>
<summary>12. Why do FUSE-based CSI drivers (`gcsfuse`, Mountpoint for S3, `JuiceFS`) sometimes fail with `Transport endpoint is not connected`, and what are their trade-offs?</summary>

A FUSE mount depends on a userspace daemon that reads and writes `/dev/fuse`. Kernel clients (`nfs`, `lustre`, `wekafs`, `ext4`, `xfs`) do not depend on a daemon.
1. **`ENOTCONN`:** if the daemon container crashes, is OOM-killed, or restarts during a CSI DaemonSet upgrade while app pods run, the `/dev/fuse` file descriptor in those pods is orphaned. Every file operation then fails. Restart the app pod, unless the driver has a pass-through or file-descriptor handover recovery proxy.
2. **Performance:** every read or write that misses the page cache crosses from kernel to userspace and back. That is fine for large sequential shards (WebDataset `.tar` files) and model weight loads. It is poor for millions of tiny random `open()` and `stat()` calls.
</details>

<details>
<summary>13. How do `subPath` and `subPathExpr` work on shared `RWX` checkpoint volumes across training ranks?</summary>

Sixty-four pods mounting one RWX PVC and writing to the root can collide on filenames. `subPathExpr` builds a per-pod path from a Downward API env var:

```yaml
env:
  - name: RANK_ID
    valueFrom: { fieldRef: { fieldPath: "metadata.annotations['batch.kubernetes.io/job-completion-index']" } }
volumeMounts:
  - name: ckpt
    mountPath: /ckpt/my-rank
    subPathExpr: runs/$(RUN_ID)/rank-$(RANK_ID)
```

Each worker gets an isolated subdirectory, such as `/ckpt/runs/142/rank-0` or `rank-1`, bind-mounted automatically.
</details>

<details>
<summary>14. Why can a Pod write fail with `No space left on device` when `df -h` shows 40% free on the PVC?</summary>

The cause is inode exhaustion, which `df -i` shows as `IUse% = 100%`. `ext4` fixes its inode count at format time. A preprocessing job that writes 20 million tiny 4 KB files uses every inode, while 40% of the bytes are still free.

Fixes: pack datasets into large sequential shards (`.tar` for WebDataset, `.parquet`, `.mds` or `.tfrecord`), format large volumes with `xfs`, which has dynamic inodes, and alert when `kubelet_volume_stats_inodes_used / kubelet_volume_stats_inodes` is above 0.8.
</details>

<details>
<summary>15. How does the 3-replica MongoDB `StatefulSet` bootstrap its replica set using a `ConfigMap` and a Headless Service?</summary>

1. The headless Service (`name: mongo`, `clusterIP: None`) gives stable DNS names: `mongo-0.mongo.default.svc.cluster.local`, `mongo-1.mongo` and `mongo-2.mongo`.
2. The StatefulSet starts pods in order (`0`, `1`, `2`), and the `mongo-init` script checks the hostname:
   - `mongo-0` initialises the set with `rs.initiate({_id: "rs0", members: [{_id: 0, host: "mongo-0.mongo:27017"}]})`.
   - `mongo-1` and `mongo-2` connect to `mongo-0.mongo:27017` and run `rs.add("<hostname>.mongo:27017")`.
3. Each pod stores `/data/db` on its own PVC from `volumeClaimTemplates` (`database-mongo-0` to `database-mongo-2`), and runs a `livenessProbe` with `mongo --eval "db.serverStatus()"`.
</details>

<details>
<summary>16. Compare four ways to distribute a 140 GB model weight directory to 16 `vLLM` Pods scaling up at once.</summary>

16 pods reading 140 GB each is 2.24 TB. A 2 GB/s NAS or bucket gateway takes more than 18 minutes to deliver that. Better options are:
1. **Parallel filesystem** (`Lustre`, `WEKA` or `VAST` as an `RWX` or `ROX` PVC): 50 to 200 GB/s aggregate reads.
2. **Pre-populated node-local NVMe cache:** a DaemonSet syncs the weights once onto each GPU node's RAID-0 NVMe. Pods mount it read-only at 20 to 40 GB/s, so 140 GB takes about 5.6 s at 25 GB/s. Fluid, Alluxio or JuiceFS can manage the cache.
3. **Kubernetes `image` volume with an OCI model artifact and a peer-to-peer registry:** mount it through `volumes[].image`. Nodes share blocks peer to peer and cache layers in `containerd` (Spegel or Dragonfly).
4. **Parallel multipart object-store streaming** into a local NVMe `emptyDir`, with `s5cmd`, `hf_transfer`, `tensorizer` or `safetensors` mmap.
</details>

<details>
<summary>17. How do asynchronous two-tier checkpointing and sharded checkpointing (`torch.distributed.checkpoint`) minimize GPU stall?</summary>

Take a 512-GPU job that saves a 1 TB checkpoint every 30 minutes.
- **Synchronous** to a 2 GB/s volume: all GPUs stall for 1000 / 2 = 500 s (8.3 min) per checkpoint.
- **Two-tier, async and sharded:** first, each of 64 nodes writes its own 15.6 GB shard (`torch.distributed.checkpoint` or Megatron `dist_ckpt`) to local NVMe, which is an `emptyDir` or a local PV, at about 15 GB/s. The stall is about 1 s. Second, training resumes at once while a background process flushes the shards to the durable RWX parallel filesystem or an S3 or GCS bucket. It commits an atomic manifest when all 64 shards succeed.
</details>

<details>
<summary>18. What is a Generic Ephemeral Volume (`volumes[].ephemeral.volumeClaimTemplate`), and when is it better than `emptyDir`?</summary>

`emptyDir` is a directory on the node's filesystem, or a RAM `tmpfs`. A generic ephemeral volume gets a real CSI PVC that is tied to the pod's lifecycle. The PVC is created at scheduling and deleted with the pod. Scratch space can therefore use any StorageClass, such as provisioned-IOPS NVMe, TopoLVM thin LVMs with hardware quotas, or array-level encryption and snapshots. It also avoids orphaned PVCs after a Job finishes.
</details>

<details>
<summary>19. What is required on a GPU node to use `GPUDirect Storage` (`GDS`/`cuFile`) inside a Pod?</summary>

GDS lets NVMe or RDMA-capable parallel filesystems (WEKA, VAST, Lustre, DDN EXAScaler, IBM Storage Scale) move data to and from GPU memory through `cuFileRead` and `cuFileWrite` over PCIe, skipping the host page cache. It needs:
1. The `nvidia-fs` (`nvidia_fs.ko`) module on the host, with `/dev/nvidia-fs*` exposed to the container. The GPU Operator manages it with `gds.enabled=true`.
2. A kernel-native CSI mount: native `wekafs`, `lustre`, or local NVMe with `xfs` or `ext4` that supports `O_DIRECT`. FUSE mounts cannot do GDS DMA.
3. The `IPC_LOCK` capability, and a `cufile.json` inside the container.
</details>

<details>
<summary>20. What does `CSINode` tell you when a Pod fails to schedule with `0/10 nodes are available: 10 node(s) exceed max volume count`?</summary>

Each CSI node plugin registers in the node's `CSINode` object, under `spec.drivers[]`. That shows whether the driver runs on the node, its `topologyKeys` (for example `topology.kubernetes.io/zone`), and `allocatable.count`. The count is the maximum number of volumes from that driver that one node can attach. AWS EBS and GCP PD cap attachments per instance type at 16, 28 or 128. Too many small PVCs on a node make the scheduler block new pods with `exceed max volume count`.
</details>
