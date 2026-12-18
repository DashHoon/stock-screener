"""수집 결과 → 배포/미룸/실패 판정. 실패 메일은 사람이 봐야 할 때만 가야 한다."""

from batch.collector.daystore import SyncResult
from batch.run import collect_verdict


def _res(**kw):
    base = dict(latest="2026-12-16", gaps=[], pending=["2026-12-17"], fetched=1)
    base.update(kw)
    return SyncResult(**base)


def test_normal_run_proceeds():
    assert collect_verdict(_res()) is None


def test_portal_outage_on_quiet_night_is_postponed():
    """12-17 21:53 실제 사례: 최근 3일 재수집이 전부 오류 → 미룸 (실패 메일 X)."""
    res = _res(fetched=0, complete=False,
               errored=["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17"])
    assert collect_verdict(res) == "postpone"


def test_gap_caused_by_error_is_postponed():
    res = _res(gaps=["2026-12-15"], errored=["2026-12-15"])
    assert collect_verdict(res) == "postpone"


def test_day_missing_at_source_fails():
    """공급처가 빈 응답을 준 지난 거래일 = 진짜 구멍 → 실패."""
    msg = collect_verdict(_res(gaps=["2026-12-15"]))
    assert msg and "2026-12-15" in msg


def test_supply_stalled_for_three_trading_days_fails_even_during_outage():
    res = _res(latest="2026-12-11", pending=["2026-12-14", "2026-12-15", "2026-12-16"],
               complete=False, errored=["2026-12-14"])
    msg = collect_verdict(res)
    assert msg and msg != "postpone" and "3거래일" in msg


def test_morning_run_with_two_pending_days_is_normal():
    """아침 회차: 어제분 미공개 + 지수 달력의 오늘 = 대기 2일은 평상시."""
    assert collect_verdict(_res(pending=["2026-12-17", "2026-12-18"])) is None


def test_nothing_stored_fails():
    assert collect_verdict(_res(latest=None, pending=[])) == "받아 둔 일자별 시세가 없다"
