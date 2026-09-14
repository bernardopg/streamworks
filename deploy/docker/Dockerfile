FROM python:3.11.16-slim-bookworm

ARG STREAMWORKS_UID=1000
ARG STREAMWORKS_GID=1000

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    STREAMWORKS_ROOT=/opt/streamworks

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates cron curl ffmpeg gzip jq procps rsync tar tini tor util-linux \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid "${STREAMWORKS_GID}" streamworks \
    && useradd --uid "${STREAMWORKS_UID}" --gid streamworks --create-home streamworks

WORKDIR /opt/streamworks
COPY --chown=streamworks:streamworks . /opt/streamworks

RUN find src tools/ci deploy/docker -type f -print0 \
    | sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1 > .image-digest \
    && chown streamworks:streamworks .image-digest


RUN python -m venv /opt/streamworks/.venv \
    && /opt/streamworks/.venv/bin/python -m pip install --no-cache-dir --upgrade pip \
    && /opt/streamworks/.venv/bin/python -m pip install --no-cache-dir -r requirements-runtime.txt \
    && /opt/streamworks/.venv/bin/python -m pip install --no-cache-dir -r deploy/docker/requirements-docker.txt \
    && /opt/streamworks/.venv/bin/python -m pip install --no-cache-dir -e . \
    && chmod +x streamworks tools/ci/*.sh tools/ci/*.py \
    && install -m 0644 deploy/docker/streamworks.cron /etc/cron.d/streamworks \
    && mkdir -p /run/lock /var/lib/tor \
    && chown streamworks:streamworks /run/lock \
    && chown debian-tor:debian-tor /var/lib/tor

# Trivy DS-0002: rodar como não-root por padrão. Os serviços que precisam de
# root (scheduler roda o daemon cron do sistema; tor ajusta o dono do
# datadir) fixam `user: root` no compose.yml.
USER streamworks

ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["/opt/streamworks/.venv/bin/python", "/opt/streamworks/streamworks", "version"]
