ARG HC_BASE
FROM ${HC_BASE}
# Start state: three days of logs in /workspace/logs (about 190 MB) from a web host, its app and its sshd.
# The generator is removed in the same layer, so the sandbox holds only the logs.
COPY gen_logs.py /tmp/gen_logs.py
RUN rm -rf /workspace/* && python3 /tmp/gen_logs.py /workspace/logs > /dev/null && rm /tmp/gen_logs.py && \
    chmod -R a-w /workspace/logs
