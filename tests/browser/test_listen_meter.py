"""D11, local trial only: the listening meter of ttp03/a-analytics wired to the real
player. `listen_meter_reference.js` is a verbatim copy of its
docs/analytics/audio-listen-meter.js (cb53b0ff25). No page loads it; send() fills
an array. Proves the player can feed it without counting twice."""
from pathlib import Path

import pytest

from .site_harness import AUDIO_SECS
from .test_player_resume import ID, ID2, SAVED, play_from, seed, seek, wait_playing

METER = Path(__file__).with_name("listen_meter_reference.js").read_text(encoding="utf-8")
WIRING = """
window.__sent = [];
window.__log = [];
for (const ev of ['play', 'playing', 'pause', 'waiting', 'seeking', 'ratechange', 'ended', 'stalled', 'error'])
  document.addEventListener(ev, e => __log.push([ev, Math.round(performance.now()), e.target.currentTime, e.target.playbackRate]), true);
document.addEventListener('DOMContentLoaded', () => {
  const m = TTPListenMeter.create({ now: () => performance.now() / 1000, send: (n, p) => __sent.push([n, p]) });
  let src = '', last = 0;
  const mine = a => a && a === TTPPlayer.audio();
  const on = (ev, fn) => document.addEventListener(ev, e => { if (mine(e.target)) fn(e.target); }, true);
  on('playing', a => {
    const s = a.currentSrc;
    if (s !== src) { src = s; const i = TTPPlayer.meta();
      m.load({ episode_id: i.id, rav: i.channel, ep_title: i.title }, a.currentTime > 5 ? 'resume' : 'click', a.duration); }
    last = a.currentTime; m.playing(last, a.playbackRate);
  });
  on('timeupdate', a => { if (a.seeking) return; last = a.currentTime; m.time(last); });
  on('seeking', a => { m.seek(last, a.currentTime); last = a.currentTime; });
  on('pause', a => m.pause(a.currentTime));
  on('waiting', a => m.stall(a.currentTime));
  on('ratechange', a => m.rate(a.currentTime, a.playbackRate));
  on('ended', a => { m.ended(a.currentTime); src = ''; });
  addEventListener('pagehide', () => m.hidden(last));
});
"""


@pytest.fixture
def metered(ctx, page):
    page.add_init_script(METER + WIRING)
    return page


def sent(page, name):
    return [p for n, p in page.evaluate("__sent") if n == name]


def site_events(page, name):
    return page.evaluate("n => dataLayer.map(a => [].slice.call(a)).filter(a => a[1] === n).length", name)


@pytest.mark.parametrize("speed", [1, 2])
def test_seconds_follow_the_clock_not_the_speed(metered, base, speed):
    seed(metered, base, playbackSpeed=speed)
    play_from(metered, base, "episode")
    t0 = metered.evaluate("performance.now()")
    metered.wait_for_timeout(4000)
    metered.click("#ttp-play-btn")
    metered.wait_for_timeout(300)
    assert sent(metered, "audio_listen"), metered.evaluate("__log")
    real = (metered.evaluate("performance.now()") - t0) / 1000
    rows = sent(metered, "audio_listen")
    listened, content = sum(r["listen_s"] for r in rows), sum(r["content_s"] for r in rows)
    assert 3 <= listened <= real + 3
    assert content == pytest.approx(listened * speed, abs=0.8)
    assert {r["rate"] for r in rows} == {speed}


def test_resume_is_told_from_a_new_class_and_a_jump_adds_nothing(metered, base):
    seed(metered, base, **{f"resume_{ID}": SAVED})
    play_from(metered, base, "rav")
    assert [p["start_mode"] for p in sent(metered, "audio_play")] == ["resume"]
    seek(metered, AUDIO_SECS * 0.95)
    metered.click("#ttp-play-btn")
    metered.wait_for_timeout(300)
    assert sum(r["listen_s"] for r in sent(metered, "audio_listen")) < 10
    done = sent(metered, "audio_complete")
    assert len(done) == 1 and done[0]["heard_pct"] < 5       # skipped, not listened to
    metered.click(f".play-btn[data-ep-id='{ID2}']")
    wait_playing(metered)
    assert [p["start_mode"] for p in sent(metered, "audio_play")] == ["resume", "click"]


def test_same_starts_as_the_site_never_twice(metered, base):
    play_from(metered, base, "rav")
    for _ in range(3):
        metered.click("#ttp-play-btn")
        metered.wait_for_timeout(250)
        metered.click("#ttp-play-btn")
        metered.wait_for_timeout(250)
    assert len(sent(metered, "audio_play")) == site_events(metered, "audio_play") == 1
    assert sent(metered, "audio_complete") == [] and site_events(metered, "audio_complete") == 0
