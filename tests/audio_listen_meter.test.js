// node --test tests/audio_listen_meter.test.js
// Simulated player only: nothing here proves behaviour in a real browser.
const test = require('node:test');
const assert = require('node:assert');
const { createListenMeter } = require('../docs/analytics/audio-listen-meter.js');

function player(duration = 600) {
  const sent = [];
  let clock = 0, pos = 0, rate = 1;
  const m = createListenMeter({ now: () => clock, send: (name, p) => sent.push({ name, ...p }) });
  const api = {
    m, sent,
    load(id = 'a', mode = 'click', at = 0) { pos = at; m.load({ episode_id: id, rav: 'R', ep_title: 'T' }, mode, duration); m.playing(pos, rate); },
    play(seconds, step = 0.25) {
      for (let t = 0; t < seconds - 1e-9; t += step) { clock += step; pos += step * rate; m.time(pos); }
    },
    wait(seconds) { clock += seconds; },
    seek(to) { m.seek(pos, to); pos = to; },
    speed(r) { m.rate(pos, r); rate = r; },
    pause() { m.pause(pos); }, resume() { m.playing(pos, rate); }, stall() { m.stall(pos); },
    hidden() { m.hidden(pos); }, end() { m.ended(pos); },
    of: n => sent.filter(e => e.name === n),
    sum: k => Math.round(sent.filter(e => e.name === 'audio_listen').reduce((t, e) => t + e[k], 0)),
  };
  return api;
}

test('normal listening: real, content and new seconds agree', () => {
  const p = player(); p.load(); p.play(150); p.pause();
  assert.deepEqual([p.sum('listen_s'), p.sum('content_s'), p.sum('new_s')], [150, 150, 150]);
  assert.deepEqual(p.of('audio_listen').map(e => e.reason), ['progress', 'progress', 'pause']);
  assert.equal(p.of('audio_play').length, 1);
});
test('double speed: 60 real seconds are 120 seconds of class', () => {
  const p = player(); p.speed(2); p.m.load({ episode_id: 'a' }, 'click', 600); p.m.playing(0, 2); p.play(60); p.pause();
  assert.deepEqual([p.sum('listen_s'), p.sum('content_s')], [60, 120]);
});
test('speed change splits the time at the right speed', () => {
  const p = player(); p.load(); p.play(10); p.speed(1.5); p.play(10); p.pause();
  assert.deepEqual(p.of('audio_listen').map(e => [e.rate, e.listen_s, e.content_s]), [[1, 10, 10], [1.5, 10, 15]]);
});
test('manual jump adds no listening, and does not fake a real completion', () => {
  const p = player(); p.load(); p.play(10); p.seek(545); p.play(5); p.pause();
  assert.equal(p.sum('listen_s'), 15);
  assert.equal(p.of('audio_complete').length, 1);
  assert.ok(p.of('audio_complete')[0].heard_pct < 5);
});
test('jump without a seek event is ignored too', () => {
  const p = player(); p.load(); p.play(10); p.wait(0.25); p.m.time(400); p.pause();
  assert.ok(p.sum('listen_s') <= 10);
});
test('hearing the same passage again is real time but not new content', () => {
  const p = player(); p.load(); p.play(60); p.seek(30); p.play(60); p.pause();
  assert.deepEqual([p.sum('listen_s'), p.sum('new_s')], [120, 90]);
});
test('three separate intervals then a pass over all of them', () => {
  const p = player(); p.load(); p.play(10); p.seek(20); p.play(10); p.seek(40); p.play(10); p.seek(0); p.play(50); p.pause();
  assert.deepEqual([p.sum('listen_s'), p.sum('new_s')], [80, 50]);
});
test('pause, sleep and buffering add nothing', () => {
  const p = player(); p.load(); p.play(20); p.pause(); p.wait(3600); p.resume(); p.play(5);
  p.stall(); p.wait(30); p.resume(); p.play(5); p.wait(7200); p.pause();
  assert.equal(p.sum('listen_s'), 30);
  assert.equal(p.of('audio_play').length, 1);
});
test('background throttling: sparse updates still count', () => {
  const p = player(); p.load(); p.play(120, 30); p.pause();
  assert.equal(p.sum('listen_s'), 120);
});
test('automatic start: abandoned or kept', () => {
  const p = player(); p.load('a', 'auto'); p.play(8); p.load('b', 'auto'); p.play(45); p.load('c');
  assert.deepEqual(p.of('audio_listen').filter(e => e.auto_result).map(e => [e.episode_id, e.auto_result]),
    [['a', 'abandoned'], ['b', 'kept']]);
});
test('resume mode is announced and earlier content is not claimed', () => {
  const p = player(); p.load('a', 'resume', 300); p.play(30); p.pause();
  assert.equal(p.of('audio_play')[0].start_mode, 'resume');
  assert.equal(p.of('audio_listen')[0].heard_pct, 5);
});
test('full listen: one completion, one end, nothing after', () => {
  const p = player(100); p.load(); p.play(100); p.end(); p.end(); p.play(5);
  assert.equal(p.of('audio_complete').length, 1);
  assert.equal(p.of('audio_listen').at(-1).reason, 'end');
  assert.equal(p.sum('listen_s'), 100);
  assert.equal(p.of('audio_listen').at(-1).heard_pct, 100);
});
test('hidden page: time is sent once, never twice', () => {
  const p = player(); p.load(); p.play(20); p.hidden(); p.hidden(); p.play(10); p.pause(); p.pause();
  assert.equal(p.sum('listen_s'), 30);
  assert.equal(p.of('audio_listen').length, 2);
});
test('unknown duration: time counted, no percentage invented', () => {
  const p = player(0); p.load(); p.play(20); p.pause();
  assert.equal(p.of('audio_listen')[0].listen_s, 20);
  assert.ok(!('heard_pct' in p.of('audio_listen')[0]));
});
test('no personal field is ever sent', () => {
  const p = player(100); p.load('a', 'auto'); p.play(100); p.end();
  const ok = new Set(['name', 'episode_id', 'rav', 'ep_title', 'start_mode', 'reason', 'listen_s', 'content_s', 'new_s', 'rate', 'heard_pct', 'auto_result']);
  p.sent.forEach(e => Object.keys(e).forEach(k => assert.ok(ok.has(k), k)));
});
