"""Backend strings in Spanish (es) and English (en).

The language is global (a single person uses the app): it is set with `set_lang()`
at startup (config.json -> "language") and from the UI toggle.
"""

SUPPORTED = ("es", "en")
_lang = "en"

STR = {
    # --- app ---
    "start": {"es": "Arrancando FSX Weather Live", "en": "Starting FSX Weather Live"},
    "ui_at": {"es": "Interfaz en http://localhost:{port}", "en": "Interface at http://localhost:{port}"},
    "fetch_fail": {"es": "No se pudo descargar el tiempo: {err}", "en": "Could not download weather: {err}"},
    "aloft_fail": {"es": "No se pudo descargar el viento en altura (se envía solo el de superficie): {err}",
                   "en": "Could not download winds aloft (sending ground wind only): {err}"},
    "fetched": {"es": "METAR descargados: {n} estaciones cerca de {lat:.2f}, {lon:.2f}",
                "en": "METARs downloaded: {n} stations near {lat:.2f}, {lon:.2f}"},
    "note_nosend": {"es": "FSX no conectado: no se envía nada", "en": "FSX not connected: nothing sent"},
    "note_nostations": {"es": "No hay estaciones meteorológicas cerca: no se envía nada",
                        "en": "No weather stations nearby: nothing sent"},
    "note_sent": {"es": "Enviado a FSX a las {time}", "en": "Sent to FSX at {time}"},
    "note_wait": {"es": "FSX no conectado (se aplicará cuando conecte)",
                  "en": "FSX not connected (will apply once it connects)"},
    "note_off": {"es": "Desactivada: FSX recupera su tiempo", "en": "Disabled: FSX gets its own weather back"},
    "log_inj_on": {"es": "Inyección ACTIVADA", "en": "Injection ENABLED"},
    "log_inj_off": {"es": "Inyección DESACTIVADA", "en": "Injection DISABLED"},
    "diag_disable_first": {"es": "Desactiva primero la inyección y vuelve a pulsar el diagnóstico",
                           "en": "Disable injection first, then run the diagnostic again"},
    "diag_nosim": {"es": "FSX no está conectado", "en": "FSX is not connected"},
    "diag_nostations": {"es": "Aún no hay estaciones descargadas", "en": "No stations downloaded yet"},
    "diag_started": {"es": "Diagnóstico lanzado: mira el Registro en unos segundos",
                     "en": "Diagnostic started: check the Log in a few seconds"},
    "s_empty": {"es": "Escribe una dirección o un código ICAO", "en": "Enter an address or an ICAO code"},
    "s_notfound": {"es": "No encuentro ese lugar", "en": "Place not found"},
    "s_error": {"es": "Error en la búsqueda: {err}", "en": "Search error: {err}"},
    # --- sim ---
    "sim_win": {"es": "SimConnect solo existe en Windows", "en": "SimConnect only exists on Windows"},
    "sim_32": {"es": "Hace falta Python de 32 bits (SimConnect.dll de FSX es de 32 bits)",
               "en": "32-bit Python is required (FSX's SimConnect.dll is 32-bit)"},
    "sim_nodll": {"es": "No encuentro SimConnect.dll en {path}", "en": "SimConnect.dll not found at {path}"},
    "sim_loadfail": {"es": "No se pudo cargar SimConnect.dll: {err}", "en": "Could not load SimConnect.dll: {err}"},
    "sim_exc": {"es": "SimConnect excepción {name} (paquete {pid}, parámetro {idx})",
                "en": "SimConnect exception {name} (packet {pid}, parameter {idx})"},
    "sim_connected": {"es": "Conectado a FSX por SimConnect", "en": "Connected to FSX via SimConnect"},
    "sim_quit": {"es": "FSX se ha cerrado", "en": "FSX has closed"},
    "sim_cmd_err": {"es": "Error en orden SimConnect: {err}", "en": "SimConnect command error: {err}"},
    "sim_read_err": {"es": "Error leyendo SimConnect: {err}", "en": "SimConnect read error: {err}"},
    "sim_restore": {"es": "WeatherSetModeGlobal hr=0x{hr:08X} (el tiempo vuelve al de FSX)",
                    "en": "WeatherSetModeGlobal hr=0x{hr:08X} (weather back to FSX's own)"},
    "sim_sent": {"es": "Tiempo enviado a FSX: {ok}/{n} estaciones{extra}",
                 "en": "Weather sent to FSX: {ok}/{n} stations{extra}"},
    "sim_exc_list": {"es": " | excepciones: {lst}", "en": " | exceptions: {lst}"},
    "sim_noexc": {"es": " | sin excepciones", "en": " | no exceptions"},
    "sim_readback": {"es": "FSX devuelve (petición {req}): {txt}", "en": "FSX returns (request {req}): {txt}"},
    "sim_check": {"es": "Comprobación {label}: FSX tiene junto al avión: {txt}",
                  "en": "Check {label}: FSX has near the aircraft: {txt}"},
    # --- diagnostic ---
    "dg_start": {"es": "DIAG ===== inicio =====", "en": "DIAG ===== start ====="},
    "dg_nonear": {"es": "DIAG FSX no devolvió ninguna estación cercana (¿no tiene estaciones aquí?)",
                  "en": "DIAG FSX returned no nearby station (does it have stations here?)"},
    "dg_station": {"es": "DIAG estación de pruebas: {sid}", "en": "DIAG test station: {sid}"},
    "dg_ok": {"es": "ACEPTADO", "en": "ACCEPTED"},
    "dg_bad": {"es": "RECHAZADO", "en": "REJECTED"},
    "dg_end": {"es": "DIAG ===== fin (FSX queda en modo global) =====",
               "en": "DIAG ===== end (FSX left in global mode) ====="},
    "dg_t1": {"es": "1 con METAR, km", "en": "1 with METAR, km"},
    "dg_t2": {"es": "2 sin METAR, km", "en": "2 without METAR, km"},
    "dg_t3": {"es": "3 sin METAR, millas", "en": "3 without METAR, miles"},
    "dg_t4": {"es": "4 minimo", "en": "4 minimal"},
    "dg_t5": {"es": "5 ejemplo Microsoft", "en": "5 Microsoft example"},
    "dg_g1": {"es": "G1 GLOB sin METAR", "en": "G1 GLOB without METAR"},
    "dg_g2": {"es": "G2 GLOB con METAR", "en": "G2 GLOB with METAR"},
    "dg_g3": {"es": "G3 GLOB ejemplo MS", "en": "G3 GLOB MS example"},
    "sim_glob_restored": {"es": "Tiempo global (GLOB) original de FSX restaurado",
                          "en": "FSX's original global weather (GLOB) restored"},
    # --- custom weather ---
    "cu_nosim": {"es": "FSX no está conectado", "en": "FSX is not connected"},
    "cu_nostation": {"es": "No encuentro la estación {icao}", "en": "Station {icao} not found"},
    "cu_noicao": {"es": "Indica el código ICAO de la estación", "en": "Enter the station's ICAO code"},
    "cu_applied_area": {"es": "Tiempo personalizado aplicado en toda la zona ({n} estaciones + global) a las {time}",
                        "en": "Custom weather applied to the whole area ({n} stations + global) at {time}"},
    "cu_applied_st": {"es": "Tiempo personalizado aplicado en {icao} a las {time}",
                      "en": "Custom weather applied at {icao} at {time}"},
    "cu_log": {"es": "Tiempo personalizado: {metar}", "en": "Custom weather: {metar}"},
    "cu_off": {"es": "Tiempo personalizado retirado: FSX recupera su tiempo",
               "en": "Custom weather removed: FSX gets its own weather back"},
    "track_saved": {"es": "Recorrido guardado junto con la partida {name}",
                    "en": "Flown track saved with the flight {name}"},
    # --- live flight on the web ---
    "pub_on": {"es": "Vuelo en directo: se enviará a {url} cuando haya un vuelo en FSX",
               "en": "Live flight: it will be sent to {url} when there is a flight in FSX"},
    "pub_ok": {"es": "Vuelo en directo en {url}", "en": "Flight is live at {url}"},
    "pub_fail": {"es": "No se pudo enviar el vuelo a la web: {err}", "en": "Could not send the flight to the web: {err}"},
    "pub_badfile": {"es": "remote.json no se puede leer: {err}", "en": "Cannot read remote.json: {err}"},
    "pub_https": {"es": "remote.json: la url tiene que empezar por https://",
                  "en": "remote.json: the url must start with https://"},
    "pub_nokey": {"es": "remote.json: pon en api_key la misma clave que en el servidor (16 caracteres o más)",
                  "en": "remote.json: set api_key to the same key as on the server (16+ characters)"},
    # --- weather radar ---
    "rd_title": {"es": "RADAR", "en": "RADAR"},
    "rd_scan": {"es": "Escaneando…", "en": "Scanning…"},
    "rd_clear": {"es": "Sin nubes en este alcance", "en": "No clouds in range"},
    # --- flight instructor ---
    "coach_pending": {"es": "Pendiente:", "en": "To do:"},
    "coach_nokey": {"es": "Para chatear necesito Claude Code instalado y con sesión iniciada en este PC (el comando claude), o una clave de la API en coach.json. Mientras, te sigo avisando de cada fase.",
                    "en": "To chat I need Claude Code installed and signed in on this PC (the claude command), or an API key in coach.json. Meanwhile I keep guiding you through each phase."},
    "coach_fail": {"es": "No he podido contestar", "en": "I could not answer"},
    "coach_noshot": {"es": "No he podido hacer la captura", "en": "I could not take the screenshot"},
    "coach_looking": {"es": "Necesito ver la pantalla; hago una captura…", "en": "I need to see the screen; taking a screenshot…"},
    "co_shot": {"es": "📷 Adjuntar captura", "en": "📷 Attach screenshot"},
    "coach_vfe": {"es": "Cuidado: {speed} nudos con estos flaps, el límite es {limit}. Reduce.",
                  "en": "Careful: {speed} knots with these flaps, the limit is {limit}. Slow down."},
    "coach_vle": {"es": "Tren fuera a {speed} nudos, el máximo es {limit}. Reduce.",
                  "en": "Gear down at {speed} knots, the maximum is {limit}. Slow down."},
    "coach_250": {"es": "{speed} nudos por debajo de 10.000 pies: el límite es 250.",
                  "en": "{speed} knots below 10,000 feet: the limit is 250."},
    "co_title": {"es": "INSTRUCTOR", "en": "INSTRUCTOR"},
    "co_wait": {"es": "Esperando a FSX…", "en": "Waiting for FSX…"},
    "co_ask": {"es": "Pregúntame algo…", "en": "Ask me something…"},
    "co_send": {"es": "Enviar", "en": "Send"},
    "co_voice": {"es": "Voz", "en": "Voice"},
    "co_manual": {"es": "(toca para marcar)", "en": "(click to tick)"},
    "co_busy": {"es": "Pensando…", "en": "Thinking…"},
    "co_phase_cold": {"es": "Avión apagado", "en": "Shut down"},
    "co_phase_parked": {"es": "Motores en marcha", "en": "Engines running"},
    "co_phase_taxi": {"es": "Rodaje", "en": "Taxi"},
    "co_phase_takeoff": {"es": "Despegue", "en": "Takeoff"},
    "co_phase_climb": {"es": "Ascenso", "en": "Climb"},
    "co_phase_cruise": {"es": "Crucero", "en": "Cruise"},
    "co_phase_descent": {"es": "Descenso", "en": "Descent"},
    "co_phase_approach": {"es": "Aproximación", "en": "Approach"},
    "co_phase_landing": {"es": "Aterrizaje", "en": "Landing"},
    "co_phase_taxi_in": {"es": "Rodaje a puerta", "en": "Taxi in"},
    "co_phase_shutdown": {"es": "Aparcado", "en": "Parked"},
    # --- wind overlay ---
    "ov_title": {"es": "VIENTO", "en": "WIND"},
    "ov_nosim": {"es": "Esperando a FSX…", "en": "Waiting for FSX…"},
    "ov_calm": {"es": "Calma", "en": "Calm"},
    "ov_head": {"es": "De cara", "en": "Headwind"},
    "ov_tail": {"es": "De cola", "en": "Tailwind"},
    "ov_cross": {"es": "Cruzado", "en": "Cross"},
    "ov_left": {"es": "desde la izq.", "en": "from left"},
    "ov_right": {"es": "desde la dcha.", "en": "from right"},
    "ov_notk": {"es": "Ventana de viento no disponible: este Python no tiene tkinter",
                "en": "Wind window unavailable: this Python has no tkinter"},
    "ov_fail": {"es": "Ventana de viento: {err}", "en": "Wind window: {err}"},
    "dg_restore": {"es": "restaurar GLOB original", "en": "restore original GLOB"},
}


def set_lang(lang):
    global _lang
    _lang = lang if lang in SUPPORTED else "es"
    return _lang


def get_lang():
    return _lang


def t(key, **kw):
    s = STR[key][_lang]
    return s.format(**kw) if kw else s
