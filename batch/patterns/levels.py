"""수평 지지선·저항선 — 비슷한 가격에서 두 번 이상 막히거나 받친 자리.

차트 패턴과 달리 채점할 모양이 없어 shape·dedupe를 거치지 않고, 시그널 키도
pat_*가 아니라 sr_*를 쓴다.

- 재료는 minor 스윙이다. 저항선은 스윙 고점, 지지선은 스윙 저점만 본다.
- 선의 가격은 접점 중 하나의 실제 고가(저가)다. 평균값이 아니라서 차트에서
  그대로 짚을 수 있다.
- 첫 접점 이후 종가의 90%(PATTERN_CONTAIN_MIN) 이상이 선 안쪽에 있어야 한다.
- 첫 접점 이후 종가가 한 번이라도 넘은 선은 죽는다. 넘은 날이 돌파(이탈)이고,
  그 접점들은 다시 쓰지 않는다. 그래서 한 자리의 돌파는 한 번만 나온다.
- 봉을 앞에서부터 하루씩 재생하고, t일의 돌파는 t-1일까지 확정된 스윙으로 그은
  선만 본다. 데이터를 t일에서 잘라도 같은 답이 나온다 (미래 참조 없음).
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from batch import config
from batch.patterns.swing import SwingCtx, build_ctx
from batch.patterns.trend import PROBE_MAX_ATR


@dataclass(frozen=True)
class Level:
    side: str                        # "res" = 저항선, "sup" = 지지선
    price: float
    touches: tuple[int, ...]         # 접점 봉 (시간순)
    broken_at: int | None = None     # 종가가 처음 넘은 봉. None = 살아 있는 선
    near: bool = False               # 마지막 종가가 선 바로 앞


class _Side:
    """한쪽(저항 또는 지지) 선을 하루씩 재생한다. 지지는 부호를 뒤집어 같은 식을 쓴다."""

    def __init__(self, ctx: SwingCtx, side: str):
        self.side = side
        self.sign = sign = 1.0 if side == "res" else -1.0
        self.atr = ctx.line_atr
        self.closes = ctx.closes * sign
        extremes = (ctx.highs if side == "res" else ctx.lows) * sign
        self.piv = [s for s in ctx.minor
                    if s.is_high == (side == "res") and s.confirmed_at is not None]
        self.tol = [min(config.SWING_TOUCH_ATR * float(self.atr[s.idx]),
                        s.price * config.SR_TOUCH_MAX_PCT / 100) for s in self.piv]
        # 스윙 가격마다: t일 종가가 넘었는가, t일까지 선을 무효로 만든 마지막 봉
        n = len(self.closes)
        self.over: list[np.ndarray] = []
        self.last_bad: list[np.ndarray] = []
        self.beyond: list[np.ndarray] = []   # 선 너머에서 끝난 봉 수 (누적, 앞에 0 하나)
        for s in self.piv:
            lv = s.price * sign
            over = self.closes > lv + config.PATTERN_BREAK_ATR * self.atr
            bad = over | (extremes > lv + PROBE_MAX_ATR * self.atr)
            self.over.append(over)
            self.beyond.append(np.r_[0, np.cumsum(self.closes > lv)])
            self.last_bad.append(np.maximum.accumulate(np.where(bad, np.arange(n), -1)))
        self.used: set[int] = set()   # 이미 돌파된 선의 접점 (스윙 번호)

    def _contacts(self, k: int, t: int) -> list[int]:
        """t일까지 알려진 스윙 중 k번 스윙 가격의 선에 닿은 것들 (스윙 번호)."""
        # 돌파는 t일의 선을 다음 날 종가로 본다. 그 돌파일까지 SR_LOOKBACK봉 안에 들어야
        # 최근(RECENT_MAX_BARS) 돌파의 첫 접점이 배포 차트(CHART_DAILY_BARS)에 남는다.
        start = max(int(self.last_bad[k][t]) + 1, t + 2 - config.SR_LOOKBACK)
        if k in self.used or self.piv[k].idx < start:
            return []
        price, out = self.piv[k].price, []
        for j, s in enumerate(self.piv):
            if s.confirmed_at > t:
                break
            if (s.idx < start or j in self.used
                    or abs(s.price - price) > min(self.tol[j], self.tol[k])):
                continue
            if out and s.idx - self.piv[out[-1]].idx < config.SR_TOUCH_GAP:
                continue
            out.append(j)
        # 앞 접점에 너무 붙어 빠진 스윙은 기준이 될 수 없다 — 선의 가격은 접점의 가격이다
        if k not in out:
            return []
        # 돌파 폭에는 못 미쳐도 선 너머에서 자주 마감했다면 막아 준 자리가 아니다
        first = self.piv[out[0]].idx
        crossed = int(self.beyond[k][t + 1] - self.beyond[k][first])
        if crossed > (1 - config.PATTERN_CONTAIN_MIN) * (t + 1 - first):
            return []
        return out

    def lines(self, t: int) -> list[tuple[int, list[int]]]:
        """t일 종가 기준 살아 있는 선 (기준 스윙, 접점). 접점이 많은 선부터, 겹치면 하나만."""
        cand = []
        for k, s in enumerate(self.piv):
            if s.confirmed_at > t:
                break
            c = self._contacts(k, t)
            if len(c) >= config.SR_MIN_TOUCHES:
                cand.append((k, c))
        cand.sort(key=lambda kc: (-len(kc[1]), -self.piv[kc[1][-1]].idx, -kc[0]))
        kept: list[tuple[int, list[int]]] = []
        for k, c in cand:
            if all(abs(self.piv[k].price - self.piv[q].price) > min(self.tol[k], self.tol[q])
                   for q, _ in kept):
                kept.append((k, c))
        return kept

    def level(self, k: int, contacts: list[int], **kw) -> Level:
        return Level(self.side, self.piv[k].price,
                     tuple(self.piv[j].idx for j in contacts), **kw)

    def replay(self) -> tuple[list[Level], list[Level]]:
        """(돌파된 선 전부, 마지막 봉에 살아 있는 선)."""
        n = len(self.closes)
        broken: list[Level] = []
        for t in range(1, n):
            hit = []
            for k, s in enumerate(self.piv):
                if s.confirmed_at > t - 1:
                    break
                if self.over[k][t]:
                    c = self._contacts(k, t - 1)
                    if len(c) >= config.SR_MIN_TOUCHES:
                        hit.append((k, c))
            if hit:
                k, c = max(hit, key=lambda kc: (len(kc[1]), self.piv[kc[1][-1]].idx, kc[0]))
                broken.append(self.level(k, c, broken_at=t))
                for _, c in hit:
                    self.used.update(c)
        last = n - 1
        reach = config.SR_NEAR_ATR * float(self.atr[last])
        alive = [
            self.level(k, c, near=bool(self.piv[k].price * self.sign - self.closes[last] <= reach))
            for k, c in self.lines(last)
        ]
        return broken, alive


def detect_levels(ohlcv: pd.DataFrame, ctx: SwingCtx | None = None) -> list[Level]:
    """지금 살아 있는 선과 지금까지 돌파된 선 전부."""
    if len(ohlcv) < config.PATTERN_MIN_BARS:
        return []
    ctx = ctx or build_ctx(ohlcv)
    out: list[Level] = []
    for side in ("res", "sup"):
        broken, alive = _Side(ctx, side).replay()
        out += broken + alive
    return out


def level_signals(levels: list[Level], n: int) -> dict[str, int]:
    """검색용 시그널. 근접은 오늘 상태라 0, 돌파·이탈은 며칠 전인지."""
    sig: dict[str, int] = {}
    for lv in levels:
        if lv.broken_at is None:
            if lv.near:
                sig[f"sr_{lv.side}_near"] = 0
            continue
        ago = n - 1 - lv.broken_at
        if ago <= config.RECENT_MAX_BARS:
            key = f"sr_{lv.side}_break"
            sig[key] = min(sig.get(key, ago), ago)
    return sig


def chart_levels(levels: list[Level], n: int, close: float) -> list[Level]:
    """차트에 그릴 선: 쪽마다 현재가에서 가장 가까운 선 하나와 최근 돌파된 선 하나.

    현재가에서 SR_CHART_MAX_PCT보다 먼 살아 있는 선은 뺀다 (급등락 뒤에 남은 옛 자리).

    돌파된 선도 싣는 이유: 검색에서 '저항선 돌파'로 찾아온 종목의 차트에 그 선이
    보여야 한다. 그래서 검색과 같은 기간(RECENT_MAX_BARS)만 싣는다.
    """
    out: list[Level] = []
    for side in ("res", "sup"):
        mine = [lv for lv in levels if lv.side == side]
        alive = [lv for lv in mine if lv.broken_at is None
                 and abs(lv.price - close) <= close * config.SR_CHART_MAX_PCT / 100]
        if alive:
            out.append(min(alive, key=lambda lv: abs(lv.price - close)))
        broken = [lv for lv in mine if lv.broken_at is not None
                  and n - 1 - lv.broken_at <= config.RECENT_MAX_BARS]
        if broken:
            out.append(max(broken, key=lambda lv: lv.broken_at))
    return out
