# An agent kit made from a folder: everything in it lands in /opt/agent, which console mode mounts read-only
# into the room. Put the agent's launcher in bin/ (it goes on the agent's PATH).
FROM scratch
COPY kit/ /opt/agent/
VOLUME /opt/agent
