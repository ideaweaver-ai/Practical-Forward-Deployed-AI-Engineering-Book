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
| [`goldens/triage_goldens.json`](goldens/triage_goldens.json) | Offline eval golden set (10 triage tickets) |
| [`evals/`](evals/) | Offline DeepEval suite for the triage agent |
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

## LangSmith prompts (separate entrypoint)

Externalized prompts live in LangSmith. The LangSmith variant is
`agents_langsmith.py` — it does **not** change `agent.py`.

1. Create an API key at [smith.langchain.com](https://smith.langchain.com) → **Settings → API Keys**
2. Put `LANGSMITH_API_KEY=...` in `.env`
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

Reports land in `eval_results/reports/` (gitignored). Optional env:
`TRIAGE_JUDGE_MODEL`, `TRIAGE_THRESHOLD`.
