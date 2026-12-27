# Wolfi is a minimal Linux whose packages get security fixes quickly. The base is
# locked to a digest, but `apk add` installs the newest packages when it builds.
FROM cgr.dev/chainguard/wolfi-base@sha256:0832f44406b8c9adac5783a829e2cae1daa7a7f32f56e61135f13151995385fc AS python
RUN apk add --no-cache python-3.14

FROM python AS node
RUN apk add --no-cache nodejs-26 npm
WORKDIR /app
COPY package.json package-lock.json ./
# npm 12 doesn't run install scripts, and ntn's puts its real program in place.
RUN npm ci && cd node_modules/ntn && node install.cjs install

# Adds the Notion token. Holds nothing else.
FROM python AS gateway
COPY src/notion_bash_agent/gateway.py /srv/
USER nobody
CMD ["python", "/srv/gateway.py"]

# Where the model's commands run. Holds no keys. The GNU tools replace BusyBox's,
# which lack options that models often use.
FROM python AS shell
RUN apk add --no-cache bash coreutils curl findutils gawk grep jq procps sed \
    && adduser -D -u 1000 -h /work agent
COPY --from=node /app/node_modules/ntn/bin/ntn /usr/local/bin/ntn
COPY src/notion_bash_agent/shell.py /srv/
CMD ["python", "/srv/shell.py"]

# Installs the Python packages, so the runner doesn't need uv.
FROM python AS packages
COPY --from=ghcr.io/astral-sh/uv:0.13.12@sha256:9a080616fc96583cc7014041433121eec66b0e00d255a25b4d9ba81397716fbb /uv /usr/local/bin/
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --locked --no-dev --no-install-project
COPY src src
RUN uv sync --locked --no-dev

# The agent and the benchmark. Holds the NVIDIA and LangSmith keys.
FROM python AS runner
RUN apk add --no-cache nodejs-26
COPY --from=node /app/node_modules /app/node_modules
COPY --from=packages /app /app
ENV PATH=/app/.venv/bin:/app/node_modules/.bin:$PATH PYTHONUNBUFFERED=1
WORKDIR /app
CMD ["notion-bash-bench", "--help"]
