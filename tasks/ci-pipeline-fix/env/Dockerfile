ARG HC_BASE
FROM ${HC_BASE}
# The pipeline's tools, pinned, installed at build time (the sandbox itself is offline).
RUN PIP_CERT=/etc/ssl/certs/ca-certificates.crt pip install --no-cache-dir ruff==0.6.9 mypy==1.11.2 "setuptools>=70" wheel
# Start state: /workspace/wordtally, a git repo whose ./ci.sh fails.
COPY wordtally/ /workspace/wordtally/
RUN cd /workspace/wordtally && chmod +x ci.sh && git init -q -b main && git add -A && \
    git -c user.email=dev@example.com -c user.name=Dev commit -qm "wordtally 0.3" && git tag hc-start
