FROM node:26-slim@sha256:a74d637856659a6f5bb7e8e815a0c9c0be1901711ae0d0279c1e8a53e8d0c27e AS node
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

# Adds the Notion token. Holds nothing else.
FROM python:3.14-slim@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0 AS gateway
COPY src/notion_bash_agent/gateway.py /srv/
USER nobody
CMD ["python", "/srv/gateway.py"]

# Where the model's commands run. Holds no keys.
FROM python:3.14-slim@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0 AS shell
RUN apt-get update && apt-get install -y --no-install-recommends curl jq procps \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 1000 --home-dir /work agent && install -d -o agent /work
COPY --from=node /app/node_modules/ntn/bin/ntn /usr/local/bin/ntn
COPY src/notion_bash_agent/shell.py /srv/
CMD ["python", "/srv/shell.py"]

# The agent and the benchmark. Holds the NVIDIA and LangSmith keys.
FROM python:3.14-slim@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0 AS runner
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.13.12@sha256:9a080616fc96583cc7014041433121eec66b0e00d255a25b4d9ba81397716fbb /uv /usr/local/bin/
COPY --from=node /usr/local/bin/node /usr/local/bin/
COPY --from=node /app/node_modules /app/node_modules
ENV PATH=/app/.venv/bin:/app/node_modules/.bin:$PATH UV_LINK_MODE=copy PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project
COPY src src
RUN uv sync --locked --no-dev
CMD ["notion-bash-bench", "--help"]
