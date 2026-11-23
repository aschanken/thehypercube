#!/bin/bash
# Boot script for the nginx-proxy sandbox: the two backends, then nginx if its config is valid.
mkdir -p /var/log/hc
python3 /opt/backends/echo_backend.py web 5001 &
python3 /opt/backends/echo_backend.py api 5002 &
sleep 0.5
if nginx -t 2>/dev/null; then nginx; else echo "nginx config invalid; nginx not started"; fi
wait
