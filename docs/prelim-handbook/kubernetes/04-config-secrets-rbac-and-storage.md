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

Suppose a training job needs a log level and a hyperparameter file. Those settings are not confidential, so they belong in a ConfigMap rather than a Secret. A ConfigMap holds non-confidential configuration as key-value pairs. Use `data` for UTF-8 text and `binaryData` for bytes. The total size is up to ~1 MiB, which is the etcd and object limit. Think of a ConfigMap as a sticky note on the fridge. Anyone in the house can read it, and nobody expects it to hold a password. You can create one from literals, files or directories:

```bash
kubectl create configmap trainer-config --from-literal=LOG_LEVEL=info --from-file=hparams.yaml
kubectl create configmap nccl-env --from-env-file=nccl.env
```

The pod spec below shows three ways to consume a ConfigMap. `envFrom` loads every key as an environment variable, `env` picks out a single key, and `volumeMounts` places the files into the container.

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

Read the spec as three separate doors into the same ConfigMap. The `envFrom` block opens the whole `nccl-env` ConfigMap at once, so every key becomes an environment variable for the NCCL library. The `env` block is more precise. It takes one key, `LOG_LEVEL`, from `trainer-config`, and it sets `optional: true` so that a missing key is handled gently instead of stopping the start. The `volumeMounts` block is the third door. It places `hparams.yaml` under `/etc/trainer`, read-only, so the trainer can read its hyperparameters but cannot change them. The `defaultMode: 0444` line sets the file permissions for every file in the volume, and the `mode: 0444` on the item does the same for that one file.

Choosing among the three doors comes down to what the program expects. A library that reads environment variables wants `envFrom` or `env`. A program that reads a YAML file from disk wants a volume.

Each consumption method behaves differently when the ConfigMap changes, and that matters for config reloads. Environment variables are resolved when the container starts. Updating the ConfigMap does not change running processes. Names must be valid env var names, and keys with dots or dashes cannot be used with `envFrom` without remapping.

Here is what that means in practice. Suppose you change `LOG_LEVEL` from `info` to `debug` while a training run is halfway through. The ConfigMap now says `debug`, but the trainer keeps logging at `info`. The process started earlier still holds the old value in its environment, and the only way to pick up the new value is to start a new container. Keep that timing in mind before you blame Kubernetes for a change that never arrived.

Volume mounts update eventually. The kubelet sync period and cache TTL mean a change typically arrives within about 1 to 2 minutes. The update happens through an atomic symlink swap of the `..data` directory. `subPath` mounts never receive updates. Your application must re-read the files, or be signalled, to pick up a change. Config reloaders automate the restart: a sidecar, `reloader`, or `kubectl rollout restart` triggered by a hash annotation. A common GitOps pattern puts a hash of the ConfigMap into the pod template annotations. Helm uses `checksum/config` for this, and Kustomize uses hashed names from `configMapGenerator`. A config change then rolls the Deployment.

Pick the pattern that fits who should own the restart. A reloader is convenient when you want a change to take effect without a new deployment. A hash annotation is often the better choice when you want every config change to appear in Git history as a rollout, because a rollout is visible and easy to reverse. Many teams prefer that trade for training configs, since a change to a learning rate deserves the same review as a change to the code.

Setting `immutable: true` makes a ConfigMap or Secret unchangeable. That protects you from accidental edits. It also reduces API server load, because kubelets stop watching the object, and that matters at scale. To change an immutable object, create a new name and roll the pods onto it.

Here is a short walkthrough. Suppose `trainer-config` is immutable and you need to change `LOG_LEVEL` from `info` to `debug`. You create `trainer-config-v2` with the new value, point the Deployment at it, and let the rollout replace the old pods. The old ConfigMap stays in place until you delete it, so a rollback is a one-line change back to the old name.

Keep ConfigMaps small. Do not store datasets, models or large JSON blobs in them. Per-job generated configs should stay small too, because thousands of per-pod ConfigMaps create etcd and watch load. For binary content, use `binaryData`. For multi-line text, use `|` block scalars.

Think of the size limit as a rule about what belongs in the cluster at all. Every ConfigMap is stored in etcd, copied to every node that uses it and watched by the control plane. A large file multiplies that cost each time it is used. A model file that runs to many gigabytes belongs on storage built for that job, and the ConfigMap should only point to it.

The downward API, through `fieldRef` and `resourceFieldRef`, exposes pod metadata and resource limits to the container. The pod name, namespace, IP, node name, labels, and CPU and memory limits can arrive as env vars or files. That helps when you derive a rank or ID, or size workers for NUMA. For example, a distributed trainer might build its worker name from the pod name, then read its rank from a label that you set in the pod template. The app never calls the API server. It reads a value the kubelet already knows, so the app stays simple.

Three details from *Kubernetes: Up and Running* Chapter 13 come up often. The first is the key naming rule. A key may begin with an optional dot (`.`). It then needs a letter or digit (`[a-zA-Z0-9]`), followed by any mix of letters, digits, dots (`.`), dashes (`-`) and underscores (`_`). A key cannot contain consecutive `..` or spaces. So `.auth_token`, `Key.pem` and `config_file` are valid, while `Token..properties`, `auth file.json` and `_password.txt` are invalid. The `validate_configmap_or_secret_key()` function in `code/part05/rbac_secrets_validator.py` models this rule.

Read the examples slowly, because each one teaches a different part of the rule. The leading dot is allowed, so `.auth_token` passes. Underscores are allowed inside a key, so `config_file` passes. A key that starts with an underscore, such as `_password.txt`, fails, and so does a key with a double dot. The rule is easy to break with a file name copied from a laptop, such as `auth file.json` with a space in it. Check the key before you apply the object, rather than finding out from a pod that will not start.

The second detail is variable substitution. Kubernetes expands `$(ENV_VAR_NAME)` inside `command` and `args`. It uses the environment variables you defined earlier in `spec.containers[].env`. For example, `command: ["/kuard", "$(EXTRA_PARAM)"]` substitutes the value of `EXTRA_PARAM`.

Think of `$(VAR_NAME)` as a fill-in-the-blank that Kubernetes completes before the container starts. Kubernetes does the substitution itself, using the `$(...)` form, not the shell's `$VAR` form. That difference trips people up often, so check which one your field expects.

The third detail is how to update a file-backed ConfigMap or Secret without `kubectl edit`. Pipe a client-side dry run into `kubectl replace`:

`kubectl create configmap my-config --from-file=my-config.txt --dry-run=client -o yaml | kubectl replace -f -`

Read that pipeline from left to right. The first command builds the ConfigMap in memory and prints it as YAML, and the `--dry-run=client` flag keeps the cluster unchanged while it does so. The second command reads that YAML and replaces the stored object. The pipe is what turns a file change into a one-step update, instead of a manual edit that someone might get wrong.

The diagram below ties these pieces together. A Secret moves from an external store into a pod's tmpfs volume, while RBAC decides who can read the objects. Trace the top half first. The value starts in Vault or a cloud secret manager, a controller delivers it into the pod as a file in memory, and the application reads that file. The bottom half is about access. A subject, such as a user, a group or a ServiceAccount, reaches a Role through a binding. A RoleBinding keeps the grant inside one namespace, while a ClusterRoleBinding covers the whole cluster.

For a config change to reach running pods, pick a rollout pattern now and wire the hash into the pod template. Keep that choice in mind for the rest of the chapter. Whenever a section talks about rotating a credential or changing a setting, ask the same two questions: what has to restart, and who triggers the restart.

### 2. Secrets

A data scientist pastes a Hugging Face token into a ConfigMap to get a job running, and the job works. Weeks later, a colleague with read access to the namespace runs `kubectl get configmap -o yaml` and copies the token into a chat message. Nothing was hacked. The token was simply stored in the wrong kind of object. That is the situation a Secret exists to prevent.

A Secret looks much like a ConfigMap. Its `data` field holds base64-encoded values, and `stringData` accepts write-only plain text. Kubernetes treats it differently, though. When a Secret is mounted, it sits in tmpfs on the node, and the kubelet does not write it to disk. RBAC restricts it through its own `secrets` resource, and it is eligible for encryption at rest. The types are `Opaque`, `kubernetes.io/tls` (which uses `tls.crt` and `tls.key`), `kubernetes.io/dockerconfigjson` for image pulls, `kubernetes.io/basic-auth`, `kubernetes.io/ssh-auth`, `kubernetes.io/service-account-token` (the legacy type) and `bootstrap.kubernetes.io/token`.

Pick the type that matches the job, because the type tells Kubernetes and other tools which keys to expect. A `kubernetes.io/tls` Secret always carries `tls.crt` and `tls.key`, so a component that handles HTTPS knows where to look. An `Opaque` Secret has no required keys, which is why it is the usual choice for a database password or an API token that you name yourself.

Secrets are not encrypted by default. Base64 is an encoding, not protection. Anyone with `get` or `list` on secrets can read them. So can someone who runs `exec` into a pod that mounts them, someone who reads etcd or an etcd backup, or someone with `nodes/proxy`. Think of base64 as a different font for the same letters. Anyone who can see the text can read it once they know the font. That is why the security model rests on five layers rather than one switch.

1. RBAC with tight `secrets` permissions. Avoid `list` and `watch` on all secrets, because listing reveals contents. Avoid wildcards too.
2. Encryption at rest in etcd. Configure the API server `EncryptionConfiguration` with a **KMS v2** provider, such as a cloud KMS or Vault transit, for envelope encryption. `aescbc` or `secretbox` with local keys is weaker, because the key sits on disk on the control plane. Rotate keys, then re-encrypt existing secrets with `kubectl get secrets -A -o json | kubectl replace -f -`. To verify, run `etcdctl get /registry/secrets/ns/name`. The output should show the `k8s:enc:kms:v2:` prefix.

Think of the encryption key as the lock on a safe-deposit box, and key rotation as changing that lock. You must keep the old key around long enough to open the boxes that were locked with it, or you lock yourself out of your own data. Checkpoint 5 at the end of this chapter walks through the safe order as a procedure.
3. Transport and node protection. TLS protects traffic between components. Secrets go only to nodes that run pods needing them, under the Node authorizer. They are mounted on tmpfs, and nodes sit inside the trust boundary.
4. Minimising exposure. Prefer files over env vars. Env vars show up in `/proc/<pid>/environ`, crash dumps, child processes, logs and runtime inspect output. Set `defaultMode: 0400` and `readOnly: true`, use `fsGroup`, avoid logging, and set `automountServiceAccountToken: false` where the workload does not need it.

Picture a crash. A framework prints its whole environment into the crash report, and the token ends up in a file that many people can open. A file path in a crash report shows only where the secret lives, not what it says. That is why the rule is to prefer files over environment variables.
5. Short-lived credentials instead of long-lived ones. Workload identity, projected tokens and dynamic secrets from Vault all fit here. A short-lived credential is a key that stops working on its own. Even if someone copies it, the window for misuse closes on its own schedule. That shift is worth more than careful storage alone, because a long-lived password stays useful to whoever copies it.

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

Suppose a workload needs its database login. The Secret API is one of the most used APIs in Kubernetes. You can create Secret objects in many ways, but workloads read them through one consistent API. Secrets look much like ConfigMaps, and workloads consume them the same way, through environment variables or volumes. Here is a Secret with base64 data:

```
apiVersion: v1
kind: Secret
metadata:
name: mysecret
type: Opaque
data:
dbuser: aGVwdGlvCg==
dbkey: YmVhcmNhbm9lCg==
```

The `data` field holds base64 encoded values, and every Kubernetes Secret stores its data this way. If you want to submit plain strings, use the `stringData` field instead:

```
apiVersion: v1
kind: Secret
metadata:
name: mysecret
type: Opaque
stringData:
dbuser: heptio
dbkey: bearcanoe
```

The API server encodes `stringData` when it applies the object to etcd. Many people assume this encoding protects Secrets, but it does not. Secret data can hold strange characters or binary data, and base64 makes sure that data is stored correctly. Protection comes from RBAC instead, so the verbs matter. These three verbs decide what a caller can do with Secrets:

- `get`: retrieve the data of a known Secret by its name.
- `list`: get a list of all Secrets and their data.
- `watch`: watch for any Secret change or any change to Secret data.

Read the three verbs as three different kinds of trust. `get` asks for one secret by name, so the caller must already know what it wants. `list` returns the secrets in the namespace, so it exposes many names and values at once. `watch` streams changes, so a caller holding it sees each new value as it arrives, not only the value that exists today.

Small RBAC mistakes can expose a lot. Granting `list` exposes every Secret in a Namespace. A ClusterRoleBinding used by accident can expose the whole cluster. In many cases, users do not need any of these verbs at all. A simple test helps. Ask whether the person needs to read the password, or only needs the application to receive it. Most people only need the second, and the kubelet already handles that path. A user's RBAC does not decide which Secrets a workload can use, though. The kubelet handles that part. As long as a Pod references a valid Secret, the kubelet makes it available through the method you choose.

Secrets are Namespace scoped. Without copying a Secret into other Namespaces, a Pod can reference only Secrets in its own Namespace. That also means any Pod in a Namespace can reach any Secret there. Think carefully about how you share Namespaces among workloads. Consider a shared namespace with two teams. If a Pod from team B names a secret that belongs to team A, the reference fails, because the Pod cannot see the other team's secrets. If an engineer on team B holds `get` on secrets in that namespace, though, that engineer can read the secret through the API without starting any Pod. Namespace boundaries only work when the RBAC behind them is also tight. Admission control can add checks on top of this model, which is a topic for a later chapter.

#### Consumption models: environment variables, volumes, and the client API

Workloads can consume a Secret in three ways. The right choice may depend on what the application expects, and each choice comes with trade-offs.

Environment variables are the first option. A workload can inject Secret data into them. The YAML names an environment variable and points to a key in a Secret. This helps workloads that already expect an environment variable, because the application code may not need to change. Here is a Pod that does this:

```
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

In that example, the application sees the variable `USER`. `mysecret` is the Secret object, and `dbuser` is the key inside it that gets injected into `USER`.

Environment variables have a downside: they cannot hot reload. A change to a Secret does not reach the Pod until the Pod is re-created. That can happen through manual action or through a system event, such as a reschedule. Some people also consider environment variables less secure than volume mounts. That point is debatable, but the leak paths are real. Process and container runtime inspection can show environment variables in plain text. Some frameworks, libraries and languages dump environment variables into logs in debug or crash modes. Weigh these risks before you use environment variables. A quick way to decide is to ask who owns the code. If the program is a library that insists on environment variables, use them and set strict rules about logging. If you control the code, read the file instead. Reading the file also gives you an easy way to rotate, because the application can re-read it when the value changes.

Volumes are the second option. The Pod spec defines a volume that references the Secret, and the container mounts that volume with a `volumeMount`:

```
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

The `volumes` entry is the Pod-level volume, and its name must match the mount. The `volumeMounts` entry places that volume into the container filesystem at `mountPath`. With this Pod, the Secret data appears under `/etc/credentials`, and each key and value pair gets its own file:

```
root@nginx:/# cat /etc/credentials/db
dbkey dbuser
```

Volumes have the biggest advantage in updates. When the Secret changes, the kubelet reloads it, and the container filesystem shows the new value without a Pod restart. On Linux, the kubelet uses tmpfs, which keeps Secret data in memory only. You can confirm this on the Linux host through the mount table:

```
# grep 'secret/creds' secret/creds
tmpfs
/var/lib/kubelet/pods/
e98df9fe-a970-416b-9ddf-bcaff15dff87/volumes/
kubernetes.io~secret/creds tmpfs rw,relatime 0 0
```

Read the mount line the way you would read a receipt. The filesystem type is `tmpfs`, and the mount point is the secret's own folder inside the pod's directory under `/var/lib/kubelet`. Because tmpfs lives in memory, the files disappear when the mount is removed, which happens when the Pod leaves the node.

When the `nginx` Pod leaves this host, the mount goes away with it. Keep Secret data small, which makes credentials and keys the right fit. Do not use a Secret as a pseudo database. On the application side, watching the directory or file and re-injecting the values is enough. The application never needs to talk to the API server, and teams have seen this pattern work well in many workloads.

The last model is client API consumption, and it is not a core Kubernetes feature. The application talks to the kube-apiserver to fetch Secrets itself. Frameworks and libraries can make this easier. For Java, Spring Cloud Kubernetes connects Spring's PropertySource type to Kubernetes, so the application can read Secrets and ConfigMaps.

Be careful with this approach. *Production Kubernetes* generally discourages it. Even for ConfigMaps, it is less than ideal to have each application talk to the API server. We prefer applications that do not need to know where they run. An app that can run on a VM should also run on Kubernetes or another container service. Most languages already read environment variables and files, and the kubelet can deliver Secret data through those channels. Direct access adds another connection and another watch on the API server. Each workload then needs its own ServiceAccount with RBAC to read its Secrets. When the kubelet delivers Secrets, no ServiceAccount is needed, and the `default` ServiceAccount can and should be disabled altogether.

Think of the difference as a courier. In one model, the courier brings the package to your door, and you never leave the house. In the other, you drive to the warehouse yourself, show your ID, and carry the package home. The second model works, but every trip adds risk and a second place to check your identity. The kubelet is the courier, and the application should only open the door.

#### Injecting workload metadata with the Downward API

Some workloads need to know facts about themselves. They may need their Namespace, their labels, or their resource limits. The Downward API provides those facts without the app having to talk to Kubernetes. As with ConfigMaps and Secrets, you can deliver the values as environment variables or as files.

This Pod receives its memory limit in the `MEM_LIMIT` environment variable:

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

The app reads `MEM_LIMIT` like any other setting. It can then size its heap or worker pool to fit inside the container. The Downward API keeps the application free of Kubernetes calls while still letting it see facts that only the platform knows.

### 3. Projected volumes and ServiceAccount tokens

![Projected volumes, ServiceAccount tokens and RBAC](/img/linux-prelims/78b-k8s-rbac.jpg)

*Figure: ServiceAccount tokens, Roles, bindings and access checks.*

A pod often needs a token, a CA bundle and its own labels at the same time. A projected volume gathers those in one directory. A projected volume combines several sources in one directory. The sources are `secret`, `configMap`, `downwardAPI`, `serviceAccountToken`, and `clusterTrustBundle`, which holds CA bundles. The example below combines three of them.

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

Notice the `serviceAccountToken` source. Its token is valid only for the `vault` audience. `expirationSeconds: 3600` means the kubelet refreshes the token before it expires.

The three sources each do a different job. The token proves who the pod is. The CA bundle lets the pod trust the server it talks to. The labels describe the pod itself. All three land in one directory, so the application reads everything from one place and does not need to know which source a file came from.

#### ServiceAccounts

Every namespace has a `default` ServiceAccount, and pods use it unless `serviceAccountName` is set. Since 1.22+, pods receive a bound ServiceAccount token. The token is a JWT signed by the API server, and it is audience-bound to the API server. It is time-limited, with a default of about 1 h, and it is refreshed automatically. It is also bound to the pod, node and Secret object, and it becomes invalid when the pod is deleted. The token is mounted at `/var/run/secrets/kubernetes.io/serviceaccount/token` through a projected volume. It replaces legacy token Secrets, which never expired. Those are no longer auto-created since 1.24. Create an explicit `type: kubernetes.io/service-account-token` Secret only when you truly need one. For short-lived tokens, use `kubectl create token <sa> --duration=...` instead. A simple way to tell the two apart is to look at how the token was made. A bound token is created for the pod at start time, and the kubelet refreshes it. A token from `kubectl create token` lasts for the duration you asked for, and then it stops working.

Follow these practices when you set up ServiceAccounts:

- Use one ServiceAccount per workload, with least-privilege RBAC. Never use `default` for anything privileged.
- Set `automountServiceAccountToken: false` on the ServiceAccount or the pod if the workload does not call the API.
- For external systems such as Vault, cloud federation, SPIFFE-like identities or OIDC discovery, use projected tokens with custom audiences instead of passing long-lived keys.

Read the three bullets as one habit. Each workload gets its own identity, it gets no more permission than it needs, and it does not carry a key that someone could copy and reuse elsewhere.

Workload identity federation maps Kubernetes ServiceAccounts to cloud IAM identities without keys. Examples are GKE Workload Identity, EKS IAM Roles for Service Accounts (IRSA), EKS Pod Identity, and Azure Workload Identity. The cluster's OIDC issuer URL is registered with cloud IAM, which trusts tokens for specific `namespace/serviceaccount` subjects. Training pods then reach buckets and registries with short-lived credentials. See 4.22 and 5.34 for more. For bare-metal clusters, expose the cluster's OIDC issuer with `--service-account-issuer` and `--service-account-jwks-uri`, and trust it from Vault, AWS or GCP.

Give each workload its own ServiceAccount, and grant it only the RBAC it needs. Workload identity works like a hotel key card issued at check-in. The cloud provider trusts the cluster's signature, so it can hand the pod a card that expires, and nobody has to store a master key inside the hotel.

### 4. Authentication

A request arrives at the API server from a caller it has never seen before. Before it can decide anything, it needs to know who is asking. Think of authentication as the front desk asking for ID, and authorization as the rules that decide which rooms that ID opens. The API server answers the first question with the methods below. Section 5.5 covers the basics.

Client certificates are one option. The certificate's CN sets the user, and its O field sets the groups. Kubelets use them, and so does the admin kubeconfig from kubeadm. Avoid long-lived admin certificates for humans.

Bearer tokens are another option. These include ServiceAccount JWTs. Static token files are deprecated.

OIDC tokens come from an identity provider such as Dex, Keycloak, Okta or Entra. The `id_token` claims map to a username and groups, through the `--oidc-*` flags or the structured `AuthenticationConfiguration`.

Webhook token authentication hands the check to a cloud IAM authenticator, such as `aws-iam-authenticator` or `gke-gcloud-auth-plugin`. An authenticating proxy relies on front proxy headers, and aggregated APIs use it. Anonymous requests are the last case. Anonymous is the name for a caller that presented no credential. What it can do depends on the RBAC rules you have written for the `system:unauthenticated` group, which is why the warning in section 5 matters.

Humans should authenticate through OIDC SSO with MFA and short-lived tokens. Tools such as `kubelogin`, `kubectl oidc-login` or `kubectl --token` handle that, and the groups from the token map to the groups used by RBAC. Machines use ServiceAccount tokens or federated workload identities. Run `kubectl auth whoami` to see the identity the API server resolved. Run it after any login change. If it shows the identity you expect, the token and the group mapping are working. If it shows an unexpected name, fix that before you start debugging RBAC.

Give humans OIDC login with MFA, and keep machines on ServiceAccount tokens or workload identities.

### 5. RBAC

A new engineer joins team A and needs to read training logs, but must not be able to delete another team's jobs. Writing that rule is what RBAC is for. Each rule answers one question: who can do which verb to which resource, and where. RBAC decides whether a request proceeds. It authorises requests by verbs on resources within namespaces. Four API objects do the work, and the table compares them.

| Object | Scope | Meaning |
|---|---|---|
| `Role` | Namespace | Set of allowed rules in that namespace |
| `ClusterRole` | Cluster | Rules for cluster-scoped resources (nodes, PVs, CRDs), non-resource URLs (`/healthz`, `/metrics`), or reusable across namespaces |
| `RoleBinding` | Namespace | Grants a Role or ClusterRole's permissions to subjects **within that namespace** |
| `ClusterRoleBinding` | Cluster | Grants a ClusterRole's permissions cluster-wide |

A binding's subjects can be a `User`, a `Group` or a `ServiceAccount`. Each rule names `apiGroups`, `resources`, and `verbs`. It can add `resourceNames` to restrict it to specific objects, or `nonResourceURLs`. Resources can include subresources such as `pods/exec`, `pods/log`, `pods/eviction`, `nodes/proxy` and `deployments/scale`. The verbs are `get`, `list`, `watch`, `create`, `update`, `patch`, `delete` and `deletecollection`. The special verbs are `impersonate`, `bind`, `escalate`, `approve`, `sign` and `use`.

Think of a Role as a list of allowed actions, and a RoleBinding as the act of handing that list to someone. The list does nothing until someone holds it. The Role and RoleBinding below show how those parts fit together.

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

Notice that the RoleBinding names an OIDC group and a ServiceAccount from another namespace.

Read the Role rule by rule. The first rule lets the trainer read pods and their logs, which covers debugging a stuck run. The second lets it manage Jobs. The third gives full control over PyTorchJobs, because the verb `*` means every verb. The fourth allows only one named ConfigMap, `trainer-config`, and nothing else. The binding then hands that role to one OIDC group and to a CI ServiceAccount in another namespace. The rule set is short, but its effect is precise, and precision is the goal.

#### Why RBAC matters and how a request is checked

Think of RBAC as the badge reader at each door of a lab. Every request has to show a card, which is authentication. The reader then checks whether that card opens that room for that action, which is authorization. Role-based access control, or RBAC, is a mechanism for restricting both access to and actions on Kubernetes APIs. Its job is to make sure only authorized users get through. It is a critical part of hardening the cluster where you deploy your application. It also prevents unexpected accidents. Picture one person working in the wrong namespace who mistakenly takes down production while believing they are clearing out their test cluster.

Every request to the API passes through two checks. Authentication comes first, and it establishes who is calling. The caller might be a user, a ServiceAccount, or no identity at all. Authorization comes second. It combines the identity, the resource (the HTTP path) and the verb, then decides whether the action may proceed. If the check fails, the caller gets an HTTP 403 error.

A simple way to say it is that RBAC decides who can ask, not what the answer does. A pod that is allowed to run may still run code that reaches further than its author meant, which is why isolation and admission rules sit beside RBAC. RBAC is one layer of defense, not the whole defense. Anyone who can run arbitrary code inside the cluster can effectively gain root on the entire cluster. A correct RBAC setup makes that harder and more expensive. For hostile multitenant workloads, you must also isolate the Pods themselves, usually with hypervisor-isolated containers or a container sandbox.

> **Warning:** By default, the API server installs a ClusterRole that lets `system:unauthenticated` users reach API discovery. On a cluster exposed to the public internet, that is a poor choice, and at least one serious vulnerability has come from it. If your cluster faces a hostile environment, set `--anonymous-auth=false` on the API server.

#### Verbs and HTTP methods

A Role grants a verb on a resource. Verbs match HTTP methods roughly, so you can reason about them from the API calls you already know. The commonly used verbs appear in this lookup table.

| Verb | HTTP method | Meaning |
|---|---|---|
| `create` | `POST` | Create a new resource. |
| `delete` | `DELETE` | Delete an existing resource. |
| `get` | `GET` | Get a resource. |
| `list` | `GET` | List a collection of resources. |
| `patch` | `PATCH` | Modify an existing resource via a partial change. |
| `update` | `PUT` | Modify an existing resource via a complete object. |
| `watch` | `GET` | Watch for streaming updates to a resource. |
| `proxy` | `GET` | Connect to a resource via a streaming WebSocket proxy. |

Notice that `get`, `list` and `watch` all show up as `GET`. The HTTP method alone does not tell you what the caller can see. Start each Role from the smallest verb set the workload needs. A monitoring agent, for example, needs `list` and `watch` on pods to see what is running. It does not need `create`, `update` or `delete`. Writing down only the verbs you need makes a later audit short.

#### Properties

RBAC is additive only. There are no deny rules, so the permissions are the union of all bindings. A user with `edit` cannot be denied one verb, except by removing the binding or by using an admission policy. Think of RBAC bindings as keys on a ring. Adding a key only opens more doors, and no key says "not this door." If you need to take access away, you take a key off the ring.

A binding's `roleRef` cannot be changed. To point a binding at a different role, delete it and create it again.

The default roles are `cluster-admin`, which can do everything, and `admin`, which is a namespace admin including RBAC within the namespace. `edit` reads and writes most objects, but not roles or bindings. It can read secrets and run pods, so in practice it gives access to namespace ServiceAccount tokens. `view` reads most objects but not secrets. System roles include `system:node`, `system:kube-scheduler`, `system:discovery`, `system:public-info-viewer` and `system:basic-user`.

*Kubernetes: Up and Running* (3rd edition, Chapter 14) notes that `kube-apiserver` automatically reconciles built-in `ClusterRole` objects on startup. It overwrites any manual edit, unless you first set the annotation `rbac.authorization.kubernetes.io/autoupdate: "false"` on the `ClusterRole`.

Aggregation works through labels. ClusterRoles with an `aggregationRule` collect rules from other ClusterRoles that carry a matching label, such as `rbac.authorization.k8s.io/aggregate-to-edit: "true"`. CRD authors ship ClusterRoles with those labels to extend `view/edit/admin` with their custom resources, such as Kueue or Argo.

Several built-in groups exist: `system:authenticated`, `system:unauthenticated`, `system:serviceaccounts`, `system:serviceaccounts:<ns>` and `system:masters`. `system:masters` is unrestricted and bypasses RBAC, so avoid it in certificates.

Escalation prevention is the next concern. You cannot create or update a Role or binding that grants permissions you do not hold, unless you have the `escalate` or `bind` verb on roles. The `impersonate` verb lets you act as someone else. A `create` on `pods` is powerful. It implies reading any Secret or ServiceAccount token in that namespace by mounting it, and it can reach node access through hostPath or privileged pods. A `create` on `pods/exec` gives you a shell in pods. `nodes/proxy` gives you kubelet API access, which means exec on any pod on the node. A `get` on `secrets` gives you credentials, and a `create` on `serviceaccounts/token` mints tokens. A practical reading of this list is that creating a Pod in a namespace is close to owning that namespace. You can usually reach whatever that Pod can mount or run as, which is why a grant on `pods` deserves the same review as a grant on `secrets`. Wildcard verbs or resources, and `cluster-admin` bindings to groups such as `system:authenticated`, are never appropriate. Updating `validatingwebhookconfigurations` or `mutatingwebhookconfigurations`, or CRDs, can disrupt the cluster. A `get` or `list` on `secrets` cluster-wide amounts to a cluster compromise.

#### Testing and auditing RBAC

These commands test what an identity can do, and they help reveal bindings that grant too much access.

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

Run these commands before you need them. A `can-i` check on a quiet afternoon is cheap. Finding out that a role is too broad in the middle of an incident is not. Audit logging, covered in 5.5, records `authorization.k8s.io/decision` and the reasons for it. Alert on `create` of ClusterRoleBindings, `exec` into production pods, secret reads by unusual identities, and token creation.

### 7. Failure modes and troubleshooting

Your first sign of trouble is usually a symptom, not a cause. The table maps common symptoms to their likely causes and fixes. Check the symptom column first, because it tells you which command to run next. Read each row as a short diagnosis: the symptom you see, the cause that usually produces it, and the first fix to try. If the cause is not obvious, go back to the symptom and inspect the object it names with `describe` or `auth can-i`.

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
| ServiceAccount token missing | Auto-mount disabled / token Secret not created (≥1.24) | Use projected token; `kubectl create token` |
| Overbroad access discovered | Wildcards, `edit` with secrets, exec rights | Tighten roles, remove bindings, rotate secrets |
| etcd compromised concern | Plaintext secrets in etcd/backups | Enable KMS encryption, rotate secrets, secure backups |

### 9. Common mistakes

Most secret and RBAC incidents are not exotic. Someone copied a convenient setting from an old example, and it stayed in place for months. This list collects the mistakes the chapter has warned about.

- Believing that Secrets are encrypted is a mistake, and so is storing real secrets in Git or ConfigMaps. Printing secrets from env vars into logs is another.
- Granting `list/watch` on secrets cluster-wide, to monitoring or `view` roles, is a mistake.
- Using `cluster-admin` for CI/CD, operators or developers is a mistake. So is binding roles to `system:authenticated`.
- Forgetting that `create pods` is roughly equivalent to reading secrets and tokens in the namespace leads to trouble. So does allowing `pods/exec` in prod.
- Using the `default` ServiceAccount with extra permissions is a mistake, and so is leaving token automount on everywhere.
- Relying on env-var ConfigMap changes to propagate is a mistake. Using `subPath` for configs that must reload is another.
- Using long-lived static credentials instead of workload identity is a mistake, and so is sharing credentials across teams.
- Not rotating secrets or keys is a mistake. So is skipping re-encryption after you enable KMS.
- Skipping audit review of RBAC lets roles accumulate wildcards over time.
- Treating RBAC as sufficient, without an admission policy for pod security or namespace quotas, leaves gaps.

Pick the bullet that matches your cluster, and check it first.

### 10. Interview angles

Interviewers often start with a simple question and listen for the follow-up. Each question below has a short answer and a longer one hiding behind it. Use these questions to test your understanding of the chapter.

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
<summary>1. In *Kubernetes: Up and Running* Chapter 13, what are the syntax rules for keys inside a `ConfigMap` or `Secret`, and how do you reference a ConfigMap env var inside a container's `command` or `args`?</summary>

- **Key syntax rules:** A key may start with one optional dot (`.`). It then needs a letter or number (`[a-zA-Z0-9]`), followed by any mix of letters, numbers, dots, dashes (`-`) and underscores (`_`). Keys cannot contain spaces (`auth file.json`) or double dots (`Token..properties`), and they cannot start with an underscore (`_password.txt`).
- **Referencing env vars in `command` / `args`:** Use Kubernetes's own `$(VAR_NAME)` syntax. It is not `$VAR_NAME` or `${VAR_NAME}`, which need a shell. For example: `args: ["--log-level=$(LOG_LEVEL)"]`.
</details>

<details>
<summary>2. Compare what happens when you update a `ConfigMap` or `Secret` that is consumed via (a) `env` / `envFrom`, (b) a directory `volumeMount`, and (c) a `subPath` `volumeMount`.</summary>

1. **`env` / `envFrom`:** Environment variables are injected only when the container is created. They never update while the container runs, so the pod needs a rollout or restart.
2. **Directory `volumeMount` (`mountPath: /etc/trainer`):** The kubelet syncs the volume within ~60–120 seconds. It performs an atomic symlink swap of the `..data` directory, which updates all mounted files in place without restarting the container.
3. **`subPath` `volumeMount` (`subPath: hparams.yaml`):** Linux bind-mounts the original file inode directly, so a `subPath` mount never receives updates when the ConfigMap or Secret changes.
</details>

<details>
<summary>3. What are the two benefits of setting `immutable: true` on a `ConfigMap` or `Secret`?</summary>

1. **Safety against accidental live mutation:** `kube-apiserver` rejects any `PUT` or `PATCH` that tries to modify `data`, `binaryData` or `immutable`. To change the config, create a new versioned ConfigMap name, such as `trainer-config-v2`, and roll the Deployment.
2. **Control-plane scalability on 5,000-node clusters:** Once `kubelet` sees `immutable: true` on a mounted ConfigMap or Secret, it closes its watch or poll on that object. That cuts `kube-apiserver` watch load across thousands of nodes.
</details>

<details>
<summary>4. Why is a default Kubernetes `Secret` no more confidential in `etcd` than a `ConfigMap`, and what five controls actually protect Secrets?</summary>

Base64 is only an encoding. `Secret.data` values are merely base64-encoded (`echo "..." | base64 -d`), so binary bytes can be represented in JSON and YAML. They are persisted in `etcd` as unencrypted cleartext. Real protection takes five controls:
1. Encryption at rest in `etcd`, using `EncryptionConfiguration` with a KMS v2 provider.
2. Least-privilege RBAC. Never grant cluster-wide `get`, `list` or `watch` on `secrets` to `view` or monitoring roles, because `list` or `watch` on `secrets` returns the full secret payloads of every Secret.
3. Read-only file mounts, with `defaultMode: 0400` and a `tmpfs` memory volume, rather than environment variables. Env vars leak into `/proc/<pid>/environ`, crash dumps and child processes.
4. External secret stores (`ESO`, `Secrets Store CSI Driver`, `Vault Agent Injector`), so plaintext secrets never enter Git.
5. Keyless, short-lived identities (`Workload Identity` or projected tokens) whenever the target service supports OIDC or IAM.
</details>

<details>
<summary>5. In *Production Kubernetes* Chapter 7, how does `EncryptionConfiguration` order providers and keys, and what is the exact procedure to rotate an encryption key without breaking existing Secrets?</summary>

`kube-apiserver` always uses the first provider, and the first key inside it, to encrypt new writes. It uses all listed providers and keys, in order, to decrypt existing objects on read. To rotate from `secret-key-1` to `secret-key-2`, follow these steps from *Production Kubernetes* Chapter 7:
1. Add `secret-key-2` below `secret-key-1` on all API servers. If the API servers restart one at a time, every server can already decrypt `secret-key-2` before any server starts writing with it.
2. Move `secret-key-2` to the first position, keep `secret-key-1` second so existing Secrets stay readable, and restart the `kube-apiserver` instances.
3. Re-encrypt all existing Secrets in `etcd` with `secret-key-2`: `kubectl get secrets --all-namespaces -o json | kubectl replace -f -`
4. Remove `secret-key-1` from `EncryptionConfiguration`.
</details>

<details>
<summary>6. Compare the `External Secrets Operator` (`ESO`), the `Secrets Store CSI Driver`, and the `HashiCorp Vault Agent Injector` in *Production Kubernetes* Chapter 7.</summary>

- **External Secrets Operator (`ESO`):** A controller watches `ExternalSecret` CRs and fetches secret values from AWS, GCP or Azure Secret Manager, or from Vault. It creates native Kubernetes `Secret` objects. Consumption is simple, through standard `secretKeyRef` or volumes. The secret payload is still stored in `etcd`.
- **Secrets Store CSI Driver (`secrets-store.csi.k8s.io` with `SecretProviderClass`):** A node-level CSI driver fetches secrets straight from Vault or a cloud KMS, and mounts them into the pod as an in-memory volume. It creates no Kubernetes `Secret` in `etcd`, unless secret syncing is enabled.
- **HashiCorp Vault Agent Injector:** A mutating admission webhook adds a `vault-agent-init` init container and a `vault-agent` sidecar, based on `vault.hashicorp.com/agent-inject-*` annotations. The pod authenticates with its ServiceAccount JWT, checked through the `TokenReview` API. Dynamic or leased templates, such as JDBC strings, are rendered into an in-memory `emptyDir` at `/vault/secrets/`, without touching `etcd`.
</details>

<details>
<summary>7. How did Kubernetes `ServiceAccount` tokens change in Kubernetes 1.22 and 1.24 (`TokenRequest` bound tokens vs. legacy Secret tokens)?</summary>

- **Legacy tokens (before 1.22, with auto-creation removed in 1.24):** Creating a `ServiceAccount` also created a `Secret` of type `kubernetes.io/service-account-token`. That Secret held a static JWT with no expiration (`exp` omitted) and no audience restriction, stored permanently in `etcd`. If it leaked, it stayed valid until someone deleted the Secret.
- **Bound ServiceAccount tokens (the default from 1.22 onward, through the `TokenRequest` API and a `projected` volume):** The token mounted at `/var/run/secrets/kubernetes.io/serviceaccount/token` is a short-lived JWT, lasting ~1 hour. The kubelet rotates it automatically at 80% of its lifetime. It is audience-bound, and its claims include the pod's `name` and `uid` (`kubernetes.io.pod.uid`). It is never stored in `etcd`, and it becomes invalid as soon as the pod is deleted or the time expires.
</details>

<details>
<summary>8. How do you generate a short-lived `ServiceAccount` token on the CLI (e.g., for testing or break-glass access), and how do you mount a token scoped to a custom audience (`vault`) inside a Pod?</summary>

- **CLI (`TokenRequest` API):**
  `kubectl create token trainer-sa -n team-a --duration=30m --audience=vault`
- **Pod `projected` volume:**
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
<summary>9. Explain the four RBAC object types (`Role`, `ClusterRole`, `RoleBinding`, `ClusterRoleBinding`) and what happens when a `RoleBinding` references a `ClusterRole`.</summary>

- **`Role` (namespaced):** Defines permissions (`rules`) within a single namespace.
- **`ClusterRole` (cluster-scoped):** Defines permissions on cluster-scoped resources such as `nodes`, `persistentvolumes` and `customresourcedefinitions`. It can also cover non-resource URLs such as `/healthz` and `/metrics`, or hold reusable namespaced rules for `pods`, `deployments` and `jobs`.
- **`ClusterRoleBinding` (cluster-scoped):** Binds a `ClusterRole` to subjects across every namespace in the cluster.
- **`RoleBinding` (namespaced) referencing a `ClusterRole`:** This is a powerful reuse pattern. A `RoleBinding` inside namespace `team-a` that binds the reusable `edit`, `admin` or `trainer-runner` `ClusterRole` grants the subject those permissions strictly inside `team-a`. You avoid duplicating identical `Role` definitions across 50 team namespaces.
</details>

<details>
<summary>10. What is the difference between the built-in `view`, `edit`, `admin`, and `cluster-admin` ClusterRoles regarding `Secret`s and `RoleBinding`s?</summary>

- **`view`:** Read-only (`get`, `list`, `watch`) on most namespaced resources. It explicitly excludes `secrets`, to prevent credential leaks, and it excludes `roles` and `rolebindings`.
- **`edit`:** Read and write on workloads such as `pods`, `deployments`, `jobs`, `services` and `configmaps`. It also includes read and write on `secrets`, plus `pods/exec`. It excludes `roles` and `rolebindings`.
- **`admin`:** Everything in `edit`, plus read and write on `roles` and `rolebindings` within that namespace. A team lead can manage namespace access this way, though not `ResourceQuota` or the `Namespace` itself.
- **`cluster-admin`:** An unrestricted superuser, with `verbs: ["*"]`, `resources: ["*"]` and `nonResourceURLs: ["*"]` across the entire cluster.
</details>

<details>
<summary>11. How do Aggregated ClusterRoles (`aggregationRule`) work when you install a new Operator like `Kueue` or the `Kubeflow Training Operator`?</summary>

The built-in `view`, `edit` and `admin` ClusterRoles use an `aggregationRule.clusterRoleSelectors` block. It matches labels such as `rbac.authorization.k8s.io/aggregate-to-edit: "true"`. When you install the Kubeflow Training Operator, its Helm chart adds a small ClusterRole, `kubeflow-pytorchjobs-edit`. That role carries the label and grants `create`, `get`, `list`, `watch` and `delete` on `pytorchjobs`. The `kube-controller-manager`'s clusterrole-aggregation controller merges those rules into `edit` and `admin` automatically. So every team bound to `edit` can submit `PyTorchJob`s right away, without anyone editing the core `edit` ClusterRole.
</details>

<details>
<summary>12. In *Kubernetes: Up and Running* Chapter 14, why do manual edits to a built-in `ClusterRole` disappear when `kube-apiserver` restarts, and what annotation prevents this?</summary>

On startup, `kube-apiserver` runs a bootstrap reconciliation loop. It resets the built-in `system:*`, `view`, `edit`, `admin` and `cluster-admin` ClusterRoles and ClusterRoleBindings to their default rules when `rbac.authorization.kubernetes.io/autoupdate` is `"true"`, which is the default. To keep a deliberate customization, set this in the role's `metadata.annotations`:
**`rbac.authorization.kubernetes.io/autoupdate: "false"`**
Creating a separate custom ClusterRole is almost always cleaner, though.
</details>

<details>
<summary>13. Why is granting `create` on `pods` in a namespace practically equivalent to granting `get` on every `Secret` and `ServiceAccount` token in that namespace?</summary>

Even if an engineer's `Role` has zero permissions on `secrets`, `create` on `pods` in namespace `team-a` is enough to reach them. That engineer can create a Pod that mounts any Secret in `team-a` as a volume, or sets `serviceAccountName: privileged-sa` in `team-a`. The Pod can then print the secret or token to `stdout`, where `kubectl logs` shows it, or send it over the network. Treat `create` on `pods` and other workloads as full read access to every secret and ServiceAccount in that namespace. If a namespace holds sensitive operator credentials, restrict arbitrary Pod creation.
</details>

<details>
<summary>14. Name six RBAC permissions that allow an attacker to escalate privileges to `cluster-admin` if granted at cluster scope.</summary>

1. `get`, `list` or `watch` on `secrets` cluster-wide reads every operator, webhook and controller ServiceAccount token, or TLS private key, in `kube-system`.
2. `create` or `patch` on `pods` (or `daemonsets`) in `kube-system`, or on any node without Pod Security restrictions, allows `hostPath: /` and `privileged: true`.
3. `create` or `get` on `nodes/proxy` gives direct access to every kubelet API (`:10250/exec`). That allows command execution inside any Pod on any node, without audit logs on `kube-apiserver`.
4. `escalate` and `bind` on `clusterroles` or `clusterrolebindings` bypass the built-in RBAC privilege-escalation check. The user can bind themselves to `cluster-admin`.
5. `impersonate` on `users`, `groups` (`system:masters`), or `serviceaccounts`.
6. `create` on `serviceaccounts/token`, or `update` on `validatingwebhookconfigurations` or `mutatingwebhookconfigurations`. The first mints tokens for any ServiceAccount. The second can inject a malicious container into `kube-system` Pods.
</details>

<details>
<summary>15. Why is using a client certificate with `O = system:masters` dangerous for day-to-day human administration, and how can you revoke it if leaked?</summary>

The `system:masters` group is hardcoded into `kube-apiserver`'s authentication layer. It is an unconditional superuser that completely bypasses the RBAC authorizer. No ClusterRoleBinding deletion or webhook can block it. Kubernetes also does not support X.509 certificate revocation lists (`CRL`s) or OCSP for client certificates. So the only way to revoke a leaked `system:masters` client certificate, such as `/etc/kubernetes/admin.conf`, is to rotate the entire cluster Root CA (`ca.crt` and `ca.key`) and re-issue every certificate in the cluster. Humans should authenticate with short-lived OIDC tokens, never with `system:masters` certificates.
</details>

<details>
<summary>16. Walk through the `sudo`-style RBAC Impersonation pattern from *Production Kubernetes* Chapter 10.</summary>

Instead of binding the `ops-team` group straight to `cluster-admin`, the pattern uses three bindings:
1. Bind `Group: ops-team` to the read-only `view` ClusterRole, through `cluster-admin-view`. Routine `kubectl` commands then cannot accidentally delete or change production objects.
2. Bind `User: cluster-admin`, a synthetic username that no human logs in as directly, to the `cluster-admin` ClusterRole.
3. Grant `Group: ops-team` a ClusterRole, `cluster-admin-impersonator`, with `verbs: ["impersonate"]`, `resources: ["users"]` and `resourceNames: ["cluster-admin"]`.

When an on-call engineer intentionally needs admin rights, they pass `kubectl --as=cluster-admin ...`. The API server audit log then records both the real human identity (`user.username: "john"`) and `impersonatedUser.username: "cluster-admin"`.
</details>

<details>
<summary>17. In *Kubernetes: Up and Running* Chapter 14, how do you test RBAC permissions for a specific subresource (such as `pods/logs` or `pods/exec`) or another ServiceAccount using `kubectl auth can-i`, and what does `kubectl auth reconcile` do?</summary>

- **Test a subresource or an impersonated ServiceAccount:**
  `kubectl auth can-i get pods --subresource=logs -n team-a --as=system:serviceaccount:team-a:trainer`
  `kubectl auth can-i create pods --subresource=exec -n team-a --as=jane@example.com`
- **Reconcile RBAC manifests from Git declaratively (`kubectl auth reconcile`):**
  `kubectl auth reconcile -f rbac-roles.yaml --dry-run=client`. It synchronizes `Role`, `ClusterRole`, `RoleBinding` and `ClusterRoleBinding` objects safely.
</details>

<details>
<summary>18. Why is `roleRef` immutable on a `RoleBinding` and `ClusterRoleBinding`?</summary>

Kubernetes makes `roleRef` immutable so that someone who can only `update` or `patch` a binding's `subjects` cannot change `roleRef.name` from `view` to `admin` or `cluster-admin`. To change which Role or ClusterRole a binding points to, delete the binding and apply the new one, or run `kubectl replace --force -f binding.yaml`.
</details>

<details>
<summary>19. How do you trigger an automatic rolling restart of a `Deployment` whenever its mounted `ConfigMap` or `Secret` changes in GitOps?</summary>

Use one of three standard patterns:
1. **Kustomize `configMapGenerator` / `secretGenerator`:** The generator appends a content hash to the generated name, such as `trainer-config-8g2m9k4f`, and rewrites every Deployment reference to that hashed name. Any change creates a new immutable ConfigMap and triggers a standard Deployment rolling update.
2. **Helm checksum annotation on the Pod template:**
   `annotations: { checksum/config: {{ include (print $.Template.BasePath "/configmap.yaml") . | sha256sum }} }`
3. **Stakater `Reloader` controller:** It watches `reloader.stakater.com/auto: "true"` annotations on Deployments, and triggers a rolling update whenever a referenced ConfigMap or Secret changes.
</details>

<details>
<summary>20. How do RBAC and Admission Policy (`Pod Security Admission` / `Kyverno` / `ValidatingAdmissionPolicy`) complement each other?</summary>

- **RBAC (authorization):** RBAC inspects only the API request envelope: the caller identity, the verb `create`, the resource `pods` and the namespace `team-a`. It cannot look inside the YAML body. If RBAC allows `create` on `pods`, RBAC alone cannot stop `privileged: true`, `hostNetwork: true` or a `hostPath: /` mount.
- **Admission control (Pod Security Admission, ValidatingAdmissionPolicy, Kyverno, Gatekeeper):** Admission control inspects the actual `spec` of the object after RBAC passes. It rejects pods that request `privileged: true`, `hostPath`, unauthorized registries or excessive GPUs. Both layers are mandatory in a multi-tenant AI cluster.
</details>

## 5.17 Storage internals: volumes, PV and PVC, CSI and mounts

### 1. Volume types at a glance

![Volume types and the PV, PVC, StorageClass model](/img/linux-prelims/79a-k8s-volumes-pv-pvc.jpg)

*Figure: Volume types at a glance and how claims bind to storage.*

Every pod needs a place to put its files, and the volume type decides how long that place lasts. If you are choosing a type for a new workload, decide first how long your data must live. Pick the wrong type and your data disappears when the pod moves. Think of the volume types as different kinds of storage. One is a shelf in the room, which gets cleared when the room is cleared. Another is a locker rented in your name, which stays rented after you leave the building. The table below compares the main types by lifetime and typical use.

| Type | Lifetime | Typical use | Notes |
|---|---|---|---|
| `emptyDir` | Pod | Scratch, caches, sharing between containers; `medium: Memory` for tmpfs | On node disk by default; counts toward ephemeral-storage; lost on pod removal (survives container restarts) |
| `hostPath` | Node | Node agents, device access, logs | Security risk; ties pod to a node; avoid for apps |
| `local` PV | Node-bound PV | Local NVMe for datasets/caches/DBs | Requires node affinity; no dynamic provisioning by default (use local-static-provisioner, TopoLVM, OpenEBS LVM/ZFS, Rancher local-path) |
| `configMap` / `secret` / `downwardAPI` / `projected` | Pod | Config and identity (5.16) | tmpfs |
| `persistentVolumeClaim` | Independent of pod | Durable data | Bound to a PV by the control plane |
| Generic `ephemeral` volume | Pod | Per-pod PVC created and deleted with the pod | Uses any StorageClass; dynamic scratch with quotas/snapshots |
| CSI inline ephemeral | Pod | Secrets Store, cert delivery, special drivers | Driver-defined |
| `image` volume | Pod | Mount an OCI image/artefact (model weights, tools) read-only | Newer feature; uses container runtime image pulling and caching |
| `nfs`, `iscsi`, `cephfs`, `rbd`, cloud disk entry types | | Legacy in-tree plugins | Largely migrated to CSI (in-tree removal) |

Lifetime works like nested boxes. A container sits inside a pod, and a pod sits on a node. A volume tied to the pod disappears with the pod, and a volume tied to the node disappears with the node. A claim sits outside both boxes, which is why it can survive both. The lifetime column is the one to check first. A volume that lives as long as the pod survives a container restart, but not a pod deletion. A volume that lives as long as the node disappears with the node. Only a persistentVolumeClaim is independent of the pod, which is why durable data belongs there. The table gives the comparison; the rest of this chapter explains how the durable options work.

#### Block, file and object storage

Applications expect one of three storage types, and that choice decides which storage system and Kubernetes integration you need. File storage is the most common type. A file system sits on top of a block device, so the application writes files the same way it would on any operating system.

A block device is the layer underneath the file system. You can skip the file system and give the application the raw block device instead. Every file system adds some overhead to writes. Most workloads never notice it, but a workload that needs raw blocks can use storage systems that support them.

Object storage has no conventional folder hierarchy. The application gives each piece of unstructured data a unique identifier, adds some metadata, and stores it. Cloud object stores such as Amazon S3 are popular for images and binaries, partly because they offer a full web API and access control.

Applications usually reach object stores directly. They use a library to authenticate and talk to the provider. Object storage has less standard interfaces than files or blocks, so platform teams rarely offer it as a transparent service. Plan for that early. A file or block volume can be mounted for the developer, but an object store usually needs the application's own code to call it. A simple way to remember the three is this. File storage is a filing cabinet with folders. Block storage is a stack of numbered drawers that a file system has to organize. Object storage is a warehouse where every item carries a label and nothing sits on shelves.

### 2. PersistentVolumes, Claims and StorageClasses

A training engineer asks for "2 TB for checkpoints" and expects it to appear on the right machine. Three objects make that happen. The claim states the need, the PersistentVolume is the storage that satisfies it, and the StorageClass describes how new storage should be created. Think of the claim as a purchase order, the PV as the item that arrives, and the StorageClass as the catalog that says how each item is made. The diagram shows how they connect.

A PersistentVolume is a cluster-scoped record of a piece of storage. It holds the capacity, access modes, reclaim policy, mount options, node affinity, and a source that names the CSI driver, a `volumeHandle` and its attributes. An administrator can create one by hand, which is called static provisioning. A provisioner can also create one on demand, which is called dynamic provisioning. A PersistentVolumeClaim is the namespaced request. It names a size, access modes, a volume mode, a StorageClass and optionally a selector or a `volumeName`. The PV controller then binds the claim to a suitable volume. It prefers the smallest volume that meets the capacity, class, modes, selector and node affinity. The binding is exclusive and one to one.

Consider a concrete case. A claim asks for 2Ti with the class `fast-nvme`. The PV controller looks for an unbound volume that fits. If none fits, a provisioner in that class creates one. From then on the claim and the volume belong to each other, and no other claim can use that volume until the first claim is gone.

A StorageClass names a provisioner and the parameters it should use when it creates volumes. If you set the annotation `storageclass.kubernetes.io/is-default-class: "true"`, that class applies to any claim that leaves out `storageClassName`. Setting `storageClassName: ""` means the claim uses no class at all, so it can only bind to a static volume. Think of the default-class annotation as a house rule. Anyone who does not name a class gets the house default. That is convenient, but it also means a claim can land on a disk type nobody chose on purpose. Setting an empty class name is the opposite rule. It says "no class," so the claim waits for a volume that someone created by hand.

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

The manifest above asks for a 2Ti volume, and the class decides how that volume is built. Look at `volumeBindingMode` and `reclaimPolicy` first, because they change what happens later.

Walk through the StorageClass one field at a time. `provisioner` names the driver that does the work. `parameters` are that driver's own settings, such as the disk type and the IOPS. `reclaimPolicy` says what happens to the data later. `allowVolumeExpansion` lets you grow the claim, and `allowedTopologies` limits the zones where the disk may be created. The claim on the other side is short. It asks for a size, an access mode and a class, and nothing more.

#### Key properties

Access modes describe how a volume may be mounted. `ReadWriteOnce` (RWO) means one node can mount it read-write, and several pods on that node may use it. `ReadOnlyMany` (ROX) allows read-only mounts across nodes. `ReadWriteMany` (RWX) allows read-write mounts across nodes. `ReadWriteOncePod` (RWOP) allows exactly one pod. The driver declares these capabilities. The filesystem does not enforce them, except where the backend does. Block devices such as cloud disks and RBD images are usually RWO. Shared filesystems such as NFS, CephFS, Lustre, WEKA, FSx and Filestore are usually RWX. An access mode is a promise the driver makes about how a volume may be attached. It is not a lock on the data. Two pods on the same node can both write to an RWO volume, and the filesystem will not stop them from overwriting each other's files.

Volume binding mode controls when storage gets created. With `Immediate`, the volume is provisioned and bound as soon as the claim exists. The zone is chosen without knowing where the pod will run, so the pod may later be unschedulable because the volume's zone has no GPUs. With `WaitForFirstConsumer`, provisioning waits until a pod using the claim is scheduled. The volume is then created in that pod's topology, meaning its zone or node. The documentation strongly recommends this mode for zonal block storage and local volumes. Think of `Immediate` as ordering a cake before you know the guest list. If the venue turns out to be in the wrong city, you have paid for a cake nobody can eat. `WaitForFirstConsumer` waits for the guest list. Suppose the claim is created first and the pod that uses it is scheduled a moment later. Under `WaitForFirstConsumer`, the disk is created in the zone where that pod landed. Under `Immediate`, it was created earlier, in whatever zone the provisioner happened to pick.

Reclaim policy decides what happens to the data when the claim goes away. `Delete` is the default for dynamic volumes. Deleting the claim then deletes the PV and the backend volume. `Retain` releases the PV and keeps the data for manual recovery or rebinding. An administrator must then clean up the volume and clear its `claimRef`. For checkpoint and dataset volumes, use `Retain` or a backup or snapshot policy. Reserve `Delete` for scratch space. Think of `Delete` as shredding a document when you throw away its folder, and `Retain` as putting the folder in a labelled archive box. For a dataset that took a week to prepare, the archive box is the safer choice.

Volume expansion works when `allowVolumeExpansion: true` is set. You edit `spec.resources.requests.storage` on the claim. The external-resizer then expands the backend volume, which is controller expansion. The node plugin then expands the filesystem, either online or on the next mount, depending on the driver. Shrinking a volume is not supported. A useful picture is a shop that adds a room to its building. The builders knock through the wall first, which is the controller stage. Then the staff fit out the room, which is the node stage. Until that second stage runs, the extra space exists, but nobody can use it.

Volume modes are `Filesystem`, the default, and `Block`. In `Filesystem` mode the kubelet and CSI format and mount the volume. In `Block` mode the raw device appears as `/dev/xxx` through `volumeDevices`. Databases, direct I/O and GPUDirect Storage experiments often use `Block` mode. Think of `Filesystem` mode as handing the application a formatted disk with folders already laid out. `Block` mode hands over the bare disk, and the application decides how to lay out its own data. Software that manages its own on-disk pages often wants that control, because it does not need a file system sitting between it and the disk.

Topology keeps pods near their storage. A CSI driver reports the zone, node or rack it can reach, and it records that in the PV's `nodeAffinity`. The scheduler's VolumeBinding plugin respects this, so pods are pinned to nodes that can reach the volume. Think of `nodeAffinity` on a PV as a delivery address. The volume can only be picked up in the zone where it lives, so the scheduler has to send the pod to that zone.

Storage protection finalizers stop a volume from being deleted while something uses it. The finalizers `kubernetes.io/pvc-protection` and `pv-protection` keep the object alive. A PVC shows `Terminating` until the pods stop using it. Think of a finalizer as a "do not remove yet" sticker. Kubernetes will not finish the deletion while the sticker is on the object, and the sticker comes off only when the last pod stops using the claim.

Snapshots and clones use the `VolumeSnapshot`, `VolumeSnapshotClass` and `VolumeSnapshotContent` objects, managed by external-snapshotter. A claim's `dataSource` can restore from a snapshot or clone from another PVC. These snapshots are crash-consistent unless the application quiesces itself first. Think of a crash-consistent snapshot as a photo of a busy kitchen. Everything in the photo was really there, but a pot that was still simmering may need a moment before it is safe to serve. An application that flushes its own writes first is like a cook who turns off the burners before the photo. Volume populators, set through `dataSourceRef`, fill a new volume from other sources such as an object store or an OCI image. That is useful for pre-seeding datasets and model weights.

Some newer features are worth checking against your cluster version. These include volume group snapshots, CSI storage capacity tracking (`CSIStorageCapacity`), and `VolumeAttributesClass`. The last one lets you change IOPS and throughput without recreating the volume. Ephemeral storage limits are also in this group.

StatefulSet claims need their own care. The `persistentVolumeClaimRetentionPolicy` field controls whether those claims are deleted on scale-down or on delete (see 5.7).

Before you create the first claim in a namespace, decide which claims must use `Retain`. Make that decision with the data owner in the room, not after the first accidental deletion.

### 3. The CSI architecture

![CSI architecture](/img/linux-prelims/79b-k8s-csi-architecture.jpg)

*Figure: Controller and node plugins, sidecars, provisioning and mount flow.*

The Container Storage Interface, or CSI, is a gRPC specification between an orchestrator and a storage driver. Kubernetes uses sidecar containers around the driver. This means a driver author implements only the CSI services and leaves the Kubernetes wiring to the sidecars. Think of CSI as a standard power socket. Each storage vendor builds its own device, and the cluster offers one standard socket. The sidecars are the adapters that connect that socket to Kubernetes objects.

The controller runs as a Deployment on any node. The node service runs as a DaemonSet on every node. The diagram shows which sidecar watches which object and calls which driver function. Read the controller side first, then the node side. If you are tracing a failed volume, follow the steps in order until you find where it stops. Think of the sidecars as office staff on the Kubernetes side. They take requests from the API objects and pass them along. The driver is the crew on the storage side, and it does not need to understand Kubernetes objects at all.

#### Why CSI replaced in-tree plugins

Imagine that a bug in the AWS volume code needs a fix today. Under the old model, that fix would wait for the next Kubernetes release, and every cluster on every cloud would receive the new code, whether it used AWS or not. Early Kubernetes shipped storage providers inside its own code. These were in-tree plugins, and examples include AWS EBS, GlusterFS, GCE PD and Ceph RBD. The core project had to hold the logic for every provider, and that code shipped inside control plane components.

That model had real costs. A provider could not be updated on its own schedule, because every change waited for a Kubernetes release. Every cluster also carried code it never used. A cluster running on AWS still contained code for Google Persistent Disks.

FlexVolume drivers tried to move this code out of the core project. They are now in maintenance mode, and CSI is the path forward. Provider code lives in out-of-tree projects, which you can manage separately from the cluster. A cluster on AWS now carries the AWS code and not the Google Persistent Disk code, and each driver can ship a fix on its own schedule.

#### Lifecycle for a dynamically provisioned volume

A training pod is scheduled, and the volume it needs must be ready before its container can start. Several components have to hand the volume along in order, and each step waits on the one before it. Follow one volume from creation to teardown. The sequence has seven steps.

1. A PVC is created. The external-provisioner sees an unbound claim for its class. With `WaitForFirstConsumer`, it waits until the scheduler selects a node and annotates the PVC with `volume.kubernetes.io/selected-node`. It then calls `CreateVolume`, passing the size, the parameters, the topology requirements and, optionally, a snapshot or clone source. Finally it creates the PV with the CSI `volumeHandle`.
2. The PV controller binds the PVC to the PV.
3. For drivers with `attachRequired: true`, which is typical for block devices, the attach/detach controller creates a `VolumeAttachment` object. The external-attacher calls `ControllerPublishVolume`, which attaches the disk to the node VM or maps the LUN. The status then shows `attached: true`. Shared filesystems such as NFS, CephFS and Lustre usually skip this step.
4. If the driver advertises `STAGE_UNSTAGE_VOLUME`, the kubelet calls `NodeStageVolume` once per node per volume. The node formats the device with mkfs if needed and mounts it at a global staging path, `/var/lib/kubelet/plugins/kubernetes.io/csi/<driver>/<hash>/globalmount`.
5. For each pod that uses the volume, the kubelet calls `NodePublishVolume`. This bind-mounts or mounts from the staging path into `/var/lib/kubelet/pods/<uid>/volumes/kubernetes.io~csi/<pv>/mount`, using the pod's options for read-only access and fsGroup handling. The container runtime then bind-mounts that path into the container.
6. While the volume is in use, `NodeGetVolumeStats` feeds the `kubelet_volume_stats_*` metrics for capacity, used space and inodes.
7. Teardown runs in reverse. `NodeUnpublishVolume` runs for each pod. `NodeUnstageVolume` runs when the last pod on the node stops. `ControllerUnpublishVolume` detaches the disk. If the PVC is deleted with the `Delete` reclaim policy, `DeleteVolume` runs last.

Read the seven steps as a chain of hand-offs. If a pod is stuck, the event log tells you which hand-off did not happen. You then need to look only at the component responsible for that step, rather than at the whole stack.

Multi-attach errors are the most common surprise in this lifecycle. Think of an RWO block volume as a rented power tool that only one site may hold at a time. If the renter's truck breaks down on the road, the tool still counts as signed out to that truck until someone confirms it is no longer in use. Forcing the return too early risks two sites running the same tool at once. If you see one of these errors, find which node still holds the attachment before you delete anything. An RWO block volume still attached to a failed or unreachable node cannot attach to another node. The attach/detach controller waits for a safe detach. After the node is unhealthy, a forced detach happens once the 6-minute `maxWaitForUnmountDuration` passes. The `out-of-service` taint speeds this up for non-graceful shutdowns, and some drivers add fencing. The symptom looks like this: `Multi-Attach error for volume ... Volume is already exclusively attached to one node`.

#### fsGroup, permissions and SELinux

Setting `securityContext.fsGroup` tells the kubelet, or the CSI driver through `fsGroupPolicy`, to chown and chmod the volume contents on mount. The recursive walk is slow on a volume with millions of files. Use `fsGroupChangePolicy: OnRootMismatch`, or a driver that applies the group at mount time. See `fsGroupPolicy` on the CSIDriver object. SELinux relabeling has the same cost on large trees, controlled by `seLinuxChangePolicy` or a mount with `-o context=`. For datasets made of many small files, it is usually better to mount read-only with the correct ownership already baked in. Think of `fsGroup` as changing the lock on every room of a building by walking the halls. One lock is quick. Millions of locks take a long time, and every pod start pays that bill again.

### 4. Mount mechanics (what the kernel does)

Suppose a pod starts, reports that its data folder is missing, and nobody can say what happened in between. The kernel did a series of quiet steps before your program ran at all. When a pod starts, the kernel does a lot of quiet work before your program runs. Knowing these steps helps you find a failed mount on the node.

- The kubelet creates directories under `/var/lib/kubelet/pods/<pod-uid>/volumes/<plugin>/<volume>/`. Bind mounts expose them in the container's mount namespace. Mount propagation, which can be `None` (the default), `HostToContainer` or `Bidirectional`, controls whether a mount made inside or outside a namespace is visible on the other side. CSI node plugins and some agents need this. Think of mount propagation as a window between two rooms. With `None`, the window is painted shut, so a mount made in one room stays in that room. `Bidirectional` opens the window in both directions.
- A block-backed volume follows a fixed path. Attach creates a device, such as `/dev/nvme1n1`, `/dev/sdb` or an entry under `/dev/disk/by-id/...`. On first use, `mkfs.ext4/xfs` formats it, based on the driver's `fsType` parameter. XFS is often preferred for large datasets and checkpoints, while ext4 is the default. The volume is then mounted at the staging path with options such as `noatime` and `discard`, and each pod gets a bind mount. Think of attach as plugging in a new hard disk, format as partitioning it with a fresh file system, and mount as opening a folder on that disk. A bind mount is then a shortcut from each pod's folder to that same opened folder, so every pod sees the same bytes.
- Network filesystems mount through kernel clients, using `mount -t nfs4`, `lustre`, the `cephfs` kernel or FUSE client, or `wekafs`. Others use FUSE, including S3 and GCS FUSE, JuiceFS and gcsfuse. FUSE runs a userspace daemon. That daemon can live inside the CSI node plugin or in a per-volume pod. If it crashes or restarts, running pods' mounts can break with `Transport endpoint is not connected`. A simple way to picture FUSE is this. The kernel hands each file request to a program running in user space, and that program does the real work. If the program stops, the requests have nowhere to go, even though the mount still looks present.
- To inspect a volume on the node, use `findmnt -T /var/lib/kubelet/pods/<uid>/volumes/...`, `mount | grep csi`, `lsblk -f`, `df -h`, `ls -l /dev/disk/by-id` and `cat /proc/self/mountinfo`. Inside the container, use `findmnt`, `df -h /data` and `stat -f /data`, which report the filesystem type and IDs. Run the node commands when you want to see what the kernel actually mounted, instead of what Kubernetes says it mounted. The two can differ, and the kernel's view is the one that matters for I/O.
- Ephemeral storage lives in several places. Writable layers sit under the runtime root. `emptyDir` data sits under `/var/lib/kubelet/pods/<uid>/volumes/kubernetes.io~empty-dir/`. Logs go under `/var/log/pods`. All of these sit on the node's root, image or container filesystems. They are subject to ephemeral-storage requests, limits and eviction (see 5.9).
- A `volumeMode: Block` volume has no filesystem. The kubelet bind-mounts the device node into the container as `devicePath`, using `securityContext` and `volumeDevices`.
- A `subPath` creates a bind mount to one subdirectory. Security fixes constrain how symlinks are handled. A `subPathExpr` uses environment or Downward API values to create per-pod directories on a shared volume. This is a common pattern for per-rank checkpoint directories. Think of `subPath` as opening a door to one room of a shared house, instead of handing over the key to the whole building. `subPathExpr` builds the room number from the pod's own environment, so each pod gets its own room without anyone typing the number by hand.
- Set `readOnly: true` on dataset mounts. You can also add `nosuid,nodev,noexec` as node mount options for defence in depth. Think of a read-only mount as a library book. Many people can read it, and nobody can write notes in the margins.

### 6. Operations and failure modes

#### Capacity and monitoring

A volume that looked fine on Monday is full by Friday, and the job that writes to it fails in the middle of the night. Watch the storage metrics, so that you hear about a filling volume long before the job does. `kubelet_volume_stats_used_bytes` and `kubelet_volume_stats_capacity_bytes` show space. `kubelet_volume_stats_inodes_used/_inodes` shows inodes. Alert at 80% for both bytes and inodes, so you hear about a filling volume early. The CSI sidecars export `csi_sidecar_operations_seconds`, and the kubelet exports `storage_operation_duration_seconds` and `volume_manager_total_volumes`. PV phases such as Pending, Bound, Released and Failed are visible through `kube_persistentvolumeclaim_status_phase` and `kube_persistentvolume_status_phase`. Backend metrics come from Ceph and the file server.

Quotas keep one team from taking every volume. A `ResourceQuota` can limit `requests.storage`, `persistentvolumeclaims` and the per-class `<class>.storageclass.storage.k8s.io/requests.storage`. A `LimitRange` sets the minimum and maximum PVC size. Think of quotas as the spending cap on a shared company card. Each team can spend up to its limit, and no single team can drain the card for everyone else.

#### Troubleshooting

A pod has been stuck in `ContainerCreating` for several minutes. Its owner wants to know whether the problem is the disk, the node or the driver. The table below maps each symptom to its likely cause and the first check to run.

| Symptom | Likely cause | Check/fix |
|---|---|---|
| PVC stays `Pending` | No default class, wrong class, provisioner down, `WaitForFirstConsumer` with no pod, quota, topology unsatisfiable | `kubectl describe pvc` events; `kubectl get sc`; provisioner logs; create a consuming pod |
| Pod `ContainerCreating`: `FailedMount` / `FailedAttachVolume` | Attach/stage failure, wrong zone, driver not registered on node (`CSINode`), mount options, auth | events, `kubectl get volumeattachment`, node plugin logs, `findmnt`, cloud console |
| `Multi-Attach error` | RWO volume attached to another (possibly dead) node | Wait/force detach, delete stuck pod/VolumeAttachment carefully; use RWOP/StatefulSet semantics; out-of-service taint |
| `AttachVolume.Attach failed ... limit` | Per-node volume attach limit | Reduce volumes per node, spread pods; CSINode `allocatable.count` |
| `permission denied` in pod | UID/GID mismatch, fsGroup, SELinux, root-squash on NFS | `securityContext`, NFS export options (`no_root_squash` carefully), init chown, `fsGroupChangePolicy` |
| Pod startup slow with big volume | Recursive chown/relabel | `fsGroupChangePolicy: OnRootMismatch`, avoid fsGroup on huge trees |
| `Transport endpoint is not connected` | FUSE daemon died/restarted | Restart pods; fix driver; use drivers with recovery |
| `no space left on device` but df shows free | Inode exhaustion, quota, reserved blocks, overlay upper dir full | `df -i`, quotas, `tune2fs`/xfs quota |
| Slow I/O | Throttled cloud volume IOPS, noisy neighbour, network, small block sizes, metadata-heavy workload | `fio` with matching pattern, `iostat -x`, backend metrics, increase provisioned IOPS/throughput, local cache |
| PVC `Terminating` forever | Pod still using it / finalizer | Delete pods; check `kubernetes.io/pvc-protection`; VolumeAttachment cleanup |
| PV `Released` not reusable | `claimRef` retained | Clear `claimRef` after data check; or re-create PVC with `volumeName` |
| Data lost on pod reschedule | Used `emptyDir`/`hostPath`/local volume without replication | Use durable volumes; design for node failure |
| Expansion stuck | `FileSystemResizePending`, driver lacks online expand | Restart pod to trigger node expansion; check resizer logs |
| Snapshot fails | Missing snapshot CRDs/controller, driver unsupported, class mismatch | Install external-snapshotter, `VolumeSnapshotClass` driver name |

When a volume misbehaves, you can start with the symptom in the table below. Start with the event log for the claim or the pod, because it names the stage that failed. The table then gives the likely cause for each stage.

### 8. Common mistakes

Most storage incidents trace back to a short list of mistakes. Each bullet below started as a reasonable-looking default that nobody revisited.

- Putting data that must survive node loss on `emptyDir`, `hostPath` or local volumes.
- Using `Immediate` binding for zonal storage. This creates volumes in zones where pods cannot run.
- Sharing RWO volumes between pods on different nodes. Also treating access modes as if they were locks.
- Leaving the default `Delete` reclaim policy on irreplaceable data. An accidental PVC deletion then destroys the data.
- Running a recursive fsGroup chown on a huge dataset. Also creating per-pod PVCs in thousands of jobs and never cleaning them up.
- Checkpointing synchronously to slow storage. Letting many ranks write to one file or volume creates a bottleneck. Skipping integrity checks and retention is another common gap.
- Underestimating per-volume throughput and IOPS limits, and per-node attach limits.
- Skipping `Retain`, snapshots or backups, or never testing restores. Treating snapshots as backups.
- Using FUSE-based drivers for latency-sensitive training without knowing their single-process limits.
- Ignoring inode limits and not monitoring PVC usage.
- Placing kubelet and container storage on the same small root disk as logs and images.

Fix any of these in your own cluster before the data matters. Most of these mistakes come from one assumption: that storage behaves the same way whatever its class, access mode or location. Check each one against the troubleshooting table in section 6 before you ship.

### 9. Interview angles

Storage questions often start with a short complaint, such as "the pod is stuck." A strong answer walks the chain from the claim to the mount, and says which hand-off is most likely to have failed.

- Explain PV, PVC, StorageClass and dynamic provisioning.
- What is CSI? Describe the controller and node services and the call sequence from PVC creation to a mounted volume.
- RWO vs RWX vs RWOP; what do access modes actually guarantee?
- What is `WaitForFirstConsumer` and why does it matter?
- A pod is stuck in ContainerCreating with a Multi-Attach error. Why and how do you fix it?
- How would you design storage for a multi-node LLM training job: dataset reads, checkpoint writes, and fast restart?
- How do you serve a 140 GB model to many inference replicas efficiently?
- How do you back up and restore stateful workloads on Kubernetes?

Each question has a short answer in the checkpoints below. Try answering each one aloud before you read the answer.

### Checkpoint questions (20)

<details>
<summary>1. What is the scope of a `PersistentVolume` (`PV`), a `PersistentVolumeClaim` (`PVC`), and a `StorageClass` (`SC`), and how are a `PVC` and `PV` bound?</summary>

A PV and a StorageClass are cluster-scoped, so they have no namespace. A PVC is namespaced, because it is a request that belongs to one team's space. The PVC states its size, `accessModes`, `storageClassName` and `volumeMode`. A PV and a PVC bind one to one, and the binding is exclusive. The link is recorded in `pv.spec.claimRef` and `pvc.spec.volumeName`. Suppose a PVC asks for `10Gi` and binds to a static `100Gi` PV. Then no other PVC can claim the remaining `90Gi` of that PV. Several pods in the same namespace can still reference that one PVC.
</details>

<details>
<summary>2. Why should every zonal block `StorageClass` (`ebs.csi.aws.com`, `pd.csi.storage.gke.io`, local NVMe) set `volumeBindingMode: WaitForFirstConsumer` instead of `Immediate` (Production Kubernetes Chapter 4)?</summary>

With `volumeBindingMode: Immediate`, the CSI provisioner creates the cloud disk as soon as the PVC is applied. That happens before `kube-scheduler` knows which pod will use the disk or where GPU capacity exists. If the provisioner picks zone `us-central1-a` at random, and your H100 GPU node pool is in `us-central1-b`, the pod later fails to schedule and stays stuck. The error reads `0/N nodes are available: node(s) had volume node affinity conflict`.

With `WaitForFirstConsumer`, provisioning waits until a pod that mounts the PVC is scheduled. `kube-scheduler` first picks a feasible GPU node in `us-central1-b`. It annotates the PVC with `volume.kubernetes.io/selected-node`, and the provisioner then creates the disk in `us-central1-b`. (Production Kubernetes Chapter 4 covers this behaviour.)
</details>

<details>
<summary>3. Compare the four PVC `accessModes` (`ReadWriteOnce`, `ReadOnlyMany`, `ReadWriteMany`, `ReadWriteOncePod`): can two Pods on the SAME node mount a `ReadWriteOnce` (`RWO`) volume simultaneously?</summary>

- **`ReadWriteOnce` (`RWO`):** The volume attaches read-write to a single node. Multiple pods on that same node may mount it at the same time, so the answer is yes.
- **`ReadWriteOncePod` (`RWOP`):** Only one pod in the whole cluster can mount the volume. This stops two pods on the same node from writing to the same SQLite, RocksDB or checkpoint directory at once.
- **`ReadOnlyMany` (`ROX`):** Many nodes can mount it read-only at the same time.
- **`ReadWriteMany` (`RWX`):** Many nodes can mount it read-write at the same time. This needs a shared, clustered filesystem such as NFS, CephFS, Lustre, WEKA, VAST, Filestore or FSx.
</details>

<details>
<summary>4. What happens to a `PersistentVolume` when a user runs `kubectl delete pvc data` under `reclaimPolicy: Delete` vs. `reclaimPolicy: Retain`, and why can't a `Released` PV be immediately bound to a new PVC?</summary>

With `reclaimPolicy: Delete`, which is the default for dynamic StorageClasses, deleting the PVC also deletes the PV and the physical cloud disk or storage volume beneath it. All the data is lost for good.

With `reclaimPolicy: Retain`, deleting the PVC leaves the PV and the physical disk intact. The PV's phase changes from `Bound` to `Released`.

A `Released` PV cannot bind to a new PVC on its own. It still holds the old claim's reference in `pv.spec.claimRef`, because the volume still contains the previous user's data. An administrator must first check or back up that data. Then they delete `spec.claimRef` from the PV. Only after that does the PV return to `Available` and become bindable.
</details>

<details>
<summary>5. What prevents a `PVC` (or `PV`) from being deleted while a running Pod is still mounting it?</summary>

Kubernetes's built-in Storage Object in Use Protection controller adds the finalizer `kubernetes.io/pvc-protection` to every PVC. It adds `kubernetes.io/pv-protection` to every PV. Suppose you run `kubectl delete pvc checkpoints` while `trainer-0` still mounts `checkpoints`. `kube-apiserver` sets `deletionTimestamp` on the PVC, and the status shows `Terminating`. The PVC stays alive until `trainer-0` terminates. Then the controller removes the finalizer and the deletion completes.
</details>

<details>
<summary>6. Name the five standard Kubernetes CSI Sidecar containers and state what each one watches and calls.</summary>

1. **`external-provisioner`:** Watches PVC objects and calls `CreateVolume` and `DeleteVolume` on the CSI driver. It also creates and deletes PV objects.
2. **`external-attacher`:** Watches `VolumeAttachment` objects, which the attach/detach controller in `kube-controller-manager` creates. It calls `ControllerPublishVolume` and `ControllerUnpublishVolume` to attach block disks to nodes and detach them.
3. **`external-resizer`:** Watches for PVC size increases. It calls `ControllerExpandVolume` and sets the `FileSystemResizePending` condition on the PVC, so the kubelet can run `NodeExpandVolume`.
4. **`external-snapshotter`:** Watches `VolumeSnapshot` objects. It calls `CreateSnapshot` and `DeleteSnapshot`, and manages `VolumeSnapshotContent`.
5. **`node-driver-registrar`:** Runs on each node in the DaemonSet. It fetches driver information through `NodeGetInfo`, then registers the CSI node plugin's Unix socket with the local `kubelet`.
</details>

<details>
<summary>7. Trace the exact difference between `ControllerPublishVolume`, `NodeStageVolume`, and `NodePublishVolume` when mounting an AWS EBS or GCP Persistent Disk (Production Kubernetes Chapter 4).</summary>

1. **`ControllerPublishVolume`** runs on the control plane and calls the cloud API. On AWS that is EC2 `AttachVolume`, and on GCP it is `attachDisk`. The hypervisor attaches the block device, such as `/dev/nvme1n1` or `/dev/sdb`, to the worker VM.
2. **`NodeStageVolume`** runs in the node plugin once per volume per node. It inspects the new device with `blkid`. If the device is unformatted, it runs `mkfs.ext4` or `mkfs.xfs`. Then it mounts the device on a node-global staging directory, `/var/lib/kubelet/plugins/kubernetes.io/csi/.../globalmount`.
3. **`NodePublishVolume`** runs in the node plugin once per pod that mounts the volume. It creates a Linux bind mount from the global staging directory to the pod's private volume path, `/var/lib/kubelet/pods/<pod-uid>/volumes/kubernetes.io~csi/<pv>/mount`.
</details>

<details>
<summary>8. Why must a CSI Node DaemonSet container configure `mountPropagation: Bidirectional` on its `/var/lib/kubelet/pods` volume mount?</summary>

By default, `mountPropagation: None` applies. A mount made inside a container's mount namespace stays in that container, invisible to the host and to other containers. The CSI node plugin runs in a DaemonSet container (`csi-node`). During `NodeStageVolume` and `NodePublishVolume`, it makes bind mounts that must show up on the host, because the kubelet and `runc` need them to pass into workload pods. So the container's mount of `/var/lib/kubelet` must set `mountPropagation: Bidirectional`.
</details>

<details>
<summary>9. What causes `Multi-Attach error for volume ... Volume is already exclusively attached to one node and can't be attached to another`, and how do you resolve it?</summary>

This happens when a pod that mounts an `RWO` (`ReadWriteOnce`) block volume on `node-a` is rescheduled to `node-b`, after `node-a` crashes suddenly or loses network. The kubelet on `node-a` is unreachable. So nothing can confirm that the old container unmounted the disk. The `VolumeAttachment` for `node-a` stays in place, which prevents two nodes from writing to the same `ext4` or `xfs` block device at once.

To resolve it, use one of two routes. You can wait for the attach/detach controller's `maxWaitForUnmountDuration`, which is 6 minutes, and it will force-detach the unhealthy node's volume. Or you can fence or power off `node-a` through its BMC or the cloud API, then apply the `node.kubernetes.io/out-of-service=nodeshutdown:NoExecute` taint to `node-a`. Kubernetes then detaches the volume at once and attaches it to `node-b`.
</details>

<details>
<summary>10. How does Online PVC Volume Expansion (`allowVolumeExpansion: true`) work in two phases (Production Kubernetes Chapter 4)?</summary>

Suppose you raise `spec.resources.requests.storage` on a PVC from `200Gi` to `500Gi`. Its StorageClass has `allowVolumeExpansion: true`. Expansion then runs in two phases.

1. **Controller expansion:** The external-resizer calls `ControllerExpandVolume`. It resizes the underlying cloud disk or Ceph RBD image from 200 GiB to 500 GiB. It also sets the `FileSystemResizePending` condition on the PVC.
2. **Node filesystem expansion:** When a pod mounts the volume, or the next time it mounts, the kubelet calls `NodeExpandVolume`. This runs `ResizeFS` (`resize2fs`) for `ext4` or `xfs_growfs` for `xfs`. The filesystem grows online to fill the 500 GiB device.
</details>

<details>
<summary>11. What is the difference between a CSI `VolumeSnapshot` and a real Disaster-Recovery Backup (`Velero` / `Kasten`)?</summary>

A `VolumeSnapshot` (`snapshot.storage.k8s.io/v1`) asks the storage array or cloud provider to take a point-in-time snapshot. Examples are an EBS snapshot, a GCP PD snapshot, or a Ceph RBD copy-on-write snapshot. Many on-premises CSI snapshots live on the same storage cluster or pool as the primary volume. So if that cluster fails catastrophically, both the PV and the snapshot are lost. A `VolumeSnapshot` also does not back up your Kubernetes manifests, such as StatefulSets, ConfigMaps, Secrets and Services. A complete solution like Velero or Kasten K10 pairs CSI snapshots with replication to an off-cluster object store, such as S3 or GCS. It backs up all the Kubernetes API resources together.
</details>

<details>
<summary>12. Why do FUSE-based CSI drivers (such as `gcsfuse`, `s3fs` / Mountpoint for S3, or `JuiceFS` in FUSE mode) sometimes fail with `Transport endpoint is not connected`, and what are their performance trade-offs?</summary>

Unlike kernel filesystem clients such as `nfs`, `lustre`, `wekafs`, `ext4` and `xfs`, a FUSE (Filesystem in Userspace) mount depends on a user-space daemon. That daemon reads and writes `/dev/fuse`.

1. **`Transport endpoint is not connected` (`ENOTCONN`):** If the FUSE daemon container crashes, gets OOM-killed, or restarts during a CSI DaemonSet upgrade while application pods still run, the file descriptor on `/dev/fuse` in those pods is orphaned. Every file operation then fails with that error. The fix is to restart the application pod. The exception is a driver with a FUSE pass-through or file-descriptor handover recovery proxy.
2. **Performance trade-off:** Every read or write that misses the page cache crosses the kernel-to-userspace boundary twice. The path runs from the app through VFS and `/dev/fuse` to the FUSE daemon, and back through VFS. This suits large sequential `.tar` shards, such as WebDataset, and model weight loads. It performs poorly on millions of tiny random `open()` and `stat()` calls.
</details>

<details>
<summary>13. How do `subPath` and `subPathExpr` work on shared `RWX` checkpoint volumes across distributed training ranks?</summary>

Suppose 64 training pods all mount the same shared RWX PVC, `checkpoints`. If they all write into the root directory with no coordination, their filenames can collide. `subPathExpr` solves this. It takes a Downward API environment variable, such as `POD_NAME` or `JOB_COMPLETION_INDEX`, and builds a path for each pod:

```yaml
env:
  - name: RANK_ID
    valueFrom: { fieldRef: { fieldPath: "metadata.annotations['batch.kubernetes.io/job-completion-index']" } }
volumeMounts:
  - name: ckpt
    mountPath: /ckpt/my-rank
    subPathExpr: runs/$(RUN_ID)/rank-$(RANK_ID)
```

The mount creates an isolated subdirectory for each worker, such as `/ckpt/runs/142/rank-0` and `rank-1`, and bind-mounts it automatically.
</details>

<details>
<summary>14. Why can a Pod write fail with `No space left on device` (`ENOSPC`) even when `df -h` shows 40% free disk space on the PVC?</summary>

The cause is inode exhaustion, which `df -i` shows as `IUse% = 100%`. A traditional `ext4` filesystem fixes its number of inodes when it is formatted. Suppose an ML preprocessing job writes 20 million tiny 4 KB image or JSON files to an `ext4` volume. Every inode gets used up while 40% of the byte capacity is still free.

The fixes are to pack training datasets into large sequential shard archives, such as `.tar` for WebDataset, `.parquet`, `.mds` or `.tfrecord`. You can also format large volumes with `xfs`, which allocates inodes dynamically, or choose a filesystem with higher inode density. And you should alert on `kubelet_volume_stats_inodes_used / kubelet_volume_stats_inodes > 0.8`.
</details>

<details>
<summary>15. In *Kubernetes: Up and Running* Chapter 16, how does the 3-replica MongoDB `StatefulSet` (`mongo-0`, `mongo-1`, `mongo-2`) bootstrap its replica set automatically using a `ConfigMap` and Headless Service?</summary>

1. The headless Service, with `name: mongo` and `clusterIP: None`, gives each pod a stable DNS name: `mongo-0.mongo.default.svc.cluster.local`, `mongo-1.mongo` and `mongo-2.mongo`.
2. A `StatefulSet` starts its pods one at a time, in ordinal order from `0` to `1` to `2`. The `mongo-init` script checks the pod's hostname.
   - When `mongo-0` starts, the script initialises the replica set with `rs.initiate({_id: "rs0", members: [{_id: 0, host: "mongo-0.mongo:27017"}]})`.
   - When `mongo-1` and `mongo-2` start, their init script connects to `mongo-0.mongo:27017` and runs `rs.add("<hostname>.mongo:27017")` to join the primary.
3. Each pod stores `/data/db` on its own PVC from `volumeClaimTemplates`, named `database-mongo-0..2`. Each pod also runs a `livenessProbe` with `mongo --eval "db.serverStatus()"`.
</details>

<details>
<summary>16. Compare the four best ways to distribute a 140 GB LLM model weight directory to 16 `vLLM` inference Pods scaling up simultaneously.</summary>

Suppose 16 pods read 140 GB each over the network at once. That is 16 times 140 GB, or 2.24 TB. A standard 2 GB/s NAS or cloud bucket gateway takes 18 minutes or more to start all the pods. There are four patterns that scale better.

1. **High-bandwidth parallel filesystem (`Lustre`, `WEKA` or `VAST` as an `RWX` or `ROX` PVC):** It delivers 50 to 200 GB/s of aggregate read throughput across nodes.
2. **Pre-populated node-local NVMe cache:** A DaemonSet syncs popular model weights onto each GPU node's local RAID-0 NVMe array, once. Inference pods mount that NVMe read-only at 20 to 40 GB/s. At 25 GB/s, 140 GB takes 140 / 25 = 5.6 seconds. Fluid, Alluxio or JuiceFS can manage the cache.
3. **Kubernetes `image` volume with an OCI model artifact and a P2P registry:** You package the weights as an OCI artifact and mount it through `volumes[].image`. Nodes share blocks peer to peer over the 100G or 400G cluster network, and they cache layers in `containerd`. Spegel or Dragonfly can provide the P2P registry.
4. **Parallel multipart object-store streaming into local NVMe `emptyDir`:** Tools such as `s5cmd`, `hf_transfer`, `tensorizer` or `safetensors` with mmap pull the weights over a fast network.
</details>

<details>
<summary>17. How do Asynchronous Two-Tier Checkpointing (`Local NVMe` -> `Durable Parallel FS / Object Store`) and Sharded Checkpointing (`torch.distributed.checkpoint`) minimize GPU training stall time?</summary>

Suppose a 512-GPU job saves a 1 TB distributed checkpoint, which is 1,000 GB, every 30 minutes.

- With a synchronous write to a 2 GB/s network volume, all 512 GPUs stall for 1000 / 2 = 500 seconds, or 8.3 minutes, on every checkpoint.
- With two-tier async and sharded checkpointing, the work splits into two stages.
  1. Each of the 64 nodes writes its own 15.6 GB shard, using `torch.distributed.checkpoint` or Megatron `dist_ckpt`. It writes straight to its local NVMe `emptyDir` or local PV at about 15 GB/s per node. The GPU stall is about 1 second.
  2. Training resumes at once. A background process or thread flushes the shards from local NVMe to the durable RWX parallel filesystem or to an S3 or GCS bucket. When all 64 shards succeed, it commits an atomic manifest.
</details>

<details>
<summary>18. What is a Kubernetes `Generic Ephemeral Volume` (`volumes[].ephemeral.volumeClaimTemplate`), and when is it better than `emptyDir`?</summary>

An `emptyDir` is just a directory on the node's root or kubelet filesystem, or in RAM as a `tmpfs`. A generic ephemeral volume is different. Kubernetes provisions a real CSI PersistentVolumeClaim for it, tied to the pod's lifecycle. The claim is created when the pod is scheduled and deleted when the pod is deleted. That lets a scratch volume use any CSI StorageClass, such as provisioned-IOPS NVMe block volumes, TopoLVM thin-provisioned LVMs with hardware disk quotas, or array-level encryption and snapshots. It also avoids leaving orphaned PVCs behind when a Job finishes.
</details>

<details>
<summary>19. What is required on a Kubernetes GPU node to use `GPUDirect Storage` (`GDS` / `cuFile`) inside a Pod?</summary>

GPUDirect Storage, or GDS, lets NVMe drives or RDMA-capable parallel filesystems, such as WEKA, VAST, Lustre, DDN EXAScaler or IBM Storage Scale, move data directly into and out of GPU HBM memory. The transfer uses `cuFileRead` and `cuFileWrite` over PCIe. It skips the host CPU page cache, so no bounce buffers are needed. To use GDS inside Kubernetes, you need three things.

1. The `nvidia-fs` (`nvidia_fs.ko`) kernel module, loaded on the host node, with `/dev/nvidia-fs*` exposed to the container. The NVIDIA GPU Operator manages this when you set `gds.enabled=true`.
2. A kernel-native CSI mount. Examples are native `wekafs`, `lustre`, or local NVMe with `xfs` or `ext4` mounted with `O_DIRECT` support. FUSE mounts cannot do GDS DMA.
3. The `IPC_LOCK` capability, and a `cufile.json` configured inside the container.
</details>

<details>
<summary>20. What does `CSINode` (`kubectl get csinodes -o yaml`) tell you when a Pod fails to schedule with `0/10 nodes are available: 10 node(s) exceed max volume count`?</summary>

Each CSI node plugin registers its capabilities in the node's `CSINode` object, under `spec.drivers[]`. That object tells you three things. It shows whether the CSI driver is installed and running on that node. It lists the `topologyKeys`, such as `["topology.kubernetes.io/zone"]`. And it gives `allocatable.count`, the maximum number of volumes from that driver one node can attach. For example, AWS EBS and GCP PD cap disk attachments per instance type at 16, 28 or 128. If pods on a node mount too many separate small PVCs, the scheduler blocks new pods with `exceed max volume count`.
</details>
