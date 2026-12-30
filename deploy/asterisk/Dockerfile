# Asterisk 22 (long-term support) from Alpine's own packages.
FROM alpine:3.24
RUN apk add --no-cache "asterisk~22.9" gettext-envsubst python3
COPY config /templates
COPY start.sh relay.py /
USER asterisk
ENTRYPOINT ["sh", "/start.sh"]
