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
| [`.github/workflows/cd.yaml`](.github/workflows/cd.yaml) | Build & push the image to Amazon ECR |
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
pip install -e .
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

Runtime safety uses Guardrails Hub validators (not a custom yes/no judge service):

| Layer | Checks |
|---|---|
| Input | Prompt injection + Kubernetes topic |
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
pip install -e .                 # includes deepeval
python -m evals.eval_agent                 # all 10 goldens
python -m evals.eval_agent --only 1 3      # by 1-based index
python -m evals.eval_agent --id triage_01_imagepull
```

Reports land in `eval_results/reports/` (gitignored).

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
pip install -e .
python -m k8s_triage_agent.experimentation.execute_experiment_pipeline
python -m k8s_triage_agent.experimentation.execute_experiment_pipeline --only 1 6
```

## CD: build & push to Amazon ECR

[`.github/workflows/cd.yaml`](.github/workflows/cd.yaml) builds [`docker/Dockerfile`](docker/Dockerfile)
(Streamlit triage UI + agent + `kubectl`) and pushes to ECR.

**GitHub Actions secrets** (repo → Settings → Secrets):

| Secret | Purpose |
|---|---|
| `AWS_ACCESS_KEY_ID` | IAM user/role key with ECR push rights |
| `AWS_SECRET_ACCESS_KEY` | Matching secret |
| `ECR_REPOSITORY` | ECR repository name (must match `create-ecr-repo.sh`) |

Or set them with the helper (requires `gh auth login`):

```bash
export AWS_ACCESS_KEY_ID=AKIA...
export AWS_SECRET_ACCESS_KEY=...
./scripts/set-github-aws-secrets.sh
# prompts: also set ECR_REPOSITORY? [y/N]
```

Create the ECR repository once (idempotent; prompts for region and name):

```bash
./scripts/create-ecr-repo.sh
```

Use the same values in `.github/workflows/cd.yaml` (`AWS_REGION`,
`ECR_REPOSITORY`). CD can also create the repo if it is missing. Images are
tagged with the commit SHA and `latest`.

Run from the Actions tab (**CD Pipeline** → Run workflow), or push a change
under `src/`, `frontend/`, `docker/`, or `params.yaml` to `main`.

Local image check (optional):

```bash
docker build -f docker/Dockerfile -t k8s-triage-agent:local .
docker run --rm -p 8501:8501 --env-file .env k8s-triage-agent:local
```

Mount or inject a kubeconfig if the container should talk to a real cluster.
