# PostgreSQL with pgBackRest, for continuous backup to object storage
# (D-15.99; outline: Backblaze B2 via pgBackRest). Production only
# (compose.prod.yaml); development keeps the plain image.
#
# Only the pgbackrest program is kept from Alpine's package: the package
# also pulls in Alpine's own PostgreSQL server, so it is installed, its
# program copied out and the package removed with what it pulled in, all in
# one layer. Its libraries stay, installed as packages.
FROM postgres:18.6-alpine3.24
ARG PGBACKREST=2.58.0-r0
RUN apk add --no-cache libbz2 libssh2 libxml2 lz4-libs zstd-libs libssl3 libcrypto3 zlib \
 && apk add --no-cache "pgbackrest=$PGBACKREST" \
 && cp /usr/bin/pgbackrest /usr/local/bin/pgbackrest \
 && apk del --no-cache pgbackrest \
 && test ! -e /usr/bin/postgres \
 && pgbackrest version \
 && install -d -o postgres -g postgres -m 750 /var/log/pgbackrest /var/spool/pgbackrest
COPY archive.sh /usr/local/bin/pgbackrest-archive
