# Shared base for every TheHypercube sandbox.
# Ubuntu 24.04 with Python 3.12, common CLI tools, the shell audit hook and a tiny init.
ARG BASE=ubuntu:24.04
FROM ${BASE}

# Build-time only: trust an extra CA bundle (for TLS-intercepting proxies) if one was staged.
COPY ca/ /tmp/hc-ca/
RUN if [ -s /tmp/hc-ca/bundle.crt ]; then \
      sed -i 's|http://|https://|g' /etc/apt/sources.list.d/ubuntu.sources && \
      echo 'Acquire::https::CaInfo "/tmp/hc-ca/bundle.crt";' > /etc/apt/apt.conf.d/99hc-ca; \
    fi

RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      ca-certificates tini bash coreutils findutils procps iproute2 curl git jq less nano vim-tiny \
      sqlite3 python3 python3-venv python3-pip python3-pytest xz-utils file \
    && rm -rf /var/lib/apt/lists/*

# Keep the extra CA trusted for later build steps (pip, npm) in task images.
RUN if [ -s /tmp/hc-ca/bundle.crt ]; then cat /tmp/hc-ca/bundle.crt >> /etc/ssl/certs/ca-certificates.crt; fi
ENV PIP_BREAK_SYSTEM_PACKAGES=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    LANG=C.UTF-8 \
    BASH_ENV=/etc/hc/audit.sh

COPY audit.sh /etc/hc/audit.sh
COPY hc-init /usr/local/bin/hc-init
RUN chmod 0755 /usr/local/bin/hc-init && chmod 0644 /etc/hc/audit.sh && \
    echo '. /etc/hc/audit.sh' >> /etc/bash.bashrc && \
    mkdir -p /var/log/hc /workspace /hc && chmod 1777 /var/log/hc

WORKDIR /workspace
ENTRYPOINT ["/usr/bin/tini", "-s", "--", "/usr/local/bin/hc-init"]
