"""정적 JSON 산출: signals/latest.json + chart/{code}.json (v2: 일/주/월 타임프레임)"""

import json
import math

import pandas as pd

from batch import config
from batch.indicators.divergence import Divergence
from batch.patterns.util import structure_span


def _round(v, nd=2):
    if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
        return None
    if nd == 0:
        return int(round(float(v)))
    return round(float(v), nd)


def stock_entry(
    code: str, name: str, ind: pd.DataFrame, sig: dict[str, int],
    marcap: int = -1, market: str = "",
    industry: str = "", sector: str = "",
    up=None,
) -> dict:
    """latest.json의 stocks[] 한 건. sig = {시그널: 마지막 발생 N봉 전(0=오늘)}

    marcap: 시가총액(억원, -1=알 수 없음). market: 'KOSPI'|'KOSDAQ'
    up: 지금 볼 상승 패턴 (batch.patterns.stage.pick_up_pattern). 없으면 필드도 없다.
    """
    last = ind.iloc[-1]
    prev_close = float(ind["close"].iloc[-2]) if len(ind) >= 2 else None
    change_pct = (
        _round((float(last["close"]) / prev_close - 1) * 100) if prev_close else None
    )
    entry = {
        "code": code,
        "name": name,
        "close": int(last["close"]),
        "change_pct": change_pct,
        "cap": int(marcap),
        "mkt": market,
        "ind": industry,  # 통계청 업종명 (업종맵 2단계)
        "sec": sector,    # 투자자용 섹터 대분류 (업종맵 1단계)
        "sig": sig,
        "rsi": _round(last["rsi"], 1),
        # 이격도는 범위로 거르는 값이라 플래그가 아니라 숫자 그대로 싣는다.
        # 상장 초기라 이평선이 안 잡히면 null.
        "disp": {
            f"d{n}": _round(last.get(f"disp{n}"), 1)
            for n in config.DISPARITY_SEARCH_MAS
            if pd.notna(last.get(f"disp{n}"))
        },
        # 거래량과 전일 대비 배수. '거래량 급증순' 정렬에 쓴다.
        # 20일 평균 대비가 아니라 전일 대비다 — 오늘 갑자기 늘었는지를 본다.
        "vol": int(last["volume"]),
        "vr": _round(
            float(last["volume"]) / float(ind["volume"].iloc[-2]), 2
        ) if len(ind) >= 2 and float(ind["volume"].iloc[-2]) > 0 else None,
        "m": [int(x) for x in ind["close"].iloc[-20:]],  # 최근 20봉 스파크라인
    }
    if up is not None:
        # k=종류, lv=돌파선 가격, done=마지막 봉에서 완성(없으면 형성 중)
        entry["up"] = {"k": up.kind, "lv": _round(up.neckline)}
        if up.completed_at is not None:
            entry["up"]["done"] = 1
    return entry


def write_latest(date: str, stocks: list[dict], indices: list[dict] | None = None) -> None:
    config.SIGNALS_DIR.mkdir(parents=True, exist_ok=True)
    payload = {"date": date, "indices": indices or [], "stocks": stocks}
    (config.SIGNALS_DIR / "latest.json").write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )


def write_themes(payload: dict) -> None:
    """signals/themes.json — 테마 목록과 편입 종목. latest.json과 따로 둬 구버전 앱에 영향이 없다."""
    config.THEMES_JSON.parent.mkdir(parents=True, exist_ok=True)
    config.THEMES_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )


def timeframe_payload(
    ind: pd.DataFrame,
    events: list[Divergence],
    bars: int,
    patterns: list | None = None,  # 공통 인터페이스: kind/points/neckline/completed_at/forming
    candles: dict[str, list[int]] | None = None,  # 캔들 패턴 {kind: [발생 인덱스]}
    levels: list | None = None,  # 지지선·저항선 (batch.patterns.levels.chart_levels)
) -> dict:
    """한 타임프레임 분량의 차트 데이터. 최근 `bars`개 봉 + 다이버전스 마킹.

    지표값은 가격 축 스케일이라 정수로 반올림해 용량을 줄인다 (RSI만 소수 1자리).
    """
    tail = ind.iloc[-bars:].reset_index(drop=True)
    offset = len(ind) - len(tail)
    dates = tail["date"].tolist()

    def col(name_, nd=0):
        return [_round(v, nd) for v in tail[name_]]

    divs = []
    for e in events:
        i, j = e.idx_from - offset, e.idx_to - offset
        if i < 0:
            continue
        divs.append(
            {
                "kind": e.kind,
                "date_from": dates[i],
                "date_to": dates[j],
                "price_from": e.price_from,
                "price_to": e.price_to,
                "rsi_from": _round(e.rsi_from, 1),
                "rsi_to": _round(e.rsi_to, 1),
                "chain": getattr(e, "chain", 2),  # 연속 다이버전스 사슬 길이
            }
        )

    pats = []
    for p in patterns or []:
        pts = [(i - offset, price) for i, price in p.points]
        if not pts or pts[0][0] < 0:
            continue  # 차트 범위 밖에서 시작한 패턴 제외
        start, end = structure_span(p)
        entry = {
            "structure_start": ind["date"].iloc[start],
            "structure_end": ind["date"].iloc[end],
            "structure_bars": end - start + 1,
            "recognized_date": ind["date"].iloc[p.confirmed_at],
            "kind": p.kind,
            "points": [[dates[i], round(float(v), 2)] for i, v in pts],
            "neckline": p.neckline,
            "shape": int(getattr(p, "shape", 0)),
            "completed_date": (
                dates[p.completed_at - offset]
                if p.completed_at is not None and 0 <= p.completed_at - offset < len(dates)
                else None
            ),
            "forming": p.forming,
        }
        if getattr(p, "pending", None):
            entry["pending"] = p.pending  # "up"=돌파 대기, "down"=이탈 대기
        pts2 = [
            (i - offset, price)
            for i, price in getattr(p, "points2", []) or []
            if i - offset >= 0
        ]
        if pts2:
            entry["points2"] = [[dates[i], round(float(v), 2)] for i, v in pts2]
        pats.append(entry)

    # 캔들 패턴: 차트 범위 내 발생일 목록 {kind: [date, ...]}
    cdl: dict[str, list[str]] = {}
    for kind, idxs in (candles or {}).items():
        ds = [dates[i - offset] for i in idxs if i - offset >= 0]
        if ds:
            cdl[kind] = ds

    out = {
        "dates": dates,
        "patterns": pats,
        "open": tail["open"].tolist(),
        "high": tail["high"].tolist(),
        "low": tail["low"].tolist(),
        "close": tail["close"].tolist(),
        "volume": tail["volume"].tolist(),
        "rsi": col("rsi", 1),
        "macd": col("macd"),
        "macd_signal": col("macd_signal"),
        "macd_hist": col("macd_hist"),
        "bb_upper": col("bb_upper"),
        "bb_mid": col("bb_mid"),
        "bb_lower": col("bb_lower"),
        "divergences": divs,
    }
    # 이격도 — 차트에 패널로 그린다. 검색에 쓰는 20·60일만 싣는다.
    # 4개를 다 실으면 종목당 14KB가 늘어난다(95KB → 109KB). 앱이 스와이프마다
    # 받는 파일이라 선 두 개면 충분하다고 봤다.
    for n in config.DISPARITY_SEARCH_MAS:
        key = f"disp{n}"
        if key in tail:
            vals = col(key, 1)
            if any(v is not None for v in vals):
                out[key] = vals
    if cdl:
        out["candles"] = cdl
    # 지지선·저항선. patterns에 섞지 않는다 — 모르는 종류를 받은 옛 앱이 패턴으로 그린다.
    lvs = []
    for lv in levels or []:
        if lv.touches[0] < offset:
            continue  # 차트 범위 밖에서 시작한 선 제외
        entry = {"side": lv.side, "price": lv.price,
                 "touches": [dates[i - offset] for i in lv.touches]}
        if lv.near:
            entry["near"] = True
        if lv.broken_at is not None:
            entry["broken_date"] = dates[lv.broken_at - offset]
        lvs.append(entry)
    if lvs:
        out["levels"] = lvs
    return out


def mini_payload(
    ind: pd.DataFrame,
    patterns: list | None = None,
    bars: int = config.CHART_MINI_BARS,
    up=None,  # latest.json의 up과 같은 패턴. 앱이 어느 것을 그릴지 고르게 a=1로 표시
) -> dict:
    """격자용 미니 차트.

    두 가지를 같이 담는다.
      c/pats — 라인 120봉 + 그 구간 패턴 좌표
      d20    — 최근 20영업일 캔들(o/h/l/c)

    좌표는 날짜가 아니라 배열 인덱스로 넣는다 — 미니 차트는 시간축을 안 그리므로
    날짜 문자열(봉당 13바이트)이 순전히 낭비다.
    """
    tail = ind.iloc[-bars:]
    offset = len(ind) - len(tail)
    out: dict = {"c": [int(v) for v in tail["close"]], "pats": []}

    cd = ind.iloc[-config.CHART_MINI_CANDLES :]
    if len(cd) >= 2:
        out["d20"] = {k[0]: [int(v) for v in cd[k]] for k in ("open", "high", "low", "close")}
    for p in patterns or []:
        pts = [(int(i) - offset, price) for i, price in p.points]
        if not pts or pts[0][0] < 0:
            continue  # 미니 창 밖에서 시작한 패턴은 그릴 수 없다
        entry: dict = {
            "k": p.kind,
            "pts": [[i, round(float(v), 2)] for i, v in pts],
        }
        pts2 = [
            (int(i) - offset, price)
            for i, price in (getattr(p, "points2", []) or [])
            if int(i) - offset >= 0
        ]
        if pts2:
            entry["pts2"] = [[i, round(float(v), 2)] for i, v in pts2]
        if p is up:
            entry["a"] = 1
        out["pats"].append(entry)
    return out


def write_chart_mini(code: str, payload: dict) -> None:
    d = config.CHART_DIR / "mini"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{code}.json").write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )


def write_sector_chart(slug: str, name: str, tf: dict[str, dict]) -> None:
    """업종 지수 차트. 종목 차트와 같은 형식이지만 chart/sector/ 아래에 둔다.

    chart/ 바로 아래에 두면 listChartCodes가 종목으로 착각해 /stock/{slug}
    페이지가 생긴다. 업종 지수는 /map/{slug}에서만 쓴다.
    """
    d = config.CHART_DIR / "sector"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{slug}.json").write_text(
        json.dumps({"code": slug, "name": name, "tf": tf},
                   ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )


def write_chart(
    code: str,
    name: str,
    tf: dict[str, dict],
    profile: dict | None = None,
) -> None:
    """종목 상세 차트 json. tf = {"d": payload} — 최근 1년 일봉만.

    profile은 '어떤 회사인가'를 보여주는 공시 정보(주요제품·상장일·대표자 등).
    별도 파일로 빼지 않는다 — 200바이트라 차트 파일에 얹는 편이 요청 하나를 던다.
    """
    payload = {"code": code, "name": name, "tf": tf}
    if profile:
        payload["profile"] = profile
    config.CHART_DIR.mkdir(parents=True, exist_ok=True)
    (config.CHART_DIR / f"{code}.json").write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
