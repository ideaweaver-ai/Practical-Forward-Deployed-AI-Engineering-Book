# Practical Forward-Deployed AI Engineering — Lab Code

Code and lab automation for a local Kind Kubernetes cluster and a
plan-and-execute triage agent that diagnoses real failures with read-only
`kubectl` tools.

## Layout

| Path | Purpose |
|---|---|
| [`kind/`](kind/) | Cluster config, broken manifests, setup/reset/teardown scripts |
| [`src/k8s_triage_agent/`](src/k8s_triage_agent/) | Plan-and-execute Kubernetes triage agent |
| [`frontend/app.py`](frontend/app.py) | Streamlit UI for asking triage questions |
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

## Triage agent (CLI)

```bash
python main.py --snapshot
python main.py "Why is my-nginx not running?"
```

## Triage agent (Streamlit UI)

```bash
streamlit run frontend/app.py
```

Then open the URL Streamlit prints (usually http://localhost:8501).

Requires `kubectl` on your `PATH` and context `kind-kind`.
