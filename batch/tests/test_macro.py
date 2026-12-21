"""매크로 FRED 수집 — 네트워크 없이 응답 해석과 키 처리를 확인한다."""

from __future__ import annotations

import pandas as pd
import requests

from batch import macro


class _Res:
    def __init__(self, status: int, body: dict):
        self.status_code = status
        self._body = body

    def json(self) -> dict:
        return self._body


def _patch_get(monkeypatch, responses: list[_Res]) -> list[dict]:
    calls: list[dict] = []

    def fake_get(url, params=None, timeout=None):
        calls.append({"url": url, "params": params})
        return responses[min(len(calls) - 1, len(responses) - 1)]

    monkeypatch.setattr(requests, "get", fake_get)
    monkeypatch.setattr(macro.time, "sleep", lambda _s: None)
    return calls


def test_fred_parses_and_fills_missing(monkeypatch):
    monkeypatch.setenv("FRED_API_KEY", "k")
    calls = _patch_get(monkeypatch, [_Res(200, {"observations": [
        {"date": "2026-12-24", "value": "3.50"},
        {"date": "2026-12-25", "value": "."},     # 휴일
        {"date": "2026-12-26", "value": "3.55"},
    ]})])
    df = macro._fetch_fred("DGS2", "2026-12-01")
    assert list(df["value"]) == [3.50, 3.50, 3.55]
    assert df.index[-1] == pd.Timestamp("2026-12-26")
    assert calls[0]["url"] == macro.FRED_BASE
    assert calls[0]["params"]["series_id"] == "DGS2"
    assert calls[0]["params"]["observation_start"] == "2026-12-01"


def test_fred_bad_key_does_not_retry(monkeypatch):
    monkeypatch.setenv("FRED_API_KEY", "bad")
    calls = _patch_get(monkeypatch, [_Res(400, {"error_message": "Bad Request."})])
    assert macro._fetch_fred("DGS2", "2026-12-01") is None
    assert len(calls) == 1


def test_fred_retries_server_error(monkeypatch):
    monkeypatch.setenv("FRED_API_KEY", "k")
    calls = _patch_get(monkeypatch, [
        _Res(500, {}),
        _Res(200, {"observations": [{"date": "2026-12-24", "value": "1"}]}),
    ])
    df = macro._fetch_fred("VIXCLS", "2026-12-01")
    assert list(df["value"]) == [1.0]
    assert len(calls) == 2


def test_run_skips_fred_without_key(monkeypatch, tmp_path):
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    monkeypatch.setenv("ECOS_API_KEY", "k")
    monkeypatch.setattr(macro.config, "OUTPUT_DIR", tmp_path)
    fetched: list[str] = []

    def fake_fetch(code, start):
        fetched.append(code)
        return pd.DataFrame({"value": [1.0, 2.0]},
                            index=pd.to_datetime(["2026-12-17", "2026-12-18"]))

    monkeypatch.setattr(macro, "_fetch", fake_fetch)
    out = macro.run()
    assert fetched and all(c.startswith("ECOS:") for c in fetched)
    # 건너뛴 FRED 계열은 실패로 세지 않는다 (yoy 계열은 이틀치라 값이 비어 실패)
    assert out["written"] + len(out["failed"]) == len(fetched)
    assert not any(macro.BY_KEY[k].code.startswith("FRED:") for k in out["failed"])
