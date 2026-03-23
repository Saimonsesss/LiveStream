# app.py — Live Timing (3 campos) + Top5 persistente + "En vivo" (hasta 4 pilotos)
from flask import Flask, request, render_template, jsonify, send_from_directory
from threading import Lock
import os, sys, time, glob, json, re

# ---------- rutas portables ----------
def resource_path(rel):
    if hasattr(sys, "_MEIPASS"):  # --onefile
        return os.path.join(sys._MEIPASS, rel)
    base = os.path.dirname(os.path.abspath(__file__))
    if getattr(sys, "frozen", False):  # --onedir
        base = os.path.dirname(sys.executable)
    return os.path.join(base, rel)

def base_writable():
    return os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))

TEMPLATES_DIR = resource_path("templates")
STATIC_DIR    = resource_path("static")
MEDIA_DIR     = os.path.join(base_writable(), "media")
BANNERS_DIR   = os.path.join(MEDIA_DIR, "banners")
DATA_DIR      = os.path.join(base_writable(), "data")
TOP5_PATH     = os.path.join(DATA_DIR, "top5.json")

os.makedirs(BANNERS_DIR, exist_ok=True)
os.makedirs(DATA_DIR,  exist_ok=True)

app = Flask(__name__, template_folder=TEMPLATES_DIR, static_folder=STATIC_DIR)
app.config["JSONIFY_PRETTYPRINT_REGULAR"] = False

# ---------- estado ----------
pilotos = {}         # {nombre: {"ultima": float|None, "mejor": float|None, "last_seen": epoch}}
best_by_name = {}    # {nombre: mejor_en_seg}
lock = Lock()
ACTIVO_WINDOW_S = 20.0

# ---------- utils ----------
def fmt_time(sec):
    if sec is None: return "-"
    try:
        s = float(sec)
        if s < 0: return "-"
        m = int(s // 60); r = s - m * 60
        return f"{m:02d}:{r:06.3f}"
    except Exception:
        return "-"

def parse_time(x):
    """float o 'mm:ss.mmm' (acepta coma decimal y espacios)."""
    if x is None: return None
    if isinstance(x, (int, float)):
        try: return float(x)
        except Exception: return None
    if isinstance(x, str):
        s = x.strip().replace(",", ".")
        s = re.sub(r"\s+", "", s)
        try:
            if ":" in s:
                m, t = s.split(":", 1)
                return int(m) * 60 + float(t)
            return float(s)
        except Exception:
            return None
    return None

def load_top5():
    global best_by_name
    try:
        with open(TOP5_PATH, "r", encoding="utf-8") as f:
            raw = json.load(f) or {}
        best_by_name = {str(k): float(v) for k, v in raw.items()}
    except Exception:
        best_by_name = {}

def save_top5():
    tmp = TOP5_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(best_by_name, f, ensure_ascii=False)
    os.replace(tmp, TOP5_PATH)

load_top5()

# ---------- páginas ----------
@app.route("/")
def index():
    return render_template("index.html")

# ---------- ingesta ----------
@app.route("/update", methods=["POST"])
def update():
    data = request.get_json(force=True, silent=True) or {}
    nombre = str(data.get("nombre") or "").strip()
    if not nombre:
        return {"status": "error", "msg": "Falta 'nombre'."}, 400

    ult = parse_time(data.get("ultima_vuelta"))
    mej = parse_time(data.get("mejor_vuelta"))

    now = time.time()
    with lock:
        cur = pilotos.get(nombre, {"ultima": None, "mejor": None, "last_seen": 0})
        if ult is not None:
            cur["ultima"] = ult
        candidatos = [cur.get("mejor"), ult, mej]
        candidatos = [c for c in candidatos if c is not None]
        if candidatos:
            cur["mejor"] = min(candidatos)
        cur["last_seen"] = now
        pilotos[nombre] = cur

        if cur.get("mejor") is not None:
            prev = best_by_name.get(nombre)
            if prev is None or cur["mejor"] < prev:
                best_by_name[nombre] = float(cur["mejor"])
                save_top5()

    return {"status": "ok"}

# ---------- datos para front ----------
@app.route("/data")
def data():
    now = time.time()
    with lock:
        # hasta 2 pilotos activos por last_seen (ventana ACTIVO_WINDOW_S)
        cand = [(n, v) for n, v in pilotos.items()
                if (now - (v.get("last_seen") or 0)) <= ACTIVO_WINDOW_S]
        cand.sort(key=lambda t: t[1]["last_seen"], reverse=True)
        en_vivo = [{
            "nombre": n,
            "ultima": fmt_time(v.get("ultima")),
            "mejor":  fmt_time(v.get("mejor")),
        } for n, v in cand[:2]]  # <<< aquí el 2

        en_pista = en_vivo[0] if en_vivo else None  # compat

        # Top 5 persistente (fallback a en-vivo si vacío)
        if best_by_name:
            top_sorted = sorted(best_by_name.items(), key=lambda kv: kv[1])[:5]
            top5_out = [{"pos": i+1, "nombre": n, "mejor": fmt_time(s)}
                        for i, (n, s) in enumerate(top_sorted)]
        else:
            live = [(n, v.get("mejor")) for n, v in pilotos.items() if v.get("mejor") is not None]
            live = sorted(live, key=lambda t: t[1])[:5]
            top5_out = [{"pos": i+1, "nombre": n, "mejor": fmt_time(s)}
                        for i, (n, s) in enumerate(live)]

    return jsonify({"en_vivo": en_vivo, "en_pista": en_pista, "top5": top5_out})


# ---------- media ----------
def _natural_key(name: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', name)]

def _list_files(folder, exts, order='name', reverse=False):
    if not os.path.isdir(folder): return []
    names = [fn for fn in os.listdir(folder) if any(fn.lower().endswith(ext) for ext in exts)]
    if order == 'name':
        names.sort(key=_natural_key, reverse=reverse)
    elif order == 'mtime':
        names.sort(key=lambda n: os.path.getmtime(os.path.join(folder, n)), reverse=reverse)
    elif order == 'ctime':
        names.sort(key=lambda n: os.path.getctime(os.path.join(folder, n)), reverse=reverse)
    else:
        names.sort(key=_natural_key, reverse=reverse)
    return names


@app.route("/banner-list")
def banner_list():
    names = _list_files(BANNERS_DIR, [".jpg", ".jpeg", ".png"], order="name")
    urls  = [f"/media/banners/{n}" for n in names]
    return jsonify({"banners": urls})

@app.route("/media/banners/<path:fn>")
def serve_banner(fn):
    return send_from_directory(BANNERS_DIR, fn, as_attachment=False)

# ---------- reset ----------
@app.route("/reset", methods=["POST"])
def reset():
    with lock:
        pilotos.clear()            # solo en vivo
    return {"status": "ok", "msg": "reset (solo en vivo)"}

@app.route("/reset_top5", methods=["POST"])
def reset_top5():
    with lock:
        best_by_name.clear()
        save_top5()
    return {"status": "ok", "msg": "top5 borrado"}

# ---------- debug ----------
@app.route("/debug/state")
def debug_state():
    with lock:
        return jsonify({
            "pilotos": {n: dict(v) for n, v in pilotos.items()},
            "persistido": dict(best_by_name)
        })

@app.route("/debug/top5")
def debug_top5():
    with lock:
        return jsonify(sorted(best_by_name.items(), key=lambda kv: kv[1])[:5])

@app.route("/debug/fake")
def debug_fake():
    now = time.time()
    with lock:
        for i in range(1,6):
            n = f"DEMO{i}"
            pilotos[n] = {"ultima": 75+i, "mejor": 72+i-0.5, "last_seen": now - i}
            prev = best_by_name.get(n)
            best = 72+i-0.5
            if prev is None or best < prev:
                best_by_name[n] = best
        save_top5()
    return {"status": "ok"}

# ---------- run ----------
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5051, debug=False, use_reloader=False, threaded=True)
