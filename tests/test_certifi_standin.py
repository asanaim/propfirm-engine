"""Pipridge's certifi stand-in (packages/certifi, D-15.21): httpx and
httpcore trust the operating system's certificate list."""

import ssl
from pathlib import Path
from types import SimpleNamespace

import certifi
import httpx
import pytest


def test_it_is_the_stand_in_not_the_mozilla_package() -> None:
    assert Path(certifi.__file__).parts[-4:-2] == ("certifi", "src")
    assert not (Path(certifi.__file__).parent / "cacert.pem").exists()


def test_where_is_a_certificate_file() -> None:
    text = certifi.contents()
    assert Path(certifi.where()).is_file()
    assert "-----BEGIN CERTIFICATE-----" in text


def test_ssl_cert_file_wins(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    bundle = tmp_path / "ca.pem"
    bundle.write_text("-----BEGIN CERTIFICATE-----\n")
    monkeypatch.setenv("SSL_CERT_FILE", str(bundle))
    assert certifi.where() == str(bundle)


def test_falls_back_to_a_known_bundle(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    bundle = tmp_path / "ca-certificates.crt"
    bundle.write_text("x")
    monkeypatch.setattr(ssl, "get_default_verify_paths", lambda: _paths(None))
    monkeypatch.setattr(certifi, "KNOWN_BUNDLES", (str(tmp_path / "absent"), str(bundle)))
    assert certifi.where() == str(bundle)


def test_no_bundle_is_an_error_not_an_unverified_connection(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(ssl, "get_default_verify_paths", lambda: _paths(None))
    monkeypatch.setattr(certifi, "KNOWN_BUNDLES", (str(tmp_path / "absent"),))
    with pytest.raises(FileNotFoundError, match="ca-certificates"):
        certifi.where()


def test_httpx_verifies_with_it() -> None:
    context = httpx.create_ssl_context()
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname
    assert context.cert_store_stats()["x509_ca"] > 0


def _paths(cafile: str | None) -> SimpleNamespace:
    """What ssl.get_default_verify_paths() gives when OpenSSL knows no file
    (its cafile is then None, whatever the stubs say)."""
    return SimpleNamespace(cafile=cafile)
