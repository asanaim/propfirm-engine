#!/bin/sh
# PostgreSQL's archive_command (D-15.99): each finished WAL segment to the
# offsite repository through pgBackRest, then the time of the last success
# for monitoring (alert WalArchiveStale). Without a repository configured
# (PGBACKREST_REPO1_TYPE unset) it does nothing and PostgreSQL recycles the
# segment, as without archiving. A failure (exit not 0) makes PostgreSQL
# keep the segment and retry: nothing is lost, the disk fills slowly, and
# the alert fires.
#
#   archive_command = '/usr/local/bin/pgbackrest-archive %p'
set -eu
[ -n "${PGBACKREST_REPO1_TYPE:-}" ] || exit 0
pgbackrest --stanza="${PGBACKREST_STANZA:-pipridge}" archive-push "$1"
if [ -d /metrics ] && [ -w /metrics ]; then
  printf 'pipridge_wal_archive_last_success_timestamp_seconds %s\n' "$(date +%s)" > /metrics/.wal.tmp
  chmod 644 /metrics/.wal.tmp && mv /metrics/.wal.tmp /metrics/wal.prom
fi
