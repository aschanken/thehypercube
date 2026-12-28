# An agent kit made from an npm package: Node and the package under /opt/agent, which console mode mounts
# read-only into the room. Nothing is installed into the room's own image.
ARG NODE_IMAGE=node:22-bookworm-slim
FROM ${NODE_IMAGE}
ARG PACKAGE
# Build-time only: trust an extra CA bundle (for TLS-intercepting proxies) if one was staged.
COPY ca/ /tmp/hc-ca/
RUN if [ -s /tmp/hc-ca/bundle.crt ]; then npm config set cafile /tmp/hc-ca/bundle.crt; fi && \
    npm install -g --prefix /opt/agent ${PACKAGE} && \
    cp "$(command -v node)" /opt/agent/bin/node && \
    npm config delete cafile && rm -rf /root/.npm
VOLUME /opt/agent
