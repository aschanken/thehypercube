ARG HC_BASE
FROM ${HC_BASE}
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*
# Start state: an empty /workspace with the public examples.
RUN rm -rf /workspace/* && mkdir -p /workspace
COPY examples/ /workspace/examples/
