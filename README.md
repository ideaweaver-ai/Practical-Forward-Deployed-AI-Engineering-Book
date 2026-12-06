# Practical Forward Deployed AI Engineering

**A Hands-On Guide to Building, Deploying, Evaluating, and Scaling Production AI Systems**  
Prashant Lakhera

![Book cover — Practical Forward Deployed AI Engineering](docs/book-cover.jpg)

This repository is the **lab code** for the book: a Kubernetes triage agent you
build, evaluate, secure, deploy to EKS, and operate — with experiment tracking
and optional GPU inference via vLLM.

```text
Users → Web App → Kubernetes Triage Agent (Planner → Executor → Responder)
                      ↕ read-only APIs (pods, services, events, logs)
         Guardrails · Prompt Management · Evaluations · MLflow

GitHub → CI/CD → Container Registry → EKS / Autoscaling
Build → Evaluate & Secure → Deploy & Scale → Observe & Operate
```

## What you build

| Stage | In this repo |
|---|---|
| **Build** | Kind lab + LangGraph plan-and-execute agent + Streamlit UI |
| **Evaluate & Secure** | DeepEval goldens, Guardrails Hub, LangSmith prompts/traces |
| **Deploy & Scale** | Docker → ECR → EKS CD, Karpenter, optional vLLM on EKS |
| **Observe & Operate** | CloudWatch + Prometheus/Grafana; MLflow (DagsHub or self-hosted) |

## Layout

| Path | Purpose |
|---|---|
| [`kind/`](kind/) | Local cluster config, broken manifests, setup/reset/teardown |
| [`src/k8s_triage_agent/`](src/k8s_triage_agent/) | Agent, tools, prompts, guards, tracing, experiment pipelines |
| [`frontend/`](frontend/) | Streamlit UI for triage questions |
| [`params.yaml`](params.yaml) | Validated agent / prompt / eval / guard parameters |
| [`goldens/`](goldens/) + [`evals/`](evals/) | Offline DeepEval suite (10 golden tickets) |
| [`eval_results/reports/`](eval_results/reports/) | Sample report checked in; new runs are gitignored |
| [`docker/`](docker/) + [`deploy/k8s/`](deploy/k8s/) | Image + EKS manifests (Deployment + LoadBalancer) |
| [`.github/workflows/cd.yaml`](.github/workflows/cd.yaml) | Build → ECR → deploy to EKS |
| [`scripts/`](scripts/) | EKS/ECR, Karpenter, monitoring, MLflow server helpers |
| [`vllm-eks/`](vllm-eks/) | Self-contained EKS + vLLM GPU inference lab |
| [`docs/book-cover.jpg`](docs/book-cover.jpg) | Cover / architecture visual |

---

## Quick start (Kind + agent)

```bash
chmod +x kind/scripts/*.sh
./kind/scripts/setup.sh
./kind/scripts/verify.sh

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -U pip
pip install -e .                   # runtime (agent + Streamlit + guards)
# pip install -e ".[eval]"         # DeepEval + MLflow (+ DagsHub)
cp .env.example .env               # set OPENAI_API_KEY
```

| Resource | Symptom | Root cause |
|---|---|---|
| Pod `crashloop-test` | CrashLoopBackOff | Exits `1` after `sleep 5` |
| Pod `my-nginx` | ImagePullBackOff | Bad image `nginx1` |
| Service `broken-service` | No endpoints | Selector `app: wrong-label` |

```bash
python main.py --snapshot
python main.py "Why is my-nginx not running?"
streamlit run frontend/app.py      # usually http://localhost:8501
```

Requires `kubectl` on your `PATH` and context `kind-kind`.

---

## Parameters (`params.yaml`)

Validated with Pydantic on import. A missing key, unknown key, or wrong type
fails immediately.

| Section | Controls |
|---|---|
| `agent` | planner/worker models, LangGraph `recursion_limit` |
| `prompts` | LangSmith prompt names + optional tag |
| `evals` | judge model + pass threshold |
| `guards` | Hub validators, injection threshold, topics, ban list |

Optional env vars in `.env` still override models / judge settings when set.

---

## Guardrails AI (Hub)

| Layer | Checks |
|---|---|
| Input | Kubernetes topic + prompt injection |
| Action (plan) | Ban mutate / write kubectl wording |
| Tool output | Injection + secrets in kubectl text |
| Output | Secrets + topic on the final diagnosis |

Configure under `guards` in `params.yaml`. Set `guards.enabled: false` when
offline-evaling the unguarded agent (e.g. injection goldens). We do **not**
install Hub `RestrictToTopic` (avoids PyTorch/CUDA in the serving image).

---

## LangSmith (tracing + prompts)

**Tracing** uses agent addressing (same vars as LangSmith’s “Configure
environment” UI):

```bash
LANGSMITH_TRACING=true
LANGSMITH_ENDPOINT=https://api.smith.langchain.com
LANGSMITH_API_KEY=...
LANGSMITH_AGENT_ID=fde-book          # your Agent ID
LANGSMITH_AGENT_ENVIRONMENT=local
```

Do **not** also set `LANGSMITH_PROJECT` / `LANGCHAIN_PROJECT`.

**Prompts** (separate entrypoint — does not change `agent.py`):

```bash
python -m k8s_triage_agent.push_prompts
python -m k8s_triage_agent.agents_langsmith "Why is my-nginx not running?"
```

Prompts: `k8s-triage-planner`, `k8s-triage-executor`, `k8s-triage-responder`.
Optional: `LANGSMITH_PROMPT_TAG=production`. Unreachable Hub → fallback texts
in `prompts.py`.

---

## Offline evals

One live agent run per golden, then **four** metrics on that same run:

| Metric | What it checks |
|---|---|
| Task Completion | Did the triage task get done? |
| Plan Quality (sees cluster) | Plan vs the kubectl snapshot |
| Plan Adherence (custom) | Did the executor follow the plan? |
| Tool Correctness | Soft match vs `expected_tools` |

```bash
pip install -e ".[eval]"
python -m evals.eval_agent
python -m evals.eval_agent --only 1 3
python -m evals.eval_agent --id triage_01_imagepull
```

> **NOTE:** New runs write under `eval_results/reports/` (gitignored). One
> sample is checked in:
> [`eval_results/reports/agent_eval_20261129_2050.md`](eval_results/reports/agent_eval_20261129_2050.md).

---

## Experiment tracking (MLflow)

Each pipeline run logs params, metric averages, goldens, reports, prompts, and
code, tagged `stage=challenger`.

### Option A — DagsHub

```bash
# .env: DAGSHUB_REPO_OWNER, DAGSHUB_REPO_NAME, DAGSHUB_USER_TOKEN
python -m k8s_triage_agent.experimentation.execute_experiment_pipeline
python -m k8s_triage_agent.experimentation.execute_experiment_pipeline --only 1 6
```

### Option B — Self-hosted MLflow

```bash
./scripts/start-mlflow-server.sh          # terminal 1 → http://127.0.0.1:5000
python scripts/mlflow-first-run-example.py
python -m k8s_triage_agent.experimentation.execute_local_mlflow_pipeline --only 1 2
```

Defaults: `MLFLOW_TRACKING_URI=http://127.0.0.1:5000`, experiment
`k8s-triage-agent`. Data lives in gitignored `mlflow-data/`.

---

## CD: ECR + EKS

[`.github/workflows/cd.yaml`](.github/workflows/cd.yaml) builds
[`docker/Dockerfile`](docker/Dockerfile) → **ECR**, then deploys to **EKS**
(`deploy/k8s/`, namespace `triage`, LoadBalancer). Runtime image only — no
DeepEval/MLflow, no PyTorch/CUDA.

```bash
./scripts/create-ecr-repo.sh
./scripts/create-eks-cluster.sh   # often 15–20 min; recommend 1 × t3.xlarge
./scripts/set-github-aws-secrets.sh
./scripts/delete-eks-cluster.sh   # tear down when finished
```

| Secret | Purpose |
|---|---|
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | ECR + EKS |
| `ECR_REPOSITORY` | ECR repository name |
| `EKS_CLUSTER_NAME` | EKS cluster name |
| `OPENAI_API_KEY` | App on EKS |

Optional LangSmith secrets: `LANGSMITH_API_KEY`, `LANGSMITH_AGENT_ID`,
`LANGSMITH_AGENT_ENVIRONMENT`, `LANGSMITH_ENDPOINT`, `LANGSMITH_TRACING`.

Workflow region: `us-west-2`. After deploy, apply lab failures on EKS:

```bash
aws eks update-kubeconfig --name k8s-triage --region us-west-2
./scripts/apply-broken-lab.sh
```

### Karpenter (optional)

```bash
./scripts/install-karpenter.sh
./scripts/demo-karpenter-scale.sh
./scripts/demo-karpenter-scale.sh cleanup
```

### Monitoring (optional)

```bash
./scripts/install-cloudwatch-observability.sh
./scripts/install-prometheus-grafana.sh
# Grafana: admin / triage-lab  (change after first login)
```

---

## vLLM on EKS (GPU inference lab)

Self-contained folder: [`vllm-eks/`](vllm-eks/). See its README for cluster
create/delete and model install/test scripts.

```bash
cd vllm-eks
# follow vllm-eks/README.md — prereqs, create-cluster, install, run, test
```

---

## Local Docker check (optional)

```bash
docker build -f docker/Dockerfile -t k8s-triage-agent:local .
docker run --rm -p 8501:8501 --env-file .env k8s-triage-agent:local
```
