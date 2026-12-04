"""Rule AC24: main and backup price providers, failover and divergence."""

import pytest

from propfirm.market.router import (
    Candidate,
    FeedEventKind,
    Router,
    RouterConfig,
    decode_candidate,
    diverges,
    encode_candidate,
    mid_points,
)

T = 1_800_000_000_000
CFG = RouterConfig(failover_ms=10_000, recover_ms=30_000, divergence_bp=50,
                   divergence_updates=3, divergence_age_ms=2_000)  # fmt: skip
EUR = "EUR/USD"


def td(at: int, price: int = 108_000, symbol: str = EUR) -> Candidate:
    return Candidate("twelve_data", symbol, at - 5, at, price)


def oa(at: int, price: int = 108_000, symbol: str = EUR) -> Candidate:
    return Candidate("oanda", symbol, at - 5, at, price, price - 1, price + 1)


def router(backup: str = "oanda", seq: dict[str, int] | None = None) -> Router:
    return Router("twelve_data", backup, CFG, seq, started=T)


def kinds(events: list) -> list[FeedEventKind]:  # type: ignore[type-arg]
    return [e.kind for e in events]


def test_the_main_is_forwarded_with_the_routers_own_contiguous_numbers() -> None:
    r = router(seq={EUR: 41})
    first, _ = r.offer(td(T))
    backup, _ = r.offer(oa(T + 1))
    second, _ = r.offer(td(T + 2, 108_001))
    assert first is not None and second is not None and backup is None
    assert (first.seq, second.seq, second.price) == (42, 43, 108_001)
    assert (first.source_ts, first.receive_ts) == (T - 5, T)


def test_a_silent_main_fails_over_to_a_fresh_backup_and_comes_back_when_steady() -> None:
    r = router()
    r.offer(td(T))
    for at in range(T + 1_000, T + 12_001, 1_000):
        r.offer(oa(at))
    assert r.tick(T + 10_000) == []  # silent for exactly failover_ms: not yet
    (event,) = r.tick(T + 10_001)
    assert (event.kind, event.active, event.symbol) == (FeedEventKind.FAILOVER, "oanda", EUR)
    update, _ = r.offer(oa(T + 10_500))
    assert update is not None and update.bid == 108_000 - 1
    assert r.offer(td(T + 11_000))[0] is None  # the main is back, not yet steady
    for at in range(T + 12_000, T + 41_001, 1_000):
        r.offer(td(at))
        r.offer(oa(at))
    assert r.tick(T + 40_999) == []  # steady for 29,999 ms
    (event,) = r.tick(T + 41_000)
    assert (event.kind, event.active) == (FeedEventKind.RESTORED, "twelve_data")
    assert r.offer(td(T + 41_001))[0] is not None


def test_a_main_that_falls_silent_again_restarts_its_steady_count() -> None:
    r = router()
    r.offer(td(T))
    r.offer(oa(T + 10_001))
    assert kinds(r.tick(T + 10_001)) == [FeedEventKind.FAILOVER]
    r.offer(td(T + 11_000))
    r.offer(td(T + 22_000))  # 11 s silence: the run starts again here
    for at in range(T + 23_000, T + 52_001, 1_000):
        r.offer(td(at))
        r.offer(oa(at))
    assert r.tick(T + 51_999) == []
    assert kinds(r.tick(T + 52_000)) == [FeedEventKind.RESTORED]


def test_the_main_returns_at_once_when_the_backup_falls_silent() -> None:
    r = router()
    r.offer(td(T))
    r.offer(oa(T + 10_001))
    r.tick(T + 10_001)
    r.offer(td(T + 15_000))
    (event,) = r.tick(T + 20_002)  # the backup silent since T + 10,001
    assert (event.kind, event.detail) == (FeedEventKind.RESTORED, "oanda silent")


def test_a_closed_market_switches_nothing_and_no_backup_means_no_failover() -> None:
    r = router()
    r.offer(td(T))
    r.offer(oa(T))
    assert r.tick(T + 3_600_000, (EUR,)) == []  # both quiet
    lone = router("none")
    lone.offer(td(T))
    assert lone.offer(oa(T + 20_000)) == (None, [])  # not a provider in use
    assert lone.tick(T + 30_000) == []


def test_a_main_that_never_priced_a_symbol_fails_over_once_the_start_is_past() -> None:
    r = router()
    r.offer(oa(T + 5_000, symbol="XAU/USD"))
    assert r.tick(T + 9_000, ("XAU/USD",)) == []
    assert kinds(r.tick(T + 10_001, ("XAU/USD",))) == [FeedEventKind.FAILOVER]


def test_prices_that_disagree_halt_the_symbol_until_they_agree_again() -> None:
    r = router()
    r.offer(oa(T))
    forwarded = [r.offer(td(T + n, 108_600))[0] for n in (1, 2)]  # 55 bp apart
    assert all(u is not None for u in forwarded)
    update, events = r.offer(td(T + 3, 108_600))
    assert update is None and kinds(events) == [FeedEventKind.HALTED]
    assert "108" not in events[0].detail  # no prices kept in events
    assert r.view()[EUR]["halted"] is True
    for n in (4, 5):
        assert r.offer(td(T + n, 108_100)) == (None, [])  # agree, not yet 3 in a row
    update, events = r.offer(td(T + 6, 108_100))
    assert update is not None and kinds(events) == [FeedEventKind.RESUMED]


def test_a_backup_price_too_old_is_not_compared_and_a_silent_backup_ends_a_halt() -> None:
    r = router()
    r.offer(oa(T))
    for n in (1, 2, 3):
        r.offer(td(T + n, 109_000))
    assert r.view()[EUR]["halted"] is True
    assert r.offer(td(T + 2_500, 109_000))[0] is None  # still halted; not compared
    (event,) = r.tick(T + 10_001)
    assert (event.kind, event.detail) == (
        FeedEventKind.RESUMED,
        "oanda silent: nothing to compare with",
    )
    assert r.offer(td(T + 10_002, 109_000))[0] is not None


def test_a_symbol_may_have_its_own_divergence_limit() -> None:
    wide = RouterConfig(divergence_bp_by_symbol={"XTI/USD": 200})
    assert wide.limit_bp("XTI/USD") == 200 and wide.limit_bp(EUR) == 50


def test_choosing_other_providers_puts_every_symbol_on_the_new_main() -> None:
    r = router()
    r.offer(td(T))
    r.offer(oa(T + 10_001))
    r.tick(T + 10_001)
    assert r.choose("twelve_data", "oanda", T) == []
    (event,) = r.choose("oanda", "twelve_data", T + 20_000)
    assert (event.symbol, event.kind, event.active) == ("*", FeedEventKind.SWITCHED, "oanda")
    assert r.view()[EUR]["active"] == "oanda"
    with pytest.raises(ValueError):
        r.choose("oanda", "oanda", T)
    with pytest.raises(ValueError):
        Router("twelve_data", "bloomberg", CFG)


def test_divergence_and_the_mid_are_exact_integers() -> None:
    assert not diverges(100_500, 100_000, 50)  # exactly 50 bp: within
    assert diverges(100_501, 100_000, 50) and diverges(99_499, 100_000, 50)
    assert mid_points(100, 103) == 101  # 101.5 rounds down, toward the bid
    assert mid_points(100, 102) == 101


def test_candidates_survive_the_stream_and_are_checked() -> None:
    c = oa(T)
    assert decode_candidate(encode_candidate(c)) == c
    raw = {b"c": encode_candidate(td(T))["c"].encode()}
    assert decode_candidate(raw) == td(T)
    for bad in ({"provider": "x"}, {"price": 0}):
        with pytest.raises(ValueError):
            Candidate(**({"provider": "oanda", "symbol": EUR, "source_ts": T,
                          "receive_ts": T, "price": 1} | bad))  # type: ignore[arg-type]  # fmt: skip
    with pytest.raises(ValueError):
        decode_candidate({})
    with pytest.raises(ValueError):
        RouterConfig(failover_ms=0)


def test_a_router_taking_over_numbers_from_the_input_as_stored() -> None:
    r = router(seq={EUR: 5})
    for n in range(3):
        r.offer(td(T + n))  # a standby: numbered 6 to 8, never written
    r.resume({EUR: 6})  # the leader wrote 6 only
    update, _ = r.offer(td(T + 10))
    assert update is not None and update.seq == 7
