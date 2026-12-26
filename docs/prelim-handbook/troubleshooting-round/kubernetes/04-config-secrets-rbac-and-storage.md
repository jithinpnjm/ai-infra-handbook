---
id: "tr-k8s-04"
title: "ConfigMaps, Secrets, RBAC and storage"
sidebar_label: "4. Config, RBAC, storage"
sidebar_position: 4
description: "ConfigMaps and Secrets, ServiceAccounts and RBAC, volumes, PersistentVolumes, StorageClasses and CSI, with console troubleshooting cases."
---

# ConfigMaps, Secrets, RBAC and storage

Most pods need three things from the cluster besides their image: settings, credentials and disks. This chapter covers how each one reaches the pod, who is allowed to read or change it, and what goes wrong when it does not arrive. A pod that will not start because a Secret is missing, a request that returns `forbidden`, and a claim that stays `Pending` are three of the most common calls on an on-call shift. Each part starts with plain definitions, then the theory, then the depth that an interview round asks for.

## 5.16 Configuration, secrets and RBAC

### Basics before you start

In simple words, configuration is the set of settings an app reads when it starts, such as a log level, a file path or a batch size. A secret is a setting that must stay private, such as a password or an API token. Kubernetes keeps both as objects inside the cluster, so you can change a setting without rebuilding the container image.

Access control answers one question: which identity may do which action to which kind of object. Kubernetes calls this RBAC, which stands for role-based access control. A ServiceAccount is an identity that a pod uses to call the API. A token is a signed text string that proves an identity. A certificate does the same job for a human or a machine.

A few more terms come up in this part.

- **ConfigMap.** A named set of plain key-value settings stored in the cluster.
- **Secret.** A named set of private values stored in the cluster. Its values are written in base64, which is an encoding and not encryption.
- **Base64.** A way to write bytes as letters and digits. Anyone can decode it, so it hides nothing.
- **Environment variable.** A named value that a process receives when it starts. A running process does not see later changes to it.
- **Mounted volume.** A folder inside the container that holds one file for each key. The kubelet can refresh these files while the pod runs.
- **Role and ClusterRole.** A list of allowed verbs on resources. A Role works inside one namespace. A ClusterRole works across the whole cluster.
- **Binding.** The link that gives a Role or ClusterRole to a user, a group or a ServiceAccount.
- **Verb.** The action: `get`, `list`, `watch`, `create`, `update`, `patch` or `delete`.
- **Admission.** The step after authentication and authorization, where the API server checks or changes a new object before saving it.
- **securityContext.** The pod or container settings for user ID, privilege and filesystem rules.

A tiny example makes the difference clear. A trainer pod reads `HF_TOKEN` from a Secret. The kubelet delivers that value without asking RBAC anything, so the pod works. A CI job that runs `kubectl get secret hf-token` gets `forbidden`, because RBAC controls API calls made by people and workloads, not the kubelet's delivery of a Secret to a pod.

### 1. ConfigMaps

![ConfigMaps and Secrets in a pod](/img/tr/k8s-04/01-configmaps-secrets.jpg)

*Figure 5.16.1. ConfigMaps and Secrets as env vars or volumes, live updates, base64 is not encryption, and the common errors.*

#### Basics before you start

In simple words, a ConfigMap is a box of plain settings that you keep in the cluster. A pod can read the box as environment variables, or as files in a folder. You can change a setting without building a new image.

- **Key.** The name of one setting inside the ConfigMap, such as `LOG_LEVEL`.
- **Environment variable.** A value read once, when the container starts.
- **Volume mount.** A folder with one file per key, which the kubelet can refresh.

A tiny example: `LOG_LEVEL=info` is a key with a value. A pod that reads it as an environment variable keeps `info` until it restarts, even after you change the ConfigMap to `debug`.

A ConfigMap holds non-confidential configuration as key-value pairs. Use `data` for UTF-8 text and `binaryData` for bytes; the total size limit is about 1 MiB, which is the etcd object limit. Create one from literals, files or directories:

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

Put the pieces together. A Secret moves from an external store (Vault or a cloud secret manager) through a controller into a pod's tmpfs volume. RBAC decides who can read the objects: a subject (user, group or ServiceAccount) reaches a Role through a binding. A RoleBinding stays inside one namespace, and a ClusterRoleBinding covers the whole cluster.

For any config or credential change, ask two questions: what has to restart, and who triggers the restart?

### 2. Secrets

#### Basics before you start

In simple words, a Secret is a ConfigMap for private values, such as passwords and tokens. It is stored in the cluster and given to pods in much the same way. Its values are written in base64, which is a way to write bytes as text. Anyone can decode base64, so the encoding hides nothing. Protection comes from RBAC, encryption at rest and careful delivery.

A tiny example: `printf 'hf_xxx' | base64` prints text that looks random, and `base64 -d` turns it back into the token at once.

A Secret looks like a ConfigMap, but the cluster treats it differently. `data` holds base64 values, and `stringData` accepts write-only plain text. Mounted Secrets sit in tmpfs on the node, so they are never written to disk. RBAC restricts the separate `secrets` resource, and Secrets are eligible for encryption at rest. Types include `Opaque`, `kubernetes.io/tls` (`tls.crt` and `tls.key`), `kubernetes.io/dockerconfigjson` (image pulls), `kubernetes.io/basic-auth`, `kubernetes.io/ssh-auth`, `kubernetes.io/service-account-token` (legacy) and `bootstrap.kubernetes.io/token`. The type tells tools which keys to expect. `Opaque` has no required keys.

Secrets are not encrypted by default. Base64 is an encoding, not protection. Anyone with `get` or `list` on secrets can read them, and so can anyone who can `exec` into a pod that mounts them, reach etcd or an etcd backup, or use `nodes/proxy`. Security rests on five layers:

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

The third model is **client API consumption**: the app fetches Secrets from the kube-apiserver itself, for example with Spring Cloud Kubernetes. It is not a core feature, and *Production Kubernetes* discourages it, for three reasons.

- Each app needs its own ServiceAccount with RBAC.
- It adds an API connection and a watch per app.
- It is no longer portable to a VM.

When the kubelet delivers Secrets, no ServiceAccount is needed, and the `default` ServiceAccount can be disabled. The kubelet is the courier, and the app just opens the door.

### 3. RBAC

![RBAC: who can do what](/img/tr/k8s-04/02-rbac.jpg)

*Figure 5.16.2. Subjects, Roles, bindings, scope, kubectl auth can-i and the 403 debugging steps.*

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

Subjects are a `User`, `Group` or `ServiceAccount`. A rule is built from these parts:

- **`apiGroups`, `resources`, `verbs`:** the required part of every rule. Resources include subresources such as `pods/exec`, `pods/log`, `pods/eviction`, `nodes/proxy` and `deployments/scale`.
- **`resourceNames`, `nonResourceURLs`:** optional narrowing, to specific objects or to URLs such as `/healthz`.
- **Verbs:** `get`, `list`, `watch`, `create`, `update`, `patch`, `delete` and `deletecollection`. The special verbs are `impersonate`, `bind`, `escalate`, `approve`, `sign` and `use`.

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

### 4. Failure modes and troubleshooting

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

### 5. Common mistakes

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

### Checkpoint questions (8)

<details>
<summary>1. Compare what happens when you update a `ConfigMap` or `Secret` consumed via (a) `env`/`envFrom`, (b) a directory `volumeMount`, (c) a `subPath` `volumeMount`.</summary>

1. **`env`/`envFrom`:** injected only at container creation. It is never updated while the container runs, so the pod needs a rollout or restart.
2. **Directory `volumeMount`:** the kubelet syncs within about 60 to 120 seconds, with an atomic symlink swap of `..data`, and updates the files in place without a restart.
3. **`subPath` mount:** bind-mounts the original file, so it never receives updates.
</details>

<details>
<summary>2. Why is a default `Secret` no more confidential in `etcd` than a `ConfigMap`, and what five controls actually protect Secrets?</summary>

`Secret.data` is just base64 (`echo "..." | base64 -d`), and it is persisted in `etcd` as cleartext. The real protection is:
1. Encryption at rest with `EncryptionConfiguration` and a KMS v2 provider.
2. Least-privilege RBAC. Never give `view` roles or monitoring roles cluster-wide `get`, `list` or `watch` on `secrets`, because `list` and `watch` return full payloads.
3. Read-only file mounts (`defaultMode: 0400`, tmpfs) rather than env vars, which leak into `/proc/<pid>/environ`, crash dumps and child processes.
4. External secret stores (`ESO`, `Secrets Store CSI Driver`, `Vault Agent Injector`), so plaintext never enters Git.
5. Keyless, short-lived identities (Workload Identity, projected tokens) where the target supports OIDC or IAM.
</details>

<details>
<summary>3. How did `ServiceAccount` tokens change in Kubernetes 1.22 and 1.24?</summary>

- **Legacy (before 1.22; auto-creation removed in 1.24):** a `kubernetes.io/service-account-token` Secret with a static JWT. It had no expiry (`exp` omitted) and no audience restriction, and it was stored permanently in `etcd`. If it leaked, it stayed valid until the Secret was deleted.
- **Bound tokens (default since 1.22, `TokenRequest` API plus a `projected` volume):** a short-lived JWT, about 1 hour, mounted at `/var/run/secrets/kubernetes.io/serviceaccount/token`. The kubelet rotates it at 80% of its lifetime. It is audience-bound, and the pod's `name` and `uid` are in its claims. It is never stored in `etcd`, and it becomes invalid once the pod is deleted or its time runs out.
</details>

<details>
<summary>4. Explain the four RBAC object types and what happens when a `RoleBinding` references a `ClusterRole`.</summary>

- **`Role`:** rules within one namespace.
- **`ClusterRole`:** rules on cluster-scoped resources (`nodes`, `persistentvolumes`, CRDs), non-resource URLs (`/healthz`, `/metrics`), or namespaced rules that can be reused.
- **`ClusterRoleBinding`:** binds a `ClusterRole` to subjects across every namespace.
- **`RoleBinding` to `ClusterRole`:** a reuse pattern. A `RoleBinding` in `team-a` that binds `edit`, `admin` or a reusable `trainer-runner` ClusterRole grants those permissions only inside `team-a`. This avoids duplicate `Role` definitions across 50 namespaces.
</details>

<details>
<summary>5. Why is `create` on `pods` practically equivalent to `get` on every `Secret` and `ServiceAccount` token in that namespace?</summary>

Even with no permissions on `secrets`, an engineer who can create Pods in `team-a` can mount any Secret there as a volume. They can also set `serviceAccountName: privileged-sa`, then print the value to `stdout` (`kubectl logs`) or send it over the network. Treat `create` on `pods` and other workloads as full read access to every secret and ServiceAccount in the namespace. Restrict arbitrary Pod creation where sensitive operator credentials live.
</details>

<details>
<summary>6. How do you test RBAC for a subresource or another ServiceAccount with `kubectl auth can-i`, and what does `kubectl auth reconcile` do?</summary>

- `kubectl auth can-i get pods --subresource=logs -n team-a --as=system:serviceaccount:team-a:trainer`
- `kubectl auth can-i create pods --subresource=exec -n team-a --as=jane@example.com`
- `kubectl auth reconcile -f rbac-roles.yaml --dry-run=client` safely synchronizes `Role`, `ClusterRole`, `RoleBinding` and `ClusterRoleBinding` objects declaratively from Git.
</details>

<details>
<summary>7. How do you trigger an automatic rolling restart of a `Deployment` whenever its mounted `ConfigMap` or `Secret` changes in GitOps?</summary>

1. **Kustomize `configMapGenerator` or `secretGenerator`:** appends a content hash to the name (`trainer-config-8g2m9k4f`) and rewrites the Deployment references. Any change makes a new ConfigMap and a rolling update.
2. **Helm checksum annotation on the Pod template:** `annotations: { checksum/config: {{ include (print $.Template.BasePath "/configmap.yaml") . | sha256sum }} }`
3. **Stakater `Reloader`:** watches `reloader.stakater.com/auto: "true"` on Deployments and rolls them when a referenced ConfigMap or Secret changes.
</details>

<details>
<summary>8. How do RBAC and Admission Policy (`Pod Security Admission`, `Kyverno`, `ValidatingAdmissionPolicy`) complement each other?</summary>

- **RBAC** checks only the request envelope: identity, verb `create`, resource `pods` and namespace. It cannot see the YAML body, so it cannot stop `privileged: true`, `hostNetwork: true` or `hostPath: /`.
- **Admission control** inspects the object's `spec` after RBAC passes. It rejects privileged pods, `hostPath`, unauthorized registries and excessive GPUs. Both are mandatory in a multi-tenant AI cluster.
</details>

## 5.17 Storage internals: volumes, PV and PVC, CSI and mounts

### Basics before you start

In simple words, a volume is a folder that a pod can see. Storage in Kubernetes answers one question: where does the data live after a container restarts, after a pod is deleted, and after a node dies? The answer depends on the kind of volume.

A few terms come up in this part.

- **PersistentVolume (PV).** A piece of real storage that the cluster knows about, such as a cloud disk, a file share or a local NVMe disk.
- **PersistentVolumeClaim (PVC).** A request from an app for storage of a given size and access type. The pod refers to the claim, not to the disk.
- **StorageClass.** A recipe that tells the cluster how to create new storage when a claim needs it, including the driver and the disk type.
- **CSI driver.** The plug-in that talks to the real storage system. The Container Storage Interface (CSI) is the standard that drivers follow.
- **Dynamic provisioning.** The cluster creates the PV automatically when a PVC asks for it.
- **Access mode.** How many nodes may mount the volume at once, and whether they may write.
- **Reclaim policy.** What happens to the PV and its data after the claim is deleted.
- **Attach.** The step that connects a disk to a node.
- **Mount.** The step that makes the disk's file system visible in a folder on the node, and then in the pod.
- **Snapshot.** A point-in-time copy of a volume, used for backup or for creating a new volume.

A tiny example: a PVC asks for 100 GiB in the class `fast-nvme` with access mode `ReadWriteOnce`. The CSI driver creates a disk. The disk is attached to the node that runs the pod, formatted if it is new and mounted. The pod then sees the disk as `/ckpt`.

### 1. Volume types at a glance

#### Basics before you start

In simple words, a pod can use several kinds of volume. Some volumes die with the pod, some die with the node, and only a claim outlives both. Choose the type by asking how long the data must live.

A tiny example: a scratch cache in `emptyDir` is fine to lose. A training checkpoint on `emptyDir` is not, because the pod can move to another node and the data is gone.

The volume type decides how long a pod's data lasts. Pick the wrong one and the data disappears when the pod moves.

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

### 2. PersistentVolumes, Claims and StorageClasses

![PVC to PV binding](/img/tr/k8s-04/03-pvc-binding.jpg)

*Figure 5.17.1. How a claim binds to a volume: StorageClass, CSI provisioning, access modes, reclaim policy and why a PVC stays Pending.*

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

### 3. The CSI architecture

#### Basics before you start

In simple words, a CSI driver is the plug-in that lets a storage system work with Kubernetes. A controller part runs once for the cluster and talks to the storage backend. A node part runs on every node and mounts the disk for the pod. Sidecar containers translate Kubernetes objects into driver calls.

A tiny example: when a pod needs a cloud disk, the controller part creates or attaches the disk, and the node part formats it and mounts it for that pod.

The Container Storage Interface (CSI) is a gRPC specification between an orchestrator and a storage driver. Kubernetes wraps the driver in sidecar containers, so a driver author implements only the CSI services. The sidecars do the Kubernetes wiring: they take requests from API objects and pass them to the driver, which needs no knowledge of Kubernetes objects.

- **Controller service:** runs as a Deployment on any node. It creates, deletes, attaches and snapshots volumes.
- **Node service:** runs as a DaemonSet on every node. It stages and mounts the volume for the pod.

To trace a failed volume, follow the chain in order (claim, provisioner, attach, stage, mount) until you find where it stops. The troubleshooting table below is arranged by those stages.

### 4. Operations and failure modes

![Volume problems: what to check](/img/tr/k8s-04/04-volume-problems.jpg)

*Figure 5.17.2. Volume troubleshooting tree: PVC Pending, FailedAttachVolume, FailedMount, Multi-Attach and full volumes.*

#### Basics before you start

In simple words, operating storage means watching how full each volume is, knowing which step failed when a claim is stuck, and fixing the cause without losing data. Watch both bytes and inodes. An inode is the record that tracks one file. A volume can run out of inodes while bytes remain free.

A tiny example: a volume with 40% of its bytes free returns `No space left on device`, because millions of small files used up every inode.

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


### 5. Common mistakes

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

### Checkpoint questions (8)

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
<summary>6. What causes `Multi-Attach error ... already exclusively attached to one node`, and how do you resolve it?</summary>

A pod mounting an `RWO` block volume on `node-a` is rescheduled to `node-b` after `node-a` crashes or loses its network. The kubelet on `node-a` is unreachable, so nothing confirms that the old container unmounted. The `VolumeAttachment` for `node-a` stays in place, which prevents two nodes from writing one `ext4` or `xfs` device.

Resolve it by either waiting for the attach/detach controller's 6-minute `maxWaitForUnmountDuration` (force-detach), or by fencing or powering off `node-a` through the BMC or cloud API and applying the `node.kubernetes.io/out-of-service=nodeshutdown:NoExecute` taint. The volume then detaches at once and attaches to `node-b`.
</details>

<details>
<summary>7. Why can a Pod write fail with `No space left on device` when `df -h` shows 40% free on the PVC?</summary>

The cause is inode exhaustion, which `df -i` shows as `IUse% = 100%`. `ext4` fixes its inode count at format time. A preprocessing job that writes 20 million tiny 4 KB files uses every inode, while 40% of the bytes are still free.

Fixes: pack datasets into large sequential shards (`.tar` for WebDataset, `.parquet`, `.mds` or `.tfrecord`), format large volumes with `xfs`, which has dynamic inodes, and alert when `kubelet_volume_stats_inodes_used / kubelet_volume_stats_inodes` is above 0.8.
</details>

<details>
<summary>8. What does `CSINode` tell you when a Pod fails to schedule with `0/10 nodes are available: 10 node(s) exceed max volume count`?</summary>

Each CSI node plugin registers in the node's `CSINode` object, under `spec.drivers[]`. That shows whether the driver runs on the node, its `topologyKeys` (for example `topology.kubernetes.io/zone`), and `allocatable.count`. The count is the maximum number of volumes from that driver that one node can attach. AWS EBS and GCP PD cap attachments per instance type at 16, 28 or 128. Too many small PVCs on a node make the scheduler block new pods with `exceed max volume count`.
</details>
