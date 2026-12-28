"""Simulated answers only: no network, no real key."""
import types
from datetime import date

import ga4_complement as c
import ga4_history as g


def session(status=200):
    class S:
        bodies = []
        def post(self, url, json, timeout):
            self.bodies.append(json)
            refuse = status != 200 and "refuse" in str(json)
            return types.SimpleNamespace(status_code=status if refuse else 200,
                                         json=lambda: {"rows": [], "rowCount": 0, "metadata": {}})
    return S()


def test_specs_respect_the_api_limits():
    for name, dims, metrics, *_ in c.EXPLORE:
        assert len(dims) <= 9 and len(metrics) <= 10, name
        assert len(set(dims)) == len(dims)


def test_filters_and_first_valid_day():
    s = session()
    out = c.collect(s, "properties/0", c.EXPLORE, date(2026, 4, 21), date(2026, 12, 27), log=lambda m: None)
    by = {r["report"]: r for r in out["reports"]}
    assert by["play_title"]["start"] == "2026-10-09" and by["signature"]["start"] == "2026-04-21"
    assert "dimensionFilter" not in s.bodies[0]
    assert s.bodies[3]["dimensionFilter"]["filter"]["inListFilter"]["values"] == g.AUDIO


def test_a_refused_report_does_not_stop_the_others():
    log = []
    out = c.collect(session(400), "properties/0", [("bad", ["refuse"], ["x"], None, None), ("ok", ["d"], ["x"], None, None)],
                    date(2026, 1, 1), date(2026, 1, 2), log=log.append)
    assert out["refused"] == ["bad"] and [r["report"] for r in out["reports"]] == ["ok"]
    assert not any(ch.isdigit() for ch in log[0].replace("HTTP 400", "").replace("GA4", ""))


def test_cloudflare_hours_hold_no_file_name():
    core = types.SimpleNamespace(downloads_from_hourly=lambda cells: {v: 1 for v, _ in cells})
    def fetch(days):
        return {days[0].isoformat(): core.downloads_from_hourly({("vid1", "H1"): 3, ("vid2", "H1"): 1, ("vid1", "H2"): 1})}
    before = core.downloads_from_hourly
    rows = c.cloudflare_hours([date(2026, 12, 1)], fetch, core)
    assert rows == [["H1", 4, 2], ["H2", 1, 1], ["2026-12-01 kept", 2, 2]]
    assert "vid" not in str(rows) and core.downloads_from_hourly is before


def test_scenarios_nest_and_never_exclude_a_whole_country():
    specs = c.scenario_specs()
    names = [x[0] for x in specs]
    assert len(set(names)) == len(names)
    for name, dims, metrics, *_ in specs:
        assert len(dims) <= 9 and len(metrics) <= 10, name
    b = c.SCENARIOS["B"]["notExpression"]["orGroup"]["expressions"]
    full = c.SCENARIOS["C"]["notExpression"]["orGroup"]["expressions"]
    assert c.SCENARIOS["A"] is None and full[:len(b)] == b and len(full) > len(b)
    for rule in full:
        assert rule.get("filter", {}).get("fieldName") != "country"
        if "country" in str(rule):
            assert len(rule["andGroup"]["expressions"]) >= 4


def test_scenario_windows_are_equal_and_sent_to_the_api():
    span = {k: (v[1] - v[0]).days + 1 for k, v in c.WINDOWS.items() if v}
    assert span == {"nov28": 28, "dec28": 28, "nov27": 27, "dec27": 27}
    assert c.WINDOWS["nov28"][0].weekday() == c.WINDOWS["dec28"][0].weekday() == 0
    s = session()
    out = c.collect(s, "properties/0", c.scenario_specs(), date(2026, 4, 21), date(2026, 12, 27), log=lambda m: None)
    by = {r["report"]: r for r in out["reports"]}
    assert by["use|C|nov28|total"]["start"] == "2026-11-02" and by["use|C|full|total"]["start"] == "2026-04-21"
