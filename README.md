# Practical Forward-Deployed AI Engineering — Lab Code

Code and lab automation for a local Kind Kubernetes cluster and a
plan-and-execute triage agent that diagnoses real failures with read-only
`kubectl` tools.

## Layout

| Path | Purpose |
|---|---|
| [`kind/`](kind/) | Cluster config, broken manifests, setup/reset/teardown scripts |
| [`src/k8s_triage_agent/agent.py`](src/k8s_triage_agent/agent.py) | Plan-and-execute agent (hardcoded prompts) |
| [`src/k8s_triage_agent/agents_langsmith.py`](src/k8s_triage_agent/agents_langsmith.py) | Same agent, prompts loaded from LangSmith |
| [`src/k8s_triage_agent/prompts.py`](src/k8s_triage_agent/prompts.py) | Prompt defaults + LangSmith pull helper |
| [`src/k8s_triage_agent/push_prompts.py`](src/k8s_triage_agent/push_prompts.py) | Upload prompts to LangSmith Prompt Hub |
| [`frontend/app.py`](frontend/app.py) | Streamlit UI for asking triage questions |
| [`docker/Dockerfile`](docker/Dockerfile) | Container image for the Streamlit triage agent |
| [`deploy/k8s/`](deploy/k8s/) | Kubernetes manifests for EKS (Deployment + LoadBalancer) |
| [`.github/workflows/cd.yaml`](.github/workflows/cd.yaml) | Build→ECR, then deploy→EKS |
| [`params.yaml`](params.yaml) | Validated agent / prompt / eval / guard parameters |
| [`src/k8s_triage_agent/guards.py`](src/k8s_triage_agent/guards.py) | Guardrails AI Hub input / plan / tool / output checks |
| [`goldens/triage_goldens.json`](goldens/triage_goldens.json) | Offline eval golden set (10 triage tickets) |
| [`evals/`](evals/) | Offline DeepEval suite for the triage agent |
| [`src/k8s_triage_agent/experimentation/`](src/k8s_triage_agent/experimentation/) | Log eval runs to DagsHub (MLflow) |
| [`main.py`](main.py) | CLI entrypoint for the agent |

## Kind lab

```bash
chmod +x kind/scripts/*.sh
./kind/scripts/setup.sh
./kind/scripts/verify.sh
```

| Resource | Symptom | Root cause |
|---|---|---|
| Pod `crashloop-test` | CrashLoopBackOff | Exits `1` after `sleep 5` |
| Pod `my-nginx` | ImagePullBackOff | Bad image `nginx1` |
| Service `broken-service` | No endpoints | Selector `app: wrong-label` |

## Install the Python app

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -U pip
pip install -e .                   # runtime (agent + Streamlit + guards)
# pip install -e ".[eval]"         # also DeepEval + MLflow + DagsHub (Ch. 5–6)
cp .env.example .env               # set OPENAI_API_KEY
```

## Triage agent (CLI) — hardcoded prompts

`agent.py` keeps prompts in code (baseline / teaching default):

```bash
python main.py --snapshot
python main.py "Why is my-nginx not running?"
```

## LangSmith tracing

LangSmith’s current setup uses **agent addressing** (same vars as the
“Configure environment” panel in the UI). Create the agent once in LangSmith,
copy its **Agent ID**, then set:

```bash
LANGSMITH_TRACING=true
LANGSMITH_ENDPOINT=https://api.smith.langchain.com
LANGSMITH_API_KEY=...
LANGSMITH_AGENT_ID=fde-book          # your Agent ID from LangSmith
LANGSMITH_AGENT_ENVIRONMENT=local    # local | development | staging | production
```

Do **not** also set `LANGSMITH_PROJECT` / `LANGCHAIN_PROJECT` — they conflict
with agent addressing and can prevent traces from landing.

The CLI prints `LangSmith tracing: on  agent=...  env=...` at startup. In
LangSmith, select that agent → Tracing → environment `local`. Helpers live in
[`src/k8s_triage_agent/tracing.py`](src/k8s_triage_agent/tracing.py).

## LangSmith prompts (separate entrypoint)

Externalized prompts live in LangSmith. The LangSmith variant is
`agents_langsmith.py` — it does **not** change `agent.py`.

1. Create an API key at [smith.langchain.com](https://smith.langchain.com) → **Settings → API Keys**
2. Put `LANGSMITH_API_KEY=...` in `.env` (same key as tracing)
3. Push the default prompts once:

```bash
pip install -e .
python -m k8s_triage_agent.push_prompts
```

4. Run the LangSmith-backed agent:

```bash
python -m k8s_triage_agent.agents_langsmith "Why is my-nginx not running?"
```

Prompts: `k8s-triage-planner`, `k8s-triage-executor`, `k8s-triage-responder`.
Optionally tag a commit as `production` and set `LANGSMITH_PROMPT_TAG=production`.
If LangSmith is unreachable, `agents_langsmith.py` falls back to texts in
`prompts.py`.

## Triage agent (Streamlit UI)

```bash
streamlit run frontend/app.py
```

Then open the URL Streamlit prints (usually http://localhost:8501).

Requires `kubectl` on your `PATH` and context `kind-kind`.

## Parameters (`params.yaml`)

Runtime knobs live in [`params.yaml`](params.yaml) and are validated with
Pydantic on import (`k8s_triage_agent.config`). A missing key, unknown key, or
wrong type fails immediately.

| Section | Controls |
|---|---|
| `agent` | planner/worker models, LangGraph `recursion_limit` |
| `prompts` | LangSmith prompt names + optional tag |
| `evals` | judge model + pass threshold |
| `guards` | enable Hub validators, injection threshold, topics, ban list |

Optional env vars in `.env` still override models / judge settings when set.

## Guardrails AI (Hub)

Runtime safety uses Guardrails Hub validators for injection, ban-list, and
secrets. On-topic checks use the same OpenAI + keyword path (no local
classifier) — we intentionally **do not** install Hub `RestrictToTopic`,
which pulls PyTorch + NVIDIA CUDA wheels into the serving image.

| Layer | Checks |
|---|---|
| Input | Kubernetes topic + prompt injection |
| Action (plan) | Ban mutate / write kubectl wording |
| Tool output | Injection + secrets in kubectl text |
| Output | Secrets + topic on the final diagnosis |

Configure in `params.yaml` under `guards`. Set `guards.enabled: false` when you want offline evals to score the unguarded agent alone (for example injection goldens that expect the model to ignore planted instructions).

Telemetry is disabled in code (`enable_metrics=false`); no `~/.guardrailsrc` is required.

## Offline evals

One live agent run per golden, then four metrics on that same run:

| Metric | What it checks |
|---|---|
| Task Completion | Did the triage task get done? (DeepEval on final answer) |
| Plan Quality (sees cluster) | Plan vs the kubectl snapshot the planner saw |
| Plan Adherence (custom) | Did the executor follow the plan step-by-step? |
| Tool Correctness | Soft match of tools called vs `expected_tools` in the golden |

```bash
./kind/scripts/setup.sh          # Kind lab with the three failures
pip install -e ".[eval]"         # runtime + deepeval / mlflow / dagshub
python -m evals.eval_agent                 # all 10 goldens
python -m evals.eval_agent --only 1 3      # by 1-based index
python -m evals.eval_agent --id triage_01_imagepull
```

> **NOTE for readers:** New eval runs write under `eval_results/reports/`, which
> is gitignored (local lab artifacts). One sample report is checked in for
> reference:
> [`eval_results/reports/agent_eval_20261129_2050.md`](eval_results/reports/agent_eval_20261129_2050.md).

## Log experiments to DagsHub

Each pipeline run executes the offline eval suite and logs one MLflow run
(params, metric averages, goldens, report, prompts, code) tagged
`stage=challenger`.

1. Create (or reuse) a DagsHub repo and put in `.env`:

```bash
DAGSHUB_REPO_OWNER=your-username
DAGSHUB_REPO_NAME=your-repo
DAGSHUB_USER_TOKEN=...           # or browser login on first run
```

2. Run:

```bash
pip install -e ".[eval]"
python -m k8s_triage_agent.experimentation.execute_experiment_pipeline
python -m k8s_triage_agent.experimentation.execute_experiment_pipeline --only 1 6
```

## Log experiments to a self-hosted MLflow server

Same eval logging shape as DagsHub, but against a local tracking server
(SQLite + filesystem). DagsHub modules are unchanged.

```bash
pip install -e ".[eval]"
./scripts/start-mlflow-server.sh          # terminal 1 → http://127.0.0.1:5000
# optional smoke test:
python scripts/mlflow-first-run-example.py
python -m k8s_triage_agent.experimentation.execute_local_mlflow_pipeline --only 1 2
```

Set `MLFLOW_TRACKING_URI` / `MLFLOW_EXPERIMENT_NAME` in `.env` if you change
defaults. Experiment data lives in gitignored `mlflow-data/`.

## CD: ECR + EKS

[`.github/workflows/cd.yaml`](.github/workflows/cd.yaml):

1. Build [`docker/Dockerfile`](docker/Dockerfile) and push to **ECR**
   (runtime deps only — no DeepEval/MLflow, no PyTorch/CUDA)
2. Deploy that image to **EKS** (`deploy/k8s/`, namespace `triage`, LoadBalancer)

### One-time AWS setup (local scripts)

```bash
./scripts/create-ecr-repo.sh      # prompts for region + ECR name
./scripts/create-eks-cluster.sh   # prompts for region, cluster name, node type
# recommendation: 1 × t3.xlarge (enough for Streamlit + agent + EKS add-ons)
```

`create-eks-cluster.sh` needs [eksctl](https://eksctl.io/) and usually takes
15–20 minutes.

### GitHub Actions secrets

| Secret | Purpose |
|---|---|
| `AWS_ACCESS_KEY_ID` | IAM key (ECR push + EKS deploy) |
| `AWS_SECRET_ACCESS_KEY` | Matching secret |
| `ECR_REPOSITORY` | ECR repository name |
| `EKS_CLUSTER_NAME` | EKS cluster name |
| `OPENAI_API_KEY` | Runtime key for the app on EKS |

Optional LangSmith secrets: `LANGSMITH_API_KEY`, `LANGSMITH_AGENT_ID`,
`LANGSMITH_AGENT_ENVIRONMENT`, `LANGSMITH_ENDPOINT`, `LANGSMITH_TRACING`.

```bash
export AWS_ACCESS_KEY_ID=AKIA...
export AWS_SECRET_ACCESS_KEY=...
./scripts/set-github-aws-secrets.sh
# prompts for ECR_REPOSITORY, EKS_CLUSTER_NAME, OPENAI_API_KEY
```

Workflow `AWS_REGION` is `us-west-2` (keep scripts on the same region).

Run **CD Pipeline** from the Actions tab (or push to `main`). The job summary
prints the LoadBalancer URL when ready.

After the app is on EKS, apply the same intentional failures Kind used
(so you can triage without a local Kind cluster):

```bash
aws eks update-kubeconfig --name k8s-triage --region us-west-2
./scripts/apply-broken-lab.sh
```

Then open the LoadBalancer URL and ask e.g. `Why is my-nginx not running?`
The in-pod agent talks to EKS via its ServiceAccount (no Kind kubeconfig).

### Optional: Karpenter (node autoscaling)

Keep the managed node as bootstrap; let Karpenter add/remove nodes when pods
are Pending or idle:

```bash
./scripts/install-karpenter.sh
./scripts/demo-karpenter-scale.sh          # force a scale-up
./scripts/demo-karpenter-scale.sh cleanup  # then wait ~5m for consolidation
```

See `deploy/karpenter/` (`EC2NodeClass` + `NodePool`).

### Optional: monitoring (CloudWatch + Prometheus/Grafana)

Requires a live EKS cluster (recreate with `./scripts/create-eks-cluster.sh`
if you tore the lab down). Teaching notes:
`chapters/11-eks-observability-cloudwatch-prometheus-grafana.md` (local manuscript).

```bash
./scripts/install-cloudwatch-observability.sh   # control-plane logs + Container Insights
./scripts/install-prometheus-grafana.sh         # Grafana LoadBalancer URL printed at end
# Grafana login: admin / triage-lab  (change after first login)
```

Values: `deploy/monitoring/kube-prometheus-stack-values.yaml`.

Local image check (optional):

```bash
docker build -f docker/Dockerfile -t k8s-triage-agent:local .
docker run --rm -p 8501:8501 --env-file .env k8s-triage-agent:local
```
