# FSX Weather Live

Real-world weather for **Microsoft Flight Simulator X (Steam Edition)**, without the dead Microsoft weather servers.

The app downloads free, public **METAR** reports from the NOAA Aviation Weather Center, shows them on a map next to your real aircraft position (read through SimConnect), refreshes every 5 minutes and can inject that weather into FSX, including the real wind at altitude from [Open-Meteo](https://open-meteo.com) (the app sends it the coordinates of the nearby weather stations).

> Unofficial project. Not affiliated with or endorsed by Microsoft, Valve, NOAA or OpenStreetMap.

## Features

- Map (Leaflet + OpenStreetMap) with nearby METAR stations and a decoded summary of each one.
- Weather for the area you are looking at: pan or zoom anywhere in the world and the airports in view appear, each marked with its ICAO code.
- Search by street address (Nominatim) or ICAO code (e.g. `LEMD`, `KJFK`).
- Live aircraft position and heading from FSX via SimConnect.
- Flown track coloured by altitude, and the expected route ahead (FSX flight plan / GPS) as a translucent dashed line. The track is recorded while the app is running.
- Real flight time: it is read from the flight loaded in FSX, so it keeps counting after you save and load it again (save the flight to resynchronise if you opened the app after loading it).
- The flown track is saved with your flights: save in FSX while the app is open, and when you load that flight again the line (and the distance flown) is back, instead of starting from where you are. FSX itself does not store it, so flights saved before have no track.
- Flight panel on the right with the aircraft's data: route and progress, time to go, altitude, speeds, heading, fuel and more.
- Weather refresh every 5 minutes (configurable) and when you fly far from the last download.
- Optional injection of real weather into FSX (disabled by default; fully reversible).
- Weather symbols on the map for each station (sun/moon, clouds, rain, snow, fog, storm) with temperature and a colour-coded wind arrow.
- Corner panel with the weather at the station nearest your aircraft: condition, temperature, wind, visibility, dew point and QNH.
- **Create my weather**: a visual editor to make your own conditions and send them to FSX. Drag the compass arrow to set where the wind comes from (it shows your aircraft and the headwind/tailwind and crosswind you will get), set speed, gusts and variation, visibility, weather (rain, snow, thunderstorms, fog, freezing rain...), up to 3 cloud layers (with CB), temperature, dew point and QNH. Apply it to the whole area (nearby stations plus FSX's global station) or to a single airport, immediately or phased in over 1-15 minutes. It has presets (CAVOK, crosswind practice, low IFR, fog, thunderstorm, snowstorm...), can start from an airport's real METAR, and lets you save your own weathers in the browser. Applying custom weather turns real-weather injection off and vice versa; "Remove" gives FSX its own weather back (including its original global weather).
- Always-on-top wind window: shows the wind FSX has at the aircraft relative to its nose, with headwind/tailwind and crosswind components. FSX must run in windowed mode (Alt+Enter) for it to appear on top; drag it with the left button, right-click hides it, and the "Wind window" checkbox in the web UI shows it again.
- **Flight instructor** (floating window, voice and chat): it recognises your aircraft, works out the phase of the flight (shut down, engines running, taxi, takeoff, climb, cruise, descent, approach, landing, taxi in, parked) and tells you, as an instructor would, what to do in each one: lights, flaps, gear, spoilers, MCDU pages, speeds. What it can read from the aircraft (gear, flaps, lights, parking brake, autopilot, spoilers) is ticked by itself; what it cannot see (MCDU, overhead panel) you tick with a click. It speaks with the Windows voices, warns when you exceed a flap or gear speed or 250 kt below 10,000 ft, and calculates your approach speed from the real weight and the headwind. It comes with a procedure profile for the Airbus A320 family (generic Airbus practice, not the manual of any particular add-on) and a basic generic one; profiles are plain JSON files in `fsxwl/profiles/`. The chat box asks your local Claude Code about doubts the procedures do not cover, with the whole flight as context and, if needed, a screenshot of the cockpit; see "Flight instructor" below.
- **Weather radar**: a floating window that looks like an airliner's navigation display, with compass arc, ground and true airspeed, wind, next GPS waypoint and the clouds FSX has ahead of your aircraft (green thin, yellow medium, red thick, counting all altitudes). Drag it anywhere, resize it from any corner, press "—" to leave only its title bar, and change the range (10/20/40 NM) with its button or the mouse wheel. It is off by default (`"radar": true` in `config.json`, or the "Weather radar" checkbox in the web UI, turns it on) because it is not reliable yet. It remembers where you left it; "✕" hides it. It shows the clouds of the simulator, which FSX only creates some 20 NM around the aircraft. FSX must run in windowed mode.
- **Live flight on your website**: upload a small PHP folder to your hosting and anyone with the link can follow your flight in real time (see below).
- English / Spanish interface (toggle in the UI or `"language"` in `config.json`).
- Python standard library only: nothing to install.

## Requirements

- Windows with FSX Steam Edition.
- **32-bit Python 3** ([python.org](https://www.python.org/downloads/windows/), "Windows installer (32-bit)"). FSX's `SimConnect.dll` is 32-bit. Without it the app still runs as a weather map, just without FSX.
- Internet access.

## Install and run

1. Copy the `FSXWeatherLive` folder into your FSX folder, e.g. `E:\SteamLibrary\steamapps\common\FSX\FSXWeatherLive`.
2. Double-click `launch.bat`. The interface opens at <http://localhost:8080>.
3. Start FSX and load a flight; the panel changes to "FSX connected".
4. With the flight loaded, press **Enable** under "FSX injection". Press **Disable** to give FSX its own weather back.

Running from another location? Set `simconnect_dll` in `config.json` to the full path of FSX's `SimConnect.dll`.

## Share your flight on your website

Visitors see a read-only map with your aircraft, the flown track, the expected route, flight data and the weather nearby, plus how many people are watching at that moment. They cannot control anything. The page works on phones and is in English or Spanish (following the visitor's browser, with a button to switch). You need a web hosting with PHP 7.4 or newer and HTTPS; no database.

**On the server**

1. Upload the contents of the [`server/`](server/) folder to a folder of your site, e.g. `https://example.com/flight/`.
2. There, copy `config.sample.php` to `config.php` and set `api_key` to a long random password (16 characters at least). You can generate one with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
3. PHP must be able to create and write the `data/` folder inside it.

**On your PC**

1. Copy `remote.sample.json` to `remote.json` (next to `config.json`).
2. Set `url` to the address of that folder and `api_key` to the same password:

```json
{
  "url": "https://example.com/flight/",
  "api_key": "the-same-long-password",
  "interval_seconds": 3
}
```

3. Start the app as usual. While a flight is loaded in FSX it is sent every few seconds, and the app shows "Live at ..." with the link. Without `remote.json` nothing is sent anywhere.

Each flight gets its own id and is stored as one JSON file on the server, deleted after `keep_hours` (24 by default). `https://example.com/flight/` always shows the latest flight; the "Link to this flight" link (`?flight=ID`) points to that one in particular.

**What is sent:** aircraft position and flight data, callsign and aircraft title, flight plan, track and nearby METARs. The log, file paths and your weather settings are not sent.

`remote.json` and `server/config.php` are in `.gitignore`, so your password is not committed. The app only sends it over HTTPS (plain HTTP is allowed for `localhost` testing) and does not follow redirects, so use the final address of your site.

## Configuration (`config.json`)

| Key | Default | Meaning |
|---|---|---|
| `language` | `"en"` | `"en"` or `"es"` |
| `port` | `8080` | Local web server port (bound to 127.0.0.1) |
| `update_minutes` | `5` | Download interval |
| `radius_km` / `max_stations` | `250` / `25` | Search radius and number of stations |
| `max_cloud_layers` | `3` | Cloud layers sent per station |
| `default_lat` / `default_lon` | Madrid | Map centre when FSX is not connected |
| `metar_type_keyword` | `false` | See notes below; keep `false` |
| `transition_seconds` | `0` | Seconds FSX takes to phase in each new METAR (`0` = immediately) |
| `freeze_dynamics` | `true` | Stops FSX evolving the injected weather on its own (dynamic update rate 0) |
| `winds_aloft` | `true` | Sends FSX the real wind at altitude, downloaded from Open-Meteo. With `false`, only the ground wind of each METAR |
| `restore_dynamic_rate` | `1` | Dynamic weather rate (0-5) set back when injection is disabled |
| `overlay` | `true` | Show the always-on-top wind window at startup |
| `overlay_alpha` | `0.85` | Wind window opacity (0-1) |
| `overlay_x` / `overlay_y` | `40` / `40` | Wind window screen position at startup |
| `radar` | `false` | Show the weather radar window at startup |
| `coach` | `true` | Show the flight instructor window at startup |
| `coach_copilot` | `true` | Copilot mode: Claude watches the flight and speaks up on its own (needs Claude Code or an API key; `false` = only local phase announcements) |
| `coach_beat` | `45` | Seconds between looks of the copilot when nothing has changed (it also looks a few seconds after every change) |
| `coach_monitor_model` | `""` | Model of the copilot's looks (`""` = Haiku: fast and cheap); the chat uses `coach_model` |
| `coach_auto_screen` | `true` | The copilot may ask for a cockpit screenshot at key moments (at most every 90 s) |
| `coach_voice` | `true` | The instructor speaks aloud |
| `coach_backend` | `"auto"` | Chat: `"auto"` (Claude Code on this PC, else API key), `"cli"` or `"api"` |
| `coach_screen` | `"fsx"` | What the 📷 screenshot captures: `"fsx"`, `"primary"` or `"all"` |
| `coach_model` | `""` | Chat model (empty = `sonnet` with Claude Code, `claude-sonnet-5-5` with the API) |
| `simconnect_dll` | `"auto"` | `"auto"` = `..\SimConnect.dll`, or a full path |

## Flight instructor

Without any setup it follows the flight, ticks what it sees and speaks. FSX must run in windowed mode, as with the other windows. Drag it by its title bar, "—" collapses it, the speaker button mutes it, and the "Flight instructor" checkbox in the web UI shows it again after "✕". Click the box and type to chat (after sending, click on FSX to give it the keyboard back).

**Copilot (Claude).** With Claude Code installed (or an API key) the instructor acts as your first officer: every few seconds, and a moment after each change (gear, flaps, lights, autopilot, engines, phase, a checklist item done), it gives Claude the state of the aircraft and what just changed, and Claude decides, as a person would, whether to say something: the next thing to do, a correction, a short acknowledgement or a heads-up. Most of the time it stays silent. The fixed callouts and limit warnings (1,000 ft, 80 kt, flap and gear speeds, 250 kt) are still local and immediate. Set `coach_copilot` to `false` to turn it off: then Claude is called only for what you type in the chat box (and a repeated question in the same phase is answered from memory). Closing the instructor window turns everything off. By default it uses the Claude Code installed on this PC (`claude` command, already signed in): no key to store, nothing to configure. If Claude Code is not installed, put an Anthropic API key in `coach.json` (copy `coach.sample.json`) or in the `ANTHROPIC_API_KEY` variable; `coach.json` is in `.gitignore`. `coach_backend` in `config.json` forces `"cli"` or `"api"`. With every question Claude receives the whole flight: aircraft and its procedures, flight plan (departure, destination, cruise level, waypoints), route to go and estimated time, time flown, speeds, configuration, weight and fuel, wind, the METARs at your position, departure and destination, the phases already flown and what the instructor said recently. Your coordinates are not sent.

**Seeing the screen.** The 📷 button next to the chat box attaches a screenshot of the FSX window to your next question. Claude can also ask for it by itself when it needs to read the MCDU, FCU, overhead or ECAM: the app takes it at that moment and sends it. Nothing is taken otherwise, and the picture is never saved (it lives in a temporary folder deleted right after the answer). `coach_screen` in `config.json` chooses what is captured: `"fsx"` (the FSX window, default; the main screen if it is not found), `"primary"` or `"all"` monitors. Pop-out panels in other windows need `"all"`. Make sure the MCDU is readable on screen: it is downscaled to 1600 px wide.

Claude Code runs in an empty temporary folder with no tools (only the reading of the screenshot, when there is one), so it cannot touch your files. It uses your Claude plan (or the API credit).

**Limits.** SimConnect only gives the standard variables, so on add-on aircraft some of them may not follow the cockpit switches, and the MCDU, overhead and FCU cannot be read; the instructor says so and asks you to read them out. Approach speeds are estimates for a typical A320, not the figures of your MCDU. Everything is for simulator training, not for real flying.

**New aircraft.** Copy `fsxwl/profiles/airbus_a320.json`, change `match` (words of the aircraft title), the speeds and the texts of each phase, and restart. Checks use the variables of the flight data, for example `["light_landing", "==", 1]`.

## Notes on the SimConnect METAR format

FSX does not accept a standard METAR verbatim. Findings so far:

- A leading `METAR` keyword is **rejected** (`WEATHER_INVALID_METAR`); hence `metar_type_keyword: false`.
- Accepted shape: `ICAO DDHHMMZ DDDSSKT[GXX] [DDDVDDD] VIS [wx] clouds TT/DD Qhhhh`, with visibility in `NNKM`, `NSM` or fractions and negative temperatures as `-05`.
- `GLOB` is accepted as the station for global weather.

The **Format diagnostic** button (with injection off) tries several variants and logs which ones FSX accepts. Results appear in the Log panel and in `fsxwl.log`. It leaves FSX in global mode and then tries to put back the global weather FSX had before the test.

While injection is on, the log shows two checks (`+10s` and `+90s`) with the weather FSX really has at the station nearest the aircraft. If they no longer match what was sent, something in FSX overwrote it: avoid opening the FSX Weather dialog, picking a weather theme or turning on FSX real-world weather while injecting.

## Safety

- No FSX file is modified; everything lives in this folder.
- Injection starts disabled, and closing the app (Ctrl+C) with injection on tries to restore FSX's weather.
- POST endpoints require a custom header and a same-origin check, so another website cannot press the buttons.
- The app's own web server only listens on your PC. The public website is a separate copy of the data: it can only be written with your API key and has no way to reach your PC or FSX.
- Use only one weather program at a time; disable FSX's real-weather option and other injectors.

## Known limits

- Weather is real at each station and FSX interpolates between them.
- Clouds are still drawn by FSX's own engine (no new textures).
- `WEATHER_UNABLE_TO_CREATE_STATION` may appear for stations FSX already has; the per-send summary in the log shows how many exceptions occurred.

## Tests

```
py -3 -m unittest discover -s tests
```

The tests of the web server are skipped unless `php` is in the PATH.

## Data sources

- Weather: [NOAA Aviation Weather Center](https://aviationweather.gov/data/api/)
- Winds aloft: [Open-Meteo](https://open-meteo.com/) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), free for non-commercial use)
- Maps and geocoding: [OpenStreetMap](https://www.openstreetmap.org/) / Nominatim
