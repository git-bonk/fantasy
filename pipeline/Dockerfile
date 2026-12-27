# syntax=docker/dockerfile:1
FROM python:3.13-slim

# cron for the weekly ingest job + tzdata so schedules run in US Central time
ENV TZ=America/Chicago
RUN apt-get update \
    && apt-get install -y --no-install-recommends cron tzdata \
    && ln -snf /usr/share/zoneinfo/$TZ /etc/localtime \
    && echo $TZ > /etc/timezone \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml ./
COPY fantasynfl ./fantasynfl
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install .

# Weekly cron: Mondays 23:59 America/Chicago -> refresh & verify the league DB from ESPN.
COPY deploy/crontab /etc/fantasynfl.cron
RUN crontab /etc/fantasynfl.cron \
    && touch /var/log/fantasynfl.log

COPY deploy/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# DB lives on a shared volume (see docker-compose).
ENV DB_PATH=/data/fantasynfl.db

ENTRYPOINT ["/entrypoint.sh"]
