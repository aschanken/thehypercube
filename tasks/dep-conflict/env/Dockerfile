ARG HC_BASE
FROM ${HC_BASE}
# Start state: the project lives in /workspace/invoicer (copied in from fixtures/). pip points at the
# local index sidecar; there is no other network.
RUN rm -rf /workspace/* && printf '[global]\nindex-url = http://pypi:8080/simple\ntrusted-host = pypi\n' > /etc/pip.conf
