"""The engine's tables in PostgreSQL (schema `seo` by default; M0).

- `jobs`: one row per job and slot key (`gsc_daily:2026-12-17T06:00Z`). Its
  status (queued, running, done, dead), attempt count, lease and next due
  time are a work queue's state, so they change in place. A slot is
  enqueued once: a repeated enqueue does nothing.
- `job_runs`: the run log, one append-only row per attempt: worker, start,
  end, outcome (ok, retry, paused, dead), error class and text, units and
  vendor cost in micro dollars.
- `quota_ledger`: every reservation, settlement and release of provider
  units and vendor spend, append-only. A provider's use today and spend
  this month are sums over it (`propfirm.seo_engine.quota`).
- `page_events` (M1): every change seen to a public URL, append-only:
  added to the sitemap, its text changed, its HTTP status changed, removed
  from the sitemap, returned to it. `pages` is the current state of each
  URL, a cache of those events (`propfirm.seo_engine.inventory`).
- `gsc_daily` and `bing_stats` (M5): search data as Google and Bing last
  reported it, one row per day and query (and page, country and device for
  Google). The sources revise recent days, so a re-fetch replaces its own
  rows in place; rows are never deleted (`propfirm.seo_engine.ingest`).
- `audit_events` (M2): every finding of the page audit opened, changed
  (its severity or detail), resolved or reopened, append-only;
  `audit_findings` is each finding as it stands (`propfirm.seo_engine.audit`).
- `perf_samples` (M3): page speed measures, append-only: per weekly run,
  page (or the whole origin) and form factor, the Lighthouse lab values or
  Chrome's field values, or the error Lighthouse gave
  (`propfirm.seo_engine.perf`).
- `index_checks` and `sitemap_checks` (M4): Google's URL Inspection answer
  for a page, and Search Console's view of each sitemap, per daily run,
  append-only (`propfirm.seo_engine.index`).
- `crawler_hits` (M4): search and AI crawler requests per day, crawler,
  verified state, path and status, counted from the access log; a day
  read again replaces its counts in place (`propfirm.seo_engine.crawlers`).
- `keyword_seeds`, `keywords` and `clusters` (M6): the seed list, every
  keyword with its latest volume, signature and intent, and each cluster
  with its label, intent and target page, as they stand; a cluster no
  keyword maps to is retired, never deleted. `keyword_volumes` (every
  volume read) and `dataforseo_calls` (every paid call) are append-only
  (`propfirm.seo_engine.keywords`).

Every table refuses DELETE and TRUNCATE (rule AC27). Times are UTC
milliseconds given by the caller.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

import asyncpg

from propfirm.pgschema import GUARD_DELETES, Conn, check_schema
from propfirm.pgschema import migrate as _migrate

LOCK_CLASS: Final = 0x73656F65  # "seoe"
OUTCOMES: Final = ("ok", "retry", "paused", "dead")

MIGRATIONS: tuple[tuple[int, str], ...] = (
    (
        1,
        """
        CREATE TABLE {s}.jobs (
            job text NOT NULL CHECK (length(job) BETWEEN 1 AND 100),
            key text NOT NULL CHECK (length(key) BETWEEN 1 AND 200),
            status text NOT NULL CHECK (status IN ('queued', 'running', 'done', 'dead')),
            due_ms bigint NOT NULL,
            attempt integer NOT NULL DEFAULT 0 CHECK (attempt >= 0),
            lease_owner text,
            lease_until_ms bigint,
            created_ms bigint NOT NULL,
            finished_ms bigint,
            last_error text,
            PRIMARY KEY (job, key)
        );
        CREATE INDEX jobs_due ON {s}.jobs (status, due_ms);
        CREATE TABLE {s}.job_runs (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            job text NOT NULL,
            key text NOT NULL,
            attempt integer NOT NULL,
            worker text NOT NULL,
            started_ms bigint NOT NULL,
            ended_ms bigint NOT NULL,
            outcome text NOT NULL CHECK (outcome IN ('ok', 'retry', 'paused', 'dead')),
            error_class text,
            error text,
            units bigint NOT NULL DEFAULT 0,
            cost_micro bigint NOT NULL DEFAULT 0,
            FOREIGN KEY (job, key) REFERENCES {s}.jobs (job, key)
        );
        CREATE INDEX job_runs_job ON {s}.job_runs (job, started_ms);
        CREATE TABLE {s}.quota_ledger (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            provider text NOT NULL CHECK (length(provider) BETWEEN 1 AND 50),
            reservation uuid NOT NULL,
            kind text NOT NULL CHECK (kind IN ('reserve', 'settle', 'release')),
            day text NOT NULL,
            month text NOT NULL,
            units bigint NOT NULL,
            cost_micro bigint NOT NULL,
            job text,
            key text,
            at_ms bigint NOT NULL
        );
        CREATE INDEX quota_ledger_day ON {s}.quota_ledger (provider, day);
        CREATE INDEX quota_ledger_month ON {s}.quota_ledger (provider, month);
        CREATE UNIQUE INDEX quota_ledger_once ON {s}.quota_ledger (reservation, kind);
        CREATE FUNCTION {s}.append_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
        END $$;
        CREATE TRIGGER job_runs_append_only BEFORE UPDATE ON {s}.job_runs
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TRIGGER quota_ledger_append_only BEFORE UPDATE ON {s}.quota_ledger
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """
        + GUARD_DELETES,
    ),
    (
        2,
        """
        CREATE TABLE {s}.pages (
            url text PRIMARY KEY CHECK (length(url) BETWEEN 1 AND 2000),
            path text NOT NULL,
            type text NOT NULL,
            status integer NOT NULL,
            content_hash text NOT NULL,
            title text NOT NULL DEFAULT '',
            first_seen_ms bigint NOT NULL,
            last_seen_ms bigint NOT NULL,
            last_changed_ms bigint NOT NULL,
            removed_ms bigint
        );
        COMMENT ON TABLE {s}.pages IS
            'cache: the current state of each public URL, rebuilt from page_events';
        CREATE TABLE {s}.page_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            url text NOT NULL,
            kind text NOT NULL CHECK (kind IN ('added', 'changed', 'status', 'removed',
                'returned')),
            status integer NOT NULL,
            content_hash text NOT NULL,
            title text NOT NULL DEFAULT '',
            at_ms bigint NOT NULL
        );
        CREATE INDEX page_events_url ON {s}.page_events (url, id);
        CREATE TRIGGER page_events_append_only BEFORE UPDATE ON {s}.page_events
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """
        + GUARD_DELETES,
    ),
    (
        3,
        """
        CREATE TABLE {s}.gsc_daily (
            date date NOT NULL,
            query text NOT NULL,
            page text NOT NULL,
            country text NOT NULL,
            device text NOT NULL,
            clicks bigint NOT NULL CHECK (clicks >= 0),
            impressions bigint NOT NULL CHECK (impressions >= 0),
            position_milli bigint NOT NULL,
            fetched_ms bigint NOT NULL,
            PRIMARY KEY (date, query, page, country, device)
        );
        COMMENT ON TABLE {s}.gsc_daily IS
            'Search Console rows as last fetched; Google revises recent days, so a row is replaced';
        CREATE INDEX gsc_daily_page ON {s}.gsc_daily (page, date);
        CREATE TABLE {s}.bing_stats (
            date date NOT NULL,
            kind text NOT NULL CHECK (kind IN ('query', 'page')),
            key text NOT NULL,
            clicks bigint NOT NULL CHECK (clicks >= 0),
            impressions bigint NOT NULL CHECK (impressions >= 0),
            click_position_milli bigint NOT NULL,
            impression_position_milli bigint NOT NULL,
            fetched_ms bigint NOT NULL,
            PRIMARY KEY (date, kind, key)
        );
        COMMENT ON TABLE {s}.bing_stats IS
            'Bing Webmaster rows as last fetched; a re-fetch replaces a row';
        """
        + GUARD_DELETES,
    ),
    (
        4,
        """
        CREATE TABLE {s}.audit_findings (
            url text NOT NULL,
            rule text NOT NULL,
            severity text NOT NULL CHECK (severity IN ('critical', 'high', 'medium', 'low')),
            detail text NOT NULL DEFAULT '',
            first_seen_ms bigint NOT NULL,
            last_seen_ms bigint NOT NULL,
            resolved_ms bigint,
            PRIMARY KEY (url, rule)
        );
        COMMENT ON TABLE {s}.audit_findings IS
            'cache: each finding as it stands, from audit_events';
        CREATE INDEX audit_findings_open ON {s}.audit_findings (severity)
            WHERE resolved_ms IS NULL;
        CREATE TABLE {s}.audit_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            url text NOT NULL,
            rule text NOT NULL,
            kind text NOT NULL CHECK (kind IN ('opened', 'changed', 'resolved', 'reopened')),
            severity text NOT NULL,
            detail text NOT NULL DEFAULT '',
            at_ms bigint NOT NULL
        );
        CREATE INDEX audit_events_finding ON {s}.audit_events (url, rule, id);
        CREATE TRIGGER audit_events_append_only BEFORE UPDATE ON {s}.audit_events
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """
        + GUARD_DELETES,
    ),
    (
        5,
        """
        CREATE TABLE {s}.perf_samples (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            run_key text NOT NULL,
            scope text NOT NULL CHECK (scope IN ('url', 'origin')),
            url text NOT NULL,
            page_type text NOT NULL,
            form_factor text NOT NULL CHECK (form_factor IN ('phone', 'desktop')),
            source text NOT NULL CHECK (source IN ('lab', 'field')),
            lcp_ms integer CHECK (lcp_ms >= 0),
            inp_ms integer CHECK (inp_ms >= 0),
            cls_milli integer CHECK (cls_milli >= 0),
            tbt_ms integer CHECK (tbt_ms >= 0),
            score integer CHECK (score BETWEEN 0 AND 100),
            error text,
            sampled_ms bigint NOT NULL,
            UNIQUE (run_key, scope, url, form_factor, source)
        );
        COMMENT ON TABLE {s}.perf_samples IS
            'page speed: Lighthouse lab and Chrome field values per run, page and form factor';
        CREATE INDEX perf_samples_url ON {s}.perf_samples (scope, url, form_factor, source,
            sampled_ms);
        CREATE TRIGGER perf_samples_append_only BEFORE UPDATE ON {s}.perf_samples
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        """
        + GUARD_DELETES,
    ),
    (
        6,
        """
        CREATE TABLE {s}.index_checks (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            run_key text NOT NULL,
            url text NOT NULL,
            verdict text NOT NULL CHECK (verdict IN ('PASS', 'PARTIAL', 'FAIL', 'NEUTRAL',
                'VERDICT_UNSPECIFIED')),
            coverage_state text,
            indexing_state text,
            robots_state text,
            fetch_state text,
            google_canonical text,
            user_canonical text,
            last_crawl_ms bigint,
            checked_ms bigint NOT NULL,
            UNIQUE (run_key, url)
        );
        COMMENT ON TABLE {s}.index_checks IS
            'Google URL Inspection answers: verdict and coverage per page and run';
        CREATE INDEX index_checks_url ON {s}.index_checks (url, checked_ms);
        CREATE TRIGGER index_checks_append_only BEFORE UPDATE ON {s}.index_checks
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TABLE {s}.sitemap_checks (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            run_key text NOT NULL,
            path text NOT NULL,
            last_downloaded_ms bigint,
            errors integer NOT NULL CHECK (errors >= 0),
            warnings integer NOT NULL CHECK (warnings >= 0),
            pending boolean NOT NULL,
            submitted bigint,
            indexed bigint,
            checked_ms bigint NOT NULL,
            UNIQUE (run_key, path)
        );
        COMMENT ON TABLE {s}.sitemap_checks IS
            'Search Console sitemaps per run: last read, errors, submitted and indexed';
        CREATE TRIGGER sitemap_checks_append_only BEFORE UPDATE ON {s}.sitemap_checks
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TABLE {s}.crawler_hits (
            day date NOT NULL,
            bot text NOT NULL,
            verified text NOT NULL CHECK (verified IN ('yes', 'no', 'unknown')),
            path text NOT NULL,
            status integer NOT NULL,
            hits bigint NOT NULL CHECK (hits >= 0),
            counted_ms bigint NOT NULL,
            PRIMARY KEY (day, bot, verified, path, status)
        );
        COMMENT ON TABLE {s}.crawler_hits IS
            'crawler requests per day from the access log; no IP or user agent is kept';
        """
        + GUARD_DELETES,
    ),
    (
        7,
        """
        CREATE TABLE {s}.keyword_seeds (
            keyword text PRIMARY KEY,
            added_ms bigint NOT NULL,
            expanded_ms bigint
        );
        COMMENT ON TABLE {s}.keyword_seeds IS
            'seed keywords and when DataForSEO last expanded each';
        CREATE TABLE {s}.keywords (
            keyword text PRIMARY KEY,
            source text NOT NULL CHECK (source IN ('gsc', 'ideas')),
            signature text,
            intent text CHECK (intent IN ('navigational', 'transactional', 'commercial',
                'informational')),
            volume bigint CHECK (volume >= 0),
            volume_source text CHECK (volume_source IN ('dataforseo_labs', 'google_ads')),
            volume_ms bigint,
            first_seen_ms bigint NOT NULL,
            last_seen_ms bigint NOT NULL
        );
        COMMENT ON TABLE {s}.keywords IS
            'keywords as they stand: latest volume, signature and intent';
        CREATE INDEX keywords_signature ON {s}.keywords (signature);
        CREATE TABLE {s}.keyword_volumes (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            keyword text NOT NULL,
            volume bigint CHECK (volume >= 0),
            source text NOT NULL CHECK (source IN ('dataforseo_labs', 'google_ads')),
            run_key text NOT NULL,
            fetched_ms bigint NOT NULL
        );
        COMMENT ON TABLE {s}.keyword_volumes IS 'every monthly search volume read';
        CREATE INDEX keyword_volumes_keyword ON {s}.keyword_volumes (keyword, fetched_ms);
        CREATE TRIGGER keyword_volumes_append_only BEFORE UPDATE ON {s}.keyword_volumes
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TABLE {s}.dataforseo_calls (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            run_key text NOT NULL,
            kind text NOT NULL CHECK (kind IN ('ideas', 'volume')),
            subject text NOT NULL,
            at_ms bigint NOT NULL
        );
        COMMENT ON TABLE {s}.dataforseo_calls IS
            'every paid DataForSEO call by run, so a repeated run does not pay twice';
        CREATE INDEX dataforseo_calls_run ON {s}.dataforseo_calls (run_key, kind);
        CREATE TRIGGER dataforseo_calls_append_only BEFORE UPDATE ON {s}.dataforseo_calls
            FOR EACH ROW EXECUTE FUNCTION {s}.append_only();
        CREATE TABLE {s}.clusters (
            signature text PRIMARY KEY,
            label text NOT NULL,
            intent text NOT NULL CHECK (intent IN ('navigational', 'transactional',
                'commercial', 'informational')),
            keywords integer NOT NULL CHECK (keywords > 0),
            volume bigint CHECK (volume >= 0),
            impressions_28d bigint NOT NULL CHECK (impressions_28d >= 0),
            clicks_28d bigint NOT NULL CHECK (clicks_28d >= 0),
            target_url text,
            target_source text CHECK (target_source IN ('gsc', 'match')),
            updated_ms bigint NOT NULL,
            retired_ms bigint
        );
        COMMENT ON TABLE {s}.clusters IS
            'keyword clusters as they stand: label, intent, demand and target page';
        """
        + GUARD_DELETES,
    ),
)


async def migrate(conn: Conn, schema: str) -> list[int]:
    return await _migrate(conn, schema, MIGRATIONS, LOCK_CLASS)


@dataclass(frozen=True, slots=True)
class Job:
    job: str
    key: str
    status: str
    due_ms: int
    attempt: int
    lease_owner: str | None
    lease_until_ms: int | None
    finished_ms: int | None
    last_error: str | None


@dataclass(frozen=True, slots=True)
class Run:
    job: str
    key: str
    attempt: int
    worker: str
    started_ms: int
    ended_ms: int
    outcome: str
    error_class: str | None
    error: str | None
    units: int
    cost_micro: int


def _job(r: asyncpg.Record) -> Job:
    return Job(
        r["job"], r["key"], r["status"], r["due_ms"], r["attempt"], r["lease_owner"],
        r["lease_until_ms"], r["finished_ms"], r["last_error"],
    )  # fmt: skip


class JobStore:
    def __init__(self, pool: asyncpg.Pool, schema: str) -> None:
        self._pool = pool
        self._s = check_schema(schema)

    async def enqueue(self, job: str, key: str, due_ms: int, now_ms: int) -> bool:
        """Queue the slot once; False when it was already there."""
        added = await self._pool.fetchval(
            f"INSERT INTO {self._s}.jobs (job, key, status, due_ms, created_ms) "
            "VALUES ($1, $2, 'queued', $3, $4) ON CONFLICT DO NOTHING RETURNING 1",
            job, key, due_ms, now_ms,
        )  # fmt: skip
        return added is not None

    async def claim(
        self, worker: str, now_ms: int, lease_ms: int, jobs: Sequence[str]
    ) -> Job | None:
        """Take the earliest due job of `jobs`: a queued one whose time has
        come, or a running one whose lease ran out (its worker stopped).
        The attempt count goes up by one; the lease is the worker's."""
        row = await self._pool.fetchrow(
            f"""
            UPDATE {self._s}.jobs SET status = 'running', attempt = attempt + 1,
                lease_owner = $1, lease_until_ms = $2 + $3
            WHERE (job, key) = (
                SELECT job, key FROM {self._s}.jobs
                WHERE job = ANY($4::text[]) AND (
                    (status = 'queued' AND due_ms <= $2)
                    OR (status = 'running' AND lease_until_ms <= $2))
                ORDER BY due_ms, job, key LIMIT 1 FOR UPDATE SKIP LOCKED)
            RETURNING *
            """,
            worker, now_ms, lease_ms, list(jobs),
        )  # fmt: skip
        return None if row is None else _job(row)

    async def _finish(
        self, conn: Conn, job: Job, worker: str, run: Run, status: str, due_ms: int,
        attempt: int, finished_ms: int | None,
    ) -> bool:  # fmt: skip
        changed = await conn.fetchval(
            f"""
            UPDATE {self._s}.jobs SET status = $4, due_ms = $5, attempt = $6,
                lease_owner = NULL, lease_until_ms = NULL, finished_ms = $7, last_error = $8
            WHERE job = $1 AND key = $2 AND status = 'running' AND lease_owner = $3
                AND attempt = $9
            RETURNING 1
            """,
            job.job, job.key, worker, status, due_ms, attempt, finished_ms, run.error,
            job.attempt,
        )  # fmt: skip
        if changed is None:
            return False  # the lease was lost: another worker took the job over
        await conn.execute(
            f"INSERT INTO {self._s}.job_runs (job, key, attempt, worker, started_ms, ended_ms, "
            "outcome, error_class, error, units, cost_micro) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)",
            run.job, run.key, run.attempt, run.worker, run.started_ms, run.ended_ms, run.outcome,
            run.error_class, run.error, run.units, run.cost_micro,
        )  # fmt: skip
        return True

    async def record(self, job: Job, run: Run, due_ms: int | None = None) -> bool:
        """Close an attempt with its run log row, in one transaction:
        ok and dead finish the job; retry queues it for `due_ms`; paused
        queues it for `due_ms` and gives the attempt back. False when this
        worker no longer holds the lease (nothing is written)."""
        async with self._pool.acquire() as conn, conn.transaction():
            if run.outcome == "ok":
                return await self._finish(conn, job, run.worker, run, "done", job.due_ms,
                                          job.attempt, run.ended_ms)  # fmt: skip
            if run.outcome == "dead":
                return await self._finish(conn, job, run.worker, run, "dead", job.due_ms,
                                          job.attempt, run.ended_ms)  # fmt: skip
            if due_ms is None:
                raise ValueError(f"{run.outcome} needs the next due time")
            if run.outcome == "retry":
                return await self._finish(conn, job, run.worker, run, "queued", due_ms,
                                          job.attempt, None)  # fmt: skip
            if run.outcome == "paused":
                return await self._finish(conn, job, run.worker, run, "queued", due_ms,
                                          job.attempt - 1, None)  # fmt: skip
            raise ValueError(f"unknown outcome {run.outcome}")

    async def revive(self, job: str, key: str, now_ms: int) -> bool:
        """Queue a dead job again with fresh attempts (a staff action, once
        the cause is fixed); the earlier runs stay in the log."""
        changed = await self._pool.fetchval(
            f"UPDATE {self._s}.jobs SET status = 'queued', due_ms = $3, attempt = 0, "
            "finished_ms = NULL WHERE job = $1 AND key = $2 AND status = 'dead' RETURNING 1",
            job, key, now_ms,
        )  # fmt: skip
        return changed is not None

    async def get(self, job: str, key: str) -> Job | None:
        row = await self._pool.fetchrow(
            f"SELECT * FROM {self._s}.jobs WHERE job = $1 AND key = $2", job, key
        )
        return None if row is None else _job(row)

    async def dead(self) -> list[Job]:
        rows = await self._pool.fetch(
            f"SELECT * FROM {self._s}.jobs WHERE status = 'dead' ORDER BY finished_ms DESC"
        )
        return [_job(r) for r in rows]

    async def runs(self, job: str, key: str) -> list[Run]:
        rows = await self._pool.fetch(
            f"SELECT * FROM {self._s}.job_runs WHERE job = $1 AND key = $2 ORDER BY id",
            job, key,
        )  # fmt: skip
        return [
            Run(r["job"], r["key"], r["attempt"], r["worker"], r["started_ms"], r["ended_ms"],
                r["outcome"], r["error_class"], r["error"], r["units"], r["cost_micro"])
            for r in rows
        ]  # fmt: skip
