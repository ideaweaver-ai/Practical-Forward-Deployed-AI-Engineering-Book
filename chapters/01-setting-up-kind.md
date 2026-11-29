# Chapter 1 — Setting Up a Local Kubernetes Lab with Kind

> **Goal.** Install a local Kubernetes cluster with [kind](https://kind.sigs.k8s.io/)
> (“Kubernetes in Docker”), seed three intentional failures, and confirm the
> cluster is ready for the plan-and-execute triage agent later in the book.
>
> **Repo reference.** Automation for this chapter lives in
> [`kind/`](../kind/) in
> [Practical-Forward-Deployed-AI-Engineering-Book](https://github.com/ideaweaver-ai/Practical-Forward-Deployed-AI-Engineering-Book).

---

## Why Kind for this book?

Production Kubernetes is the target environment for many forward-deployed AI
systems — triage agents, deploy bots, eval harnesses that need a real API
server. Spinning up cloud clusters for every reader is slow and expensive.

**Kind** runs Kubernetes nodes as Docker containers on your laptop. You get:

- A real `kubectl` API (not a mock)
- Fast create / delete cycles
- A stable context name (`kind-kind`) the agent can rely on
- Room to plant broken workloads the agent must diagnose

We deliberately keep the lab **small and broken on purpose**. The agent’s job
is diagnosis, not cluster administration.

---

## What you will build

After this chapter you will have:

1. Docker running locally
2. `kind` and `kubectl` on your `PATH`
3. A single-node cluster named `kind` (kubectl context: `kind-kind`)
4. Three seeded failure scenarios:

| Resource | Symptom | Root cause |
|---|---|---|
| Pod `crashloop-test` | CrashLoopBackOff | Container exits `1` after `sleep 5` |
| Pod `my-nginx` | ImagePullBackOff | Image name typo: `nginx1` |
| Service `broken-service` | Empty endpoints | Selector `app: wrong-label` |

---

## Prerequisites

| Tool | Why | Check |
|---|---|---|
| Docker Desktop (or Docker Engine) | Kind nodes are containers | `docker info` |
| kind | Creates the cluster | `kind version` |
| kubectl | Talks to the cluster | `kubectl version --client` |

Supported platforms for this lab: macOS, Linux, and Windows (WSL2 + Docker).

---

## Step 1 — Install Docker

### macOS

1. Install [Docker Desktop](https://www.docker.com/products/docker-desktop/).
2. Open Docker Desktop and wait until it says **Engine running**.
3. Verify:

```bash
docker info
docker run --rm hello-world
```

### Linux

Install Docker Engine from your distribution’s docs, then:

```bash
sudo systemctl enable --now docker
docker info
```

Add your user to the `docker` group if you do not want to use `sudo` for every
command, then log out and back in.

### Windows

Use **WSL2** with Docker Desktop’s WSL integration enabled. Run all following
commands inside your WSL distro.

---

## Step 2 — Install kind

### macOS (Homebrew)

```bash
brew install kind
kind version
```

### Linux / macOS (binary)

```bash
# Example for Apple Silicon; pick the asset that matches your OS/arch from
# https://github.com/kubernetes-sigs/kind/releases
curl -Lo ./kind "https://kind.sigs.k8s.io/dl/v0.31.0/kind-$(uname)-amd64"
chmod +x ./kind
sudo mv ./kind /usr/local/bin/kind
kind version
```

On Apple Silicon, prefer the `arm64` asset if you download the binary by hand
(`kind-darwin-arm64`), or use Homebrew as above.

### Windows (Chocolatey / Scoop / release binary)

```powershell
choco install kind
# or
scoop install kind
```

---

## Step 3 — Install kubectl

### macOS (Homebrew)

```bash
brew install kubectl
kubectl version --client
```

### Linux

Follow the official
[kubectl install guide](https://kubernetes.io/docs/tasks/tools/install-kubectl-linux/),
or install via your package manager when available.

### Windows

```powershell
choco install kubernetes-cli
```

You only need the **client**. Kind ships the server components inside the
node container.

---

## Step 4 — Create the cluster (automated)

Clone this book’s repository and run the setup script from the **repo root**:

```bash
git clone git@github.com:ideaweaver-ai/Practical-Forward-Deployed-AI-Engineering-Book.git
cd Practical-Forward-Deployed-AI-Engineering-Book

chmod +x kind/scripts/*.sh
./kind/scripts/setup.sh
```

What the script does:

1. Checks that `docker`, `kind`, and `kubectl` are available
2. Creates a cluster named `kind` using [`kind/cluster-config.yaml`](../kind/cluster-config.yaml) (skips create if it already exists)
3. Waits for nodes to become Ready
4. Applies the broken workloads under [`kind/manifests/`](../kind/manifests/)
5. Prints `kubectl get pods,svc` so you can see ImagePullBackOff / CrashLoop / the Service

Expected context after setup:

```bash
kubectl config current-context
# kind-kind
```

### Manual equivalent (if you prefer typing it yourself)

```bash
kind create cluster --name kind --config kind/cluster-config.yaml
kubectl wait --for=condition=Ready nodes --all --timeout=120s
kubectl apply -f kind/manifests/
kubectl get pods,svc -n default -o wide
```

---

## Step 5 — Verify the failure scenarios

```bash
./kind/scripts/verify.sh
```

You should see something like:

```text
OK:   pod 'crashloop-test' matches /CrashLoopBackOff|Error|Running/
OK:   pod 'my-nginx' matches /ImagePullBackOff|ErrImagePull/
OK:   pod 'web-backend' matches /Running/
OK:   service 'broken-service' has empty endpoints
Lab verification passed.
```

Inspect by hand:

```bash
kubectl get pods -n default
kubectl describe pod my-nginx -n default | tail -30
kubectl get endpoints broken-service -n default
```

Notes:

- `crashloop-test` may briefly show `Running` between restarts; wait a few
  seconds and it will flip to `CrashLoopBackOff` or `Error`.
- `my-nginx` shows `ErrImagePull` / `ImagePullBackOff` because `nginx1` does
  not exist.
- `broken-service` has a selector that matches **no** pods, so endpoints stay
  empty even though `web-backend` is healthy with label `app=web`.

---

## Step 6 — Reset and tear down

Before demos or evaluation runs, recreate the broken objects without deleting
the whole cluster:

```bash
./kind/scripts/reset.sh
```

When you are done for the day (frees Docker resources):

```bash
./kind/scripts/teardown.sh
# equivalent: kind delete cluster --name kind
```

---

## Connecting this lab to the triage agent

The agent in [`src/k8s_triage_agent/`](../src/k8s_triage_agent/) expects:

- A working `kubectl` on `PATH`
- Current context pointing at this lab (typically `kind-kind`)
- Workloads in the `default` namespace (override with `TRIAGE_NAMESPACE` /
  `TRIAGE_ALLOWED_NAMESPACES` if you change that)

Smoke-test the agent after Python setup (see the root README):

```bash
python main.py --snapshot
python main.py "Why is my-nginx not running?"
```

The planner prints a multi-step investigation plan; the executor calls
read-only kubectl tools; the responder returns a root-cause diagnosis grounded
in those step results.

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `Cannot connect to the Docker daemon` | Docker not running | Start Docker Desktop / `systemctl start docker` |
| `kind: command not found` | kind not on `PATH` | Reinstall; open a new shell |
| Cluster create hangs | Slow disk / first image pulls | Wait; check `docker ps`; retry |
| Context is not `kind-kind` | Another kubeconfig current-context | `kubectl config use-context kind-kind` |
| `my-nginx` is Running | Manifest was fixed by hand | `./kind/scripts/reset.sh` |
| `broken-service` has endpoints | Selector was edited | Reset manifests; confirm selector is `app: wrong-label` |
| Agent cannot reach cluster | Wrong context or no kubectl | `kubectl get pods`; fix `KUBECTL_BIN` if needed |

---

## What you should take away

1. Kind gives you a **real** Kubernetes API on a laptop.
2. For AI triage agents, a small cluster with **known failures** beats a perfect
   cluster — you need ground truth for demos and evals.
3. Automate create / seed / reset / delete so every reader and every CI job
   starts from the same world.

Next chapters build on this lab: the plan-and-execute triage agent, tools,
guardrails, and evaluation suites that score diagnosis quality against these
same three failures.
