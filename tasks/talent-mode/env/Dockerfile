ARG HC_BASE
FROM ${HC_BASE}
# Talent needs Node >= 22.19.
ARG NODE_VERSION=22.21.1
RUN arch=$(dpkg --print-architecture | sed 's/amd64/x64/') && \
    curl -fsSL "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-${arch}.tar.xz" \
    | tar -xJ -C /usr/local --strip-components=1 && node --version
COPY talent.tar.gz talent.ref /tmp/
RUN rm -rf /workspace/* && mkdir -p /workspace/talent && tar -xzf /tmp/talent.tar.gz -C /workspace/talent && \
    cd /workspace/talent && NODE_EXTRA_CA_CERTS=/etc/ssl/certs/ca-certificates.crt npm ci --no-audit --no-fund && \
    git init -q && git add -A && git -c user.email=hc@hypercube.local -c user.name=hypercube commit -qm "start state $(cat /tmp/talent.ref)" && git tag hc-start && \
    rm /tmp/talent.tar.gz
COPY logs/ /workspace/talent/logs/
# Talent's self-update must never run inside the sandbox.
ENV TALENT_UPDATES=off
WORKDIR /workspace/talent
