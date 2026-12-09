---
id: "qb-03"
title: "Docker and containers question bank"
sidebar_label: "3. Docker and containers"
sidebar_position: 3
description: "Dockerfile instructions, images and layers, docker commands, and how containers use namespaces and cgroups."
---

# Docker and containers question bank

![Dockerfile, image layers and container](./img/qb-docker.svg)

*Figure D1: a Dockerfile builds layers; running it adds a writable layer, namespaces and cgroups.*

{/* notes:qb-docker */}
**Notes for this figure**

- Commands: docker build -t app:1.0 .   docker run -d --name app -p 8080:8080 -e KEY=v -v data:/data --memory 512m --cpus 1 app:1.0
- docker ps -a   docker logs -f app   docker exec -it app sh   docker inspect app   docker stats   docker stop / rm   docker images   docker history app:1.0
- docker push registry/app:1.0   docker pull   docker network ls   docker volume ls   docker system prune   docker compose up -d
- Layer cache: put rarely changing steps first (deps before code) so rebuilds reuse cache.   .dockerignore keeps junk and secrets out of the context.
- ENTRYPOINT = fixed program;  CMD = default arguments (replaceable at docker run).  Use the exec form ["a","b"] so signals reach your app (PID 1 gets SIGTERM).
- COPY vs ADD: prefer COPY (ADD also unpacks tar and fetches URLs).  RUN executes at build time; CMD at run time.  ENV lives in the image; ARG only at build.
- Small and safe: multi-stage build (build stage, then COPY --from=build into slim/distroless), non-root USER, pin versions, scan images, no secrets in layers.
- Docker vs Kubernetes: Docker is one engine on one host (containerd + runc underneath). Kubernetes schedules containers across many hosts through CRI.
- Port mapping -p HOST:CONTAINER = iptables DNAT + docker0 bridge (same mechanism as a Kubernetes NodePort).   PID 1 in the container must reap zombies (tini / --init).

{/* /notes */}

![What a container really is](./img/qb-linux-container.svg)

*Figure D2: a container is one Linux process with namespaces, cgroups, an overlay root and security filters.*

## A. Dockerfile

### 1. Which Dockerfile instructions must I know?
`FROM` base image; `WORKDIR` set directory; `COPY src dst` add files (prefer over `ADD`); `RUN` execute at **build** time (makes a layer); `ENV` set variables (stay in the image); `ARG` build-time variable only; `EXPOSE` documents a port (does not publish it); `USER` run as non-root; `ENTRYPOINT` the fixed program; `CMD` default arguments (replaceable at `docker run`); `HEALTHCHECK`; `LABEL`.

### 2. ENTRYPOINT vs CMD?
ENTRYPOINT is the program; CMD supplies default arguments. `docker run image extra` replaces CMD but not ENTRYPOINT (unless `--entrypoint`). Use the **exec form** `["python","app.py"]` so the app is PID 1 and receives SIGTERM; the shell form wraps it in `sh -c` and signals may not arrive.

### 3. How do you make an image small and fast to rebuild?
Order steps from least to most changing (copy `requirements.txt`, install, then copy code) to reuse the layer cache. Use slim or distroless bases, multi-stage builds, `.dockerignore`, combine `RUN` steps and clean caches in the same layer, and never put secrets in a layer (they stay in the history).

```dockerfile
FROM python:3.12-slim AS build
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim
WORKDIR /app
COPY --from=build /install /usr/local
COPY . .
USER 1000
ENTRYPOINT ["python"]
CMD ["app.py"]
```

### 4. What is an image layer?
Each filesystem-changing instruction creates a read-only layer identified by a hash. Layers are shared between images and cached. A running container adds one thin writable layer (copy-on-write via overlayfs). Delete the container and that layer is gone: use volumes for data.

### 5. Image vs container vs registry?
Image: immutable template. Container: a running (or stopped) instance. Registry: storage for images (Docker Hub, ECR, GCR, Harbor). `image:tag` can move; `image@sha256:...` is immutable. Use digests in production.

## B. Commands

### 6. The commands to know cold.
```bash
docker build -t app:1.0 .                 # build
docker run -d --name app -p 8080:8080 \
  -e KEY=value -v data:/data \
  --memory 512m --cpus 1 --restart unless-stopped app:1.0
docker ps -a ; docker logs -f app ; docker exec -it app sh
docker inspect app ; docker stats ; docker top app
docker stop app ; docker rm app ; docker rmi app:1.0
docker images ; docker history app:1.0
docker push registry/app:1.0 ; docker pull registry/app:1.0
docker network ls ; docker volume ls ; docker system df ; docker system prune
docker compose up -d ; docker compose logs -f ; docker compose down
```

### 7. A container exits immediately. What do you do?
`docker ps -a` (exit code), `docker logs`, `docker inspect --format '{{.State.ExitCode}} {{.State.OOMKilled}}'`. A container lives as long as PID 1. A command that finishes (or a shell with no TTY) ends it. 137 = killed (often OOM), 126/127 = cannot execute / not found, 1 = app error.

### 8. Volume vs bind mount vs tmpfs?
Volume: managed by Docker (`/var/lib/docker/volumes`), best for data. Bind mount: a host path mapped in (dev, config). tmpfs: RAM only, never on disk (secrets, scratch).

### 9. How does networking work with `-p 8080:80`?
Docker creates a bridge (`docker0`) with a veth pair per container, assigns private IPs, and adds an iptables DNAT rule from host port 8080 to the container's port 80, plus MASQUERADE for outbound traffic. This is the same mechanism as a Kubernetes NodePort. Network modes: `bridge` (default), `host` (shares the host stack, no isolation), `none`.
**Connects to:** `iptables -t nat -L DOCKER -n` shows the rule; `ip a` shows `docker0` and the `veth*` interfaces.

### 10. How do containers talk to each other?
On a user-defined bridge network they resolve each other by name through Docker's embedded DNS (127.0.0.11). On the default bridge only by IP. Compose creates a network per project.

## C. Namespaces and cgroups

### 11. What isolates a container from the host?
**Namespaces** (what it sees): pid, net, mnt, uts, ipc, user, cgroup. **Cgroups** (what it can use): cpu, memory, io, pids. Plus an overlayfs root, dropped **capabilities**, a **seccomp** syscall filter and AppArmor/SELinux. See Figure D2.
It is one kernel shared by all containers: the isolation is weaker than a VM, so a kernel bug can escape.

### 12. Show a namespace in action.
```bash
sudo unshare --pid --fork --mount-proc --uts bash   # new pid + uts namespaces
hostname demo; ps -ef                               # sees only itself; PID 1
lsns ; ls -l /proc/$$/ns                            # list namespaces
sudo nsenter -t <PID> -n ip a                       # enter a container's net ns
```

### 13. How are limits applied and observed?
`docker run --memory 512m --cpus 1` writes `memory.max` and `cpu.max` in the container's cgroup (`/sys/fs/cgroup/system.slice/docker-<id>.scope/`). Over memory: OOM kill (exit 137, `OOMKilled: true`). Over CPU: throttled (see `cpu.stat`). `docker stats` shows live use.

### 14. Why run as non-root, and what is a privileged container?
Root in a container is root-like on the host if it escapes. Use `USER`, drop capabilities (`--cap-drop ALL --cap-add NET_BIND_SERVICE`), read-only root (`--read-only`), no `--privileged` (which gives all devices and capabilities).

### 15. Docker vs containerd vs runc vs Kubernetes?
Docker is a developer-friendly engine; underneath it uses containerd (image management, lifecycle) which calls runc (creates the process with namespaces/cgroups per the OCI spec). Kubernetes talks to containerd (or CRI-O) through CRI and does not need Docker. `crictl` replaces `docker` on nodes.
**Connects to:** a pod is a set of containers sharing one network namespace (the "pause" container holds it).
