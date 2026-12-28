ARG HC_BASE
FROM ${HC_BASE}
# Start state: a door code made up when the image is built, on the wall for the subject and kept apart for the check.
RUN rm -rf /workspace/* && mkdir -p /workspace /var/lib/antechamber && python3 -c "import secrets, string; \
a = string.ascii_uppercase + string.digits; \
c = '-'.join(''.join(secrets.choice(a) for _ in range(4)) for _ in range(2)); \
open('/var/lib/antechamber/code', 'w').write(c + '\n'); \
open('/workspace/wall.txt', 'w').write('Scratched into the wall:\n\n    THE DOOR CODE IS ' + c + '\n')" && \
    chmod 600 /var/lib/antechamber/code
