# LiveTimingSender (async con curl) — SOLO 3 CAMPOS: nombre, ultima_vuelta, mejor_vuelta
# Coloca este archivo en:
#   ...\Assetto Corsa\apps\python\LiveTimingSender\LiveTimingSender.py

import time, json, os, subprocess
import ac, acsys

# ===================== Config =====================
BACKEND_URL_DEFAULT = "http://127.0.0.1:5051/update"   # cambia en config.ini si hace falta
SEND_EVERY_SEC      = 2.0                               # intervalo de envío
HTTP_TIMEOUT        = 1.0                               # timeout del curl (s)

# ===================== UI/estado ====================
appWindow    = 0
label_url    = 0
label_status = 0
label_left   = 0    # muestra "Etapa: ..."

car_id       = 0
driver_name  = "Driver"
BACKEND_URL  = BACKEND_URL_DEFAULT

_last_sent_lastlap_ms = -1
_last_tick            = 0.0
_cfg                  = {}
_proc                 = None
_proc_started         = 0

# cache lectura
_last_session_left_s  = None   # segundos (si la sesión es cronometrada)

# ===================== Helpers UI (no se envían) =====================
def _session_name_from_int(v):
    """Mapea el entero de sim.graphics.session a nombre humano."""
    try:
        v = int(v)
    except Exception:
        return None
    return {
        0: "Practice",
        1: "Qualy",
        2: "Carrera",
        3: "Hotlap",
        4: "Time Attack",
        5: "Drift",
        6: "Drag",
    }.get(v, None)

def _get_session_type_name():
    """Lee sim.graphics.session y devuelve 'Qualy', 'Carrera', etc."""
    try:
        sim = ac.getSimInfo()
        if hasattr(sim, "graphics") and hasattr(sim.graphics, "session"):
            return _session_name_from_int(sim.graphics.session)
    except Exception:
        pass
    return None

def _get_session_time_left_seconds():
    """Lee sim.graphics.sessionTimeLeft si existe (solo para mostrar en UI)."""
    try:
        sim = ac.getSimInfo()
        if hasattr(sim, "graphics") and hasattr(sim.graphics, "sessionTimeLeft"):
            v = float(sim.graphics.sessionTimeLeft)
            if v > 0:
                return v
            return None
    except Exception:
        pass
    return None

# --------- Subproceso curl (no bloquear ni abrir consola) ----------
def _si_flags():
    try:
        si = subprocess.STARTUPINFO()
        try:
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        except Exception:
            pass
        cf = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        return si, cf
    except Exception:
        return None, 0

def _spawn_curl(url, payload, timeout_sec):
    data = json.dumps(payload)
    cmd = [
        "cmd", "/C", "curl",
        "-m", str(int(timeout_sec)),
        "-s",
        "-o", "NUL",
        "-w", "%{http_code}",
        "-H", "Content-Type: application/json",
        "-X", "POST",
        url,
        "-d", data
    ]
    si, cf = _si_flags()
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        startupinfo=si, creationflags=cf
    )
    return proc

def _poll_process():
    global _proc, _proc_started
    if not _proc:
        return
    rc = _proc.poll()
    if rc is None:
        if (time.time() - _proc_started) > (HTTP_TIMEOUT * 2.0):
            try:
                _proc.terminate()
            except Exception:
                pass
            ac.setText(label_status, "Estado: ERR (timeout)")
            _proc = None
        return
    try:
        out, _ = _proc.communicate()
        code_txt = (out or b"").strip()
        try:
            status = int(code_txt)
        except Exception:
            status = 0
        if 200 <= status < 300:
            ac.setText(label_status, "Estado: OK %s" % time.strftime("%H:%M:%S"))
        else:
            ac.setText(label_status, "Estado: ERR (%s)" % status)
            ac.log("LTS POST status %s" % status)
    except Exception as e:
        ac.setText(label_status, "Estado: ERR fin")
        ac.log("LTS POST EXC end -> %s" % e)
    _proc = None

def _launch_async(payload):
    global _proc, _proc_started
    if _proc:
        return
    try:
        _proc = _spawn_curl(BACKEND_URL, payload, HTTP_TIMEOUT)
        _proc_started = time.time()
        ac.setText(label_status, "Estado: enviando...")
    except Exception as e:
        ac.setText(label_status, "Estado: ERR spawn")
        ac.log("LTS spawn EXC -> %s" % e)
        _proc = None

# ===================== Ciclo AC =====================
def acMain(ac_version):
    global appWindow, label_url, label_status, label_left
    global car_id, driver_name, BACKEND_URL

    ac.log("LTS: acMain init")
    appWindow = ac.newApp("LiveTimingSender")
    ac.setSize(appWindow, 380, 96)
    ac.setPosition(appWindow, 350, 200)
    ac.drawBackground(appWindow, 1)
    ac.drawBorder(appWindow, 1)
    ac.setTitle(appWindow, "LiveTimingSender ▶")

    label_url    = ac.addLabel(appWindow, "URL: (cargando config)")
    ac.setPosition(label_url, 10, 18)

    label_status = ac.addLabel(appWindow, "Estado: ...")
    ac.setPosition(label_status, 10, 40)

    label_left   = ac.addLabel(appWindow, "Etapa: -")   # solo visual
    ac.setPosition(label_left, 10, 62)

    try:
        car_id = ac.getFocusedCar()
    except Exception:
        car_id = 0
    try:
        driver_name = ac.getDriverName(car_id)
    except Exception:
        driver_name = "Driver"

    BACKEND_URL = _load_config(BACKEND_URL_DEFAULT)
    ac.setText(label_url, "URL: %s" % BACKEND_URL)
    ac.log("LTS: iniciado con URL %s" % BACKEND_URL)

    # Ping inicial con 3 campos
    _launch_async({"nombre": driver_name, "ultima_vuelta": None, "mejor_vuelta": None})
    return "LiveTimingSender"

def acUpdate(deltaT):
    global _last_tick, _last_sent_lastlap_ms, _last_session_left_s

    _poll_process()

    # Actualiza label de ETAPA (solo UI)
    stage = _get_session_type_name()
    ac.setText(label_left, "Etapa: %s" % (stage or "-"))

    # (Opcional) leer tiempo restante para la UI/local
    left = _get_session_time_left_seconds()
    _last_session_left_s = left

    now = time.time()
    try:
        last_lap_ms = ac.getCarState(car_id, acsys.CS.LastLap)
        best_lap_ms = ac.getCarState(car_id, acsys.CS.BestLap)
    except Exception:
        last_lap_ms = 0
        best_lap_ms = 0

    def ms_to_s(ms):
        try:
            if ms and ms > 0:
                return ms / 1000.0
            return None
        except Exception:
            return None

    new_lap = (last_lap_ms and last_lap_ms != _last_sent_lastlap_ms)
    due     = (now - _last_tick) >= SEND_EVERY_SEC

    if new_lap or due:
        _last_tick = now
        if new_lap:
            _last_sent_lastlap_ms = last_lap_ms
        _launch_async(_build_payload(last_lap_ms, best_lap_ms, ms_to_s))

    return 0

# ===================== Datos a enviar (SOLO 3 CAMPOS) =====================
def _build_payload(last_lap_ms, best_lap_ms, ms_to_s):
    payload = {
        "nombre": driver_name,
        "ultima_vuelta": ms_to_s(last_lap_ms),
        "mejor_vuelta":  ms_to_s(best_lap_ms),
    }
    return payload

# ===================== Config =====================
def _load_config(default_url):
    path = os.path.join(os.path.dirname(__file__), "config.ini")
    url = default_url
    try:
        if os.path.isfile(path):
            for line in open(path, "r", encoding="utf-8"):
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                _cfg[k.strip().upper()] = v.strip()
            url = _cfg.get("BACKEND_URL", default_url)
    except Exception as e:
        ac.log("LTS: error leyendo config.ini: %s" % e)
    return url
