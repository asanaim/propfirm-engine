"""Images for the website against PostgreSQL (rule AC17; D-15.41): an
upload is kept once, with its metadata removed, served only after a second
person approves a section naming it, and never changed or deleted."""

import asyncio

import asyncpg
import pytest

from tests.integration.test_customers import platform
from tests.integration.test_settings import ADMIN, OWNERS, two_admins
from tests.test_site_images import b64, jpeg

pytestmark = pytest.mark.integration


def test_an_uploaded_image_is_kept_once_and_served_once_approved(
    database_url: str, valkey_url: str, pg_schema: str
) -> None:
    async def scenario() -> None:
        async with platform(database_url, valkey_url, pg_schema, owners=OWNERS) as p:
            body = {"name": "closed.jpg", "data": b64(jpeg())}
            first = await p.call("POST", "/admin/site-images", "admin-1", body, ADMIN)
            assert first.status_code == 201, first.text
            view = first.json()
            assert view["new"] is True and view["width"] == 640
            again = await p.call("POST", "/admin/site-images", "admin-2", body, ADMIN)
            assert again.json()["new"] is False
            assert again.json()["uploaded_by"] == "admin-1"
            listed = await p.call("GET", "/admin/site-images", "admin-1", None, ADMIN)
            assert [i["address"] for i in listed.json()] == [view["address"]]

            path = view["address"].removeprefix("/api")
            assert (await p.api.get(path)).status_code == 404
            fields = {"title": "Back soon", "message": "Upgrading.", "image": view["address"]}
            ok = await two_admins(
                p, "/admin/site/maintenance", {"fields": fields, "reason": "launch"}
            )
            assert ok.status_code == 200, ok.text
            served = await p.api.get(path)
            assert served.status_code == 200 and served.content == jpeg(metadata=False)
            assert served.headers["content-type"] == "image/jpeg"

            conn = await asyncpg.connect(database_url)
            try:
                schema = p.config.settings_schema
                stored = await conn.fetchval(f"SELECT content FROM {schema}.images")
                assert b"GPS" not in stored
                for sql in (
                    f"UPDATE {schema}.images SET name = 'x.jpg'",
                    f"DELETE FROM {schema}.images",
                    f"TRUNCATE {schema}.images",
                ):
                    with pytest.raises(asyncpg.RaiseError):
                        await conn.execute(sql)
            finally:
                await conn.close()

    asyncio.run(scenario())
