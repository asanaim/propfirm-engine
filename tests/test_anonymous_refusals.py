"""M17 (D-15.136): anonymous refusals are recorded once a minute per
address, request and status, with one summary for the rest."""

from propfirm.audit.refusals import MINUTE_MS, AnonymousRefusals, Summary

T = 1_000 * MINUTE_MS


def test_the_first_is_recorded_the_rest_summarised_after_the_minute() -> None:
    r = AnonymousRefusals()
    assert r.record_in_full("1.2.3.4", "GET /staff/members", 401, T)
    assert [r.record_in_full("1.2.3.4", "GET /staff/members", 401, T + i) for i in range(5)] == [
        False
    ] * 5
    assert r.record_in_full("1.2.3.4", "GET /staff/audit", 401, T)  # another request
    assert r.record_in_full("5.6.7.8", "GET /staff/members", 401, T)  # another address
    assert r.record_in_full("1.2.3.4", "GET /staff/members", 403, T)  # another status
    assert r.due(T + MINUTE_MS - 1) == []
    assert r.due(T + MINUTE_MS) == [Summary(T, "1.2.3.4", "GET /staff/members", 401, 5)]
    assert r.due(T + MINUTE_MS) == []  # once
    assert r.record_in_full("1.2.3.4", "GET /staff/members", 401, T + MINUTE_MS)


def test_a_new_minute_keeps_the_old_minute_s_summary_until_it_is_taken() -> None:
    r = AnonymousRefusals()
    r.record_in_full("1.2.3.4", "GET /me", 401, T)
    r.record_in_full("1.2.3.4", "GET /me", 401, T)
    assert r.record_in_full("1.2.3.4", "GET /me", 401, T + 2 * MINUTE_MS)
    got = r.due(T + 2 * MINUTE_MS)
    assert got == [Summary(T, "1.2.3.4", "GET /me", 401, 1)]
    assert got[0].target == f"action=GET /me&count=1&minute_start={T}"


def test_many_addresses_share_one_key_past_the_limit() -> None:
    r = AnonymousRefusals(max_keys=2)
    assert r.record_in_full("a", "GET /me", 401, T)
    assert r.record_in_full("b", "GET /me", 401, T)
    assert not r.record_in_full("c", "GET /me", 401, T)
    assert not r.record_in_full("d", "GET /me", 401, T)
    assert r.due(T + MINUTE_MS) == [Summary(T, "*", "GET /me", 401, 2)]
