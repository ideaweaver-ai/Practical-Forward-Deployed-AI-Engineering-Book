"""CLI entrypoint for the standalone Kubernetes triage agent.

    python main.py "Why is my-nginx not running?"
    python main.py --snapshot
"""

from k8s_triage_agent.agent import main

if __name__ == "__main__":
    raise SystemExit(main())
