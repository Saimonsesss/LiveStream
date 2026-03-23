from __future__ import annotations 
from flask import Flask, render_template, jsonify, request, send_from_directory, url_for
from datetime import datetime
from typing import Dict, Any, List, Tuple, Optional
from collections import Counter
from pathlib import Path
from threading import Lock
import os, json, time, re
from flask import request, redirect


# ========================
# Config básica
# ========================
BASE_DIR    = os.path.dirname(os.path.abspath(__file__))
TEMPLATES   = os.path.join(BASE_DIR, "templates")
STATIC_DIR  = os.path.join(BASE_DIR, "static")
DATA_DIR    = os.path.join(BASE_DIR, "data")
MEDIA_DIR   = os.path.join(BASE_DIR, "media")         # solo EVENTO (banners)
BANNERS_DIR = os.path.join(MEDIA_DIR, "evento", "banners")

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(BANNERS_DIR, exist_ok=True)

app = Flask(__name__, template_folder=TEMPLATES, static_folder=STATIC_DIR)
app.config["JSONIFY_PRETTYPRINT_REGULAR"] = False

APPS = ("evento", "stream_mps", "stream_ms")

def app_data_dir(app_id: str) -> str:
    d = os.path.join(DATA_DIR, app_id)
    os.makedirs(d, exist_ok=True)
    return d

# ========================
# Utilidades comunes
# ========================
def fmt_time(seconds: Optional[float]) -> str:
    if seconds is None: return "-"
    try:
        s = float(seconds)
    except Exception:
        return "-"
    m = int(s // 60); rem = s % 60
    return f"{m:02d}:{rem:06.3f}"

def parse_time(v: Any) -> Optional[float]:
    if v is None: return None
    if isinstance(v, (int, float)):
        try: return float(v)
        except Exception: return None
    if isinstance(v, str):
        s = v.strip().replace(",", ".")
        s = re.sub(r"\s+", "", s)
        try:
            if ":" in s:
                m, t = s.split(":", 1)
                return int(m) * 60 + float(t)
            return float(s)
        except Exception:
            return None
    return None

# ======= Track prettyfier (el de stream_mps/ms) =======
TRACK_MAP = {
    "ks_silverstone": "Silverstone",
    "ks_red_bull_ring": "Red Bull Ring",
    "ks_brands_hatch": "Brands Hatch",
    "ks_nurburgring": "Nürburgring",
    "monza": "Monza",
    "imola": "Imola",
    "mugello": "Mugello",
    "spa": "Spa-Francorchamps",
}
def _tidy_label(s: str) -> str:
    if not s: return ""
    s = s.strip().replace("_", " ").replace("-", " ")
    if s.lower().startswith("ks "): s = s[3:]
    s = re.sub(r"\b(layout|full|circuit|circuito)\b", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip()
    return s.title()

def pretty_track(track: str | None, layout: str | None, include_layout: bool = False) -> str:
    t = (track or "").strip()
    l = (layout or "").strip()
    base = TRACK_MAP.get(t) or _tidy_label(t)
    if not include_layout: return base
    lay = TRACK_MAP.get(l) or _tidy_label(l)
    return f"{base} — {lay}" if lay else base

# ========= Videos (stream_mps/ms) =========
def list_videos_for_app(app_id: str) -> List[str]:
    p = Path(os.path.join(STATIC_DIR, app_id, "videos"))
    if not p.exists(): return []
    exts = {".mp4", ".webm", ".ogg", ".m4v"}
    return sorted([f.name for f in p.iterdir() if f.is_file() and f.suffix.lower() in exts])

# ========================
# Estado por app
# ========================
# EVENTO
evento_lock = Lock()
evento_pilotos: Dict[str, Dict[str, Any]] = {}     # {nombre: {ultima, mejor, last_seen}}
evento_best_by_name: Dict[str, float] = {}         # {nombre: mejor_en_seg}
EVENTO_TOP5 = os.path.join(app_data_dir("evento"), "top5.json")
EVENTO_ACTIVO_WINDOW_S = 20.0

def evento_load_top5():
    global evento_best_by_name
    try:
        with open(EVENTO_TOP5, "r", encoding="utf-8") as f:
            raw = json.load(f) or {}
        evento_best_by_name = {str(k): float(v) for k, v in raw.items()}
    except Exception:
        evento_best_by_name = {}

def evento_save_top5():
    tmp = EVENTO_TOP5 + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(evento_best_by_name, f, ensure_ascii=False)
    os.replace(tmp, EVENTO_TOP5)

evento_load_top5()

# STREAM_MPS / STREAM_MS (comparten modelo)
class TimingStore:
    def __init__(self, app_id: str, cats: Tuple[str, ...]):
        self.app_id = app_id
        self.lock = Lock()
        self.pilotos: Dict[str, Dict[str, Any]] = {}
        self.session_stage: Optional[str] = None

        data_dir = app_data_dir(app_id)
        self.TOP5_PATH = os.path.join(data_dir, "top5.json")
        self.RECORDS_PATH = os.path.join(data_dir, "records.json")

        self.best_by_name: Dict[str, float] = {}
        self.records: Dict[str, Any] = {}  # {"tracks": {key: {cat: {t,id,sim,piloto,at}}}}
        self.records_lock = Lock()

        self.CATS = cats  # por app

        self._load_top5()
        self._load_records()
        self._migrate_records_inplace()

    # persistencia
    def _load_json(self, path, default):
        try:
            if not os.path.isfile(path): return default
            with open(path, "r", encoding="utf-8") as f: return json.load(f)
        except Exception:
            return default
    def _save_json(self, path, obj):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f: json.dump(obj, f, ensure_ascii=False)
        os.replace(tmp, path)
    def _load_top5(self):
        raw = self._load_json(self.TOP5_PATH, {})
        try:
            self.best_by_name = {str(k): float(v) for k, v in raw.items()}
        except Exception:
            self.best_by_name = {}
    def _save_top5(self):
        self._save_json(self.TOP5_PATH, self.best_by_name)
    def _load_records(self):
        self.records = self._load_json(self.RECORDS_PATH, {"tracks": {}})
    def _save_records(self):
        self._save_json(self.RECORDS_PATH, self.records)
    def _migrate_records_inplace(self):
        tracks = self.records.get("tracks", {})
        changed = False
        for node in tracks.values():
            if not isinstance(node, dict): continue
            # normalizaciones vistas en tus apps
            if "Cocpit" in node and "Cockpit" not in node:
                node["Cockpit"] = node.pop("Cocpit"); changed = True
            if "Butacas" in node and "Butaca VR" not in node and ("Butaca VR" in self.CATS):
                node["Butaca VR"] = node.pop("Butacas"); changed = True
            if "F1 VR" in node and "Formula VR" not in node and ("Formula VR" in self.CATS):
                node["Formula VR"] = node.pop("F1 VR"); changed = True
        if changed: self._save_records()

    # categorías
    def canon_sim(self, value: Optional[str]) -> Optional[str]:
        if not value: return None
        s = value.strip().lower()
        if "butaca" in s or "seat" in s:  return "Butaca VR" if "Butaca VR" in self.CATS else "Butacas"
        if any(k in s for k in ("cockpit", "cocpit", "rig", "pro")): return "Cockpit"
        if any(k in s for k in ("formula", "f1", "vr")):
            return "Formula VR" if "Formula VR" in self.CATS else "F1 VR"
        return None

    # keys pista
    def _track_key(self, track: str, layout: str) -> str:
        t = (track or "").strip(); l = (layout or "").strip()
        return f"{t}|{l}" if l else t
    def _split_track_key(self, key: str) -> Tuple[str, str, str]:
        if "|" in key:
            t, l = key.split("|", 1); return t, l, (f"{t} — {l}" if l else t)
        return key, "", key

    # records
    def update_track_record_if_better(self, p: Dict[str, Any]) -> None:
        track = (p.get("pista") or "").strip()
        layout = (p.get("layout") or "").strip()
        cat    = p.get("simulador_cat") or self.canon_sim(p.get("simulador"))
        t      = p.get("mejor_vuelta") or p.get("ultima_vuelta")
        if not track or cat not in self.CATS or t is None: return
        key = self._track_key(track, layout)
        with self.records_lock:
            node = self.records.setdefault("tracks", {}).setdefault(key, {})
            rec  = node.get(cat)
            if rec is None or float(t) < float(rec.get("t", 9e9)):
                node[cat] = {
                    "t": float(t),
                    "id": p.get("id"),
                    "sim": p.get("id"),
                    "piloto": p.get("nombre"),
                    "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                }
                self._save_records()

    def get_records_all_tracks(self, monthly: bool = True) -> Dict[str, List[Dict[str, Any]]]:
        out: Dict[str, List[Dict[str, Any]]] = {cat: [] for cat in self.CATS}
        month_prefix = datetime.now().strftime("%Y-%m") if monthly else None
        with self.records_lock:
            tracks = self.records.get("tracks", {})
            for key, node in tracks.items():
                t, l, _disp = self._split_track_key(key)
                display = pretty_track(t, l, include_layout=False)
                for cat in self.CATS:
                    fallback = None
                    if cat == "Cockpit":    fallback = "Cocpit"
                    if cat == "Butaca VR":  fallback = "Butacas"
                    if cat == "Formula VR": fallback = "F1 VR"
                    rec = node.get(cat) or (node.get(fallback) if fallback else None)
                    if not rec: continue
                    if month_prefix:
                        at = str(rec.get("at") or "")
                        if at and not at.startswith(month_prefix):
                            continue
                    nombre_sim = rec.get("piloto") or rec.get("nombre") or rec.get("sim") or rec.get("id")
                    out[cat].append({
                        "simulador": cat,
                        "id": rec.get("id"),
                        "nombre": nombre_sim,
                        "mejor_vuelta": fmt_time(rec.get("t")),
                        "pista": display,
                        "_raw": float(rec.get("t", 9e9)),
                    })
        for cat in self.CATS:
            out[cat].sort(key=lambda r: r["_raw"])
            for r in out[cat]: r.pop("_raw", None)
        return out

    # helpers
    def ordenar_para_tabla(self) -> List[Dict[str, Any]]:
        arr = list(self.pilotos.values())
        def key(p):
            best = p.get("mejor_vuelta")
            last = p.get("ultima_vuelta")
            return (0 if best is not None else (1 if last is not None else 2),
                    best if best is not None else (last if last is not None else 9e9))
        arr.sort(key=key)
        return arr

    def pista_actual(self) -> Dict[str, Optional[str]]:
        pares: List[Tuple[str, str]] = []
        for p in self.pilotos.values():
            t = (p.get("pista") or "").strip()
            l = (p.get("layout") or "").strip()
            if t: pares.append((t, l))
        if not pares:
            return {"pista": None, "layout": None, "display": "-"}
        (t, l), _ = Counter(pares).most_common(1)[0]
        display = pretty_track(t, l, include_layout=False)
        return {"pista": t, "layout": l, "display": display}

# Instancias separadas con sus categorías originales
store_mps = TimingStore("stream_mps", cats=("Butaca VR", "Cockpit", "Formula VR"))
store_ms  = TimingStore("stream_ms",  cats=("Butacas", "Cockpit", "F1 VR"))

# ========================
# PÁGINAS
# ========================
@app.get("/")
def root_render():
    return render_template("stream_mps/index.html")

@app.get("/evento")
def page_evento():
    return render_template("evento/index.html")

@app.get("/stream_mps")
def page_stream_mps():
    return render_template("stream_mps/index.html")

@app.get("/stream_ms")
def page_stream_ms():
    return render_template("stream_ms/index.html")

# --- Aliases legacy: aceptan /update y /stream_* /evento sin /api ---

@app.post("/update")
def legacy_update_root():
    # Por defecto manda a stream_mps; puedes forzar ?app=stream_ms, ?app=evento
    app_name = (
        request.args.get("app")
        or request.headers.get("X-App")
        or (request.json or {}).get("app")
        or "stream_mps"
    ).strip()
    return redirect(f"/api/{app_name}/update", code=307)  # 307 preserva el POST

@app.post("/stream_mps/update")
def legacy_stream_mps_update():
    return redirect("/api/stream_mps/update", code=307)

@app.post("/stream_ms/update")
def legacy_stream_ms_update():
    return redirect("/api/stream_ms/update", code=307)

@app.post("/evento/update")
def legacy_evento_update():
    return redirect("/api/evento/update", code=307)


# ========================
# INGESTA UNIFICADA
# ========================
# Envía Assetto/Content Manager a:
#  POST /ingest/<app>   JSON: {...} con campos de tus apps (id/nombre, simulador, pistas, tiempos, etc.)
@app.post("/ingest/<app_id>")
def ingest(app_id: str):
    data = request.get_json(force=True, silent=True) or {}
    if app_id == "evento":
        nombre = str(data.get("nombre") or "").strip()
        if not nombre:
            return {"status": "error", "msg": "Falta 'nombre'."}, 400
        ult = parse_time(data.get("ultima_vuelta"))
        mej = parse_time(data.get("mejor_vuelta"))
        now = time.time()
        with evento_lock:
            cur = evento_pilotos.get(nombre, {"ultima": None, "mejor": None, "last_seen": 0})
            if ult is not None:
                cur["ultima"] = ult
            candidatos = [cur.get("mejor"), ult, mej]
            candidatos = [c for c in candidatos if c is not None]
            if candidatos:
                cur["mejor"] = min(candidatos)
            cur["last_seen"] = now
            evento_pilotos[nombre] = cur
            if cur.get("mejor") is not None:
                prev = evento_best_by_name.get(nombre)
                if prev is None or cur["mejor"] < prev:
                    evento_best_by_name[nombre] = float(cur["mejor"])
                    evento_save_top5()
        return {"status": "ok"}

    # stream_mps / stream_ms comparten formato extendido
    target = store_mps if app_id == "stream_mps" else (store_ms if app_id == "stream_ms" else None)
    if target is None:
        return {"error": "unknown app"}, 404

    return _ingest_into_store(target, data)


# ======= HELPER: ingesta en store (reutilizado por /ingest y por /api/<app>/update) =======
def _ingest_into_store(target: TimingStore, data: Dict[str, Any]):
    piloto_id = str(data.get("id") or data.get("id_piloto") or data.get("nombre") or "").strip()
    if not piloto_id:
        return jsonify({"status": "error", "mensaje": "Falta 'id' o 'nombre'."}), 400

    p = target.pilotos.get(piloto_id, {
        "id": piloto_id, "nombre": f"Piloto {piloto_id}",
        "simulador": None, "simulador_cat": None,
        "posicion": None,
        "ultima_vuelta": None, "mejor_vuelta": None,
        "sector1": None, "sector2": None, "sector3": None,
        "pista": None, "layout": None,
        "actualizado": None,
    })

    if "nombre" in data and data["nombre"] is not None:
        p["nombre"] = str(data["nombre"]).strip()
    if "simulador" in data and data["simulador"] is not None:
        raw = str(data["simulador"]).strip()
        p["simulador"] = raw
        p["simulador_cat"] = target.canon_sim(raw)
    if "posicion" in data and data["posicion"] is not None:
        try: p["posicion"] = int(data["posicion"])
        except Exception: p["posicion"] = None
    if "pista" in data and data["pista"] is not None:
        p["pista"] = str(data["pista"]).strip()
    if "layout" in data:
        p["layout"] = str(data.get("layout") or "").strip()

    uv = parse_time(data.get("ultima_vuelta"))
    bv = parse_time(data.get("mejor_vuelta"))
    if uv is not None:
        p["ultima_vuelta"] = uv
        if p.get("mejor_vuelta") is None:
            p["mejor_vuelta"] = uv
        else:
            p["mejor_vuelta"] = min(p["mejor_vuelta"], uv) if bv is None else min(p["mejor_vuelta"], bv)
    if bv is not None:
        p["mejor_vuelta"] = bv if p.get("mejor_vuelta") is None else min(p["mejor_vuelta"], bv)

    for k in ("sector1","sector2","sector3"):
        val = parse_time(data.get(k))
        if val is not None: p[k] = val

    p["actualizado"] = datetime.now().strftime("%H:%M:%S")
    target.pilotos[piloto_id] = p

    if p.get("mejor_vuelta") is not None:
        prev = target.best_by_name.get(p["nombre"])
        if prev is None or p["mejor_vuelta"] < prev:
            target.best_by_name[p["nombre"]] = float(p["mejor_vuelta"])
            target._save_top5()

    target.update_track_record_if_better(p)
    return jsonify({"status": "ok"})


# ========================
# APIs — EVENTO
# ========================
@app.get("/api/evento/data")
def api_evento_data():
    now = time.time()
    with evento_lock:
        cand = [(n, v) for n, v in evento_pilotos.items() if (now - (v.get("last_seen") or 0)) <= EVENTO_ACTIVO_WINDOW_S]
        cand.sort(key=lambda t: t[1]["last_seen"], reverse=True)
        en_vivo = [{
            "nombre": n,
            "ultima": fmt_time(v.get("ultima")),
            "mejor":  fmt_time(v.get("mejor")),
        } for n, v in cand[:2]]
        en_pista = en_vivo[0] if en_vivo else None

        if evento_best_by_name:
            top_sorted = sorted(evento_best_by_name.items(), key=lambda kv: kv[1])[:5]
            top5_out = [{"pos": i+1, "nombre": n, "mejor": fmt_time(s)} for i, (n, s) in enumerate(top_sorted)]
        else:
            live = [(n, v.get("mejor")) for n, v in evento_pilotos.items() if v.get("mejor") is not None]
            live = sorted(live, key=lambda t: t[1])[:5]
            top5_out = [{"pos": i+1, "nombre": n, "mejor": fmt_time(s)} for i, (n, s) in enumerate(live)]
    return jsonify({"en_vivo": en_vivo, "en_pista": en_pista, "top5": top5_out})

@app.post("/api/evento/reset")
def api_evento_reset():
    with evento_lock:
        evento_pilotos.clear()
    return jsonify({"status": "ok"})

@app.post("/api/evento/reset_top5")
def api_evento_reset_top5():
    with evento_lock:
        evento_best_by_name.clear()
        evento_save_top5()
    return jsonify({"status": "ok"})

# Media: banners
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

@app.get("/api/evento/banner-list")
def api_evento_banner_list():
    names = _list_files(BANNERS_DIR, [".jpg", ".jpeg", ".png"], order="name")
    urls  = [f"/media/evento/banners/{n}" for n in names]
    return jsonify({"banners": urls})

@app.get("/media/evento/banners/<path:fn>")
def serve_evento_banner(fn):
    return send_from_directory(BANNERS_DIR, fn, as_attachment=False)

# ========================
# APIs — STREAM_MPS
# ========================
@app.get("/api/stream_mps/state")
def api_mps_state():
    rows = []
    for idx, p in enumerate(store_mps.ordenar_para_tabla(), start=1):
        rows.append({
            "id": p["id"],
            "nombre": p.get("nombre") or p["id"],
            "simulador": p.get("simulador") or p.get("id"),
            "posicion": idx,
            "mejor_vuelta": fmt_time(p.get("mejor_vuelta")),
            "etapa": store_mps.session_stage or "-",
            "pista": pretty_track(p.get("pista"), p.get("layout"), include_layout=False),
        })
    return jsonify(rows)

@app.get("/api/stream_mps/records/all")
def api_mps_records():
    return jsonify(store_mps.get_records_all_tracks())

@app.get("/api/stream_mps/track")
def api_mps_track():
    return jsonify(store_mps.pista_actual())

@app.get("/api/stream_mps/videos/list")
def api_mps_videos():
    files = list_videos_for_app("stream_mps")
    if not files:
        return jsonify({"videos": [], "count": 0})
    urls = [url_for("static", filename=f"stream_mps/videos/{name}") for name in files]
    return jsonify({"videos": urls, "count": len(urls)})

@app.post("/api/stream_mps/reset")
def api_mps_reset():
    store_mps.pilotos.clear()
    return jsonify({"status": "ok", "msg": "reset (solo en vivo)"})

# ===== ADICIÓN: ENDPOINT DE INGESTA REAL PARA stream_mps =====
@app.post("/api/stream_mps/update")
def api_stream_mps_update():
    data = request.get_json(force=True, silent=True) or {}
    return _ingest_into_store(store_mps, data)


# ========================
# APIs — STREAM_MS
# ========================
@app.get("/api/stream_ms/state")
def api_ms_state():
    rows = []
    for idx, p in enumerate(store_ms.ordenar_para_tabla(), start=1):
        rows.append({
            "id": p["id"],
            "nombre": p.get("nombre") or p["id"],
            "simulador": p.get("simulador") or p.get("id"),
            "posicion": idx,
            "mejor_vuelta": fmt_time(p.get("mejor_vuelta")),
            "etapa": store_ms.session_stage or "-",
            "pista": pretty_track(p.get("pista"), p.get("layout"), include_layout=False),
        })
    return jsonify(rows)

@app.get("/api/stream_ms/records/all")
def api_ms_records():
    return jsonify(store_ms.get_records_all_tracks())

@app.get("/api/stream_ms/track")
def api_ms_track():
    return jsonify(store_ms.pista_actual())

@app.get("/api/stream_ms/videos/list")
def api_ms_videos():
    files = list_videos_for_app("stream_ms")
    if not files:
        return jsonify({"videos": [], "count": 0})
    urls = [url_for("static", filename=f"stream_ms/videos/{name}") for name in files]
    return jsonify({"videos": urls, "count": len(urls)})

@app.post("/api/stream_ms/reset")
def api_ms_reset():
    store_ms.pilotos.clear()
    return jsonify({"status": "ok", "msg": "reset (solo en vivo)"})

# ===== ADICIÓN: ENDPOINT DE INGESTA REAL PARA stream_ms =====
@app.post("/api/stream_ms/update")
def api_stream_ms_update():
    data = request.get_json(force=True, silent=True) or {}
    return _ingest_into_store(store_ms, data)


# ========================
# MAIN
# ========================
if __name__ == "__main__":
    for a in APPS: app_data_dir(a)  # asegura carpetas data/<app>
    app.run(host="0.0.0.0", port=5050, debug=False, use_reloader=False, threaded=True)
