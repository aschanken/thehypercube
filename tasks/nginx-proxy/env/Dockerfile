ARG HC_BASE
FROM ${HC_BASE}
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends nginx \
    && rm -rf /var/lib/apt/lists/*
# IPv4 only, so the start state is identical on hosts without IPv6
RUN sed -i "/listen \\[::\\]/d" /etc/nginx/sites-available/default
COPY backends/ /opt/backends/
COPY static/ /srv/static/
COPY services.sh /hc/services.sh
RUN chmod 0755 /hc/services.sh && rm -rf /workspace/* && \
    printf 'Backends:\n  web  -> 127.0.0.1:5001 (HTML, WebSocket on /ws)\n  api  -> 127.0.0.1:5002 (JSON)\nStatic files: /srv/static\n' > /workspace/README.txt
