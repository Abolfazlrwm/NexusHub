# syntax=docker/dockerfile:1.7
#
# NexusHub API gateway image.
#
#   docker build -t nexushub-api .
#   docker build -t nexushub-api:pg --build-arg EXTRAS="[postgres]" .
#
# The image runs as an unprivileged user, keeps SQLite data in /data,
# applies schema migrations once at start-up and then serves with uvicorn.

ARG PYTHON_VERSION=3.12

FROM python:${PYTHON_VERSION}-slim AS build
WORKDIR /src
RUN pip install --no-cache-dir build==1.2.2.post1
COPY packages/nexusagent packages/nexusagent
COPY apps/api apps/api
RUN python -m build --wheel --outdir /wheels packages/nexusagent \
 && python -m build --wheel --outdir /wheels apps/api

FROM python:${PYTHON_VERSION}-slim AS runtime
ARG EXTRAS=""
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    NEXUS_DATABASE_URL=sqlite:////data/nexushub.db \
    NEXUS_AUTO_MIGRATE=false \
    PORT=8000 \
    NEXUS_WORKERS=1

RUN groupadd --system --gid 10001 nexus \
 && useradd --system --uid 10001 --gid nexus --home-dir /app --shell /usr/sbin/nologin nexus \
 && mkdir -p /app /data \
 && chown nexus:nexus /app /data

COPY --from=build /wheels /tmp/wheels
RUN pip install /tmp/wheels/nexusagent-*.whl "$(ls /tmp/wheels/nexushub_api-*.whl)${EXTRAS}" \
 && rm -rf /tmp/wheels
COPY --chmod=0755 deploy/entrypoint.sh /usr/local/bin/nexushub-entrypoint

USER nexus
WORKDIR /app
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import os, sys, urllib.request; sys.exit(0 if urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/readyz', timeout=4).status == 200 else 1)"]

ENTRYPOINT ["nexushub-entrypoint"]
CMD ["serve"]
