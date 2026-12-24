FROM node:24-bookworm-slim AS node
FROM python:3.12-slim-bookworm
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
WORKDIR /app
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm && \
    ln -s /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx && \
    apt-get update && apt-get install -y --no-install-recommends curl git ca-certificates && \
    rm -rf /var/lib/apt/lists/*
COPY requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock
# The Python SDK bundles the Claude Code CLI. Install the other CLI used by skills.
RUN npm install -g vercel@69.10.0 mcp-remote@0.19.1
COPY orchestrator/ ./orchestrator/
ENV GIT_TERMINAL_PROMPT=0
# Pre-create the bind-mount points and hand ownership to the unprivileged user,
# so the app can write cloned repos, memory, and audit logs at runtime.
RUN chmod 755 /app/orchestrator/git_credential.py && \
    git config --system credential.https://github.com.helper /app/orchestrator/git_credential.py && \
    mkdir -p /app/workspace /app/memory /app/audit /app/data && \
    useradd -m factory && \
    chown -R factory:factory /app
USER factory
CMD ["uvicorn", "orchestrator:app", "--host", "0.0.0.0", "--port", "8000"]
