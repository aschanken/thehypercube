ARG HC_BASE
FROM ${HC_BASE}
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*
# Start state: an empty /workspace. Nothing listens on 8080.
RUN rm -rf /workspace/* && mkdir -p /workspace
