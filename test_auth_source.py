"""Token source selection: VPS keeper row first, crm_tokens id=1 fallback."""
import datetime as dt
import json

import pytest
from cryptography.fernet import Fernet

import watch_schedule as ws

KEY = Fernet.generate_key().decode()


def enc(cookie):
    return Fernet(KEY.encode()).encrypt(json.dumps({"cookie": cookie, "headers": {}}).encode()).decode()


class _Q:
    def __init__(self, rows, err=None):
        self.rows, self.err = rows, err

    def select(self, *_):
        return self

    def eq(self, *_):
        return self

    def limit(self, *_):
        return self

    def execute(self):
        if self.err:
            raise self.err
        return type("R", (), {"data": self.rows})()


class FakeSB:
    def __init__(self, tables):
        self.tables = tables

    def table(self, name):
        v = self.tables.get(name, [])
        return _Q(None, v) if isinstance(v, Exception) else _Q(v)


def now_iso(minutes_ago=0):
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=minutes_ago)).isoformat()


def test_prefers_fresh_vps_row():
    sb = FakeSB({"crm_session_tokens": [{"cookie_value": enc("token=vps"), "updated_at": now_iso(5)}],
                 "crm_tokens": [{"cookie_value": enc("token=ext"), "updated_at": now_iso(1)}]})
    bundle, src, _ = ws._load_bundle(sb, KEY)
    assert (bundle["cookie"], src) == ("token=vps", "vps")


def test_stale_vps_row_falls_back():
    sb = FakeSB({"crm_session_tokens": [{"cookie_value": enc("token=vps"), "updated_at": now_iso(300)}],
                 "crm_tokens": [{"cookie_value": enc("token=ext"), "updated_at": now_iso(1)}]})
    bundle, src, _ = ws._load_bundle(sb, KEY)
    assert (bundle["cookie"], src) == ("token=ext", "crm_tokens")


def test_missing_vps_table_falls_back():
    sb = FakeSB({"crm_session_tokens": RuntimeError("relation does not exist"),
                 "crm_tokens": [{"cookie_value": enc("token=ext"), "updated_at": now_iso(1)}]})
    _, src, _ = ws._load_bundle(sb, KEY)
    assert src == "crm_tokens"


def test_both_empty_raises_unavailable():
    sb = FakeSB({"crm_session_tokens": [], "crm_tokens": [{"cookie_value": "", "updated_at": now_iso(1)}]})
    with pytest.raises(ws.CrmTokenUnavailable):
        ws._load_bundle(sb, KEY)


def test_empty_cookie_in_json_raises_unavailable():
    sb = FakeSB({"crm_tokens": [{"cookie_value": enc(""), "updated_at": now_iso(1)}]})
    with pytest.raises(ws.CrmTokenUnavailable):
        ws._load_bundle(sb, KEY)


def test_watch_main_skips_when_no_token(monkeypatch, capsys):
    monkeypatch.setenv("GOOGLE_SHEET_ID", "x")
    monkeypatch.setattr(ws, "get_auth_headers",
                        lambda: (_ for _ in ()).throw(ws.CrmTokenUnavailable("trống")))
    monkeypatch.setattr(ws, "write_sheet", lambda *a: pytest.fail("must not write sheet"))
    ws.main()
    assert "[skip]" in capsys.readouterr().out
