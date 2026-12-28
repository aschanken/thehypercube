#!/bin/bash
# Reference solution for nginx-proxy.
set -euo pipefail
cat > /etc/nginx/sites-available/hypercube <<'CONF'
map $http_upgrade $connection_upgrade {
    default upgrade;
    ''      close;
}

upstream web_backend { server 127.0.0.1:5001; }
upstream api_backend { server 127.0.0.1:5002; }

server {
    listen 80 default_server;
    server_name _;

    client_max_body_size 1m;

    gzip on;
    gzip_min_length 256;
    gzip_types text/plain text/css application/json application/javascript;
    gzip_proxied any;

    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;

    location /static/ {
        alias /srv/static/;
    }

    location /api/ {
        proxy_pass http://api_backend/;
    }

    location /ws {
        proxy_pass http://web_backend;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $connection_upgrade;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 3600s;
    }

    location / {
        proxy_pass http://web_backend;
    }
}
CONF
rm -f /etc/nginx/sites-enabled/default
ln -sf /etc/nginx/sites-available/hypercube /etc/nginx/sites-enabled/hypercube
# nginx's stock gzip line lives in nginx.conf; keep a single definition in our server block
sed -i 's/^\(\s*\)gzip on;/\1# gzip on; (set per server in sites-available\/hypercube)/' /etc/nginx/nginx.conf
nginx -t
if pgrep -x nginx >/dev/null; then nginx -s reload; else nginx; fi
echo "nginx configured"
