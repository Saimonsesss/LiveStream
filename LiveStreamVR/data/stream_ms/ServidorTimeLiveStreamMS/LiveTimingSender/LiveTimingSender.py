# LiveTimingSender (async con curl, ID consistente + simulador + tiempo restante)
# Colocar en: ...\Assetto Corsa\apps\python\LiveTimingSender\LiveTimingSender.py

import time, json, os, subprocess
import ac, acsys # type: ignore

# ===================== Config =====================
BACKEND_URL_DEFAULT = "http://127.0.0.1:5051/update"   # cambia en config.ini si hace falta
SEND_EVERY_SEC      = 2.0                               # intervalo de envío
HTTP_TIMEOUT        = 1.0                               # timeout del curl (s)

# ===================== UI/estado ====================
appWindow    = 0
label_url    = 0
label_status = 0
label_left   = 0

car_id       = 0
driver_name  = "Driver"
BACKEND_URL  = BACKEND_URL_DEFAULT

_last_sent_lastlap_ms = -1
_last_tick            = 0.0
_cfg                  = {}
_proc                 = None
_proc_started         = 0
_pid_value            = None

# cache para depurar / mostrar
_last_session_left_s  = None  # segundos (lo que leemos del API)

# ===================== Helpers =====================
def _get_pid():
    """ID estable por simulador: si hay ID en config.ini úsalo; si no, el nombre."""
    global _pid_value
    if _pid_value:
        return _pid_value
    raw = _cfg.get("ID", "")
    pid = raw.strip() if isinstance(raw, str) else ""
    if not pid:
        pid = driver_name
    _pid_value = pid
    return _pid_value

def _fmt_mmss(s):
    """formatea segundos a MM:SS.s"""
    try:
        s = float(s)
        if s < 0:
            return "-"
        m = int(s // 60)
        r = s % 60
        return "%02d:%04.1f" % (m, r)
    except Exception:
        return "-"

def _get_session_time_left_seconds():
    """
    Intenta leer tiempo restante de sesión desde el API de AC.
    Devuelve segundos (float) o None si no hay tiempo (p.ej., carrera por vueltas).
    """
    try:
        sim = ac.getSimInfo()
        if hasattr(sim, "graphics"):
            g = sim.graphics
            # En Assetto Corsa el campo se llama sessionTimeLeft
            if hasattr(g, "sessionTimeLeft"):
                v = float(getattr(g, "sessionTimeLeft"))
                # algunas builds devuelven valores <=0 cuando no hay tiempo
                if v > 0:
                    return v
                return None
    except Exception:
        pass
    return None

# ------------- Subproceso curl (no bloquear ni abrir consola) --------------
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
    ac.setSize(appWindow, 360, 92)
    ac.setPosition(appWindow, 350, 200)
    ac.drawBackground(appWindow, 1)
    ac.drawBorder(appWindow, 1)
    ac.setTitle(appWindow, "LiveTimingSender ▶")

    label_url    = ac.addLabel(appWindow, "URL: (cargando config)")
    ac.setPosition(label_url, 10, 18)

    label_status = ac.addLabel(appWindow, "Estado: ...")
    ac.setPosition(label_status, 10, 40)

    label_left   = ac.addLabel(appWindow, "Restante: -")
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

    # test inicial con el ID real
    _launch_async({"id": _get_pid(), "nombre": driver_name, "simulador": _cfg.get("SIMULADOR", "")})
    return "LiveTimingSender"

def acUpdate(deltaT):
    global _last_tick, _last_sent_lastlap_ms, _last_session_left_s

    _poll_process()

    now = time.time()
    # Lee tiempo restante del API cada frame y muéstralo
    left = _get_session_time_left_seconds()
    _last_session_left_s = left
    ac.setText(label_left, "Restante: %s" % (_fmt_mmss(left) if left is not None else "-"))

    try:
        last_lap_ms = ac.getCarState(car_id, acsys.CS.LastLap)
    except Exception:
        last_lap_ms = 0

    new_lap = (last_lap_ms and last_lap_ms != _last_sent_lastlap_ms)
    due     = (now - _last_tick) >= SEND_EVERY_SEC

    if new_lap or due:
        _last_tick = now
        if new_lap:
            _last_sent_lastlap_ms = last_lap_ms
        _launch_async(_build_payload())

    return 0

# ===================== Datos a enviar =====================
def _build_payload():
    # Posición
    pos = None
    try:
        if hasattr(ac, "getCarRealTimeLeaderboardPosition"):
            pos = ac.getCarRealTimeLeaderboardPosition(car_id)
        elif hasattr(ac, "getCarLeaderboardPosition"):
            pos = ac.getCarLeaderboardPosition(car_id)
    except Exception:
        pos = None

    # Tiempos (ms -> s)
    def ms_to_s(ms):
        try:
            if ms and ms > 0:
                return ms / 1000.0
            return None
        except Exception:
            return None

    try:
        last_lap_ms = ac.getCarState(car_id, acsys.CS.LastLap)
        best_lap_ms = ac.getCarState(car_id, acsys.CS.BestLap)
    except Exception:
        last_lap_ms = 0
        best_lap_ms = 0

    try:
        splits = ac.getLastSplits(car_id) or []
    except Exception:
        splits = []

    s1 = ms_to_s(splits[0]) if len(splits) > 0 else None
    s2 = ms_to_s(splits[1]) if len(splits) > 1 else None
    s3 = ms_to_s(splits[2]) if len(splits) > 2 else None

    # Pista / layout
    try:
        track = ac.getTrackName(0)
    except Exception:
        track = ""
    try:
        layout = ac.getTrackConfiguration(0)
    except Exception:
        layout = ""

    # Tiempo restante (segundos) desde sim info
    left_s = _last_session_left_s
    if left_s is None:
        left_s = _get_session_time_left_seconds()

    payload = {
        "id": _get_pid(),
        "nombre": driver_name,
        "simulador": _cfg.get("SIMULADOR", ""),
        "posicion": int(pos) if pos is not None else None,
        "ultima_vuelta": ms_to_s(last_lap_ms),
        "mejor_vuelta":  ms_to_s(best_lap_ms),
        "sector1": s1, "sector2": s2, "sector3": s3,
        "pista": track,
        "layout": layout,
    }

    # Solo añade el campo si tenemos valor (>0)
    if left_s is not None and left_s > 0:
        payload["tiempo_restante"] = float(left_s)

    return payload

# ===================== Config =====================
def _load_config(default_url):
    path = os.path.join(os.path.dirname(__file__), "config.ini")
    url = default_url
    try:
        if os.path.isfile(path):
            for line in open(path, "r"):
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                _cfg[k.strip().upper()] = v.strip()
            url = _cfg.get("BACKEND_URL", default_url)
    except Exception as e:
        ac.log("LTS: error leyendo config.ini: %s" % e)
    return url
