"""The SEO and AI search engine (blueprint v1, Prop Firm project; D-15.143).

A service of its own beside the platform: it collects free first party
search data, audits the public site, ranks the work by expected impact and
drafts changes; a change to a public page is only ever a proposal that a
second person approves in the Office (rule AC00). It is built module by
module (M0 to M16, `docs/modules/`).

Isolation: the engine keeps its tables in its own schema (`seo` by
default) and imports nothing from the trading, journal, ledger, customer,
staff or settings packages (tests/test_seo_engine_isolation.py), so it can
never read a trader's data or touch a rule outcome. It reads the public
site as any crawler does and writes only its own schema.

M0 (this package's core): configuration, secrets, schedules, the job
runner with leases, retries and a dead letter state, the quota ledger with
spend caps, a circuit breaker per provider, the run log and metrics.
"""
