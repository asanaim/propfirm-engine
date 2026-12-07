"""Pipridge's stand-in for the certifi package (D-15.21).

httpx and httpcore call `certifi.where()` for the file of certificate
authorities that HTTPS connections trust. certifi answers with a copy of
Mozilla's list under MPL-2.0; this package answers with the operating
system's own list instead (the `ca-certificates` package on the Linux the
engine runs on, which is also Mozilla's list), kept current by the image's
security updates. No other certifi function is used by those packages.

Order: the file OpenSSL itself would use (which honours `SSL_CERT_FILE`),
then the usual places on Linux distributions and macOS. No file found is an
error rather than a silent connection without verification.
"""

import ssl
from pathlib import Path

__version__ = "2026.12.5"

KNOWN_BUNDLES = (
    "/etc/ssl/certs/ca-certificates.crt",  # Debian, Ubuntu, Alpine
    "/etc/pki/tls/certs/ca-bundle.crt",  # Fedora, RHEL
    "/etc/ssl/cert.pem",  # macOS, the BSDs
)


def where() -> str:
    """The path of the certificate authority file to trust."""
    for path in (ssl.get_default_verify_paths().cafile, *KNOWN_BUNDLES):
        if path and Path(path).is_file():
            return path
    raise FileNotFoundError(
        "no certificate authority file found: install the operating system's "
        "ca-certificates package or set SSL_CERT_FILE"
    )


def contents() -> str:
    """The certificate authority file's text (UTF-8: some systems' bundles
    name their authorities in comments, e.g. "Főtanúsítvány")."""
    return Path(where()).read_text(encoding="utf-8")
