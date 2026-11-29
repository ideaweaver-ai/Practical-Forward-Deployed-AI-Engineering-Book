"""
Module entrypoint — same CLI as main.py.

    python -m k8s_triage_agent "Why is my-nginx not running?"
"""

from .agent import main

if __name__ == "__main__":
    raise SystemExit(main())
