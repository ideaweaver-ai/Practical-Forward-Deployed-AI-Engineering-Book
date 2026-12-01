# Kubernetes triage agent — Streamlit UI + LangGraph package.
# Expects OPENAI_API_KEY (and optional LangSmith / guard settings) at runtime.
# kubectl talks to whatever kubeconfig you mount or inject (Kind, EKS, …).

FROM python:3.12-slim

WORKDIR /app

# kubectl for read-only cluster tools used by the agent
ARG KUBECTL_VERSION=v1.31.4
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates \
    && curl -fsSL -o /usr/local/bin/kubectl \
         "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl" \
    && chmod +x /usr/local/bin/kubectl \
    && apt-get purge -y curl \
    && apt-get autoremove -y \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src \
    STREAMLIT_SERVER_HEADLESS=true \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

# Dependency layer first (code changes should not always reinstall wheels).
# pyproject.toml declares readme="README.md"; create a stub so pip/hatch do not
# require README.md from the build context (.dockerignore may omit *.md).
COPY pyproject.toml ./
RUN printf '%s\n' '# llmops-book' > README.md
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --no-cache-dir .

COPY frontend ./frontend
COPY params.yaml ./params.yaml

# Quiet Guardrails Hub telemetry inside the image
RUN printf 'enable_metrics=false\nuse_remote_inferencing=false\n' > /root/.guardrailsrc

EXPOSE 8501

CMD ["streamlit", "run", "frontend/app.py", \
     "--server.port=8501", \
     "--server.address=0.0.0.0", \
     "--server.headless=true", \
     "--browser.gatherUsageStats=false"]
