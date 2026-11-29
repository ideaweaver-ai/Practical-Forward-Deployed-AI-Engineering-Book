# Practical Forward-Deployed AI Engineering

Companion repository for the book
[Practical-Forward-Deployed-AI-Engineering-Book](https://github.com/ideaweaver-ai/Practical-Forward-Deployed-AI-Engineering-Book).

This repo starts with a **local Kind Kubernetes lab** and a **plan-and-execute
triage agent** that diagnoses real cluster failures with read-only `kubectl`
tools.

## Repository map

| Path | Purpose |
|---|---|
| [`chapters/01-setting-up-kind.md`](chapters/01-setting-up-kind.md) | Book chapter: install Docker, kind, kubectl; create and verify the lab |
| [`kind/`](kind/) | Automation: cluster config, broken manifests, setup/reset/teardown scripts |
| [`src/k8s_triage_agent/`](src/k8s_triage_agent/) | Plan-and-execute Kubernetes triage agent |
| [`main.py`](main.py) | CLI entrypoint for the agent |

## 1. Set up the Kind lab

Full walkthrough: **[Chapter 1 — Setting Up Kind](chapters/01-setting-up-kind.md)**.

```bash
chmod +x kind/scripts/*.sh
./kind/scripts/setup.sh
./kind/scripts/verify.sh
```

## 2. Run the triage agent

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -U pip
pip install -e .
cp .env.example .env               # set OPENAI_API_KEY
```

```bash
python main.py --snapshot
python main.py "Why is my-nginx not running?"
```

Requires `kubectl` on your `PATH` and context `kind-kind` (created by the Kind lab).

## Lab failure scenarios

| Resource | Symptom | Root cause |
|---|---|---|
| Pod `crashloop-test` | CrashLoopBackOff | Exits `1` after `sleep 5` |
| Pod `my-nginx` | ImagePullBackOff | Bad image `nginx1` |
| Service `broken-service` | No endpoints | Selector `app: wrong-label` |
