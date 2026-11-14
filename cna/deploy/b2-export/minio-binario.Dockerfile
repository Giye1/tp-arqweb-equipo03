# syntax=docker/dockerfile:1
FROM debian:bookworm-slim AS verified
ARG BINARY_URL
ARG BINARY_SHA256
ADD --checksum=sha256:${BINARY_SHA256} --chmod=0555 ${BINARY_URL} /download/binary

FROM debian:bookworm-slim AS runtime
ARG COMPONENT
ARG RELEASE
LABEL org.opencontainers.image.title="CNA ${COMPONENT}" \
      org.opencontainers.image.version="${RELEASE}" \
      org.opencontainers.image.source="https://github.com/minio/${COMPONENT}" \
      org.opencontainers.image.licenses="AGPL-3.0-only"
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl passwd \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --no-create-home app
COPY --from=verified /download/binary /usr/local/bin/${COMPONENT}
COPY --chmod=0555 minio-entrypoint.sh /usr/local/bin/cna-minio-entrypoint
ENV CNA_MINIO_COMPONENT=${COMPONENT} HOME=/tmp MC_CONFIG_DIR=/tmp/mc
USER 10001:10001
WORKDIR /tmp
ENTRYPOINT ["/usr/local/bin/cna-minio-entrypoint"]
CMD ["--help"]
