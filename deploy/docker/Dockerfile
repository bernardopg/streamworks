FROM python:3.14.10-slim-trixie@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604

ARG STREAMWORKS_UID=1000
ARG STREAMWORKS_GID=1000

# MALLOC_ARENA_MAX=2: o ffmpeg 7 (trixie) é multithread mesmo com -threads 1
# e cada thread ganha uma arena glibc de 64 MiB de espaço de endereço. Sob o
# prlimit --as de IPTV_FFMPEG_MEMORY_LIMIT_MIB (640) isso esgotava o limite:
# get_buffer()/pthread_create() falhavam e streams bons viravam inválidos.
# Amostra A/B de 2026-11-14 com regressões do bookworm->trixie: 3/12 sem o
# limite, 12/12 com ele.
ENV DEBIAN_FRONTEND=noninteractive \
    MALLOC_ARENA_MAX=2 \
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

# Toda dependência entra por hash (requirements-*.txt); o pacote em si entra
# sem dependências e sem ambiente de build isolado, que baixaria o backend de
# build fora dos pins. O pip da imagem base basta: atualizá-lo aqui seria um
# download sem versão nem hash.
#
# As dependências vêm antes do código: um commit que não mexe nelas reaproveita
# esta camada. O host de publicação (2 núcleos) reconstrói a imagem a cada
# merge (OPS-01), e com o código copiado antes ele reinstalava tudo.
COPY requirements-runtime.txt /opt/streamworks/
COPY deploy/docker/requirements-docker.txt deploy/docker/requirements-build.txt \
     /opt/streamworks/deploy/docker/
RUN python -m venv /opt/streamworks/.venv \
    && /opt/streamworks/.venv/bin/python -m pip install --no-cache-dir --require-hashes \
       -r requirements-runtime.txt -r deploy/docker/requirements-docker.txt \
       -r deploy/docker/requirements-build.txt

COPY --chown=streamworks:streamworks . /opt/streamworks

RUN find src tools/ci deploy/docker -type f -print0 \
    | sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1 > .image-digest \
    && chown streamworks:streamworks .image-digest \
    && /opt/streamworks/.venv/bin/python -m pip install --no-cache-dir --no-deps \
       --no-build-isolation -e . \
    && chmod +x streamworks tools/ci/*.sh tools/ci/*.py \
    && install -m 0644 deploy/docker/streamworks.cron /etc/cron.d/streamworks \
    && mkdir -p /run/lock /var/lib/tor \
    && chown streamworks:streamworks /run/lock \
    && install -d -m 0750 -o streamworks -g streamworks /run/streamworks \
    && chown debian-tor:debian-tor /var/lib/tor

# Trivy DS-0002: rodar como não-root por padrão. Os serviços que precisam de
# root (scheduler roda o daemon cron do sistema; tor ajusta o dono do
# datadir) fixam `user: root` no compose.yml.
USER streamworks

# Commit do código, no fim para não invalidar o cache das camadas acima.
# STREAMWORKS_REVISION também fica no ambiente: o Control Room mostra em
# /api/state a revisão que roda (OPS-03), sem .git dentro da imagem.
ARG STREAMWORKS_REVISION=unknown
LABEL org.opencontainers.image.revision="${STREAMWORKS_REVISION}"
ENV STREAMWORKS_REVISION="${STREAMWORKS_REVISION}"

ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["/opt/streamworks/.venv/bin/python", "/opt/streamworks/streamworks", "version"]
