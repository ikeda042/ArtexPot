import json

import pytest

from artexpot.report import render

SAMPLE = {
    "v": 1,
    "ts": "2026-04-11T12:00:00+09:00",
    "event": "auth_rejected",
    "source": "0123456789abcdef",
    "method": "POST",
    "route": "/token",
    "status": 401,
    "delay_ms": 0,
}


def snapshot(html):
    start = '<script type="application/json" id="snapshot">'
    return json.loads(html.split(start, 1)[1].split("</script>", 1)[0])


def test_report_strips_unknown_fields_and_skips_malformed_input():
    extra = "</script><script>alert('private-marker')</script>"
    lines = [
        "invalid line",
        json.dumps(SAMPLE | {"secret": extra}),
        json.dumps(SAMPLE | {"route": extra}),
        json.dumps(SAMPLE | {"source": extra}),
        json.dumps(SAMPLE | {"v": 2}),
        json.dumps(SAMPLE | {"event": "token_reused"}),
    ]
    html = render(lines)
    assert "private-marker" not in html
    assert snapshot(html) == {"demo": False, "events": [SAMPLE | {"ts": "2026-04-11T03:00:00Z"}]}


@pytest.mark.parametrize("demo", [False, True])
def test_empty_report(demo):
    assert snapshot(render([], demo=demo)) == {"demo": demo, "events": []}


def test_report_has_a_cap_and_sorts_by_timestamp(monkeypatch):
    monkeypatch.setattr("artexpot.report.MAX_EVENTS", 2)
    lines = [json.dumps(SAMPLE | {"ts": f"2026-01-01T0{hour}:00:00Z"}) for hour in (1, 3, 2)]
    assert [e["ts"] for e in snapshot(render(lines))["events"]] == [
        "2026-01-01T02:00:00Z",
        "2026-01-01T03:00:00Z",
    ]
