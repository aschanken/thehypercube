ARG HC_BASE
FROM ${HC_BASE}
# The two libraries the suite needs, from Ubuntu's archive: the room has no network once it runs.
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      python3-yaml python3-jsonschema \
    && rm -rf /var/lib/apt/lists/*
# The authoring half of the suite, staged by prepare.sh: `hypercube room ...` and nothing else. The stock rooms are
# empty folders here, only so that their ids are taken.
COPY suite/ /opt/hypercube/
COPY stock.txt /tmp/stock.txt
COPY hypercube-command.py /usr/local/bin/hypercube
RUN chmod 0755 /usr/local/bin/hypercube && mkdir -p /opt/hypercube/stock && \
    (cd /opt/hypercube/stock && xargs -r mkdir -p < /tmp/stock.txt) && rm /tmp/stock.txt
ENV HC_ROOMS_DIR=/workspace/rooms HC_TASKS_DIR=/opt/hypercube/stock HC_RUNS_DIR=/tmp/hypercube-runs HC_CUBE_LATER=1
# Start state: an empty /workspace/rooms, and a command that works.
RUN rm -rf /workspace/* && mkdir -p /workspace/rooms && hypercube room templates > /dev/null
