"""The engine's Prometheus metrics (M0). Served on PROPFIRM_METRICS_PORT
like every other process (`__main__`); read in tests from `REGISTRY`.

    propfirm_seo_job_runs_total{job,outcome}        attempts by outcome
    propfirm_seo_job_seconds{job}                   one attempt's duration
    propfirm_seo_vendor_cost_micro_usd_total{provider}  settled vendor spend
    propfirm_seo_provider_units_total{provider}     settled units
    propfirm_seo_breaker_open{provider}             1 while a breaker is open
    propfirm_seo_alerts_total{severity,kind}        alerts raised
    propfirm_seo_findings_open{severity}            open page audit findings (M2)
    propfirm_seo_perf_poor{metric,form_factor}      sampled pages whose field LCP,
                                                    INP or CLS is poor (M3)
    propfirm_seo_pages_indexed{verdict}             inspected pages by Google's
                                                    latest verdict (M4)
    propfirm_seo_crawler_hits{bot,verified}         crawler requests yesterday (M4)
    propfirm_seo_clusters{intent}                   keyword clusters by intent (M6)

No trader data, no URLs with ids: job names, providers and outcomes only.
"""

from prometheus_client import Counter, Gauge, Histogram

JOB_RUNS = Counter("propfirm_seo_job_runs_total", "SEO engine job attempts", ["job", "outcome"])
JOB_SECONDS = Histogram("propfirm_seo_job_seconds", "SEO engine job attempt duration", ["job"])
VENDOR_COST = Counter(
    "propfirm_seo_vendor_cost_micro_usd_total", "Settled vendor spend, micro USD", ["provider"]
)
PROVIDER_UNITS = Counter("propfirm_seo_provider_units_total", "Settled units", ["provider"])
BREAKER_OPEN = Gauge("propfirm_seo_breaker_open", "Provider breaker open", ["provider"])
ALERTS = Counter("propfirm_seo_alerts_total", "SEO engine alerts", ["severity", "kind"])
FINDINGS_OPEN = Gauge("propfirm_seo_findings_open", "Open SEO audit findings", ["severity"])
PERF_POOR = Gauge(
    "propfirm_seo_perf_poor", "Sampled pages with a poor field value", ["metric", "form_factor"]
)
PAGES_INDEXED = Gauge(
    "propfirm_seo_pages_indexed", "Inspected pages by Google's latest verdict", ["verdict"]
)
CRAWLER_HITS = Gauge("propfirm_seo_crawler_hits", "Crawler requests yesterday", ["bot", "verified"])
CLUSTERS = Gauge("propfirm_seo_clusters", "Keyword clusters by intent", ["intent"])
