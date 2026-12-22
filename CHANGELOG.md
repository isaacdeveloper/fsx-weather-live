# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

## [0.17.1] - 2026-12-22

### Fixed
- Loading a new flight now also forgets the chat, your standing orders and the instructor's messages, so nothing from the previous flight leaks into the next.

## [0.17.0] - 2026-12-22

### Added
- The copilot's looks use a fast model (Haiku; `coach_monitor_model` to change it) while the chat keeps Sonnet. A reply that arrives after the situation changed (phase, gear, flaps, engines, on the ground) is dropped, and a new look follows.
- The copilot can ask for a screenshot of the cockpit by itself (MCDU, FCU, ECAM) at key moments, at most every 90 seconds. `coach_auto_screen: false` turns it off.
- New phases: line-up / holding point, go-around (with its own procedure) and touch-and-go. Everything stops while FSX is paused.
- Navigation numbers calculated locally and given to Claude: top of descent (3:1) and distance to it, height above or below the 3:1 path, vertical speed needed, elevation and QNH of the destination, and the runway the wind favours with its head and crosswind (a hint: there is no runway database).

## [0.16.1] - 2026-12-22

### Added
- The copilot remembers what you type in the chat as standing orders ("stay quiet until takeoff", "remind me at 10,000 ft") and follows them.
- At the start of a session it takes stock like a copilot joining the flight: engines already running, cold and dark, or flight over with everything off.

## [0.16.0] - 2026-12-22

### Added
- Copilot mode for the instructor: Claude watches the flight continuously (every `coach_beat` seconds and after every change of gear, flaps, lights, autopilot, engines, phase or checklist item) and speaks up on its own, briefly and naturally like a first officer, or stays silent. `coach_copilot: false` brings back the old behaviour.

### Changed
- The chat uses the same first-officer voice.
- Phase detection has hysteresis for gentle climbs and descents, and detects the approach also after a level-off.

## [0.15.1] - 2026-12-22

### Fixed
- Closing the instructor window (or unticking its checkbox) now really turns it off: it stops following the flight, speaking, answering the chat and calling Claude. Ticking it again resumes from the current phase.

## [0.15.0] - 2026-12-18

### Added
- The instructor chat now gives Claude the whole flight as context: flight plan (departure, destination, cruise level, waypoints), route to go and ETA, time flown, weather at departure, destination and your position, the phases already flown and what the instructor said recently.
- Screenshots for the chat: a 📷 button attaches the FSX window to your question, and Claude can ask for one by itself when it needs to read the MCDU, FCU or ECAM. The picture is never saved. `coach_screen` chooses `"fsx"`, `"primary"` or `"all"`.

## [0.14.1] - 2026-12-18

### Changed
- The instructor chat now uses the Claude Code installed on this PC (`claude -p`, no key needed, no tools, empty temporary folder). The Anthropic API key in `coach.json` is only the fallback (`coach_backend` forces one or the other). Repeated questions in the same phase are answered from memory.

## [0.14.0] - 2026-12-18

### Added
- Flight instructor: a floating window that recognises the aircraft, detects the phase of the flight and guides you through it with a checklist (ticked automatically for what SimConnect can read: gear, flaps, lights, parking brake, spoilers, autopilot), spoken announcements with the Windows voices and warnings for flap, gear and 250 kt speed limits. It calculates the approach speed and green dot from the real weight and headwind. Includes an Airbus A320 family profile and a generic one (JSON files in `fsxwl/profiles/`).
- Chat with Claude in the instructor window (optional, needs an Anthropic API key in `coach.json`). It receives the flight state and procedures, never your position.
- The flight data now also reads gear, flaps, spoilers, parking brake, lights, autopilot, weight, fuel, engines and altimeter setting.

### Changed
- The weather radar is off by default because it is not reliable yet. Turn it on with `"radar": true` or from the web UI.

## [0.13.0] - 2026-12-11

### Added
- Weather radar: a floating window with the clouds FSX has ahead of the aircraft, laid out like the navigation display of an airliner (compass arc, speeds, wind, next waypoint) and coloured by how thick they are, at 10, 20 or 40 NM. Drag it anywhere, resize it from any corner and collapse it to its title bar. It remembers its position and size.

## [0.12.2] - 2026-12-11

### Changed
- Over the ocean the app no longer replaces FSX's global weather; it only updates the farther stations with the wind over the aircraft. FSX froze and closed shortly after receiving that global weather, so it was removed as a precaution.

## [0.12.1] - 2026-12-11

### Fixed
- If FSX crashed or was killed, the app did not notice: it kept showing old flight data, the wind window waited for FSX forever and the weather panel showed a station thousands of km away. It now reconnects by itself.

## [0.12.0] - 2026-12-11

### Added
- The flight data shows the total air temperature (TAT, the one on the cockpit display) next to the outside air temperature (SAT), in the app and on the public page.

## [0.11.2] - 2026-12-11

### Fixed
- Over the ocean, with no weather station within `radius_km`, nothing was sent to FSX. The app now looks further away and sends the wind at altitude over the aircraft.
- The injection panel said "FSX not connected" when the real problem was that there were no stations nearby.

## [0.11.1] - 2026-12-11

### Fixed
- Winds aloft did not reach FSX: it kept only the highest layer and used it as the ground wind. They are now sent in the format FSX understands, together with the temperature at each altitude.

## [0.11.0] - 2026-12-11

### Added
- Real winds aloft: the wind at several altitudes (up to about 39,000 ft) is downloaded from [Open-Meteo](https://open-meteo.com) and sent to FSX with each station. Set `winds_aloft` to `false` in `config.json` to turn it off.

### Fixed
- FSX had no wind above about 1,000 ft, so the wind window showed "calm" and no arrow once airborne.

## [0.10.2] - 2026-12-11

### Changed
- The live badge with the viewer count is now in the bottom right corner of the map.

## [0.10.1] - 2026-12-11

### Changed
- The viewer count looks like a video stream: a red "Live" label with a pulsing dot next to an eye and the number of viewers. It turns grey when the flight has no signal.

## [0.10.0] - 2026-12-11

### Added
- The public flight page shows how many people are watching the flight, in a red circle in the top left corner of the map. It updates as visitors arrive and leave. Upload `api.php` and `index.html` again to get it.

## [0.9.0] - 2026-12-10

### Added
- The public flight page shows the weather like the desktop app: airport markers with weather symbol, temperature and wind, and a corner panel with the weather at the station nearest the aircraft. Up to 25 nearby stations are sent.

## [0.8.0] - 2026-12-10

### Added
- Saving a flight in FSX also saves the flown track (in `tracks/`); loading that flight brings the line and the distance flown back.
- Altitude colour legend on the public flight page.

### Changed
- Flight time is now the one FSX stores with the flight, so it carries on after saving and loading it, instead of counting from when the app was opened. It stops while the simulator is paused. If the app is opened after the flight was loaded, it starts from the time in that file until you save the flight again.

## [0.7.8] - 2026-12-10

### Changed
- The public flight page shows the same flight data as the desktop app: it adds true airspeed, Mach, track, fuel, latitude and longitude.

## [0.7.7] - 2026-12-10

### Added
- The notice on the map also shows the program's name, linking to its GitHub repository.

## [0.7.6] - 2026-12-10

### Fixed
- A `//` comment left at the end of an aircraft title in `aircraft.cfg` is no longer shown as part of the name.

## [0.7.5] - 2026-12-10

### Fixed
- Some add-on aircraft showed internal codes instead of their name (e.g. `Plane0 FREEWARE_COPYRIGHT_...`). The whole title is now read and those codes are removed.

## [0.7.4] - 2026-12-10

### Changed
- The copyright notice is now on top of the map (bottom left), where it can be seen, instead of at the end of the side panel.

## [0.7.3] - 2026-12-10

### Added
- Copyright notice at the bottom of the local interface and the public flight page.

## [0.7.2] - 2026-12-10

### Fixed
- On the public flight page the expected route was drawn as a straight line on the map, so on long legs it did not match where the aircraft was heading. It now follows the great circle, like the local interface.

## [0.7.1] - 2026-12-10

### Fixed
- The public flight page now has an English / Spanish button, and the weather summaries follow the visitor's language instead of the language of the desktop app.

## [0.7.0] - 2026-12-10

### Added
- Live flight on your own website: `server/` is a small PHP app (no database) with an API protected by a key set in `server/config.php`, and a read-only page, also usable on phones, where anyone can follow the flight.
- The desktop app sends the flight there when `remote.json` (see `remote.sample.json`) has the server address and key. The local interface shows whether it is live.
- Each flight has its own id and JSON file on the server, with a permanent link, and is deleted after `keep_hours`.

## [0.6.0] - 2026-12-10

### Added
- Flown track on the map, like flight trackers: a line showing where the aircraft has really been, coloured by altitude. It is recorded while the app is running (it survives reloading the page), starts over when a different flight is loaded, and can be hidden or cleared.
- Expected route ahead as a translucent dashed line: the remaining waypoints of the active FSX flight plan, or the GPS "direct to" point. Without a GPS route, a faint 10-minute projection of the current track.
- Flight panel on the right (collapsible): callsign and aircraft, departure and destination with progress, time and distance to go, next waypoint, altitude, vertical speed, ground/indicated/true speed, Mach, heading, track, height above ground, outside temperature, fuel, wind, planned cruise altitude, distance and time flown, and coordinates.
- `GET /api/track`, `POST /api/track/clear` and a `flight` field in `/api/state`.

### Fixed
- The aircraft position is now received while FSX is paused.

## [0.5.1] - 2026-11-27

### Changed
- The language chosen in the web UI is saved to `config.json`, so the next session starts in that language. Other settings in the file are kept as they are.

## [0.5.0] - 2026-11-25

### Added
- "Create my weather" editor in the web UI: a draggable compass sets the wind direction (showing the aircraft and the resulting headwind/tailwind and crosswind), with quick buttons for head/cross/tail wind relative to the aircraft, plus speed, gusts, variation, visibility, weather phenomenon and intensity, up to 3 cloud layers with CB, temperature, dew point, QNH (with inHg) and a phase-in time. A live preview shows the exact METAR sent to FSX.
- Custom weather goes to every nearby station plus FSX's global station (GLOB), or to a single airport. In area mode, new stations around the aircraft get it too as you fly. FSX's original GLOB weather is saved and put back when custom weather is removed or real weather is enabled.
- Built-in presets (CAVOK, pleasant VFR, crosswind practice at 90° to the aircraft, strong gusty wind, low IFR, thick fog, thunderstorm, snowstorm, freezing rain), "start from the real weather at" an airport, and user presets saved in the browser.
- Endpoints `POST /api/custom/preview`, `/api/custom/apply`, `/api/custom/clear` and `GET /api/custom/from?icao=`.

### Fixed
- North wind is now sent as `360` instead of `000` (which means calm in a METAR).
- SimConnect request ids no longer run into the diagnostic's fixed ids after many updates.

## [0.4.0] - 2026-11-25

### Added
- Always-on-top wind window over FSX: the aircraft points up, an arrow shows where the wind comes from relative to the nose, plus headwind/tailwind (green/red) and crosswind (left/right) components. It uses the wind FSX actually has at the aircraft (`Ambient Wind Direction/Velocity`). Needs FSX in windowed mode; drag to move, right-click to hide, toggle from the web UI (`overlay`, `overlay_alpha`, `overlay_x`, `overlay_y`).
- `POST /api/overlay` endpoint and `overlay` field in `/api/state`.

### Changed
- Aircraft data is read from SimConnect every 6th visual frame instead of once per second, so the wind window follows turns smoothly.

## [0.3.2] - 2026-11-23

### Fixed
- Injected weather seemed to switch back to FSX's default right after enabling injection: each METAR was sent with a 10-minute phase-in (`Seconds = 600`), so FSX kept showing its own weather while it slowly blended. It is now applied immediately (`transition_seconds`, default `0`).
- FSX's dynamic weather could drift the injected conditions; the dynamic update rate is set to 0 while injecting and given back afterwards (`freeze_dynamics`, `restore_dynamic_rate`).
- Disabling injection no longer tries to remove stations that already existed in FSX (dozens of `WEATHER_UNABLE_TO_REMOVE_STATION` in the log): only stations the app really created are removed.
- The format diagnostic no longer leaves the test weather as FSX's global weather; it puts back the original GLOB observation.

### Added
- Readback checks 10 s and 90 s after each injection log what FSX actually has near the aircraft.

## [0.3.1] - 2026-11-22

### Added
- Clicking an airport on the map (or in the nearby-stations list) puts its ICAO code in the search box.

## [0.3.0] - 2026-11-22

### Added
- The map loads the weather for whatever area is on screen: panning or zooming anywhere in the world fetches the METAR airports in view (refreshed every `update_minutes` too).
- Every weather marker now shows the airport's ICAO code.
- Airports are thinned to one per grid cell (international airports preferred) so the map stays readable when zoomed out.
- `GET /api/area?s=&w=&n=&e=` endpoint, with a 5-minute cache and support for views that cross the date line.

### Fixed
- A diagnostic test depended on test execution order for its language.

## [0.2.1] - 2026-11-22

### Changed
- Launcher renamed from `iniciar.bat` to `launch.bat`, with English-only messages.
- English is now the default language (`"language": "en"`); Spanish is still available from the UI toggle or `config.json`.
- README updated with the new map features; code comments and docstrings translated to English.

### Removed
- Spanish documentation (`README.es.md`, `LEEME.txt`); the project docs are English-only.

## [0.2.0] - 2026-11-22

### Added
- Weather symbols on the map: each station shows an icon (sun/moon, clouds, rain, snow, fog, storm), temperature and a wind arrow with speed/gusts, colour-coded by strength.
- Corner panel (top right, collapsible) with the weather at the station nearest the aircraft: condition, temperature, wind, visibility, dew point and QNH.
- `weather` object (condition category + key values) in each station of `/api/state` and `/api/search`.

## [0.1.1]

### Added
- English translation of the whole app (UI and backend messages) with an ES/EN toggle and a `language` option in `config.json`.
- `POST /api/lang` endpoint.
- "Format diagnostic" button that probes which METAR variants FSX accepts.
- English `README.md` and this changelog; Spanish docs moved to `README.es.md`.

### Changed
- Aircraft icon is now an SVG pointing north, so the heading matches (the ✈ glyph is rotated ~45° in many fonts).
- Exceptions raised while sending weather are summarised in one log line per send instead of one line each.

### Fixed
- FSX rejected every METAR with `WEATHER_INVALID_METAR`: the leading `METAR` keyword is no longer sent (`metar_type_keyword` is `false` by default).
- Custom weather mode is re-enabled after a reconnect, and a stale restore can no longer switch FSX back to global mode.
- Crash when the NOAA response contained non-object items.
- Fractional visibility such as `1 1/2SM` was rounded down.

## [0.1.0]

### Added
- Initial release: NOAA METAR download, Leaflet map, address/ICAO search, live aircraft position through SimConnect, 5-minute refresh and optional weather injection into FSX.
