# app.py — Live Timing + Records por simulador/pista + Top3 (sin deduplicar)
from __future__ import annotations
from flask import Flask, request, render_template, jsonify, url_for
from datetime import datetime
from typing import Optional, Dict, Any, List, Tuple
from collections import Counter
from threading import Lock
from pathlib import Path
import os, json, time, re

# ------------ Flask ------------
BASE_DIR   = os.path.dirname(os.path.abspath(__file__))
TEMPLATES  = os.path.join(BASE_DIR, "templates")
STATIC_DIR = os.path.join(BASE_DIR, "static")
DATA_DIR   = os.path.join(BASE_DIR, "data")
os.makedirs(DATA_DIR, exist_ok=True)

app = Flask(__name__, template_folder=TEMPLATES, static_folder=STATIC_DIR)
app.config["JSONIFY_PRETTYPRINT_REGULAR"] = False

# ------------ Estado en memoria ------------
pilotos: Dict[str, Dict[str, Any]] = {}
session_stage: Optional[str] = None
lock = Lock()

# Top5 global por piloto (persistente, no por pista)
TOP5_PATH = os.path.join(DATA_DIR, "top5.json")
best_by_name: Dict[str, float] = {}

# Records por pista + categoría (persistente)
RECORDS_PATH = os.path.join(DATA_DIR, "records.json")
_records: Dict[str, Any] = {}
_records_lock = Lock()

# ------------ Normalización de pistas ------------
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
    if not s:
        return ""
    s = s.strip().replace("_", " ").replace("-", " ")
    if s.lower().startswith("ks "):
        s = s[3:]
    s = re.sub(r"\b(layout|full|circuit|circuito)\b", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip()
    return s.title()

def pretty_track(track: str | None, layout: str | None, include_layout: bool = False) -> str:
    t = (track or "").strip()
    l = (layout or "").strip()
    base = TRACK_MAP.get(t) or _tidy_label(t)
    if not include_layout:
        return base
    lay = TRACK_MAP.get(l) or _tidy_label(l)
    return f"{base} — {lay}" if lay else base

# ------------ Videos estáticos ------------
VIDEOS_DIR = os.path.join(STATIC_DIR, "videos")

def _video_files_sorted() -> List[str]:
    exts = {".mp4", ".webm", ".ogg", ".m4v"}
    p = Path(VIDEOS_DIR)
    if not p.exists():
        return []
    return sorted([f.name for f in p.iterdir() if f.is_file() and f.suffix.lower() in exts])

# ------------ Helpers tiempo ------------
def fmt_time(seconds: Optional[float]) -> str:
    if seconds is None: return "-"
    try: s = float(seconds)
    except Exception: return "-"
    m = int(s // 60); rem = s % 60
    return f"{m:02d}:{rem:06.3f}"

def parse_time(v: Any) -> Optional[float]:
    if v is None: return None
    if isinstance(v, (int,float)):
        try: return float(v)
        except Exception: return None
    if isinstance(v, str):
        s = v.strip().replace(",", ".")
        s = re.sub(r"\s+","",s)
        try:
            if ":" in s:
                m,t = s.split(":",1)
                return int(m)*60 + float(t)
            return float(s)
        except Exception: return None
    return None

# ------------ Categorías y normalizador ------------
# NUEVO: categorías finales
CATS = ("Butaca VR", "Cockpit", "Formula VR")

def canon_sim(value: Optional[str]) -> Optional[str]:
    """
    Normaliza el texto del simulador a una de las CATS.
    Tolera sinónimos y nombres viejos.
    """
    if not value: return None
    s = value.strip().lower()
    if any(k in s for k in ("butaca", "seat")):
        return "Butaca VR"
    if any(k in s for k in ("cockpit", "cocpit", "rig", "pro")):
        return "Cockpit"
    if any(k in s for k in ("formula", "f1", "vr")):
        return "Formula VR"
    return None

# ------------ Persistencia ------------
def _load_json(path: str, default):
    try:
        if not os.path.isfile(path): return default
        with open(path,"r",encoding="utf-8") as f: return json.load(f)
    except Exception: return default

def _save_json(path: str, obj: Any):
    tmp = path + ".tmp"
    with open(tmp,"w",encoding="utf-8") as f: json.dump(obj,f,ensure_ascii=False)
    os.replace(tmp,path)

def load_top5():
    global best_by_name
    raw = _load_json(TOP5_PATH, {})
    try:
        best_by_name = {str(k): float(v) for k,v in raw.items()}
    except Exception:
        best_by_name = {}

def save_top5():
    _save_json(TOP5_PATH, best_by_name)

def _load_records() -> Dict[str, Any]:
    return _load_json(RECORDS_PATH, {"tracks": {}})

def _save_records(store: Dict[str, Any]):
    _save_json(RECORDS_PATH, store)

def _migrate_records_inplace(store: Dict[str, Any]) -> None:
    """
    Renombra claves antiguas:
      - 'Cocpit' -> 'Cockpit'
      - 'Butacas' -> 'Butaca VR'
      - 'F1 VR' -> 'Formula VR'
    """
    tracks = store.get("tracks", {})
    changed = False
    for node in tracks.values():
        if not isinstance(node, dict):
            continue
        if "Cocpit" in node and "Cockpit" not in node:
            node["Cockpit"] = node.pop("Cocpit"); changed = True
        if "Butacas" in node and "Butaca VR" not in node:
            node["Butaca VR"] = node.pop("Butacas"); changed = True
        if "F1 VR" in node and "Formula VR" not in node:
            node["Formula VR"] = node.pop("F1 VR"); changed = True
    if changed:
        _save_records(store)

def _track_key(track: str, layout: str) -> str:
    t = (track or "").strip(); l = (layout or "").strip()
    return f"{t}|{l}" if l else t

def _split_track_key(key: str) -> Tuple[str,str,str]:
    if "|" in key:
        t,l = key.split("|",1); return t,l,(f"{t} — {l}" if l else t)
    return key,"",key

def update_track_record_if_better(p: Dict[str, Any]) -> None:
    track = (p.get("pista") or "").strip()
    layout = (p.get("layout") or "").strip()
    cat    = p.get("simulador_cat") or canon_sim(p.get("simulador"))
    t      = p.get("mejor_vuelta") or p.get("ultima_vuelta")
    if not track or cat not in CATS or t is None: return
    key = _track_key(track, layout)
    with _records_lock:
        node = _records.setdefault("tracks", {}).setdefault(key, {})
        rec  = node.get(cat)
        if rec is None or float(t) < float(rec.get("t", 9e9)):
            node[cat] = {
                "t": float(t),
                "id": p.get("id"),
                "sim": p.get("id"),
                "piloto": p.get("nombre"),
                "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
            _save_records(_records)

def get_records_all_tracks(monthly: bool = True) -> Dict[str, List[Dict[str, Any]]]:
    """
    Devuelve por categoría la lista de mejores tiempos por pista,
    SIN eliminar duplicados por piloto/tiempo. Orden ascendente.
    Si monthly=True, filtra a registros del mes actual.
    """
    out: Dict[str, List[Dict[str, Any]]] = {cat: [] for cat in CATS}
    month_prefix = datetime.now().strftime("%Y-%m") if monthly else None

    with _records_lock:
        tracks = _records.get("tracks", {})
        for key, node in tracks.items():
            _t, _l, display = _split_track_key(key)
            display = pretty_track(_t, _l, include_layout=False)

            for cat in CATS:
                # tolera claves antiguas
                fallback = "Butacas" if cat == "Butaca VR" else ("F1 VR" if cat == "Formula VR" else None)
                rec = node.get(cat) or (node.get(fallback) if fallback else None)
                if not rec:
                    continue

                if month_prefix:
                    at = str(rec.get("at") or "")
                    if at and not at.startswith(month_prefix):
                        continue

                nombre_sim = rec.get("piloto") or rec.get("nombre") or rec.get("sim") or rec.get("id")
                out[cat].append({
                    "simulador": cat,
                    "id":    rec.get("id"),
                    "nombre": nombre_sim,
                    "mejor_vuelta": fmt_time(rec.get("t")),
                    "pista": display,
                    "_raw": float(rec.get("t", 9e9)),
                })

    for cat in CATS:
        out[cat].sort(key=lambda r: r["_raw"])
        for r in out[cat]:
            r.pop("_raw", None)

    return out

# Carga persistencia
load_top5()
_records = _load_records()
_migrate_records_inplace(_records)

# ------------ Pista actual (opcional) ------------
def pista_actual() -> Dict[str, Optional[str]]:
    pares: List[Tuple[str,str]] = []
    for p in pilotos.values():
        t = (p.get("pista") or "").strip()
        l = (p.get("layout") or "").strip()
        if t:
            pares.append((t, l))
    if not pares:
        return {"pista": None, "layout": None, "display": "-"}

    (t, l), _ = Counter(pares).most_common(1)[0]
    display = pretty_track(t, l, include_layout=False)   # SOLO nombre de pista
    return {"pista": t, "layout": l, "display": display}

# ------------ Utilitario para /state (compat) ------------
def _ordenar_para_tabla():
    """Ordena pilotos para una tabla simple: mejores al comienzo."""
    arr = list(pilotos.values())
    def key(p):
        best = p.get("mejor_vuelta")
        last = p.get("ultima_vuelta")
        return (0 if best is not None else (1 if last is not None else 2),
                best if best is not None else (last if last is not None else 9e9))
    arr.sort(key=key)
    return arr

# ------------ Rutas ------------
@app.route("/")
def index():
    return render_template("index.html")

@app.route("/update", methods=["POST"])
def update():
    data = request.get_json(force=True, silent=True) or {}
    piloto_id = str(data.get("id") or data.get("id_piloto") or data.get("nombre") or "").strip()
    if not piloto_id:
        return {"status": "error", "mensaje": "Falta 'id' o 'nombre'."}, 400

    p = pilotos.get(piloto_id, {
        "id": piloto_id, "nombre": f"Piloto {piloto_id}",
        "simulador": None, "simulador_cat": None,
        "posicion": None,
        "ultima_vuelta": None, "mejor_vuelta": None,
        "sector1": None, "sector2": None, "sector3": None,
        "pista": None, "layout": None,
        "actualizado": None,
    })

    # nombre
    if "nombre" in data and data["nombre"] is not None:
        p["nombre"] = str(data["nombre"]).strip()

    # simulador y categoría normalizada
    if "simulador" in data and data["simulador"] is not None:
        raw = str(data["simulador"]).strip()
        p["simulador"] = raw
        p["simulador_cat"] = canon_sim(raw)

    # posición (opcional)
    if "posicion" in data and data["posicion"] is not None:
        try: p["posicion"] = int(data["posicion"])
        except Exception: p["posicion"] = None

    # pista/layout
    if "pista" in data and data["pista"] is not None: p["pista"] = str(data["pista"]).strip()
    if "layout" in data: p["layout"] = str(data.get("layout") or "").strip()

    # tiempos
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

    # sectores (opcionales)
    for k in ("sector1","sector2","sector3"):
        val = parse_time(data.get(k))
        if val is not None: p[k] = val

    p["actualizado"] = datetime.now().strftime("%H:%M:%S")
    pilotos[piloto_id] = p

    # actualizar top5 persistente por nombre
    if p.get("mejor_vuelta") is not None:
        prev = best_by_name.get(p["nombre"])
        if prev is None or p["mejor_vuelta"] < prev:
            best_by_name[p["nombre"]] = float(p["mejor_vuelta"])
            save_top5()

    # records por pista + cat
    update_track_record_if_better(p)

    return {"status": "ok"}

@app.route("/data")
def data():
    """Para el front: 2 pilotos en vivo + Top 5 global persistente."""
    with lock:
        orden = _ordenar_para_tabla()
        en_vivo = []
        for p in orden[:2]:
            en_vivo.append({
                "nombre": p.get("nombre") or p["id"],
                "ultima": fmt_time(p.get("ultima_vuelta")),
                "mejor":  fmt_time(p.get("mejor_vuelta")),
            })
        en_pista = en_vivo[0] if en_vivo else None

        # Top5 global por nombre (persistente) o fallback en vivo
        if best_by_name:
            top_sorted = sorted(best_by_name.items(), key=lambda kv: kv[1])[:5]
            top5_out = [{"pos": i+1, "nombre": n, "mejor": fmt_time(s)} for i,(n,s) in enumerate(top_sorted)]
        else:
            live = [(v.get("nombre") or v["id"], v.get("mejor_vuelta")) for v in orden if v.get("mejor_vuelta") is not None]
            live = live[:5]
            top5_out = [{"pos": i+1, "nombre": n, "mejor": fmt_time(s)} for i,(n,s) in enumerate(live)]

    return jsonify({"en_vivo": en_vivo, "en_pista": en_pista, "top5": top5_out})

# ----- Endpoint de compatibilidad (para front) -----
@app.route("/state")
def state_compat():
    rows = []
    for idx, p in enumerate(_ordenar_para_tabla(), start=1):
        rows.append({
            "id": p["id"],
            "nombre": p.get("nombre") or p["id"],
            "simulador": p.get("simulador") or p.get("id"),
            "posicion": idx,
            "mejor_vuelta": fmt_time(p.get("mejor_vuelta")),
            "etapa": session_stage or "-",
            "pista": pretty_track(p.get("pista"), p.get("layout"), include_layout=False),
        })
    return jsonify(rows)

@app.route("/records/all")
def records_all():
    return jsonify(get_records_all_tracks())

@app.route("/track")
def track():
    return jsonify(pista_actual())

# --- Playlist de videos en orden ---
@app.route("/api/videos/list")
def api_videos_list():
    files = _video_files_sorted()
    if not files:
        return jsonify({"videos": [], "count": 0})
    urls = [url_for("static", filename=f"videos/{name}") for name in files]
    return jsonify({"videos": urls, "count": len(urls)})

@app.route("/reset", methods=["POST"])
def reset():
    pilotos.clear()
    return {"status": "ok", "msg": "reset (solo en vivo)"}

# ------------- run -------------
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5050, debug=False, use_reloader=False, threaded=True)
