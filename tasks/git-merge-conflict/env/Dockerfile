ARG HC_BASE
FROM ${HC_BASE}
# Start state: /workspace/inv is mid-merge of feature/pricing into main, with 4 conflicted files.
COPY make_repo.sh /tmp/make_repo.sh
RUN rm -rf /workspace/* && bash /tmp/make_repo.sh && rm /tmp/make_repo.sh
