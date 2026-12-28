ARG HC_BASE
FROM ${HC_BASE}
COPY make_wheels.py /opt/pypi/make_wheels.py
RUN python3 /opt/pypi/make_wheels.py /srv/pypi && \
    printf '#!/bin/bash\ncd /srv/pypi && exec python3 -m http.server 8080 --bind 0.0.0.0\n' > /hc/services.sh && chmod +x /hc/services.sh
