# Audio listening events: contract v1 (not implemented on the site)

Status: specification. No page loads it. `js/utils.js` is unchanged.
Reference logic: `docs/analytics/audio-listen-meter.js`. Tests: `node --test tests/audio_listen_meter.test.js` (simulated player).

## Three events, nine facts

| Event | When | Sent |
|---|---|---|
| `audio_play` | First sound of a class | Once per class and page load. Same name and rule as today |
| `audio_listen` | Every 60 s really played, then at each pause, speed change, hidden page, class change or end | Only the time since the previous one |
| `audio_complete` | Position reaches 90 %, or end | Once. Same name and rule as today |

| Fact | Where it is read |
|---|---|
| Start | `audio_play`, `start_mode = click` |
| Resume | `audio_play`, `start_mode = resume` (saved position). Unpausing sends nothing |
| Pause | `audio_listen`, `reason = pause` |
| Progress | `audio_listen`, `reason = progress`, `heard_pct` |
| End | `audio_listen`, `reason = end`, and `audio_complete` |
| Speed change | `audio_listen`, `reason = speed`; `rate` is the speed of the time just reported |
| Class change | `audio_listen`, `reason = change` |
| Autoplay | `start_mode = auto`; `auto_result = abandoned` under 30 s, else `kept` |
| Time really played | Sum of `listen_s` |

## Parameters

| Name | Meaning | Declare in GA4 as |
|---|---|---|
| `episode_id`, `rav`, `ep_title` | The class | Dimension (`rav` and `ep_title` exist; `episode_id` to add) |
| `start_mode`, `reason`, `auto_result` | See above | Dimension, event scope |
| `rate` | 1, 1.5, 2… | Dimension, event scope |
| `listen_s` | Real seconds of sound | Metric, seconds |
| `content_s` | Seconds of class covered: `listen_s` × speed | Metric, seconds |
| `new_s` | Part of `content_s` not yet heard in this session | Metric, seconds |
| `heard_pct` | Share of the class really heard in this session | Not declared at first; readable in raw exports |

Rules for reading:
- `content_s − new_s` is listening again. A seek adds nothing to any of the three.
- `audio_complete` with a low `heard_pct` is a class skipped to its end, not listened to.
- Values are increments: add them. Never add users across days.
- Losing the last event loses at most 60 s of listening.

## Wiring (later, in the single emitter `TTPPlayer.bind`)

| Player fact | Call |
|---|---|
| New source | `load(meta, mode, duration)` |
| `playing` / `pause` / `waiting` | `playing(position, rate)` / `pause(position)` / `stall(position)` |
| `timeupdate` | `time(position)` |
| `seeking` | `seek(lastPosition, newPosition)` |
| `ratechange` | `rate(position, rate)` |
| `visibilitychange` to hidden, `pagehide` | `hidden(position)`, with GA4 `transport_type: 'beacon'` |
| `ended` | `ended(position)` |

`mode = auto` must be passed by `TTPAutoplayNext`: today it clicks a button, so an automatic start looks like a human one.
Browsers fire `pause` just before `ended`; the meter supports it. On seek, use the position remembered at the last `timeupdate`.
Replace the current emitter, do not add a second one: `audio_play` would count twice.

## Privacy

- Never sent: name, email, account, IP added by us, search text, free text, exact position history.
- What someone listens to here can reveal a religious belief. No user identifier, no advertising use, no cross-site link.
- Before activation: the consent choice must be settled, and the privacy page must mention listening time. Without consent, send nothing.

## Before going live

1. Merge after the player work in progress, in one change to the single emitter.
2. Declare the dimensions and metrics in GA4 first: they are not retroactive.
3. Test in real browsers: iPhone locked screen, Android background, desktop; speeds 1, 1.5 and 2; autoplay; seek; page closed while playing.
4. Compare 7 days of `audio_play` with the previous week. Write the change date as a break in the series.

Rollback: restore the previous emitter. `audio_play` and `audio_complete` keep their meaning, so the old series continues.
