FROM postgres:16

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        postgresql-16-pgaudit \
        python3 \
    && rm -rf /var/lib/apt/lists/*

COPY pg-role-healthcheck.py /usr/local/bin/pg-role-healthcheck.py
COPY parkflow-pg-entrypoint.sh /usr/local/bin/parkflow-pg-entrypoint.sh
COPY parkflow-standby-entrypoint.sh /usr/local/bin/parkflow-standby-entrypoint.sh

RUN chmod 0755 \
    /usr/local/bin/pg-role-healthcheck.py \
    /usr/local/bin/parkflow-pg-entrypoint.sh \
    /usr/local/bin/parkflow-standby-entrypoint.sh
