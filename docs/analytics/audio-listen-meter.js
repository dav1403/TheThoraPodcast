// Reference listening meter for the audio event contract (audio-events.md).
// NOT LOADED BY ANY PAGE. Pure logic: no DOM, no network, no storage.
// The player feeds it media facts; it calls send(name, params).
//
// Played time is derived from media progress divided by speed, and bounded by
// the clock: a sleeping device, a stalled network or a seek adds nothing.
(function (root) {
  'use strict';
  var FLUSH_S = 60;          // one audio_listen per minute really played
  var ABANDON_S = 30;        // an automatic start heard less than this is abandoned
  var SLACK_S = 1.5;         // timer jitter accepted between clock and media

  function createListenMeter(opts) {
    var now = opts.now, send = opts.send;   // now() in seconds, monotonic
    var s = null;

    function round(x) { return Math.round(x * 10) / 10; }

    // Union of the media intervals heard during this session, to tell new
    // content from content heard again. Returns the seconds that were new.
    function cover(a, b) {
      var fresh = b - a, out = [];
      s.heard.forEach(function (i) {
        if (i[1] < a || i[0] > b) { out.push(i); return; }
        fresh -= Math.max(0, Math.min(b, i[1]) - Math.max(a, i[0]));
        a = Math.min(a, i[0]); b = Math.max(b, i[1]);
      });
      // Overlaps are measured against the original [a, b]: stored intervals are
      // disjoint, so widening a or b never counts a second time.
      out.push([a, b]);
      s.heard = out;
      return Math.max(0, fresh);
    }

    function heardPct() {
      if (!(s.duration > 0)) return null;
      var n = s.heard.reduce(function (t, i) { return t + i[1] - i[0]; }, 0);
      return Math.min(100, Math.floor(100 * n / s.duration));
    }

    function tick(pos) {
      if (!s || !s.running) return;
      var t = now(), dm = pos - s.pos, dw = t - s.at;
      if (dm > 0 && dm <= dw * s.rate + SLACK_S) {
        s.listen += dm / s.rate;
        s.content += dm;
        s.total += dm / s.rate;
        s.fresh += cover(s.pos, pos);
      }
      s.pos = pos; s.at = t;
    }

    function common() {
      return { episode_id: s.meta.episode_id, rav: s.meta.rav, ep_title: s.meta.ep_title, start_mode: s.mode };
    }

    function flush(reason) {
      if (!s) return;
      var p = common(), pct = heardPct();
      var last = reason === 'end' || reason === 'change';
      if (s.listen < 0.05 && !(last && s.started)) return;
      p.reason = reason;
      p.listen_s = round(s.listen);
      p.content_s = round(s.content);
      p.new_s = round(s.fresh);
      p.rate = s.rate;
      if (pct !== null) p.heard_pct = pct;
      if (last && s.mode === 'auto') p.auto_result = s.total < ABANDON_S ? 'abandoned' : 'kept';
      s.listen = s.content = s.fresh = 0;
      send('audio_listen', p);
    }

    return {
      // mode: click | resume | auto. A new class closes the previous one.
      load: function (meta, mode, duration) {
        if (s) flush('change');
        s = { meta: meta, mode: mode || 'click', duration: duration || 0, heard: [], pos: 0, at: now(), rate: 1,
              running: false, started: false, done: false, listen: 0, content: 0, fresh: 0, total: 0 };
      },
      duration: function (d) { if (s && isFinite(d) && d > 0) s.duration = d; },
      playing: function (pos, rate) {
        if (!s) return;
        if (s.running) tick(pos);
        s.rate = rate || 1; s.pos = pos; s.at = now(); s.running = true;
        if (!s.started) { s.started = true; send('audio_play', common()); }
      },
      time: function (pos) {
        if (!s) return;
        tick(pos);
        if (s.listen >= FLUSH_S) flush('progress');
        // Same rule as today's site (position at 90 %), kept for continuity.
        if (s.started && !s.done && s.duration > 0 && pos / s.duration >= 0.9) this._complete();
      },
      _complete: function () {
        s.done = true;
        var p = common(), pct = heardPct();
        if (pct !== null) p.heard_pct = pct;
        send('audio_complete', p);
      },
      pause: function (pos) { if (!s) return; tick(pos); s.running = false; flush('pause'); },
      stall: function (pos) { if (!s) return; tick(pos); s.running = false; },
      seek: function (from, to) { if (!s) return; tick(from); s.pos = to; s.at = now(); },
      rate: function (pos, r) { if (!s || r === s.rate) return; tick(pos); flush('speed'); s.rate = r; },
      hidden: function (pos) { if (!s) return; tick(pos); flush('hidden'); },
      ended: function (pos) {
        if (!s || !s.started) return;
        tick(pos); s.running = false;
        if (!s.done) this._complete();
        flush('end'); s = null;
      }
    };
  }

  if (typeof module !== 'undefined' && module.exports) module.exports = { createListenMeter: createListenMeter };
  else root.TTPListenMeter = { create: createListenMeter };
})(typeof window !== 'undefined' ? window : this);
