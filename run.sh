#!/bin/sh
# Start the containers and run a command in the runner, such as:
#   ./run.sh notion-bash-agent bash "task"
#   ./run.sh notion-bash-bench --out results/pilot --repeats 1
set -eu
cd "$(dirname "$0")"
mkdir -p results # or Docker makes it, owned by root
HOST_UID=$(id -u) HOST_GID=$(id -g) GIT_COMMIT=$(git describe --always --dirty)
export HOST_UID HOST_GID GIT_COMMIT
docker compose --profile run build --quiet
docker compose up --detach --wait
exec docker compose run --rm runner "$@"
