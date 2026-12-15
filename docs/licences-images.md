# Container image licences

Every container image the platform runs or is built from, its own
program's licence and what it carries (sale readiness H1, item 3;
D-15.94). Pinned in the Compose files and Dockerfiles; a test
(`tests/test_image_licences.py`) fails when an image there is not listed
here with the same reference. The weekly CI run lists every operating
system package of each image with its licence (Syft, then
`scripts/image_licences.py`) and keeps the list as the run's artefact
`image-licences`. Reasons are for the buyer's counsel to confirm.

| Image | Reference | Program and licence | Base system | Role | Distributed by |
| --- | --- | --- | --- | --- | --- |
| PostgreSQL | `postgres:18.6-alpine` | PostgreSQL, PostgreSQL License (permissive) | Alpine Linux | The database | Pulled from Docker Hub by the operator |
| PostgreSQL, production | `pipridge-postgres:18.6`, built from `postgres:18.6-alpine3.24` (`deploy/postgres/Dockerfile`) | PostgreSQL, PostgreSQL License; pgBackRest 2.58.0 (Alpine's build), MIT | Alpine Linux | The database, with continuous backup to object storage (D-15.99) | Built on the operator's server; not distributed |
| Valkey | `valkey/valkey:9.1.3-alpine` | Valkey, BSD-3-Clause | Alpine Linux | Stream, live state, caches | Pulled from Docker Hub by the operator |
| Keycloak | `quay.io/keycloak/keycloak:26.8.1` | Keycloak, Apache-2.0 | Red Hat Universal Base Image | Sign in | Pulled from Quay by the operator |
| Caddy (edge) | `caddy:2.11.6-alpine@sha256:d44355d3c2149dc580ce2cac735955d1c08d3d00882c30489c241aa51a5c10d9` | Caddy, Apache-2.0 | Alpine Linux | HTTPS edge | Pulled from Docker Hub by the operator |
| Prometheus | `prom/prometheus:v3.17.0@sha256:a6f2ddb4d32d78318cb4b13444db5bc15121785be19b74599ae1067a9a20761c` | Prometheus, Apache-2.0 | BusyBox (Prometheus's own base image) | Metrics and alert rules (D-15.96) | Pulled from Docker Hub by the operator |
| Alertmanager | `prom/alertmanager:v0.35.1@sha256:4e3d029e69c7f61dd53a2b31a3dc427a2b81736cffca185c0854075e07969e36` | Alertmanager, Apache-2.0 | BusyBox (Prometheus's own base image) | Alert email (D-15.96) | Pulled from Docker Hub by the operator |
| Node exporter | `prom/node-exporter:v1.13.1@sha256:7296504d4ada44b7d7ab4431e27e9f9900d8488f8d55842f4b12ae2704e16dfe` | node_exporter, Apache-2.0 | BusyBox (Prometheus's own base image) | Host disk, memory, CPU; last backup time (D-15.96) | Pulled from Docker Hub by the operator |
| Grafana | `grafana/grafana:13.3.3@sha256:0446304a3080a17bd1a795e37471547791d04ca3a72f40279013202e04a61e64` | Grafana, AGPL-3.0, run unmodified and reachable on the server's own address only (the outline's rule for the two AGPL tools) | Alpine Linux | Monitoring dashboards, staff only (D-15.96) | Pulled from Docker Hub by the operator |
| Web apps | built by `web/Dockerfile` on `caddy:2.11.6-alpine@sha256:d44355d3c2149dc580ce2cac735955d1c08d3d00882c30489c241aa51a5c10d9` | Caddy, Apache-2.0, serving the portal or the Office (Pipridge's, proprietary; their npm notices in `public/third-party-notices.txt`) | Alpine Linux | Portal, Office | Built on the operator's host by `deploy/install.sh` |
| Services | built by `Dockerfile` on `python:3.15.2-slim@sha256:e97b88e416c3c01eb427b21fd8cd3ebf006e6ee38afcfcc3cae1c54ee2ab0a75` | CPython, PSF-2.0; the engine and API (Pipridge's, proprietary); Python packages in `docs/licences-python.md` | Debian | API, engine and the other services | Built on the operator's host by `deploy/install.sh` |
| Node (build stage) | `node:22.23.4-alpine@sha256:0e1754758c2df4cfa3e68d59e2e1b7374bb7fd9ea6328eaaacf15cc934af8202` | Node.js, MIT | Alpine Linux | Builds the web apps; not in any image that runs | Not shipped |
| uv (build stage) | `ghcr.io/astral-sh/uv:0.13.6` | uv, Apache-2.0 OR MIT | none | Installs Python packages; removed from the runtime image | Not shipped |

## The operating systems inside

Alpine, Debian and the Red Hat base carry programs under many licences,
GNU GPL and LGPL among them (BusyBox, the GNU C library, coreutils,
bash). Pipridge does not change, link to or combine with any of them: they
run as separate programs inside their images. Two points for counsel:

1. Images pulled from public registries are distributed by their
   publishers; the operator pulls them.
2. The two images Pipridge builds (services and web apps) are built on the
   operator's own host by `deploy/install.sh`, not handed out. If the
   operator or a buyer ever pushes those built images to others (a
   registry, a customer), the GPL packages inside them are then
   distributed, and their source must be offered as those licences say;
   the Debian and Alpine source archives serve.
