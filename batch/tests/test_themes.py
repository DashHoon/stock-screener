"""테마 편입 규칙과 집계."""

import json

from batch import themes
from batch.themes import THEMES, Theme, build_themes, select_members, summarize


def entry(code, cap, chg=1.0, m=None):
    return {"code": code, "cap": cap, "change_pct": chg, "m": m or [100] * 20}


def test_table_is_well_formed():
    assert len({t.slug for t in THEMES}) == len({t.name for t in THEMES}) == len(THEMES)
    for t in THEMES:
        assert len(set(t.codes)) == len(t.codes), t.name
        # 보통주만 (master가 우선주를 뺀다)
        assert all(len(c) == 6 and c.endswith("0") for c in t.codes), t.name


def test_cap_threshold_has_a_gap():
    codes = ("A", "B", "C", "D", "E")
    caps = {"A": 1000, "B": 999, "C": 800, "D": 799}  # E는 시총 없음
    assert select_members(codes, caps, set()) == ["A"]
    assert select_members(codes, caps, set(codes)) == ["A", "B", "C"]


def test_halted_stays_listed_but_not_counted():
    t = Theme("x", "x", "", ())
    out = summarize(t, [entry("A", 3000, 2.0), entry("B", 1000, -2.0),
                        entry("C", 9000, 0.0)], {"C"})
    assert out["codes"] == ["C", "A", "B"]
    assert (out["change_pct"], out["up"], out["down"], out["live"]) == (1.0, 1, 1, 2)
    assert summarize(t, [entry("C", 9000)], {"C"})["change_pct"] is None


def test_spark_is_cap_weighted_from_first_bar():
    a = entry("A", 3000, m=[100] * 19 + [120])
    b = entry("B", 1000, m=[5000] * 19 + [5000])
    out = summarize(Theme("x", "x", "", ()), [a, b, entry("NEW", 9000, m=[1, 2])], set())
    assert out["m"][0] == 1 and out["m"][-1] == 1.15  # 상장 20봉 미만은 뺀다


def test_membership_persists_between_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(themes, "THEMES", (Theme("x", "X", "", ("A", "B", "C")),))
    st = tmp_path / "state.json"

    def run(**caps):
        got = build_themes("d", [entry(c, v) for c, v in caps.items()], set(), st)["themes"]
        return got[0]["codes"] if got else None

    assert run(A=5000, B=2000, C=1000) == ["A", "B", "C"]
    assert run(A=5000, B=2000, C=850) == ["A", "B", "C"]
    assert run(A=5000) is None  # --limit 실행: 두 종목이 안 보인다
    assert run(A=5000, B=2000, C=850) == ["A", "B", "C"]  # 그래도 상태는 안 잃는다
    assert run(A=5000, B=2000, C=799) is None
    assert run(A=5000, B=2000, C=850) is None  # 다시 1000을 넘어야 들어온다


def test_broken_state_falls_back_to_entry_threshold(tmp_path):
    st = tmp_path / "state.json"
    st.write_text("{oops")
    build_themes("d", [], set(), st)
    assert set(json.loads(st.read_text())) == {t.slug for t in THEMES}
