# syntax=docker/dockerfile:1

ARG UBUNTU_VERSION=24.04
ARG BAZELISK_VERSION=1.26.0

FROM ubuntu:${UBUNTU_VERSION} AS builder

ARG BAZELISK_VERSION

ENV DEBIAN_FRONTEND=noninteractive

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

RUN apt-get update -y -qq \
    && apt-get install -y -qq --no-install-recommends \
        binutils \
        build-essential \
        ca-certificates \
        curl \
        python3 \
        zstd \
    && rm -rf /var/lib/apt/lists/* \
    && curl -fsSL "https://github.com/bazelbuild/bazelisk/releases/download/v${BAZELISK_VERSION}/bazelisk-linux-amd64" \
        -o /usr/local/bin/bazel \
    && chmod 0755 /usr/local/bin/bazel

WORKDIR /usr/src/endgate

COPY . .

RUN --mount=type=cache,target=/root/.cache/bazel \
    --mount=type=cache,target=/root/.cache/bazelisk \
    --mount=type=cache,target=/root/.cache/rattle-bazel-disk-cache \
    --mount=type=cache,target=/root/.cache/bazel-repo \
    set -euo pipefail \
    && test -z "$(find crates test -name '*.axioms')" \
    && printf 'build --disk_cache=/root/.cache/rattle-bazel-disk-cache\nbuild --repository_cache=/root/.cache/bazel-repo\n' > user.bazelrc \
    && bazel build :endgate \
    && install -m 0755 target/bazel-bin/crates/endgate_bin/endgate.o3 /usr/local/bin/endgate \
    && rm -f user.bazelrc

FROM ubuntu:${UBUNTU_VERSION} AS final

LABEL org.opencontainers.image.title="Endgate" \
      org.opencontainers.image.description="A formally verified Minecraft: Bedrock Edition proxy written in Rattle." \
      org.opencontainers.image.licenses="AGPL-3.0-only" \
      org.opencontainers.image.vendor="EndstoneMC"

ENV TZ=UTC

RUN apt-get update -y -qq \
    && apt-get install -y -qq --no-install-recommends ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && (userdel --remove ubuntu || true) \
    && groupadd --gid 1000 endgate \
    && useradd --uid 1000 --gid 1000 --create-home --shell /usr/sbin/nologin endgate \
    && mkdir -p /data \
    && chown endgate:endgate /data

COPY --from=builder /usr/local/bin/endgate /usr/local/bin/endgate

USER endgate
WORKDIR /data
VOLUME ["/data"]

EXPOSE 19132/udp 19132/tcp

STOPSIGNAL SIGTERM

ENTRYPOINT ["/usr/local/bin/endgate"]
