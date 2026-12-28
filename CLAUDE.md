# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Is

Raspberry Pi 4B (ARM64 / Ubuntu Server) deployment of [nobo-web-control](https://github.com/aba1975/nobo-web-control). The application code in `app/` is a direct copy from the source repo — identical Python + frontend.

## Where This Has Got To

Read this before offering to "add tests" or "verify" something. It is the
difference between what has been proven and what has only been reasoned about.

**Commissioned against real hardware, September 2026.** A live Nobø Hub
(firmware 116, 7 zones, 11 heaters) in the house it was built for. Phases 1–5
and 7 of `docs/TEST_MATRIX.md` were run. That found **ten defects that had all
passed the automated suite** — see the record at the end of the matrix, which is
worth reading before writing anything that touches the hub.

**Still never run against real hardware:** device **discovery and pairing** (5.5,
5.6). These cannot be run on this house at all: autosearch only finds devices in
pairing mode, and neither the R80 RDC 700 nor the NTB-2R supports it. Nobø's own
manual says the RDC "must be registered manually". Testing pairing needs an SW4,
a TCU 700 or another searchable model.

**The power cut (1.6) has now been run** — 4 September 2026, mains pulled for two
minutes. Clean boot, service up by itself 36 s later, hub reconnected, exactly
one socket, and every zone, set point, schedule and persisted file identical
afterwards. The set point guard came back with no false drift flags. Run again on
28 September 2026 with the Zigbee stack, by cutting the main breaker. The heating
came back identical, but the sensors had two defects, both now fixed: the
automation forgot every room while the hub was still booting, and the broker
replayed a door state older than one already heard. Details at the end of
`docs/TEST_MATRIX.md`.

**Two lessons from the commissioning, both worth keeping.**

*Demo mode used to be more forgiving than the hardware.* It stored set points as
floats where the hub sends **strings**, and tidied up state the hub leaves alone.
Two defects passed their tests *because* of that — the tests were asserting
demo's behaviour, not the hub's. Demo has since been changed to model the hub:
string set points, and a zone override that survives a global change. If you add
demo behaviour, make it match the hub even when the hub is less tidy.

*A desktop browser is not the device.* The week editor could not be used on a
phone for months: every change rebuilt the row list, which destroys the `<input>`
mid-gesture, because a time input fires `change` *while* a touch picker is being
spun. Check UI work under touch emulation, not just a desktop window.

**The honest limit of the fake hub.** It answers each connection faithfully,
but nothing in a functional test counts open sockets or measures how long they
live. Two real bugs were found with `ss -tn` after the fake-hub suite passed —
see rule 4 under "Talking to a Real Hub". Anything about *how many* connections
exist needs real sockets.

**Facts established on hardware, so they need not be re-derived:**

- A **zone override outranks the global override**, whatever `override_allowed`
  says. The away-exception feature depends on it. It is also why choosing a
  global mode now releases the zone overrides of every zone that is set to
  follow the house — otherwise a zone put on Eco by hand held it for ever.
- Every override carries a **lifetime**. `OVERRIDE_TYPE_NOW` is cancelled by the
  hub at the next week-profile switch point — the official app calls it
  "automatic return" — and `OVERRIDE_TYPE_CONSTANT` holds until something
  cancels it. This app sends `CONSTANT` everywhere, via
  `OVERRIDE_UNTIL_CANCELLED`. Sending `NOW` silently expired open-ended away
  periods, hand-set zones, and the away exceptions that keep a room above
  7 °C. There is a test that fails if `OVERRIDE_TYPE_NOW` reappears in
  `server.py` at all.
- Each zone carries **`override_allowed`** (field 6 of its record, and the
  checkbox the Nobø app shows). It gates only the *global* override, never a
  zone-level one. Absent means allowed. Surfaced here as **Follow Home and
  Away**.
- `U00` carries the **whole zone record**, and pynobo rebuilds it from its own
  cache. Two updates in quick succession therefore fight: the second writes back
  a field the hub has not yet echoed. Name and `override_allowed` are sent as one
  command for exactly this reason.
- `off` is a valid **schedule** state (wire status 4) but **not** a valid
  override — `POST /api/zones/{id}/override/off` returns 400. It is no longer
  offered as a choice, but is still read and displayed.
- The hub **silently ignores** `U02` for its own built-in schedules. It reports
  no error and changes nothing, so success has to be checked, not assumed.
- The hub stores set points as **whole degrees**. Half-degree steps are not
  merely imprecise; a half step down rounds back to where it started.
- **No temperature reaches this hub at all.** All 11 components report
  `tempsensor_for_zone_id = None`. Of the 25 models pynobo knows, only the SW4
  has a thermometer, so a blank room temperature is correct behaviour. The one
  exception is a **Zigbee room thermometer** (sensor kind `climate`, see
  `docs/SENSORS.md`), which fills in `current_temperature` with
  `temperature_source = "sensor"` only where the hub has nothing. Never
  substitute anything else. No real thermometer has joined yet. The UI labels
  that reading **Actual**, always, beside the set point — never an unlabelled
  second number. Humidity, near-freezing (fixed at 5 °C, critical, bypasses
  quiet hours) and a 24-hour history ride on the same thermometer.
- A **dial on a thermostat rewrites the hub's set point outright** — no override
  is created, and the old value is not recoverable from the hub. That is why
  `app/setpoint_guard.py` exists.

Test 4.2 — standing next to the heater — is still the only test that proves the
hub reached the hardware; everything else proves a message reached the hub.

## Architecture

- **Backend:** FastAPI (Python 3.12) using `pynobo` for TCP communication with the Nobo Eco Hub
- **Frontend:** Two interfaces sharing one backend (`app/static/`), with live updates over a WebSocket
- **Deployment:** Docker container with `network_mode: host` (required for LAN hub access)
- **Auto-start:** systemd service (`deploy/systemd/nobo-control.service`)
- **Configuration:** `.env` — see `.env.example` for the full list. Hub (`NOBO_SERIAL`, `NOBO_IP`, `NOBO_DEMO`), binding (`NOBO_BIND`, `NOBO_PORT`), optional HTTPS (`NOBO_DOMAIN`, `COMPOSE_PROFILES`) and the optional Zigbee stack (`NOBO_ZIGBEE_ADAPTER`, `NOBO_ZIGBEE_CHANNEL`, `NOBO_ZIGBEE_TRANSMIT_POWER`, `NOBO_MQTT_URL`, `ZIGBEE2MQTT_TAG`, `NOBO_TZ`)
- **Data persistence:** Docker named volumes — `nobo-data` at `/app/data` (accounts, schedules, demo state, `site.json`, `notifications.json`, room groups, rooms without a schedule, every `sensor_*`/`zigbee_*`/climate file, `alarm_*.json`, `verisure_sensors.json`, `weather_*.json`, `simulated_weather.json`, `forecast.json`, `forecast_cache.json`, `house.json`, `house_demo.json`, `user_prefs.json` and `webpush/`), `caddy-data` (TLS certificates and, with the internal CA, its private root), `zigbee2mqtt-data` (the Zigbee network key and paired devices) and `mosquitto-data` (retained messages only, deliberately not backed up). `/app/data` is the whole of the application's own state; `backup.sh` copies it entire except `data/verisure/`, the alarm account's session, `data/netatmo/`, the weather station's tokens, and `data/webpush/`, the push signing key and phones, all left out on purpose

## Key Files

- `app/server.py` — the FastAPI application (~4,300 lines), every API endpoint, and both interfaces' HTML for the sign-in page
- `app/auth.py` — session auth with bcrypt. Five failed attempts lock a username for 60s, which is sized for a LAN and thin for the internet
- `app/away_schedule.py` — the scheduled away window. `away_schedule_loop()` is the only thing that writes to the hub unprompted, and both its paths require `enabled: true`
- `app/config_persistence.py` — atomic JSON persistence: demo zones and schedules, hub config, zone icons, room groups and their order, rooms without a schedule, away exceptions, applied away exceptions, intended set points, site identity. The sensor files are in `app/sensor_persistence.py`
- `app/setpoint_guard.py` — what temperatures this system *means* each zone to have. A dial on a thermostat rewrites the hub's set point outright and the hub keeps no history, so this is the only record that a room was ever meant to be something else. Drift is derived on read, never stored
- `app/sensor_*.py` — the optional Zigbee sensors: the provider contract,
  simulator, Zigbee2MQTT provider, persistence and the automation engine.
  Contacts and room thermometers (`climate`) share one registry and one
  per-zone ownership ledger; `docs/SENSORS.md` is the design.
  `app/climate_history.py` keeps each room's hourly lowest/highest for 24 h,
  and `app/pressure_outlook.py` turns the 3-hour pressure change into a
  house-wide weather outlook (rooms without a barometer show the 24 h instead)
- `app/alarm_*.py` — the optional alarm integration (Verisure, or a simulated
  alarm in demo mode): armed away → global Away, armed or locked from outside →
  a left-open warning. `docs/ALARM.md` is the design. **Read-only is enforced**
  by `check_read_only` in `alarm_verisure.py`, and a test fails if that module
  names any of vsure's commands. The Verisure password is never stored; the
  session in `data/verisure/` is 0600, excluded from backups and deleted on
  sign-out. Keep all of that true. The alarm owns at most one global mode at
  a time (`AlarmLedger.owned_mode`: Away when armed, or Eco/Away for the lock)
  and releases only that; an Away already there when it armed is never taken
  over
- `app/sensor_verisure.py` — the alarm's door sensors and smoke-detector
  temperatures as room sensors (`data/verisure_sensors.json`). Not a provider:
  snapshots are built from the alarm reading and merged with Zigbee's, then
  `apply_precedence` sets aside whichever should not count — **Zigbee first**.
  Anything that counts sensors must use the `counts` flag, not the raw list
- `app/weather_*.py` and `app/sensor_weather.py` — the optional weather
  station (Netatmo, or a simulated one in demo mode). `docs/WEATHER.md` is the
  design. Display and warnings only: **nothing in it may change the heating**.
  The outdoor temperature and the outlook go on the top card; with a station
  the outlook is read from its barometer (`_house_outlook`). Indoor modules are
  room thermometers ranked **Zigbee, then Netatmo, then Verisure**. Netatmo is
  OAuth with `read_station` only; `check_allowed` in `weather_netatmo.py`
  permits exactly `oauth2/token` and `api/getstationsdata`. The app secret and
  tokens are in `data/netatmo/` (0600 in 0700), excluded from backups and
  deleted when the integration is turned off. `tests/conftest.py` makes every
  test unable to reach Netatmo
- `app/forecast.py` — the optional MET Norway forecast. `docs/FORECAST.md`
  is the design. Display only: **nothing in it may change the heating**.
  MET's free API has terms, and they are kept to the letter: identifying
  User-Agent, nothing before `Expires` (plus jitter), never twice in ten
  minutes, `If-Modified-Since`, backoff on 429. **No background polling** —
  MET is asked only from `GET /api/forecast` while somebody is looking.
  `check_allowed` permits only MET's compact forecast and Kartverket's place
  search and elevation. Never name or link MET's consumer weather site; a
  test fails if you do. `tests/conftest.py` makes every test unable to reach
  either service
- `app/display_tokens.py`, `app/display_render.py` and `display/papercolor/` —
  the wall display. `docs/DISPLAY.md` is the design. **The Pi draws the
  picture** (`/api/display/frame.png`, six inks) and the firmware only shows
  it. The ETag is `sensor_fingerprint`, **not** a hash of the PNG: a Spectra
  6 refresh takes about 15 s and flashes, so the panel redraws only for doors,
  windows, their warnings, the ski wax (grip, glide or off, per display, and
  its colour), the display's low battery or a
  `DESIGN_VERSION` bump. Anything else drawn must therefore stay true while it
  waits (times carry a weekday; the outdoor reading says when). Bump
  `DESIGN_VERSION` when the drawing changes. The LED colour in
  `X-Display-Light` goes through `light_for_firmware`, because firmware older
  than 1.4.0 reads an unknown colour as off. A display key
  (`nd_…`, SHA-256 only in `data/displays.json`) opens exactly
  `DISPLAY_TOKEN_PATHS` for GET and nothing else; keep it that way. Wi-Fi,
  key and CA reach the device only through `provision.py`, never the repo
- `app/notifications.py` / `app/notify_watch.py` — optional alerts, by email and to phones. Read the module docstring before extending: it documents what the hub genuinely cannot report. Email is sent only when a mail server is set; phones alone are a valid setup
- `app/webpush.py` and `app/static/ui/cabin/sw.js` — Web Push to Cabin on a
  phone's Home Screen. `docs/PUSH.md` is the design and the setup guide.
  RFC 8291/8292 written on `cryptography`, no push library; a test checks the
  RFC's worked example. `check_allowed` permits only the browsers' push
  services (https, port 443, no redirects), or a subscription would let anyone
  signed in make the Pi POST into the LAN. Key and subscriptions are in
  `data/webpush/` (0600 in 0700), out of backups, and the key is never
  silently replaced. Any signed-in user owns their own phones; another user's
  device is a 404. `sw.js` is served at `/sw.js` **behind sign-in**, must show
  a notification for every push (iOS revokes push otherwise), and has no fetch
  handler. `tests/conftest.py` makes every test unable to reach a push service
- `app/house_model.py`, `app/user_prefs.py` and `app/demo_house.json` — the
  optional house view (`docs/HOUSE.md`). The floor plan
  (`data/house.json`, `data/house_demo.json` in demo mode) says where each
  heater and sensor is **drawn**, never which room it acts for: nothing that
  heats, warns or writes to the hub may read it. Rooms point at zones by
  `zone_id` and take the zone's name. It is the owner's building, so it stays
  behind sign-in, off `/login`, out of `DISPLAY_TOKEN_PATHS` and **out of the
  repository**; the committed `demo_house.json` is a made-up building.
  `user_prefs.json` holds each user's display choices only (the front page
  is `list` unless they chose `house`), follows a rename, and goes with the user
- `app/static/ui/cabin/house.js` and `house_logic.js` — the house view itself,
  the Dollhouse: walls cut at 1.35 m, one floor at a time. `house_logic.js` is
  every rule about *what* is shown (tint is mode, never "on"; Actual only from
  `current_temperature`; open only when a contact that `counts` says so), has
  no imports, and is tested in node. `house.js` only draws. `cabin.js` loads it
  with `import()` on first use, so nobody who keeps the list downloads it or
  three.js. three.js r160 is vendored under `app/static/ui/shared/vendor/three/`
  (not `ui/vendor`, which `test_concept_wiring` would take for an interface)
  and pinned by the hashes in its `VERSION`. The addons import the bare
  `'three'`, so the import map in `index.html` is required
- `app/static/ui/cabin/house_plan.js` — placing devices (admin, Settings →
  House View → Place devices), the `place` view in `cabin.js`. SVG from
  above, never WebGL, so it works where the house view cannot. `planSvg` is
  pure and tested in node; the geometry it and the placing sheets use lives
  in `house_logic.js`. A placement is confirmed in a sheet before it is saved,
  and one outside the device's own room is drawn, flagged, and never acted on
- `scripts/make_house.py` — turns a floor-plan *template* (rooms, heaters and
  sensors by name) into the `house.json` one Pi accepts: signs in, reads,
  resolves, validates with `house_model`. Writes nothing to the Pi without
  `--upload`, which asks. A real building's template is **never committed**
  (`*.template.json` is ignored); `docs/house.template.example.json` is the
  demo building, and `tests/test_make_house.py` proves it reproduces
  `app/demo_house.json` exactly
- `app/static/ui/cabin/` — the interface. The classic one was removed entirely in October 2026 (tag `classic-ui-final`); there is no `/classic` and no `NOBO_UI`. Users are managed under Settings → Account, and Settings → About reads `GET /api/about` plus `app/build_info.json`, which `update.sh`/`install.sh` stamp before each build (the image has no `.git`)
- `app/static/ui/shared/core.js` — the API client and all date/temperature formatting, shared by both
- `tls/` — Caddy for optional HTTPS. Two Caddyfiles: the internal CA (default) and Let's Encrypt over DNS-01. With the internal CA, Caddy itself answers `/certificate` and `/nobo-root.crt` without sign-in, so a new device can fetch the root. Only `root.crt` can come out: `root.key` is in the same directory, so keep the rewrite fixed and never add `browse`
- `Dockerfile` — Python 3.12-slim, ARM64. `compose.yml` — the app, plus Caddy behind the `tls` profile

## Build and Run

```bash
docker compose up --build -d         # build and start
docker compose logs -f               # follow logs
docker compose down                  # stop
```

With HTTPS enabled, `COMPOSE_PROFILES=tls` in `.env` makes those same commands
include the proxy, and `tls,zigbee` adds Mosquitto and Zigbee2MQTT (`zigbee`
alone for the sensor stack without the proxy). Do not rely on `--profile tls`
on the command line: the
systemd unit does not pass it, so a reboot would start the application alone —
and with `NOBO_BIND=127.0.0.1` that leaves nothing answering the network.

## Running Tests

`pytest.ini` puts `app/` on the import path, so the plain command works from the
repository root with no environment variables:

```bash
# On the Pi or any machine with Python 3.12 + dev dependencies
cd /opt/nobo-control
pip install -r requirements-dev.txt
python -m pytest -q          # add -v for per-test output
```

If you would rather not install anything on the host, run the suite inside a
throwaway container using the image the app already builds:

```bash
cd /opt/nobo-control
docker run --rm -v "$PWD":/src -w /src \
  nobo-control-nobo-web-control:latest \
  sh -c 'pip install -q -r requirements-dev.txt && python -m pytest -q'
```

`tests/` is deliberately excluded from the production image by `.dockerignore`,
so `docker compose exec ... pytest` will not work — the tests are not in the
running container. Mount the repository as above instead.

`tests/test_datetime_format.py` runs the real browser code in `node`, so it
needs node on the path. Without it those tests **skip** rather than fail, which
is easy to miss — see the container command in the README for how to include
it.

**Reach the app through `server.<name>`, never `from server import <name>`.**
Nothing reloads `server` today, but the tests that switched interfaces used to
call `importlib.reload(server)`, and any test that does so again will hit this.
Reload rebinds the module's globals while reusing the module `__dict__`, so the
request handlers pick up the new `DEMO_ZONES` while any name a test module
imported earlier still points at the old list. A test file that ran after it
would then assert against a list nothing writes to, and pass or fail for reasons
unrelated to the code — the symptom is a test that passes alone and fails in the
full suite. `conftest.py` already resets
`DEMO_ZONE_OVERRIDES` and the applied-exception set for the same reason.

Most tests run in demo mode, so they never touch a real Nobø Hub. The real-hub
code paths are covered separately, against `tests/fake_hub.py`:

- `tests/fake_hub.py` — a TCP server speaking the real hub protocol (handshake,
  initial dump, zone/component/week-profile commands, search and pairing,
  errors). The genuine `pynobo` client connects to it.
- `tests/test_fake_hub.py` — proves the fake is faithful. If it fails, every
  other real-hub test is meaningless.
- `tests/test_real_hub_endpoints.py` — drives the whole FastAPI app against the
  fake hub over HTTP.

**Any change to a protocol assumption belongs in `fake_hub.py` first.**

The code has now been run against real hardware (a real hub), and it
worked: seven zones, eleven devices and seven week profiles read correctly, and
a mode change made in the official app arrived unprompted a few seconds later.
That exercise also found a connection leak the fake hub could not have caught —
see rule 4 below — so treat the fake as necessary but not sufficient. Anything
about *how many* connections exist, or how long they live, needs real sockets or
`ss` to verify. `docs/TEST_MATRIX.md` is the checklist for that.

## Important Design Notes

- The hub accepts **two** LAN connections at once, plus up to ten via the Internet
  (`API_Nobo.pdf` §5.8). The Pi holds one permanently, so the official app can stay
  connected too and the hub pushes every change to both. The reconnect logic with
  exponential backoff exists for dropped connections and the hub's ~18-hourly
  reboot, **not** because only one client is allowed
- `network_mode: host` is intentional and required — bridge networking breaks hub discovery
- Demo mode activates when `NOBO_DEMO=true` or `NOBO_SERIAL=111111111111`
- Everything is behind session auth. Only `/login`, `/auth/login`, `/favicon.ico`
  and `/api/health` are public; `/api/health` is public so the container
  healthcheck works and it does not disclose the hub serial. Setting
  `NOBO_ALLOW_ANON_API=true` re-opens `/api/*` and `/ws` for headless
  integrations such as Home Assistant, at the cost of letting anyone on the
  network control the heating
- `BaseHTTPMiddleware` never sees WebSocket handshakes, so `/ws` repeats the
  session check inside the endpoint
- Any successful write under `/api/` is broadcast to all WebSocket clients by
  `ZoneBroadcastMiddleware`, so individual handlers do not call
  `broadcast_zone_update()` themselves
- Paths are resolved from the module location, never the working directory, so
  the app and the tests behave the same wherever they are started from
- The installation's name (`data/site.json`) is Pi-only — the hub has no such
  field. It resolves to **two** forms, and they are not interchangeable:
  `display_name` stands alone ("Lakeside", default `Cabin`) and `inline_name`
  goes mid-sentence ("all of the cabin", default `the cabin`). Write new strings
  to *take* a name rather than to *be* one, or the unnamed default reads as
  "Warm all of Cabin?". `site_settings()` resolves both; never re-derive them.
- The name reaches `/login`, which is public, so it is escaped with
  `html.escape` and gated behind `show_on_login`. A user may reasonably name the
  system after their street address; that must not be readable to anyone who can
  reach the Pi unless they chose it
- **The clock is 24-hour and the unit is Celsius, everywhere, and neither is a
  setting.** The hub's week profiles are `HHMM` and its handshake is
  `yyyyMMddHHmmss`; `API_Nobo.pdf` p11 says "temperatures are in celsius". Only
  the *date* format is configurable (`site.json` → `locale`), and it is applied
  through `Intl` in `core.js` with `hourCycle: 'h23'` forced — so a locale that
  would normally use AM/PM still renders 24-hour. Never format a date by hand
  with a table of month names; that is what this replaced.
- **Day names are not part of that setting.** The regional format decides how a
  date is *written*; it does not decide what language the application is in. The
  schedule labels are English whatever the region, because "man. tir. ons." next
  to Comfort and Save schedule is neither one language nor the other.
- **Set points are whole degrees.** The hub stores nothing else, so the +/−
  buttons step by 1 and the current value is rounded before stepping. A
  half-degree step is not merely imprecise: the server rounds to nearest, so a
  half step *down* returns to where it started and the button appears dead.
- **Both set points are editable regardless of mode.** Making the stepper act on
  whichever set point the zone was running meant changing the zone's mode to
  edit the other one — and a mode left switched is how a cabin gets cold.
- **A zone with no heater may have no heating schedule.** The hub cannot say
  "none" — `A00`/`U00` always carry a week profile id — so the choice lives in
  `data/zones_without_schedule.json`, the zone is parked on the hub's built-in
  profile (`0`, else `1`), and it
  is left out of "used by" and `shared_with_zones`. The zone field
  `no_schedule` is derived on read and is only ever true while the zone has no
  components: adding a heater brings the schedule back.
- **"Room" in the interface, "zone" in the code.** The Cabin interface says
  room everywhere a person reads it; the API, the hub and the code keep
  `zone`. Adding a room lives under Settings → Rooms and Groups, not on the
  front page. Write new user-facing strings with "room".
- **A contact can heat other rooms.** `data/sensor_heating_links.json` maps a
  sensor to extra zone ids (`PUT /api/sensors/{id}/heating`). A linked contact
  follows **its own room's** rule and delay, never the target's; the target
  runs the coldest due demand under its one ownership ledger and releases only
  when nothing open still asks. Warnings stay on the sensor's own room. The
  automation file is at schema 7 for `linked_open_since`; every other sensor
  file stays at 6, so a rollback sets aside only the ownership record and
  cannot lose Zigbee names or rules. See
  `docs/SENSORS.md` → "One door, several rooms".
- **A week profile is a shared object.** Several zones can follow one. Editing
  from a zone's week copies it when shared; editing from Settings changes the
  schedule itself and every zone on it. That distinction is the feature, not an
  implementation detail — see the README's schedule rules before changing it.

## Talking to a Real Hub

Comments throughout the code cite `API_Nobo.pdf` (Nobø Hub API v1.1) and
`Manual_Nobo.pdf`. **Neither is in the repository** — they are Glen Dimplex
Nordic's copyright, and this repo is public. See "Reference documents" in the
README for where to get them. The short version: the manual is still published
by Nobø, and the API spec no longer is anywhere — the vendor's URLs 404 and only
Internet Archive captures of their own server survive. Keep local copies if you
are working on the protocol; `.gitignore` covers them.

Four rules, each learned from a bug:

1. **Never call pynobo's synchronous wrappers from a request handler.** They
   create their task on whichever event loop is running, which inside FastAPI is
   the web server's loop, not the loop that owns the hub socket. Use the
   `async_*` variants wrapped in `hub_command(...)`, which runs them on
   `hub_loop`, the dedicated loop that owns the connection.
2. **`nobo.stop()` is a coroutine.** There is no synchronous version. Use
   `stop_hub_client()`; calling `stop()` bare leaks the connection.
3. **Never build a component update from `hub.components`.** pynobo overwrites
   `zone_id` with `tempsensor_for_zone_id` when a component is only a
   temperature sensor, so echoing its dict back would move the device into that
   zone. Use `HubProtocolTap.component_row()`, which keeps the raw wire rows.
4. **Never assign to `hub` without stopping what was there, and never clear it
   from a failure.** Connection attempts are serialised by `hub_connect_lock`,
   skipped entirely when a healthy client is already installed, and any client
   they displace is passed to `stop_hub_client()`. Before that, a configuration
   change and the reconnect loop could each start an attempt in the same
   five-second window; both succeeded, the second won, and the first was left
   holding a socket with its keep-alive still running — so the hub never timed
   it out either. With only two LAN slots, two orphans lock the user out of
   their own heating, and the handshake has no "busy" reject code to explain
   why. Found with `ss -tn`, not by a test; `tests/test_connection_leak.py`
   covers it now.

   The mirror image is just as bad: a *failed* attempt must not clear `hub`,
   `hub_tap` or `hub_connected` if something else has connected since. An
   attempt against an unreachable address sits in a TCP timeout for up to
   thirty seconds, and if a working connection is made beside it, the eventual
   failure used to disconnect a hub it never owned. The generation guard cannot
   catch this — generation only moves when the *configuration* changes, and
   here it has not — so the handler checks `hub is None` as well.

Also worth knowing:

- **The hub keeps its own clock, and only this application sets it.** The
  `HELLO` handshake carries `yyyyMMddHHmmss` and is sent **once, at connect**
  (`pynobo` line 648); the keep-alive `HANDSHAKE` carries no time, and `H05`
  reports serial, versions and production date but *no* clock — so the hub's
  time cannot be read back, and drift cannot be observed from here.

  The consequence is seasonal. The hub runs the week profile itself, in wall
  clock. Norway is UTC+1 in winter and UTC+2 in summer, so at each transition a
  connection that simply stays up leaves the hub an hour out until something
  forces a fresh `HELLO` — in practice the hub's own ~18-hourly reboot. Spring
  is the one that matters: Comfort would start an hour *late*, in a building
  whose whole purpose is not being cold.

  `resync_hub_clock_if_season_changed()` handles it: the offset in force when
  `HELLO` was sent is recorded beside the connection, the reconnect loop
  compares it with the offset now, and a change forces one reconnect so the hub
  is told the new local time. The new offset is claimed *before* the attempt, so
  a reconnect that fails does not retry every five seconds until the next
  season — the hub's own reboot stays the backstop it always was.

  This is the one thing in the codebase that displaces a *healthy* hub client on
  purpose, which is otherwise precisely the mistake rule 4 exists to prevent. It
  therefore goes through `connect_to_hub_sync(force=True)`, the same guarded
  path a configuration change uses, which serialises the attempt and hands
  whatever it replaces to `stop_hub_client()`. `tests/test_hub_clock_resync.py`
  asserts that, and the existing leak tests still hold.

  The premise is still unproved: it rests on the hub adopting the `HELLO`
  timestamp, which is the usual understanding for a device with no RTC or NTP
  but is not something this repository has demonstrated, and the hub reports no
  clock so it cannot be checked. The mitigation costs one reconnect twice a
  year, which is cheap enough to be worth it even if the premise is wrong.

  Everything on *this* side of the wire is already correct and was checked:
  `local_now()` is `datetime.now().astimezone()` and follows DST; the away
  schedule stores absolute ISO-8601 instants and compares them in UTC; sensor
  delays are durations in epoch seconds, which DST cannot move.

- pynobo has no handling for `Y00`/`Y01`/`Y03`/`Y04`, so device search and
  pairing go entirely through `HubProtocolTap`.- Names travel with U+00A0 instead of spaces. pynobo encodes on write but does
  not decode on read; `decode_hub_name()` / `encode_hub_name()` handle both.
- **Design note: no picker opens by itself.** A sheet focuses its first control
  when it opens, which is right for a keyboard — but on iOS focusing a `date` or
  `time` input opens its picker immediately, so tapping "I'm leaving" threw a
  full-screen calendar over the sheet before you had read a word of it.
  `sheetFocusTarget()` in `cabin.js` skips picker-type inputs. If you add a
  control that opens something on focus, add its type to `PICKER_TYPES`.
- Week profile states are `0=Comfort, 1=Eco, 2=Away, 4=Off`. `API_Nobo.pdf`
  page 6 says "3: Off" and is wrong — pynobo's `validate_week_profile` accepts
  only `0124`, and it is pynobo that talks to the hub.
- Ids for new zones and week profiles are assigned by the hub, not the client.
  Send a placeholder and find the real one by diffing state before and after.
- Week profiles are shared between zones. **The commissioned hub's factory
  "Default" is profile `0`, and it has no profile `1` at all** — the fake hub's
  default is `1`, which is how sending `1` went unnoticed. Found on hardware in
  September 2026: parking a zone on `1` pointed it at a schedule that did not
  exist, and the hub accepted it. New zones and parked zones now go on
  `_hub_built_in_week_profile()`: `0` if the hub has it, else `1`.
  `apply_week_profile_to_zone()` only edits in place when the profile belongs to
  that zone alone and is not `1`; otherwise it creates a per-zone copy.
- **`current_temperature` is `null` for most devices, and that is correct.**
  Receivers such as the R80 RDC 700 and NTB-2R have no thermometer, so the hub
  reports no reading and the UI must not present the absence as a fault. Models
  that do measure (for example thermostats reporting via `Y02`) populate it
  normally. Do not "fix" a null by substituting the setpoint — that would show a
  number the hardware never measured.

## Working on a Running Pi

Things that cost time to rediscover, in the order they usually bite.

**A code change needs a rebuild.** `COPY app/ .` bakes the interface into the
image, so restarting the container serves the old assets. Always
`sudo bash scripts/update.sh`, never just `systemctl restart`.

**Check which branch the Pi is on before trusting an update.** `git pull` on a
Pi left on an old branch updates that branch and reports success. `update.sh`
warns about this now; `git status -sb` confirms it.

**Calling the API by hand:**

| | |
| --- | --- |
| `POST /auth/login` | **form-encoded**, not JSON |
| `POST /api/zones/{id}/temperature` | body is `{"comfort": N, "eco": N}` — *not* `comfort_temp`/`eco_temp`, which returns 400 |
| `POST /api/hub/config` | deliberately signs you out; log in again after a few seconds |
| `GET /api/log` | in-memory, so **empty after every restart**. Not a bug |
| everything else | needs the session cookie; only `/login`, `/auth/login`, `/favicon.ico`, `/api/health` and the two sign-in icons are public |

**Demo mode rounds temperatures to whole degrees**, so a test that sets 23.5
and reads back 24 has not found a bug.

**Static assets are served with `Cache-Control: no-cache`** by
`RevalidatingStaticFiles`. Plain `StaticFiles` sends `ETag` but no
`Cache-Control`, so browsers applied heuristic caching and shipped new HTML with
stale JavaScript — buttons that did nothing. `no-cache` means "revalidate", not
"do not store"; the ETag still makes it a 304.

**The sign-in page's own artwork must stay public.** It is displayed to somebody
who has not logged in, so anything it references has to be in
`PUBLIC_ASSET_PATHS` or the browser gets a 302 to `/login` where it expected an
image — and draws a letter from the hostname instead.

## If You Are Picking This Up Fresh

Likely next task: **`docs/TEST_MATRIX.md` against real hardware**, Phase 5
especially. Ask which Pi is being tested and get its address — there are
usually two, and they serve identical-looking pages, so a test that "passed" on
the wrong one is worse than a test not run. Giving them different names under
Settings makes the header say which is which.

Before starting, confirm rather than assume:

```bash
git rev-parse --abbrev-ref HEAD && git log --oneline -1   # is this Pi current?
curl -s localhost:8000/api/health                         # or https://<name>/api/health
```

The full suite, with node so the browser-code tests actually run rather than
skip, is in the README under Testing.
