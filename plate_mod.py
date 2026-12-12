
"""Inject plates.json into CPM1 account (sync, uses cpm1_core.nuker)."""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent
DEFAULT_PLATES = ROOT / "plates.json"


def normalize_plate(p: dict) -> dict:
    if not isinstance(p, dict):
        return {"plateId": 0, "frontCarId": 0, "rearCarId": 0, "vinyls": []}
    vinyls = []
    for v in p.get("vinyls") or []:
        if not isinstance(v, dict):
            continue
        vinyls.append({
            "vectors": v.get("vectors") or [],
            "v": v.get("v") or [],
            "floats": v.get("floats") or [],
            "text": str(v.get("text") or ""),
        })
    return {
        "plateId": int(p.get("plateId") or 0),
        "frontCarId": int(p.get("frontCarId") or 0),
        "rearCarId": int(p.get("rearCarId") or 0),
        "vinyls": vinyls,
    }


def load_plates(path: Path = None) -> Dict[str, Any]:
    path = path or DEFAULT_PLATES
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {"allPlates": [normalize_plate(p) for p in data]}
    if isinstance(data, dict) and "allPlates" in data:
        return {"allPlates": [normalize_plate(p) for p in data["allPlates"]]}
    return {"allPlates": []}


def inject_plates(email: str, password: str, merge: bool = True, plates_path: Path = None) -> Dict[str, Any]:
    from cpm1_core import nuker
    plates_data = load_plates(plates_path)
    incoming = plates_data.get("allPlates") or []
    if not incoming:
        return {"ok": False, "message": "No plates in plates.json"}
    lr = nuker.login(email, password)
    if not lr.get("ok"):
        return {"ok": False, "message": lr.get("message", "login failed")}
    uid = abs(hash(email + ":plates")) % (10**9)
    nuker.save_token(uid, lr["auth"], email, password, lr.get("refresh_token", ""), lr.get("firebase_uid", ""))
    if not nuker.load(uid, force=True):
        return {"ok": False, "message": "Could not load account"}
    record = nuker.get_record(uid, email) or {}
    current = record.get("platesData") if isinstance(record.get("platesData"), dict) else {"allPlates": []}
    if merge:
        by_id = {}
        for p in current.get("allPlates") or []:
            if isinstance(p, dict):
                by_id[int(p.get("plateId") or 0)] = normalize_plate(p)
        for p in incoming:
            by_id[int(p.get("plateId") or 0)] = p
        final = {"allPlates": list(by_id.values())}
    else:
        final = {"allPlates": incoming}
    res = nuker._modify(uid, {"platesData": final}, force_fields={"platesData"})
    if res.get("ok"):
        res["message"] = "OK — %d plate(s) injected" % len(incoming)
        res["injected"] = len(incoming)
        res["total_on_account"] = len(final["allPlates"])
    return res


# Plate Studio (owner test): image rectangles -> plates 1-6.
# First in-game test (2026-12-11) showed the image stretched ~1.45x too
# wide/tall, so the visible plate face is smaller than the editor
# coordinate range in plates.json: width 0.73, height 0.386, centered
# at x=0, y=-0.25. Shape 0 is the plain rectangle shape;
# vectors[5] is RGB color 0..1.
_PLATE_X0, _PLATE_W = -0.365, 0.73
_PLATE_Y0, _PLATE_H = -0.057, 0.386


def _rect_vinyl(index, rect, total=100, wide=False):
    """One colored rectangle tile, calibrated from Marco's test patterns.

    Calibration (2026-12-11): shape 0 is a rectangle; vectors[1] scale is
    ignored by the game for plate vinyls; vectors[4] controls size
    (width % of plate ~= 10 * v4.x, height % ~= 2.5 * v4.y).
    Positions: x -0.51..0.51 spans the plate width, y 0.02..-0.54 spans
    the plate height (top to bottom).
    """
    x, y, w, h, r, g, b = rect
    # Marco's grid test: image occupied middle ~74% of width on both
    # plate types, so x range is wider than first calibrated.
    # Square plates (1/3/5) showed full height; wide plates (2/4/6)
    # only showed the lower band, so compress y into that band there.
    cx = (x + w / 2.0 - 0.5) * 1.40
    if wide:
        cy = -0.26 - (y + h / 2.0) * 0.28
        v4y = max(0.05, h * 23.0)
    else:
        cy = 0.02 - (y + h / 2.0) * 0.56
        v4y = max(0.05, h * 40.0)
    return {
        "vectors": [
            {"x": cx, "y": cy, "z": -0.01 * (total - index)},
            {"x": 0.03, "y": 0.0035, "z": -0.03},
            {"x": 90.0, "y": 0.0, "z": 0.0},
            {"x": 0.0, "y": 0.0, "z": 0.0},
            {"x": max(0.05, w * 13.5), "y": v4y, "z": 1.0},
            {"x": r / 255.0, "y": g / 255.0, "z": b / 255.0},
        ],
        "v": [],
        "floats": [float(index), 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 13.0, -12.3],
        "text": "",
    }


def plate_studio(email, password, rects, backup_callback=None):
    """Replace plates 1-6 with the same image rectangles on each plate.

    rects: list of [x, y, w, h, r, g, b] with x/y/w/h normalized 0..1
    and r/g/b 0..255. Max 100 rectangles (one plate's vinyl limit).
    backup_callback(current_plates_data) runs before anything is replaced;
    if it raises, nothing is changed.
    """
    clean = []
    for rect in rects or []:
        if not isinstance(rect, (list, tuple)) or len(rect) != 7:
            return {"ok": False, "message": "Bad plate image data"}
        try:
            x, y, w, h = (float(rect[0]), float(rect[1]), float(rect[2]), float(rect[3]))
            r, g, b = (int(rect[4]), int(rect[5]), int(rect[6]))
        except Exception:
            return {"ok": False, "message": "Bad plate image data"}
        if not (0 <= x <= 1 and 0 <= y <= 1 and 0 < w <= 1 and 0 < h <= 1):
            return {"ok": False, "message": "Plate image out of bounds"}
        if not (0 <= r <= 255 and 0 <= g <= 255 and 0 <= b <= 255):
            return {"ok": False, "message": "Plate image color out of bounds"}
        clean.append([x, y, w, h, r, g, b])
    if not clean:
        return {"ok": False, "message": "No plate image pieces"}
    if len(clean) > 100:
        return {"ok": False, "message": "Plate image has too many pieces (%d/100)" % len(clean)}

    from cpm1_core import nuker
    lr = nuker.login(email, password)
    if not lr.get("ok"):
        return {"ok": False, "message": lr.get("message", "login failed")}
    uid = abs(hash(email + ":plates")) % (10**9)
    nuker.save_token(uid, lr["auth"], email, password, lr.get("refresh_token", ""), lr.get("firebase_uid", ""))
    if not nuker.load(uid, force=True):
        return {"ok": False, "message": "Could not load account"}
    record = nuker.get_record(uid, email) or {}
    current = record.get("platesData") if isinstance(record.get("platesData"), dict) else {"allPlates": []}
    if backup_callback is not None:
        try:
            backup_callback(current)
        except Exception as exc:
            return {"ok": False, "message": "Plate backup failed, nothing changed: %s" % exc}

    by_id = {}
    for p in current.get("allPlates") or []:
        if isinstance(p, dict):
            by_id[int(p.get("plateId") or 0)] = normalize_plate(p)
    for plate_id in range(1, 7):
        vinyls = [_rect_vinyl(i, rect, len(clean), wide=(plate_id % 2 == 0))
                  for i, rect in enumerate(clean)]
        old = by_id.get(plate_id) or {}
        by_id[plate_id] = {
            "plateId": plate_id,
            "frontCarId": int(old.get("frontCarId") or 0),
            "rearCarId": int(old.get("rearCarId") or 0),
            "vinyls": vinyls,
        }
    final = {"allPlates": [by_id[k] for k in sorted(by_id)]}
    res = nuker._modify(uid, {"platesData": final}, force_fields={"platesData"})
    if not res.get("ok"):
        return {"ok": False, "message": res.get("message") or "Plate save failed"}

    # Reload-check: plates 1-6 must come back with the pieces we sent.
    verified = 0
    try:
        if nuker.load(uid, force=True):
            record2 = nuker.get_record(uid, email) or {}
            saved = record2.get("platesData") if isinstance(record2.get("platesData"), dict) else {}
            for p in saved.get("allPlates") or []:
                if isinstance(p, dict) and 1 <= int(p.get("plateId") or 0) <= 6:
                    if len(p.get("vinyls") or []) == len(clean):
                        verified += 1
    except Exception:
        verified = 0
    if verified == 6:
        return {"ok": True, "message": "Plate Studio: image saved to plates 1-6 (%d pieces each, reload verified). Check your plates in game." % len(clean), "pieces": len(clean), "verified": verified}
    return {"ok": False, "message": "Plate Studio save was accepted but reload check only saw %d/6 plates with %d pieces. Check plates in game before retrying." % (verified, len(clean)), "pieces": len(clean), "verified": verified}


def plate_test_pattern(email, password, backup_callback=None):
    """Owner calibration v2: what controls piece size?

    Columns are red/green/blue/yellow at x=-0.36/-0.12/0.12/0.36.
    Rows y=-0.05/-0.18/-0.31/-0.44.
    Plate 1: shape0 rectangle, scale rows 0.05/0.1/0.2/0.4, v4=(5,5)
    Plate 2: shape89 circle, scale rows, v4=(5,5)
    Plate 3: shape0 rectangle, v4 rows (1,1)/(2,2)/(5,5)/(10,10)
    Plate 4: shape89 circle, v4 rows
    Plate 5: shape95 triangle, scale rows
    Plate 6: shape95 triangle, v4 rows
    """
    from cpm1_core import nuker
    lr = nuker.login(email, password)
    if not lr.get("ok"):
        return {"ok": False, "message": lr.get("message", "login failed")}
    uid = abs(hash(email + ":plates")) % (10**9)
    nuker.save_token(uid, lr["auth"], email, password, lr.get("refresh_token", ""), lr.get("firebase_uid", ""))
    if not nuker.load(uid, force=True):
        return {"ok": False, "message": "Could not load account"}
    record = nuker.get_record(uid, email) or {}
    current = record.get("platesData") if isinstance(record.get("platesData"), dict) else {"allPlates": []}
    if backup_callback is not None:
        try:
            backup_callback(current)
        except Exception as exc:
            return {"ok": False, "message": "Plate backup failed, nothing changed: %s" % exc}
    by_id = {}
    for p in current.get("allPlates") or []:
        if isinstance(p, dict):
            by_id[int(p.get("plateId") or 0)] = normalize_plate(p)
    colors = [(1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 0)]
    # (shape, mode) mode: 'scale' rows vary vectors[1], 'v4' rows vary vectors[4]
    plates_spec = [(0, "scale"), (89, "scale"), (0, "v4"), (89, "v4"), (95, "scale"), (95, "v4")]
    for plate_id, (shape, mode) in enumerate(plates_spec, 1):
        vinyls = []
        index = 0
        for row in range(4):
            if mode == "scale":
                scale = [0.05, 0.1, 0.2, 0.4][row]
                v4 = (5.0, 5.0)
            else:
                scale = 0.03
                v4 = [(1.0, 1.0), (2.0, 2.0), (5.0, 5.0), (10.0, 10.0)][row]
            for col, color in enumerate(colors):
                vinyls.append({
                    "vectors": [
                        {"x": -0.36 + col * 0.24, "y": -0.05 - row * 0.13, "z": -0.01 * (16 - index)},
                        {"x": scale, "y": 0.0035, "z": -scale},
                        {"x": 90.0, "y": 0.0, "z": 0.0},
                        {"x": 0.0, "y": 0.0, "z": 0.0},
                        {"x": v4[0], "y": v4[1], "z": 1.0},
                        {"x": float(color[0]), "y": float(color[1]), "z": float(color[2])},
                    ],
                    "v": [],
                    "floats": [float(index), 0.0, 0.0, 0.0, float(shape), 0.0, 0.0, 1.0, 13.0, -12.3],
                    "text": "",
                })
                index += 1
        old = by_id.get(plate_id) or {}
        by_id[plate_id] = {
            "plateId": plate_id,
            "frontCarId": int(old.get("frontCarId") or 0),
            "rearCarId": int(old.get("rearCarId") or 0),
            "vinyls": vinyls,
        }
    final = {"allPlates": [by_id[k] for k in sorted(by_id)]}
    res = nuker._modify(uid, {"platesData": final}, force_fields={"platesData"})
    if not res.get("ok"):
        return {"ok": False, "message": res.get("message") or "Plate test save failed"}
    return {"ok": True, "message": "Plate test pattern v2 saved to plates 1-6. Screenshot each plate in game."}
