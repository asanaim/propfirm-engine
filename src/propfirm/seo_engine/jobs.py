"""The jobs the engine runs (M0 registry). Each later module adds its
`JobSpec` here (M1 inventory sync, M5 search data ingest, ...)."""

from propfirm.seo_engine.runner import JobSpec

JOBS: tuple[JobSpec, ...] = ()
