"""Simulated GA4 answers only: no network, no real key."""
import json, sys, types
from datetime import date
import pytest
import ga4_history as g

SECRET_FIGURE = "987654321"


class Resp:
    def __init__(self, j, status=200):
        self._j, self.status_code, self.text = j, status, json.dumps(j)
    def json(self):
        return self._j


def row(dims, mets):
    return {"dimensionValues": [{"value": d} for d in dims], "metricValues": [{"value": m} for m in mets]}


class Fake:
    """Serves n rows with paging; hooks to break the answer."""
    def __init__(self, n, hook=None):
        self.n, self.hook, self.calls = n, hook, []
    def post(self, url, json, timeout):
        self.calls.append(json)
        if self.hook:
            r = self.hook(len(self.calls), json)
            if r is not None:
                return r
        a = json["offset"]; b = min(a + json["limit"], self.n)
        nm = len(json["metrics"]); nd = len(json["dimensions"])
        n = self.n if nd else min(self.n, 1); b = min(b, n)
        rows = [row([f"d{i}"] * nd, [SECRET_FIGURE] * nm) for i in range(a, b)]
        return Resp({"rows": rows, "rowCount": n, "metadata": {"timeZone": "Asia/Jerusalem"}})


BODY = g.body_for(g.SPECS[1], date(2026, 5, 1), date(2026, 5, 31))


def test_more_than_100000_rows():
    f = Fake(250_001)
    r = g.run_report(f, "properties/0", BODY)
    assert len(r["rows"]) == r["rowCount"] == 250_001
    assert [c["offset"] for c in f.calls] == [0, 100_000, 200_000]


def test_exactly_one_full_page_makes_one_call():
    f = Fake(100_000)
    assert len(g.run_report(f, "p", BODY)["rows"]) == 100_000 and len(f.calls) == 1


def test_server_smaller_page_is_followed():
    f = Fake(25)
    def hook(k, j):
        a = j["offset"]
        return Resp({"rows": [row([f"d{i}"], ["1"]) for i in range(a, min(a + 10, 25))], "rowCount": 25})
    f.hook = hook
    assert len(g.run_report(f, "p", BODY)["rows"]) == 25


@pytest.mark.parametrize("answers", [
    [{"rows": [row(["a"], ["1"])], "rowCount": 5}, {"rowCount": 5}],             # short
    [{"rows": [row(["a"], ["1"]), row(["b"], ["1"])], "rowCount": 1}],           # too many
    [{"rows": [row(["a"], ["1"])], "rowCount": 3}, {"rows": [row(["b"], ["1"])], "rowCount": 4}],  # moved
    [{"rows": [row(["a"], ["1"])]}],                                             # no rowCount
    [{"rows": [row(["a"], ["1"])], "rowCount": 2}, {"rows": [row(["a"], ["1"])], "rowCount": 2}],  # dup
])
def test_inconsistent_row_count_stops(answers):
    f = Fake(0, lambda k, j: Resp(answers[k - 1]))
    with pytest.raises(g.Inconsistent):
        g.run_report(f, "p", BODY)


def test_empty_answer():
    f = Fake(0, lambda k, j: Resp({"metadata": {"emptyReason": "x"}}))
    r = g.run_report(f, "p", BODY)
    assert r["rows"] == [] and r["rowCount"] == 0 and g.quality(r["metadata"])["empty_reason"] == "x"


def test_quality_flag_of_any_page_is_kept():
    def hook(k, j):
        return Resp({"rows": [row([f"d{k}"], ["1"])], "rowCount": 2,
                     "metadata": {"dataLossFromOtherRow": True} if k == 1 else {}})
    assert g.quality(g.run_report(Fake(0, hook), "p", BODY)["metadata"])["other_row"]


def test_retry_then_ok_and_403_not_retried():
    f = Fake(1, lambda k, j: Resp({}, 503) if k == 1 else None)
    assert g.run_report(f, "p", BODY, sleep=lambda s: None)["rowCount"] == 1
    f = Fake(1, lambda k, j: Resp({}, 403))
    with pytest.raises(g.Refused):
        g.run_report(f, "p", BODY, sleep=lambda s: None)
    assert len(f.calls) == 1


def test_months_cover_the_range_once():
    m = list(g.months(date(2026, 4, 21), date(2026, 12, 28)))
    assert m[0] == (date(2026, 4, 21), date(2026, 4, 30)) and m[-1] == (date(2026, 12, 1), date(2026, 12, 28))
    assert len(m) == 9 and sum((b - a).days + 1 for a, b in m) == 252


def test_users_asked_per_period_and_custom_dims_from_october():
    f = Fake(1)
    d = g.collect(f, "p", date(2026, 4, 21), date(2026, 12, 28), log=lambda s: None)
    t = [r for r in d["reports"] if r["report"] == "totals"]
    assert [r["period"] for r in t] == ["range"] + ["month"] * 9
    assert min(r["start"] for r in d["reports"] if r["report"].startswith(("audio_rav", "audio_course"))) == "2026-10-09"
    assert all(len(s[1]) <= 9 and len(s[2]) <= 10 for s in g.SPECS)
    print("requests:", len(f.calls))


@pytest.fixture(scope="module")
def keys(tmp_path_factory):
    d = tmp_path_factory.mktemp("k")
    mp = pytest.MonkeyPatch()
    mp.delenv("CI", raising=False); mp.delenv("GITHUB_ACTIONS", raising=False)
    assert g.main(["keygen", "--dir", str(d)]) == 0
    mp.undo()
    return d


@pytest.fixture
def env(monkeypatch):
    monkeypatch.delenv("CI", raising=False); monkeypatch.delenv("GITHUB_ACTIONS", raising=False)


def export(monkeypatch, fake, keys, out):
    fake.get = lambda url, timeout: Resp({"timeZone": "Asia/Jerusalem", "id": "123456"})
    monkeypatch.setitem(sys.modules, "stats_sources",
                        types.SimpleNamespace(_ga_session=lambda: fake, ga4_property=lambda s: "properties/123456"))
    monkeypatch.setattr(g.time, "sleep", lambda s: None)
    return g.main(["export", "--start", "2026-04-21", "--end", "2026-12-27",
                   "--pub", str(keys / "ga4_export_public.pem"), "--out", str(out)])


def test_export_sealed_and_logs_silent(env, monkeypatch, capsys, tmp_path, keys):
    out, clear = tmp_path / "a.bin", tmp_path / "a.json"
    assert export(monkeypatch, Fake(3), keys, out) == 0
    log = capsys.readouterr(); log = log.out + log.err
    assert SECRET_FIGURE not in log and "123456" not in log
    blob = out.read_bytes()
    assert SECRET_FIGURE.encode() not in blob and b"Jerusalem" not in blob
    assert g.main(["open", "--file", str(out), "--key", str(keys / "ga4_export_private.pem"),
                   "--out", str(clear)]) == 0
    d = json.loads(clear.read_text(encoding="utf-8"))
    assert d["reports"][0]["rows"] and d["settings"]["property"]["timeZone"] == "Asia/Jerusalem"


def test_size_says_nothing(keys):
    pub = (keys / "ga4_export_public.pem").read_bytes()
    assert len(g.seal(pub, {"a": 1})) == len(g.seal(pub, {"a": "xyz" * 5000}))


def test_wrong_key_or_altered_file_is_refused(keys, tmp_path, env):
    assert g.main(["keygen", "--dir", str(tmp_path)]) == 0
    blob = g.seal((keys / "ga4_export_public.pem").read_bytes(), {"a": 1})
    with pytest.raises(Exception):
        g.unseal((tmp_path / "ga4_export_private.pem").read_bytes(), blob)
    good = (keys / "ga4_export_private.pem").read_bytes()
    assert g.unseal(good, blob) == {"a": 1}
    with pytest.raises(Exception):
        g.unseal(good, blob[:-1] + bytes([blob[-1] ^ 1]))


def test_errors_write_nothing_and_leak_nothing(env, monkeypatch, capsys, keys, tmp_path):
    def boom(k, j):
        raise RuntimeError(f"figure {SECRET_FIGURE} properties/123456")
    bad = [Fake(0, lambda k, j: Resp({"error": SECRET_FIGURE}, 403)), Fake(0, boom),
           Fake(0, lambda k, j: Resp({"rows": [row([], [SECRET_FIGURE])], "rowCount": 7} if k == 1 else {"rowCount": 7}))]
    out = tmp_path / "a.bin"
    for f in bad:
        assert export(monkeypatch, f, keys, out) == 1 and not out.exists()
    log = capsys.readouterr(); log = log.out + log.err
    assert SECRET_FIGURE not in log and "123456" not in log


def test_one_refused_report_is_listed(env, monkeypatch, capsys, keys, tmp_path):
    f = Fake(1, lambda k, j: Resp({"error": SECRET_FIGURE}, 400) if any("customEvent" in d["name"] for d in j["dimensions"]) else None)
    out = tmp_path / "a.bin"
    assert export(monkeypatch, f, keys, out) == 0
    d = g.unseal((keys / "ga4_export_private.pem").read_bytes(), out.read_bytes())
    assert {r["report"] for r in d["refused"]} == {"audio_rav", "audio_course", "clicks_platform", "clicks_share"}
    log = capsys.readouterr().out
    assert SECRET_FIGURE not in log and "audio_rav: refused" in log


def test_never_overwrites_and_private_commands_refused_in_ci(env, monkeypatch, keys, tmp_path):
    out = tmp_path / "a.bin"; out.write_bytes(b"x")
    assert export(monkeypatch, Fake(1), keys, out) == 1 and out.read_bytes() == b"x"
    monkeypatch.setenv("CI", "true")
    for cmd in (["open", "--file", "x", "--key", "k", "--out", "y"], ["keygen", "--dir", "z"]):
        with pytest.raises(SystemExit):
            g.main(cmd)
