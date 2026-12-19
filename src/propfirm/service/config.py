"""Service settings from environment variables.

Secrets (the database password inside DATABASE_URL) come from the
environment, which in production is filled from the SOPS-encrypted file;
they are never written to logs or to the repository.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from propfirm.policy import DEFAULT_POLICY
from propfirm.rules.calendar import DEFAULT_NEWS_DIR

_EMAIL = re.compile(r"[^@\s,]+@[^@\s,]+\.[^@\s,]+")
_NAME = re.compile(r"[a-z_][a-z0-9_]{0,62}")
_KEY = re.compile(r"[A-Za-z0-9:_.-]{1,200}")
_OWNER_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")  # a Keycloak user id
# development hosts: loopback, a one label name (a compose service) and the
# names reserved for testing (RFC 2606, RFC 6761)
_DEV_SUFFIXES = (".localhost", ".test", ".example", ".invalid", ".internal")
_DEV_NAMES = frozenset({"localhost", "127.0.0.1", "::1", "example.com", "example.net",
                        "example.org"})  # fmt: skip


def development_url(url: str) -> bool:
    """Whether `url` points at a development host, never a live one."""
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    if not host:
        return False
    if host in _DEV_NAMES or host.endswith(_DEV_SUFFIXES) or host.startswith("127."):
        return True
    return "." not in host and ":" not in host


def _owners(raw: str) -> tuple[tuple[str, str], ...]:
    """STAFF_OWNERS: `<keycloak id>=<name>` entries separated by `;`."""
    out = []
    for entry in raw.split(";"):
        if not entry.strip():
            continue
        subject, sep, name = entry.partition("=")
        if not sep:
            raise ConfigError("STAFF_OWNERS: each entry is <keycloak id>=<name>")
        out.append((subject.strip(), name.strip()))
    return tuple(out)


def parse_owners(raw: str) -> tuple[tuple[str, str], ...]:
    """STAFF_OWNERS read for a tool outside the service (the re-key command)."""
    return _owners(raw)


class ConfigError(ValueError):
    """A setting is missing or invalid."""


@dataclass(frozen=True, slots=True)
class ServiceConfig:
    database_url: str
    valkey_url: str
    schema: str = "engine"  # journal schema
    read_schema: str = "engine_read"  # projections (rebuildable)
    stream: str = "engine:inputs"
    group: str = "engine"
    consumer: str = "engine-1"
    anchor_path: Path | None = None
    policy_path: Path = DEFAULT_POLICY
    news_dir: Path = DEFAULT_NEWS_DIR  # restricted-events calendar files (M13)
    news_collector: bool = True  # read the publishers' schedules (needs internet access)
    collect_hours: int = 6  # how often the collector runs
    collector_agent: str = "pipridge-news-collector/1.0"  # User-Agent: name the firm
    news_alert_emails: tuple[str, ...] = ()  # staff and admins told when a source fails
    news_alert_remind_hours: int = 24  # reminder while a source still fails
    customer_schema: str = "customers"  # CIF, orders, accounts (personal data)
    settings_schema: str = "settings"  # admin setting changes
    staff_schema: str = "staff"  # the staff directory and grants (employees' data)
    audit_schema: str = "audit"  # the security audit trail (7b)
    # the owners, recorded once as T5 (STAFF_OWNERS="<keycloak id>=<name>;...")
    staff_owners: tuple[tuple[str, str], ...] = ()
    staff_legacy_roles: bool = False  # Keycloak staff/admin roles count as access (D-15.137)
    # leavers' logins disabled at Keycloak (service account with manage-users only)
    staff_idp_url: str = ""  # Keycloak base URL reachable from the API, e.g. http://keycloak:8080
    staff_idp_realm: str = "propfirm"
    staff_idp_client_id: str = ""
    staff_idp_client_secret: str = ""
    oidc_issuer: str = ""  # e.g. http://localhost:8080/realms/propfirm (API only)
    oidc_jwks_url: str = ""  # where the API fetches the realm's signing keys
    oidc_audience: str = "propfirm-api"
    # D-14.19: the OIDC clients (token `azp`) of each app; `dev-cli` is a
    # development client the production realm does not have
    oidc_portal_clients: tuple[str, ...] = ("portal", "dev-cli")
    oidc_office_clients: tuple[str, ...] = ("backoffice", "dev-cli")
    sandbox: bool = False  # sandbox payments and screening; never in production
    country_header: str | None = None  # header a trusted proxy sets with the IP country
    client_ip_header: str | None = None  # header a trusted proxy sets with the client's address
    edge_per_min: int = 900  # requests a minute from one address; 0 = no limit (D-15.116)
    edge_write_per_min: int = 30  # changes a minute without a sign-in; 0 = no limit
    streams_per_login: int = 5  # open account streams per sign-in; 0 = no cap (D-15.134)
    # headers a trusted proxy sets with the client's rough place (D-14.35),
    # e.g. Cloudflare's cf-iplatitude and cf-iplongitude
    latitude_header: str | None = None
    longitude_header: str | None = None
    didit_api_key: str | None = None  # Tier 2 identity checks (C7); secret
    didit_workflow_id: str | None = None
    didit_webhook_secret: str | None = None  # secret
    public_url: str | None = None  # the portal's address, for the provider's callback
    smtp_host: str | None = None  # security emails; without it, the sandbox mailer
    smtp_port: int = 587
    smtp_tls: str = "starttls"  # or "implicit" (port 465)
    smtp_username: str | None = None
    smtp_password: str | None = field(default=None, repr=False)  # secret
    mail_from: str | None = None  # the From address; required with SMTP_HOST
    price_source: str = "synthetic"  # "synthetic" or "twelve_data": named beside prices
    batch: int = 200  # inputs per transaction, at most
    block_ms: int = 1_000  # how long one stream read waits for input
    publish_ms: int = 250  # live state is published at most this often
    # the engine re-reads its journal's hash chain this often while it runs
    # (and checks it against its anchors); 0: never (audit L12, D-15.140)
    verify_hours: int = 24

    def __post_init__(self) -> None:
        for name in ("database_url", "valkey_url"):
            if not getattr(self, name):
                raise ConfigError(f"{name} is required")
        schemas = (
            "schema",
            "read_schema",
            "customer_schema",
            "settings_schema",
            "staff_schema",
            "audit_schema",
        )
        for name in schemas:
            if not _NAME.fullmatch(getattr(self, name)):
                raise ConfigError(f"{name} must match {_NAME.pattern}")
        if len({getattr(self, name) for name in schemas}) != len(schemas):
            raise ConfigError(f"{', '.join(schemas)} must differ")
        for name in ("stream", "group", "consumer"):
            if not _KEY.fullmatch(getattr(self, name)):
                raise ConfigError(f"{name} must match {_KEY.pattern}")
        didit = (self.didit_api_key, self.didit_workflow_id, self.didit_webhook_secret)
        if any(didit) and not all(didit):
            raise ConfigError(
                "DIDIT_API_KEY, DIDIT_WORKFLOW_ID and DIDIT_WEBHOOK_SECRET go together"
            )
        if self.sandbox:
            # the sandbox pays and screens without a provider: never next to
            # a live site or sign in (audit L28, D-15.141)
            for name in ("public_url", "oidc_issuer", "oidc_jwks_url", "staff_idp_url"):
                url = getattr(self, name) or ""
                if url and not development_url(url):
                    raise ConfigError(
                        f"PROPFIRM_SANDBOX=1 runs only on development addresses; {name} is {url!r}"
                    )
        if self.price_source not in ("synthetic", "twelve_data"):
            raise ConfigError("PROPFIRM_PRICE_SOURCE must be synthetic or twelve_data")
        if self.smtp_host and not self.mail_from:
            raise ConfigError("MAIL_FROM is required with SMTP_HOST")
        if self.smtp_tls not in ("starttls", "implicit"):
            raise ConfigError("SMTP_TLS must be starttls or implicit")
        if bool(self.smtp_username) != bool(self.smtp_password):
            raise ConfigError("SMTP_USERNAME and SMTP_PASSWORD go together")
        for address in self.news_alert_emails:
            if not _EMAIL.fullmatch(address):
                raise ConfigError(f"NEWS_ALERT_EMAILS: {address!r} is not an email address")
        idp = (self.staff_idp_url, self.staff_idp_client_id, self.staff_idp_client_secret)
        if any(idp) and not all(idp):
            raise ConfigError(
                "STAFF_IDP_URL, STAFF_IDP_CLIENT_ID and STAFF_IDP_CLIENT_SECRET go together"
            )
        subjects = [subject for subject, _ in self.staff_owners]
        if len(set(subjects)) != len(subjects):
            raise ConfigError("STAFF_OWNERS names each login once")
        for subject, name in self.staff_owners:
            if not _OWNER_ID.fullmatch(subject) or not 1 <= len(name.strip()) <= 200:
                raise ConfigError("STAFF_OWNERS: each entry is <keycloak id>=<name>")
        if (
            not isinstance(self.verify_hours, int)
            or isinstance(self.verify_hours, bool)
            or self.verify_hours < 0
        ):
            raise ConfigError("PROPFIRM_VERIFY_HOURS must be a whole number of hours (0: never)")
        if not self.collector_agent.strip() or len(self.collector_agent) > 200:
            raise ConfigError("PROPFIRM_COLLECTOR_AGENT must be 1 to 200 characters")
        for name in (
            "batch",
            "block_ms",
            "publish_ms",
            "smtp_port",
            "collect_hours",
            "news_alert_remind_hours",
        ):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise ConfigError(f"{name} must be a positive integer")

    @property
    def didit(self) -> bool:
        """Whether Didit is configured."""
        return self.didit_api_key is not None

    @property
    def live_prefix(self) -> str:
        """Valkey key prefix of the published live state."""
        return f"live:{self.schema}"

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> ServiceConfig:
        def text(name: str, default: str) -> str:
            return env.get(name, default)

        def number(name: str, default: int) -> int:
            raw = env.get(name)
            if raw is None:
                return default
            if not re.fullmatch(r"[0-9]+", raw):
                raise ConfigError(f"{name} must be a whole number, got {raw!r}")
            return int(raw)

        def flag(name: str, default: bool) -> bool:
            raw = env.get(name)
            if raw is None:
                return default
            if raw not in ("0", "1"):
                raise ConfigError(f"{name} must be 0 or 1")
            return raw == "1"

        anchor = env.get("PROPFIRM_ANCHOR_PATH")
        policy = env.get("PROPFIRM_POLICY")
        news = env.get("PROPFIRM_NEWS_DIR")
        sandbox = env.get("PROPFIRM_SANDBOX", "0")
        if sandbox not in ("0", "1"):
            raise ConfigError("PROPFIRM_SANDBOX must be 0 or 1")
        return cls(
            database_url=text("DATABASE_URL", ""),
            valkey_url=text("VALKEY_URL", ""),
            schema=text("PROPFIRM_SCHEMA", "engine"),
            read_schema=text("PROPFIRM_READ_SCHEMA", "engine_read"),
            stream=text("PROPFIRM_STREAM", "engine:inputs"),
            group=text("PROPFIRM_GROUP", "engine"),
            consumer=text("PROPFIRM_CONSUMER", "engine-1"),
            anchor_path=Path(anchor) if anchor else None,
            policy_path=Path(policy) if policy else DEFAULT_POLICY,
            news_dir=Path(news) if news else DEFAULT_NEWS_DIR,
            news_collector=flag("PROPFIRM_NEWS_COLLECTOR", True),
            collect_hours=number("PROPFIRM_COLLECT_HOURS", 6),
            collector_agent=text("PROPFIRM_COLLECTOR_AGENT", "pipridge-news-collector/1.0"),
            news_alert_emails=tuple(
                a.strip() for a in env.get("NEWS_ALERT_EMAILS", "").split(",") if a.strip()
            ),
            news_alert_remind_hours=number("NEWS_ALERT_REMIND_HOURS", 24),
            customer_schema=text("PROPFIRM_CUSTOMER_SCHEMA", "customers"),
            settings_schema=text("PROPFIRM_SETTINGS_SCHEMA", "settings"),
            staff_schema=text("PROPFIRM_STAFF_SCHEMA", "staff"),
            audit_schema=text("PROPFIRM_AUDIT_SCHEMA", "audit"),
            staff_owners=_owners(env.get("STAFF_OWNERS", "")),
            # D-15.137: on by default only in a sandbox (development logins)
            staff_legacy_roles=flag("STAFF_LEGACY_ROLES", sandbox == "1"),
            staff_idp_url=env.get("STAFF_IDP_URL", ""),
            staff_idp_realm=env.get("STAFF_IDP_REALM", "propfirm"),
            staff_idp_client_id=env.get("STAFF_IDP_CLIENT_ID", ""),
            staff_idp_client_secret=env.get("STAFF_IDP_CLIENT_SECRET", ""),
            oidc_issuer=text("OIDC_ISSUER", ""),
            oidc_jwks_url=text("OIDC_JWKS_URL", ""),
            oidc_audience=text("OIDC_AUDIENCE", "propfirm-api"),
            oidc_portal_clients=_clients(env.get("OIDC_PORTAL_CLIENTS", "portal,dev-cli")),
            oidc_office_clients=_clients(env.get("OIDC_OFFICE_CLIENTS", "backoffice,dev-cli")),
            sandbox=sandbox == "1",
            country_header=env.get("PROPFIRM_COUNTRY_HEADER") or None,
            client_ip_header=env.get("PROPFIRM_CLIENT_IP_HEADER") or None,
            edge_per_min=int(env.get("PROPFIRM_EDGE_PER_MIN") or 900),
            edge_write_per_min=int(env.get("PROPFIRM_EDGE_WRITE_PER_MIN") or 30),
            streams_per_login=int(env.get("PROPFIRM_STREAMS_PER_LOGIN") or 5),
            latitude_header=env.get("PROPFIRM_LATITUDE_HEADER") or None,
            longitude_header=env.get("PROPFIRM_LONGITUDE_HEADER") or None,
            didit_api_key=env.get("DIDIT_API_KEY") or None,
            didit_workflow_id=env.get("DIDIT_WORKFLOW_ID") or None,
            didit_webhook_secret=env.get("DIDIT_WEBHOOK_SECRET") or None,
            public_url=env.get("PROPFIRM_PUBLIC_URL") or None,
            smtp_host=env.get("SMTP_HOST") or None,
            smtp_port=number("SMTP_PORT", 587),
            smtp_tls=text("SMTP_TLS", "starttls"),
            smtp_username=env.get("SMTP_USERNAME") or None,
            smtp_password=env.get("SMTP_PASSWORD") or None,
            mail_from=env.get("MAIL_FROM") or None,
            price_source=text("PROPFIRM_PRICE_SOURCE", "synthetic"),
            batch=number("PROPFIRM_BATCH", 200),
            block_ms=number("PROPFIRM_BLOCK_MS", 1_000),
            publish_ms=number("PROPFIRM_PUBLISH_MS", 250),
            verify_hours=number("PROPFIRM_VERIFY_HOURS", 24),
        )


def _clients(text: str) -> tuple[str, ...]:
    """A comma list of OIDC client ids; at least one."""
    found = tuple(c.strip() for c in text.split(",") if c.strip())
    if not found:
        raise ValueError("an app needs at least one OIDC client")
    return found
