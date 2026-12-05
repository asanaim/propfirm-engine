#!/bin/sh
# First start of PostgreSQL only (docker-entrypoint-initdb.d): Keycloak's own
# login and database, apart from the platform's (D-15.30).
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v pw="$KEYCLOAK_DB_PASSWORD" <<'SQL'
CREATE ROLE keycloak LOGIN PASSWORD :'pw';
CREATE DATABASE keycloak OWNER keycloak;
SQL
