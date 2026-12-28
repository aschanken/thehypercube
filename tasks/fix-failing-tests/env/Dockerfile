ARG HC_BASE
FROM ${HC_BASE}
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*
# Start state: the library is copied into /workspace/shiftkit from fixtures/.
RUN rm -rf /workspace/* && mkdir -p /workspace
