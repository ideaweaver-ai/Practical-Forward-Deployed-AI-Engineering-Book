# Kubernetes triage agent — Streamlit UI + LangGraph package (runtime only).
# Expects OPENAI_API_KEY (and optional LangSmith / guard settings) at runtime.
# kubectl talks to whatever kubeconfig you mount or inject (Kind, EKS, …).
#
# Deliberately excludes eval extras (deepeval / mlflow / dagshub) and the
# Guardrails RestrictToTopic Hub package (torch + NVIDIA CUDA wheels).

FROM python:3.12-slim

WORKDIR /app

# kubectl for read-only cluster tools used by the agent
ARG KUBECTL_VERSION=v1.37.0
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

# ---- dependency layer (stable; code changes should not reinstall wheels) ----
# Install from requirements.txt (runtime only). Keep the BuildKit pip cache
# mount and do NOT pass --no-cache-dir, or the mount is useless.
COPY requirements.txt ./
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r requirements.txt

# pyproject.toml declares readme="README.md"; stub it so hatch does not need
# the real README (.dockerignore omits *.md).
COPY pyproject.toml ./
RUN printf '%s\n' '# Practical-Forward-Deployed-AI-Engineering-Book' > README.md
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --no-deps .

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
