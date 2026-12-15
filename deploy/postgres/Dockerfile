# PostgreSQL with pgBackRest, for continuous backup to object storage
# (D-15.99; outline: Backblaze B2 via pgBackRest). Production only
# (compose.prod.yaml); development keeps the plain image.
#
# Only the pgbackrest program is taken from Alpine's package: installing the
# package would also install Alpine's own PostgreSQL server beside the
# image's. Its libraries are installed as packages.
FROM postgres:18.6-alpine3.24
ARG PGBACKREST=2.58.0-r0
RUN apk add --no-cache libbz2 libssh2 libxml2 lz4-libs zstd-libs libssl3 libcrypto3 zlib \
 && apk fetch --no-cache -o /tmp "pgbackrest=$PGBACKREST" \
 && tar -xzf "/tmp/pgbackrest-$PGBACKREST.apk" -C / usr/bin/pgbackrest \
 && rm "/tmp/pgbackrest-$PGBACKREST.apk" \
 && pgbackrest version \
 && install -d -o postgres -g postgres -m 750 /var/log/pgbackrest /var/spool/pgbackrest
COPY archive.sh /usr/local/bin/pgbackrest-archive
