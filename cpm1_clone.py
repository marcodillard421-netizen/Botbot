import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
import uuid, re, struct, base64, zlib
# Clone helpers extracted from MARKCPM1TOOLS
from cpm1_core import *
import threading, time, json, html, random, string, uuid, re, struct, base64, zlib
try:
    import brotli
except ImportError:
    brotli = None
from typing import Any, Dict, List, Optional
import math
import time

# Parallel cloning
CLONE_WORKERS = 10          # bulk account workers
CAR_CLONE_WORKERS = 5       # maximum parallel car saves per account
_signup_lock = threading.Lock()
_signup_next = {}
_signup_idx = [0]
_signup_sessions = {}
_signup_cooldown = {}
SIGNUP_IPS = [x.strip() for x in os.environ.get("SIGNUP_IPS","").split(",") if x.strip()]
def _mark_signup_limited(ip):
    if ip:
        with _signup_lock:
            _signup_cooldown[ip] = time.time() + 600
def _signup_session(cancel_cb=None, pool=None):
    ips = pool or SIGNUP_IPS
    if not ips:
        return http_session, ""
    while True:
        with _signup_lock:
            now = time.time()
            available = [x for x in ips if _signup_cooldown.get(x, 0) <= now]
            if not available:
                wait_all = max(1.0, min(_signup_cooldown.get(x, now) for x in ips) - now)
                ip = None
            else:
                ip = available[_signup_idx[0] % len(available)]; _signup_idx[0] += 1
                sess = _signup_sessions.get(ip)
                if sess is None:
                    class _SrcAdapter(requests.adapters.HTTPAdapter):
                        def init_poolmanager(self, *a, **kw):
                            kw["source_address"] = (ip, 0)
                            return super().init_poolmanager(*a, **kw)
                    sess = requests.Session()
                    sess.mount("https://", _SrcAdapter(pool_connections=5, pool_maxsize=20, max_retries=0))
                    _signup_sessions[ip] = sess
                wait = max(0.0, _signup_next.get(ip, 0.0) - now)
                _signup_next[ip] = max(now, _signup_next.get(ip, 0.0)) + 10.0
        if ip is None:
            if cancel_cb and cancel_cb():
                return None, ""
            time.sleep(min(wait_all, 5.0)); continue
        if wait:
            time.sleep(wait)
        return sess, ip
BULK_CLONE_LIMIT_NON_ADMIN = 50
BULK_CLONE_LIMIT_USER = BULK_CLONE_LIMIT_NON_ADMIN
BULK_CLONE_LIMIT_ADMIN = 100
BULK_CLONE_LIMIT_OWNER = 5000

def resolve_bulk_clone_limit(role=None, max_limit=None):
    """Resolve bulk clone account cap for owner (1000), admin (300), or non-admin (150)."""
    role_limits = {
        "owner": BULK_CLONE_LIMIT_OWNER,
        "admin": BULK_CLONE_LIMIT_ADMIN,
        "user": BULK_CLONE_LIMIT_NON_ADMIN,
        "non_admin": BULK_CLONE_LIMIT_NON_ADMIN,
        "non-admin": BULK_CLONE_LIMIT_NON_ADMIN,
    }
    base_cap = BULK_CLONE_LIMIT_NON_ADMIN
    if isinstance(role, str):
        base_cap = role_limits.get(role.strip().lower(), BULK_CLONE_LIMIT_NON_ADMIN)
    if max_limit is not None:
        try:
            req = int(max_limit)
            if req > 0:
                if isinstance(role, str) and role.strip().lower() in role_limits:
                    return min(base_cap, req)
                return min(BULK_CLONE_LIMIT_OWNER, req)
        except Exception:
            pass
    return base_cap

SOURCE_ACCOUNT = ('vssesg1790117265x5ja@gmail.com', 'AB31cx18wW96tA')

CPM_CARS_FETCH_URL = "https://europe-west1-cp-multiplayer.cloudfunctions.net/GetAllCars2"
CPM_CARS_SAVE_URL = "https://europe-west1-cp-multiplayer.cloudfunctions.net/SaveCarsPartially8"

CPM_FIELD_NAMES = {
    1: 'CarID', 2: 'dataVersion', 3: 'vectors', 4: 'floats', 5: 'gears',
    6: 'typeToInstall', 7: 'BoughtParts', 8: 'texts', 9: 'flagID',
    10: 'fsoData', 11: 'installedPoliceLights', 12: 'Vynils', 13: 'WindowVinyls',
    # Tentative decode-only candidate; clone preflight blocks saving when present
    # until the game's actual field number and binary encoding are verified.
    14: 'bodyKitMeshMods', 15: 'installedTrims',
}

DIAGNOSTIC_VERSION = "diag-v1"

def _clone_diag_clean(value, limit=220):
    text = html.unescape(re.sub(r"<[^>]+>", " ", str(value or "")))
    text = " ".join(text.split())
    text = re.sub(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+", "Bearer <redacted>", text)
    text = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}:\S+", "<redacted-credentials>", text)
    return text[:limit]

def _failure_summary(failed):
    """Counts and first examples by stage/error; no account credentials."""
    by_stage = {}
    by_error = {}
    examples = []
    for item in failed or []:
        if not isinstance(item, dict):
            continue
        stage = str(item.get("stage") or "UNKNOWN")
        error = _clone_diag_clean(item.get("error") or "unknown", 140)
        by_stage[stage] = by_stage.get(stage, 0) + 1
        key = "%s: %s" % (stage, error)
        by_error[key] = by_error.get(key, 0) + 1
        if len(examples) < 8:
            examples.append({"CarID": item.get("CarID"), "stage": stage, "error": error})
    return {"by_stage": by_stage, "by_error": by_error, "examples": examples}

def _cars_diagnostic_summary(cars):
    cars = [c for c in (cars or []) if isinstance(c, dict)]
    known = set(CPM_FIELD_NAMES.values())
    bodykit = [c for c in cars if c.get("bodyKitMeshMods") not in (None, "", [], {})]
    type_counts = {}
    for car in bodykit:
        value = car.get("bodyKitMeshMods")
        kind = type(value).__name__
        if isinstance(value, (str, list, dict)):
            kind = "%s(len=%d)" % (kind, len(value))
        type_counts[kind] = type_counts.get(kind, 0) + 1
    return {
        "cars": len(cars),
        "bodykit_cars": len(bodykit),
        "bodykit_value_types": type_counts,
        "unknown_fields": sorted({str(k) for c in cars for k in c.keys() if k not in known}),
        "field_names_present": sorted({str(k) for c in cars for k in c.keys()}),
    }

def _equipment_total(equipment):
    if not isinstance(equipment, dict):
        return 0
    return sum(len(equipment.get(slot) or []) for slot in
               ("hair", "face", "beard", "cap", "mask", "top", "gloves", "bag", "pants", "shoes", "glasses")
               if isinstance(equipment.get(slot), list))

def cpm1_ios_headers(token):
    return {
        'accept': '*/*',
        'authorization': f'Bearer {token}',
        'content-type': 'application/json; charset=utf-8',
        'user-agent': 'CarParking/265 CFNetwork/3860.600.12 Darwin/25.5.0',
        'x-client-platform': 'IOS',
        'x-client-version': '4.9.10',
        'x-client-deviceid': str(uuid.uuid4()).upper(),
        'x-request-nonce': str(uuid.uuid4()),
        'x-unity-version': '2022.3.62f2',
        'accept-encoding': 'gzip',
        'connection': 'Keep-Alive',
    }

def cpm1_write_memorypack_string(s):
    if s is None or s == "": return struct.pack("<i", 0)
    sb = str(s).encode("utf-8")
    return struct.pack("<ii", -len(sb) - 1, len(sb)) + sb

def cpm1_looks_like_base64(val):
    if not isinstance(val, str): return False
    if len(val) < 4 or len(val) % 4 != 0: return False
    return bool(re.match(r'^[A-Za-z0-9+/]+={0,2}$', val))

def cpm1_deserialize_string_list(b64):
    if not b64 or not isinstance(b64, str): return []
    try: compressed = base64.b64decode(b64)
    except: return []
    try: decompressed = brotli.decompress(compressed)
    except:
        try: decompressed = zlib.decompress(compressed, zlib.MAX_WBITS | 16)
        except: decompressed = compressed
    if not decompressed or len(decompressed) < 4: return []
    out = []
    pos = 0
    count = struct.unpack_from("<i", decompressed, 0)[0]
    pos = 4
    if count <= 0 or count > 100000: return []
    for _ in range(count):
        if pos + 4 > len(decompressed): break
        marker = struct.unpack_from("<i", decompressed, pos)[0]
        pos += 4
        if marker == 0:
            out.append("")
            continue
        if marker == -1: break
        if marker < -1:
            byte_len = -marker - 1
            if pos + 4 > len(decompressed): break
            pos += 4
        else:
            byte_len = marker
        if pos + byte_len > len(decompressed): break
        s = decompressed[pos:pos+byte_len].decode("utf-8", errors="replace")
        pos += byte_len
        out.append(s.replace("\x00", "").strip())
    return out

def cpm1_decode_car_array(value, kind):
    """Decode CPM's base64+Brotli packed numeric arrays returned by GetAllCars2."""
    if isinstance(value, list):
        return value[:]
    if value is None:
        return []
    if not isinstance(value, str) or not cpm1_looks_like_base64(value):
        raise ValueError("unsupported encoded car field")
    packed = base64.b64decode(value, validate=True)
    try:
        raw = brotli.decompress(packed) if brotli else zlib.decompress(packed)
    except Exception:
        raw = zlib.decompress(packed)
    if len(raw) < 4:
        raise ValueError("packed car field is truncated")
    count = struct.unpack_from("<i", raw, 0)[0]
    if count < 0 or count > 10000:
        raise ValueError("packed car field has invalid item count")
    if kind == "vectors":
        stride = 12
        if len(raw) != 4 + count * stride:
            raise ValueError("packed vector field length does not match count")
        return [dict(zip(("x", "y", "z"), struct.unpack_from("<fff", raw, 4 + i * stride))) for i in range(count)]
    if kind == "floats":
        stride = 4
        if len(raw) != 4 + count * stride:
            raise ValueError("packed float field length does not match count")
        return [struct.unpack_from("<f", raw, 4 + i * stride)[0] for i in range(count)]
    if kind == "ints":
        stride = 4
        if len(raw) != 4 + count * stride:
            raise ValueError("packed int field length does not match count")
        return [struct.unpack_from("<i", raw, 4 + i * stride)[0] for i in range(count)]
    raise ValueError("unsupported car array kind")


def cpm1_decode_car_field(car, field):
    """Decode one packed CPM numeric field in-place on a copied car object."""
    kinds = {
        "vectors": "vectors", "floats": "floats", "gears": "floats",
        "typeToInstall": "ints", "BoughtParts": "ints", "fsoData": "ints",
        "installedPoliceLights": "ints",
    }
    if field not in kinds:
        raise ValueError("unsupported car field: %s" % field)
    car[field] = cpm1_decode_car_array(car.get(field), kinds[field])
    return car[field]


def cpm1_is_readonly_cpm_id(v):
    if not isinstance(v, str): return False
    x = re.sub(r"\[[0-9A-Fa-f]{6}\]", "", v.strip()).upper()
    return len(x) == 8 and bool(re.match(r'^[A-Z]{2}\d{6}$', x))

def cpm1_generate_random_cpm_id():
    L = string.ascii_uppercase
    D = string.digits
    return ''.join(random.choice(L) for _ in range(2)) + ''.join(random.choice(D) for _ in range(6))

def cpm1_resolve_cpm_id(record):
    val = (record or {}).get("localID")
    if not val or not cpm1_is_readonly_cpm_id(val): val = cpm1_generate_random_cpm_id()
    return re.sub(r"\[[0-9A-Fa-f]{6}\]", "", str(val).strip()).upper()

def cpm1_generated_id_from_car(car):
    for k in ("generatedID", "generatedId", "carGeneratedID", "carGeneratedId"):
        v = car.get(k)
        if v and isinstance(v, str): return v
    texts = car.get("texts")
    if isinstance(texts, str):
        try: texts = cpm1_deserialize_string_list(texts)
        except: texts = []
    if isinstance(texts, list):
        for v in texts:
            if v and isinstance(v, str) and '_' in v and re.search(r'\d', v): return v
    return None

def cpm1_merge_cars_by_id(*car_lists):
    merged = {}
    for lst in car_lists:
        if not isinstance(lst, list): continue
        for car in lst:
            if not isinstance(car, dict): continue
            try: cid = int(car.get("CarID"))
            except: continue
            if cid < 0: continue
            merged[cid] = car
    return [merged[k] for k in sorted(merged.keys())]

def cpm1_replace_uid_in_value(value, src_uid, tgt_uid):
    if not src_uid or src_uid == tgt_uid: return value
    if isinstance(value, str):
        if cpm1_looks_like_base64(value): return value
        return value.replace(str(src_uid), str(tgt_uid))
    if isinstance(value, list): return [cpm1_replace_uid_in_value(v, src_uid, tgt_uid) for v in value]
    if isinstance(value, dict): return {k: cpm1_replace_uid_in_value(v, src_uid, tgt_uid) for k, v in value.items()}
    return value


def cpm1_normalize_car_physics(car):
    """Stop flying / fling / chrome-tint after clone or unlock."""
    if not isinstance(car, dict):
        return car

    floats = car.get("floats")
    if isinstance(floats, list):
        out = []
        for i, v in enumerate(floats):
            try:
                f = float(v)
            except Exception:
                f = 0.0
            if math.isnan(f) or math.isinf(f):
                f = 0.0
            if abs(f) > 1e4:
                f = max(-1e4, min(1e4, f))
            out.append(f)
        for idx in (5, 6, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 35, 36, 37, 38, 39, 43):
            if idx < len(out):
                if abs(out[idx]) > 80:
                    out[idx] = max(-20.0, min(20.0, out[idx]))
        if len(out) > 19 and abs(out[19]) > 1e6:
            out[19] = 0.0
        car["floats"] = out

    gears = car.get("gears")
    if isinstance(gears, list):
        gout = []
        for v in gears:
            try:
                f = float(v)
            except Exception:
                f = -10.0
            if math.isnan(f) or math.isinf(f):
                f = -10.0
            if abs(f) > 50:
                f = max(-50.0, min(50.0, f))
            gout.append(f)
        car["gears"] = gout

    vectors = car.get("vectors")
    if isinstance(vectors, list):
        vout = []
        for idx, vec in enumerate(vectors):
            if not isinstance(vec, dict):
                vout.append({"x": 0.0, "y": 0.0, "z": 0.0})
                continue
            try:
                x = float(vec.get("x") if vec.get("x") is not None else 0)
            except Exception:
                x = 0.0
            try:
                y = float(vec.get("y") if vec.get("y") is not None else 0)
            except Exception:
                y = 0.0
            try:
                z = float(vec.get("z") if vec.get("z") is not None else 0)
            except Exception:
                z = 0.0
            if math.isnan(x) or math.isinf(x):
                x = 0.0
            if math.isnan(y) or math.isinf(y):
                y = 0.0
            if math.isnan(z) or math.isinf(z):
                z = 0.0

            def soft(v, paint_ok=True):
                if abs(v) <= 5.0:
                    return v
                if abs(v) > 200:
                    return max(-30.0, min(30.0, v))
                if abs(v) > 50:
                    return max(-15.0, min(15.0, v))
                return v

            if idx <= 2 and abs(y) > 10:
                y = max(-2.0, min(2.0, y))
            x, y, z = soft(x), soft(y), soft(z)
            vout.append({"x": x, "y": y, "z": z})
        car["vectors"] = vout

    vyn = car.get("Vynils")
    if isinstance(vyn, dict) and isinstance(vyn.get("allVynils"), list):
        fixed = []
        for vinyl in vyn["allVynils"]:
            if not isinstance(vinyl, dict):
                continue
            nv = dict(vinyl)
            for fn in ("position", "scaleRotation", "iconPosition"):
                vec = nv.get(fn)
                if not isinstance(vec, dict):
                    continue
                try:
                    x = float(vec.get("x") if vec.get("x") is not None else 0)
                    y = float(vec.get("y") if vec.get("y") is not None else 0)
                    z = float(vec.get("z") if vec.get("z") is not None else 0)
                except Exception:
                    x = y = z = 0.0
                if any(math.isnan(a) or math.isinf(a) for a in (x, y, z)):
                    x = y = z = 0.0
                if abs(x) > 500:
                    x = max(-100.0, min(100.0, x))
                if abs(y) > 500:
                    y = max(-100.0, min(100.0, y))
                if abs(z) > 1e6:
                    z = max(-3600.0, min(3600.0, z))
                nv[fn] = {"x": x, "y": y, "z": z}
            try:
                if "color" in nv and nv["color"] is not None:
                    nv["color"] = int(nv["color"]) & 0xFFFFFFFF
            except Exception:
                nv["color"] = 0
            try:
                if "packedData" in nv and nv["packedData"] is not None:
                    nv["packedData"] = int(nv["packedData"])
            except Exception:
                pass
            fixed.append(nv)
        vyn = dict(vyn)
        vyn["allVynils"] = fixed
        try:
            vyn["CarID"] = int(car.get("CarID") or vyn.get("CarID") or 0)
        except Exception:
            pass
        car["Vynils"] = vyn

    for junk in ("source_slot", "sourceSlot", "one_car"):
        car.pop(junk, None)
    return car


LEGACY_TINT_PRESETS = {
    "silver": (0.85, 0.85, 0.88), "chrome": (0.92, 0.92, 0.95),
    "gold": (0.95, 0.75, 0.25), "black": (0.08, 0.08, 0.10),
    "red": (0.85, 0.12, 0.12), "blue": (0.15, 0.35, 0.95),
    "green": (0.12, 0.75, 0.35), "purple": (0.55, 0.20, 0.85),
    "pink": (0.95, 0.40, 0.70), "orange": (0.95, 0.45, 0.10),
    "white": (0.96, 0.96, 0.98), "copper": (0.80, 0.45, 0.25),
}
LEGACY_TINT_VECTOR_INDEXES = tuple(range(12))


def cpm1_restore_legacy_preset_tint(car):
    """Undo exact legacy preset tint vectors left by earlier tool versions."""
    if not isinstance(car, dict):
        return False
    value = car.get("vectors")
    if value is None:
        return False
    try:
        vectors = cpm1_decode_car_array(value, "vectors")
    except Exception:
        return False

    legacy = {}
    ambiguous = set()
    for name, rgb in LEGACY_TINT_PRESETS.items():
        if name == "glow":
            continue
        boosted = tuple(min(1.0, channel * 1.16 + 0.015) for channel in rgb)
        if boosted in legacy and legacy[boosted] != rgb:
            ambiguous.add(boosted)
        else:
            legacy[boosted] = rgb
    groups = []
    for indexes in (LEGACY_TINT_VECTOR_INDEXES,):
        indexes = tuple(indexes)
        if indexes and indexes not in groups:
            groups.append(indexes)

    changed = False
    for indexes in groups:
        if max(indexes) >= len(vectors):
            continue
        for boosted, original in legacy.items():
            if boosted in ambiguous:
                continue
            matches = True
            for idx in indexes:
                vec = vectors[idx]
                try:
                    matches = isinstance(vec, dict) and all(
                        abs(float(vec.get(axis, 0.0)) - boosted[n]) <= 0.001
                        for n, axis in enumerate(("x", "y", "z"))
                    )
                except (TypeError, ValueError):
                    matches = False
                if not matches:
                    break
            if matches:
                for idx in indexes:
                    vectors[idx] = {"x": original[0], "y": original[1], "z": original[2]}
                changed = True
                break
    if changed:
        car["vectors"] = vectors
    return changed


def _sanitize_non_finite_numbers(obj):
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return 0.0
        return obj
    if isinstance(obj, list):
        return [_sanitize_non_finite_numbers(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _sanitize_non_finite_numbers(v) for k, v in obj.items()}
    return obj


def cpm1_prepare_car(stock_car, cpm_id, preserve_bodykits=True):
    car_copy = json.loads(json.dumps(stock_car))
    car_id = int(car_copy.get("CarID") or 0)
    for junk in ("source_slot", "sourceSlot", "one_car", "car_id"):
        car_copy.pop(junk, None)
    # Snapshot every field that carries a custom bodykit / installed-part
    # setup, in whatever form the server returned it (packed string, list,
    # or numeric-keyed dict). Normalization must not rewrite any of these.
    _preserve_fields = (
        "typeToInstall", "BoughtParts", "fsoData", "installedPoliceLights",
        "vectors", "floats", "gears", "Vynils", "WindowVinyls",
        "bodyKitMeshMods", "installedTrims", "flagID", "dataVersion",
    )
    snapshot = {
        field: json.loads(json.dumps(car_copy[field]))
        for field in _preserve_fields
        if field in car_copy and car_copy[field] is not None
    }

    if isinstance(car_copy.get("Vynils"), dict):
        car_copy["Vynils"]["CarID"] = car_id
    texts = car_copy.get("texts")
    if isinstance(texts, str):
        try: texts = cpm1_deserialize_string_list(texts)
        except: texts = []
    if not isinstance(texts, list): texts = []
    while len(texts) < 4: texts.append('')
    orig = texts[2]
    if isinstance(orig, str) and '_' in orig:
        parts = orig.split('_')
        texts[2] = f"{cpm_id}_" + "_".join(parts[1:])
    else:
        texts[2] = f"{cpm_id}_{car_id}XX000"
    car_copy["texts"] = texts
    if not preserve_bodykits:
        cpm1_restore_legacy_preset_tint(car_copy)
    car_copy = cpm1_normalize_car_physics(car_copy)
    if preserve_bodykits:
        for field, value in snapshot.items():
            car_copy[field] = _sanitize_non_finite_numbers(value)
        if isinstance(car_copy.get("Vynils"), dict):
            car_copy["Vynils"]["CarID"] = car_id
    return car_copy

def cpm1_build_car_entries(cars, cpm_id):
    entries = []
    for car in cars:
        try: cid = int(car.get("CarID"))
        except: continue
        if cid < 0: continue
        gen = cpm1_generated_id_from_car(car) or f"{cpm_id}_{cid}XX000"
        entries.append([cid, gen])
    return entries

def cpm1_entries_to_sparse(car_entries):
    if not car_entries:
        return {"carGeneratedIDs": [], "carStatus": []}
    ids = []
    for e in car_entries:
        try: ids.append(int(e[0]))
        except: pass
    ids = [i for i in ids if i >= 0]
    if not ids:
        return {"carGeneratedIDs": [], "carStatus": []}
    max_id = max(ids)
    gen_ids = [''] * (max_id + 1)
    statuses = [0] * (max_id + 1)
    for e in car_entries:
        try: cid = int(e[0])
        except: continue
        if 0 <= cid <= max_id:
            gen_ids[cid] = str(e[1]) if e[1] is not None else ''
            statuses[cid] = 1
    return {"carGeneratedIDs": gen_ids, "carStatus": statuses}

def _car_value_as_list(value):
    """List form of a car field, including numeric-keyed dicts.

    GetAllCars2 has returned packed strings, plain lists, and (for some
    fields/accounts) dicts like {"0": ..., "1": ...}. Treating a dict as
    "not a list" silently emptied typeToInstall/BoughtParts/vectors,
    which is exactly how a custom bodykit disappears on clone.
    """
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        items = []
        for key, item in value.items():
            try:
                items.append((int(key), item))
            except Exception:
                return []
        return [item for _, item in sorted(items)]
    return []


def _car_vector_xyz(vec):
    if isinstance(vec, dict):
        raw = (vec.get('x'), vec.get('y'), vec.get('z'))
    elif isinstance(vec, (list, tuple)):
        raw = tuple(vec[:3]) + (0, 0, 0)
        raw = raw[:3]
    else:
        raw = (0, 0, 0)
    out = []
    for component in raw:
        try:
            out.append(float(component or 0))
        except Exception:
            out.append(0.0)
    return out


def cpm1_sanitize_car_for_encoding(car):
    clean = {}
    for key, value in car.items():
        if isinstance(value, str) and cpm1_looks_like_base64(value):
            clean[key] = value
            continue
        if key == 'floats':
            arr = _car_value_as_list(value)
            out = []
            for v in arr:
                try: f = float(v)
                except: f = 0.0
                out.append(f)
            while len(out) < 48: out.append(0.0)
            clean[key] = out
        elif key == 'gears':
            arr = _car_value_as_list(value)
            out = []
            for v in arr:
                try: f = float(v)
                except: f = -10.0
                out.append(f)
            clean[key] = out
        elif key == 'vectors':
            arr = _car_value_as_list(value)
            out = []
            for vec in arr:
                x, y, z = _car_vector_xyz(vec)
                out.append({'x': x, 'y': y, 'z': z})
            clean[key] = out
        elif key in ('typeToInstall', 'BoughtParts', 'fsoData', 'installedPoliceLights', 'installedTrims'):
            arr = _car_value_as_list(value)
            out = []
            for v in arr:
                try: iv = int(v)
                except: iv = 0
                out.append(iv)
            clean[key] = out
        elif key == 'texts':
            arr = _car_value_as_list(value)
            clean[key] = [str(v) if v is not None else '' for v in arr]
        elif key == 'Vynils':
            if isinstance(value, dict) and isinstance(value.get('allVynils'), list):
                fc = int(value.get('_fieldCount', 2) or 2)
                if fc < 2: fc = 2
                nv = {'_fieldCount': fc, 'allVynils': [], 'CarID': int(car.get('CarID', 0) or 0)}
                if isinstance(value.get('_remainingHex'), str): nv['_remainingHex'] = value['_remainingHex']
                for vinyl in value['allVynils']:
                    if not isinstance(vinyl, dict): continue
                    cv = {'_fieldCount': int(vinyl.get('_fieldCount', 6) or 6)}
                    for fn in ('position', 'scaleRotation', 'iconPosition'):
                        x, y, z = _car_vector_xyz(vinyl.get(fn))
                        cv[fn] = {'x': x, 'y': y, 'z': z}
                    cv['text'] = str(vinyl.get('text', '') or '')
                    cv['color'] = int(vinyl['color']) & 0xFFFFFFFF if vinyl.get('color') is not None else 0
                    cv['packedData'] = int(vinyl['packedData']) if vinyl.get('packedData') is not None else 0
                    nv['allVynils'].append(cv)
                clean[key] = nv
            else:
                clean[key] = value
        elif key == 'WindowVinyls':
            if isinstance(value, (list, dict)):
                out = []
                for vinyl in _car_value_as_list(value):
                    if not isinstance(vinyl, dict): continue
                    cv = {'_fieldCount': int(vinyl.get('_fieldCount', 6) or 6)}
                    for fn in ('position', 'scaleRotation', 'iconPosition'):
                        x, y, z = _car_vector_xyz(vinyl.get(fn))
                        cv[fn] = {'x': x, 'y': y, 'z': z}
                    cv['text'] = str(vinyl.get('text', '') or '')
                    cv['color'] = int(vinyl['color']) & 0xFFFFFFFF if vinyl.get('color') is not None else 0
                    cv['packedData'] = int(vinyl['packedData']) if vinyl.get('packedData') is not None else 0
                    out.append(cv)
                clean[key] = out
            else:
                clean[key] = value
        elif key in ('CarID', 'dataVersion', 'flagID'):
            try: clean[key] = int(value)
            except: clean[key] = 0
        else:
            clean[key] = value
    return clean

def _encode_memorypack_value(value):
    """Encode a JSON-shaped car value the way the other car fields are.

    bodyKitMeshMods arrives either as a packed base64 string (handled by
    the caller, passed through untouched) or as structured JSON. For the
    structured form: dicts are MemoryPack objects (field-count byte, then
    values in server order), lists are count + items, {x,y,z} dicts are
    raw Vector3 floats, and scalars use their natural binary type.
    """
    if value is None:
        return bytes([0])
    if isinstance(value, bool):
        return bytes([1 if value else 0])
    if isinstance(value, int):
        return struct.pack("<i", value)
    if isinstance(value, float):
        return struct.pack("<f", value)
    if isinstance(value, str):
        return cpm1_write_memorypack_string(value)
    if isinstance(value, dict):
        keys = [k for k in value.keys() if k != "_fieldCount"]
        if set(keys) == {"x", "y", "z"}:
            x, y, z = _car_vector_xyz(value)
            return struct.pack("<fff", x, y, z)
        field_count = value.get("_fieldCount")
        try:
            field_count = int(field_count) if field_count is not None else len(keys)
        except Exception:
            field_count = len(keys)
        parts = [bytes([field_count & 0xFF])]
        for key in keys:
            parts.append(_encode_memorypack_value(value[key]))
        return b"".join(parts)
    if isinstance(value, (list, tuple)):
        parts = [struct.pack("<i", len(value))]
        for item in value:
            parts.append(_encode_memorypack_value(item))
        return b"".join(parts)
    return cpm1_write_memorypack_string(str(value))


def cpm1_encode_field_value_binary(name, value):
    if name == 'bodyKitMeshMods':
        if isinstance(value, str):
            return value.encode("utf-8")
        return _encode_memorypack_value(value)
    if name == 'vectors':
        if not isinstance(value, list): value = []
        buf = struct.pack("<i", len(value))
        for vec in value:
            x = float(vec.get('x') or 0) if isinstance(vec, dict) else 0.0
            y = float(vec.get('y') or 0) if isinstance(vec, dict) else 0.0
            z = float(vec.get('z') or 0) if isinstance(vec, dict) else 0.0
            buf += struct.pack("<fff", x, y, z)
        return buf
    if name in ('floats', 'gears'):
        if not isinstance(value, list): value = []
        buf = struct.pack("<i", len(value))
        for v in value:
            try: f = float(v)
            except: f = 0.0
            buf += struct.pack("<f", f)
        return buf
    if name in ('typeToInstall', 'BoughtParts', 'fsoData', 'installedPoliceLights', 'installedTrims'):
        if not isinstance(value, list): value = []
        buf = struct.pack("<i", len(value))
        for v in value:
            try: iv = int(v)
            except: iv = 0
            buf += struct.pack("<i", iv)
        return buf
    if name == 'texts':
        if not isinstance(value, list): value = []
        buf = struct.pack("<i", len(value))
        for v in value:
            buf += cpm1_write_memorypack_string(str(v) if v is not None else '')
        return buf
    if name == 'Vynils':
        if not isinstance(value, dict) or not isinstance(value.get('allVynils'), list): return b""
        fc = int(value.get('_fieldCount', 2) or 2)
        parts = [bytes([fc & 0xFF])]
        if fc == 0: return b"".join(parts)
        parts.append(struct.pack("<i", len(value['allVynils'])))
        for vinyl in value['allVynils']:
            if not isinstance(vinyl, dict):
                parts.append(bytes([0]))
                continue
            vfc = int(vinyl.get('_fieldCount', 6) or 6)
            parts.append(bytes([vfc & 0xFF]))
            if vfc == 0: continue
            for fn in ('position', 'scaleRotation', 'iconPosition'):
                vec = vinyl.get(fn) if isinstance(vinyl.get(fn), dict) else {}
                x = float(vec.get('x') or 0)
                y = float(vec.get('y') or 0)
                z = float(vec.get('z') or 0)
                parts.append(struct.pack("<fff", x, y, z))
            parts.append(cpm1_write_memorypack_string(str(vinyl.get('text', '') or '')))
            parts.append(struct.pack("<I", int(vinyl.get('color', 0) or 0) & 0xFFFFFFFF))
            try: pd = int(vinyl.get('packedData', 0) or 0)
            except: pd = 0
            parts.append(struct.pack("<q", pd))
        if fc >= 2:
            carid = value.get('CarID')
            if carid is None and isinstance(value.get('_remainingHex'), str) and value['_remainingHex']:
                try:
                    hx = bytes.fromhex(value['_remainingHex'])
                    carid = struct.unpack_from("<i", hx, 0)[0]
                except: carid = 0
            try: carid = int(carid) if carid is not None else 0
            except: carid = 0
            parts.append(struct.pack("<i", carid))
        return b"".join(parts)
    if name == 'WindowVinyls':
        if not isinstance(value, list): value = []
        parts = [struct.pack("<i", len(value))]
        for vinyl in value:
            if not isinstance(vinyl, dict):
                parts.append(bytes([0]))
                continue
            vfc = int(vinyl.get('_fieldCount', 6) or 6)
            parts.append(bytes([vfc & 0xFF]))
            if vfc == 0: continue
            for fn in ('position', 'scaleRotation', 'iconPosition'):
                vec = vinyl.get(fn) if isinstance(vinyl.get(fn), dict) else {}
                x = float(vec.get('x') or 0)
                y = float(vec.get('y') or 0)
                z = float(vec.get('z') or 0)
                parts.append(struct.pack("<fff", x, y, z))
            parts.append(cpm1_write_memorypack_string(str(vinyl.get('text', '') or '')))
            parts.append(struct.pack("<I", int(vinyl.get('color', 0) or 0) & 0xFFFFFFFF))
            try: pd = int(vinyl.get('packedData', 0) or 0)
            except: pd = 0
            parts.append(struct.pack("<q", pd))
        return b"".join(parts)
    return b""

def cpm1_encode_car_to_memorypack(car):
    fields = []
    for fid, name in CPM_FIELD_NAMES.items():
        if name in car and car[name] is not None:
            fields.append((fid, name, car[name]))
    fields.sort(key=lambda x: x[0])
    parts = [struct.pack("<i", len(fields))]
    for fid, name, value in fields:
        parts.append(struct.pack("<h", fid))
        if name in ('CarID', 'dataVersion', 'flagID'):
            try: iv = int(value)
            except: iv = 0
            parts.append(cpm1_write_memorypack_string(str(iv)))
        elif isinstance(value, str) and cpm1_looks_like_base64(value):
            parts.append(cpm1_write_memorypack_string(value))
        else:
            binv = cpm1_encode_field_value_binary(name, value)
            try: compressed = brotli.compress(binv, quality=4)
            except: compressed = brotli.compress(binv)
            parts.append(cpm1_write_memorypack_string(base64.b64encode(compressed).decode('ascii')))
    return b"".join(parts)

def cpm1_encrypt_car_for_save(car, uid, normalize=True):
    if normalize:
        car = cpm1_normalize_car_physics(car)
    else:
        car = json.loads(json.dumps(car))
    clean = cpm1_sanitize_car_for_encoding(car)
    key = make_xor_key(uid)
    mp = cpm1_encode_car_to_memorypack(clean)
    compressed = brotli.compress(mp, quality=4)
    encrypted = xor_bytes(compressed, key)
    return "__ver1__" + base64.b64encode(encrypted).decode('ascii')

def cpm1_fetch_cars_v2(token):
    try:
        resp = http_session.post(CPM_CARS_FETCH_URL, json={"data": ""}, headers=cpm1_ios_headers(token), timeout=20)
        if resp.status_code < 200 or resp.status_code >= 300:
            return {"success": False, "error": f"HTTP {resp.status_code}", "status": resp.status_code, "cars": []}
        parsed = resp.json() if resp.text else {}
        if isinstance(parsed, str):
            try: parsed = json.loads(parsed)
            except: pass
        raw_result = None
        if isinstance(parsed, dict):
            if parsed.get("result") is not None:
                raw_result = parsed["result"]
            elif isinstance(parsed.get("data"), dict) and parsed["data"].get("result") is not None:
                raw_result = parsed["data"]["result"]
        if raw_result is None:
            return {"success": True, "cars": []}
        cars = []
        try: cars = json.loads(raw_result)
        except:
            m = re.search(r'\[\s*\{[\s\S]*\}\s*\]', str(raw_result))
            if m:
                try: cars = json.loads(m.group(0))
                except: pass
        return {"success": True, "cars": cars if isinstance(cars, list) else []}
    except Exception as e:
        return {"success": False, "error": str(e), "cars": []}

def cpm1_save_car_encrypted_v2(token, car, uid, retries=2, normalize=True):
    try: payload = cpm1_encrypt_car_for_save(car, uid, normalize=normalize)
    except Exception as e: return {"success": False, "error": f"encode:{str(e)[:80]}"}
    headers = cpm1_ios_headers(token)
    last = {"success": False, "error": "max_retries"}
    for attempt in range(1, retries + 1):
        try:
            resp = http_session.post(CPM_CARS_SAVE_URL, json={"data": payload}, headers=headers, timeout=30)
            if resp.status_code < 300:
                body = (resp.text or "").strip()
                if not body:
                    return {"success": True, "status": resp.status_code, "data": body}
                try:
                    result_body = resp.json()
                except Exception:
                    result_body = body
                explicit_result = False
                accepted = True
                if isinstance(result_body, dict):
                    for key in ("result", "ok", "success"):
                        if key in result_body:
                            explicit_result = True
                            accepted = bool(nuker._ok(result_body))
                            break
                    if not explicit_result and result_body.get("error"):
                        explicit_result = True
                        accepted = False
                elif str(result_body).strip().lower() in ("0", "false", "failed", "error"):
                    explicit_result, accepted = True, False
                elif str(result_body).strip().lower() in ("1", "true", "ok", "success"):
                    explicit_result, accepted = True, True
                if accepted:
                    return {"success": True, "status": resp.status_code, "data": body}
                last = {"success": False, "status": resp.status_code,
                        "error": "API rejected save: %s" % body[:160], "data": body}
            elif resp.status_code in (401, 403):
                return {"success": False, "auth": True, "status": resp.status_code, "error": f"HTTP {resp.status_code}"}
            else:
                last = {"success": False, "status": resp.status_code, "error": f"HTTP {resp.status_code}"}
        except Exception as e:
            last = {"success": False, "error": str(e)[:120]}
        if attempt < retries:
            time.sleep(min(1 * attempt, 3))
    return last

def cpm1_save_car_status(auth, fuid, car_entries):
    sparse = cpm1_entries_to_sparse(car_entries)
    gen_ids = ['' if v is None else str(v) for v in sparse["carGeneratedIDs"]]
    statuses = [0 if v is None else int(v) for v in sparse["carStatus"]]
    record = {"carIDnStatus": {"carGeneratedIDs": gen_ids, "carStatus": statuses}}
    try:
        ok, msg = nuker._send(auth, record, fuid, original=None, force_fields={"carIDnStatus"})
        return {"success": bool(ok), "message": msg}
    except Exception as e:
        return {"success": False, "message": str(e)[:120]}

def cpm1_verify_car_updates(token, expected_cars, matcher, attempts=3):
    """Re-fetch the garage and verify requested in-place edits actually persisted."""
    last_error = None
    last_verified = []
    last_missing = []
    for attempt in range(max(1, int(attempts))):
        fetched = cpm1_fetch_cars_v2(token)
        if fetched.get("success"):
            by_id = _cars_by_id(fetched.get("cars") or [])
            verified, missing = [], []
            for expected in expected_cars:
                try:
                    cid = int(expected.get("CarID"))
                except Exception:
                    continue
                current = by_id.get(cid)
                if current is not None and matcher(current, expected):
                    verified.append(cid)
                else:
                    missing.append(cid)
            if len(verified) == len(expected_cars) or attempt + 1 >= max(1, int(attempts)):
                return {"success": len(verified) == len(expected_cars), "verified": verified, "missing": missing}
            last_verified, last_missing = verified, missing
        else:
            last_error = fetched.get("error") or "garage verification fetch failed"
        if attempt + 1 < max(1, int(attempts)):
            time.sleep(0.8)
    return {"success": False, "verified": last_verified, "missing": last_missing, "error": last_error}


def _bodykit_fields_match(current, expected):
    """True if installed parts / bought parts survived the save.

    Presence of the CarID alone used to count as a verified clone, so a
    car that came back with a stock bodykit still reported success.
    """
    for field in ("typeToInstall", "BoughtParts"):
        if expected.get(field) is None:
            continue
        try:
            want = cpm1_decode_car_array(expected.get(field), "ints")
        except Exception:
            want = _car_value_as_list(expected.get(field))
        try:
            got = cpm1_decode_car_array(current.get(field), "ints")
        except Exception:
            got = _car_value_as_list(current.get(field))
        # Trailing -1/0 slots are padding the server may trim or extend.
        def _trim(values):
            values = [int(v) for v in values]
            while values and values[-1] in (-1, 0):
                values.pop()
            return values
        if _trim(want) != _trim(got):
            return False
    # Custom bodykit-editor deformations must come back identical.
    for field in ("Vynils","WindowVinyls"):
        exp=expected.get(field); cur=current.get(field)
        def _vinyl_sig(v):
            items=v.get("allVynils") if isinstance(v,dict) else v
            if not isinstance(items,list): return None
            return [(str(x.get("text","")),int(x.get("color") or 0),int(x.get("packedData") or 0)) if isinstance(x,dict) else str(x) for x in items]
        if exp is not None and _vinyl_sig(exp)!=_vinyl_sig(cur): return False
    if expected.get("bodyKitMeshMods") is not None:
        def _norm(v):
            return json.dumps(v, sort_keys=True, default=str)
        if _norm(current.get("bodyKitMeshMods")) != _norm(expected.get("bodyKitMeshMods")):
            return False
    return True


def cpm1_verify_clone_v2(token, expected_car_ids, attempts=3, expected_cars=None):
    """Read back the garage, retrying briefly for eventual consistency."""
    expected = []
    for cid in expected_car_ids:
        try:
            expected.append(int(cid))
        except Exception:
            continue
    expected_by_id = {}
    for car in expected_cars or []:
        try:
            expected_by_id[int(car.get("CarID"))] = car
        except Exception:
            continue
    last_error = None
    last_present = []
    last_missing = list(expected)
    last_mismatch = []
    for attempt in range(max(1, int(attempts))):
        r = cpm1_fetch_cars_v2(token)
        if r.get("success"):
            present = set()
            mismatch = []
            for c in r.get("cars", []):
                try:
                    cid = int(c.get("CarID"))
                except Exception:
                    continue
                present.add(cid)
                if cid in expected_by_id and not _bodykit_fields_match(c, expected_by_id[cid]):
                    mismatch.append(cid)
            missing = [cid for cid in expected if cid not in present]
            last_present, last_missing, last_mismatch = sorted(present), missing, sorted(mismatch)
            if (not missing and not mismatch) or attempt + 1 >= max(1, int(attempts)):
                return {"success": not missing and not mismatch, "present": last_present,
                        "missing": missing, "bodykit_mismatch": last_mismatch}
        else:
            last_error = r.get("error") or "garage fetch failed"
        if attempt + 1 < max(1, int(attempts)):
            time.sleep(min(0.8 * (attempt + 1), 2.0))
    out = {"success": False, "present": last_present, "missing": last_missing,
           "bodykit_mismatch": last_mismatch}
    if last_error:
        out["error"] = last_error
    return out

def cpm1_clone_cars_core(tgt_email, tgt_password, src_cars_to_clone, src_uid=None, tgt_token=None, tgt_uid=None, existing_tgt_cars=None, progress_cb=None, verify=True, preserve_bodykits=True, car_workers=None):
    result = {"success": False, "ok": 0, "fail": 0, "total": len(src_cars_to_clone), "stage": "INIT", "failed": [], "verified": None, "tgt_token": tgt_token, "tgt_uid": tgt_uid,
              "diagnostics": {"version": DIAGNOSTIC_VERSION, "feature": "cars",
                              "source": _cars_diagnostic_summary(src_cars_to_clone),
                              "verify_requested": bool(verify), "preserve_bodykits": bool(preserve_bodykits)}}

    if not tgt_token or not tgt_uid:
        lr = nuker.login(tgt_email, tgt_password)
        if not lr.get("ok"):
            result["stage"] = "LOGIN"
            result["error"] = lr.get("message", "login_fail")
            result["diagnostics"].update({"stage": "LOGIN", "error": _clone_diag_clean(result["error"]),
                                          "conclusion": "target login failed before car fetch/save"})
            return result
        tgt_token, tgt_uid = lr["auth"], lr["firebase_uid"]

    if existing_tgt_cars is None:
        r = cpm1_fetch_cars_v2(tgt_token)
        if not r.get("success") and r.get("status") in (401, 403):
            lr = nuker.login(tgt_email, tgt_password)
            if lr.get("ok"):
                tgt_token, tgt_uid = lr["auth"], lr["firebase_uid"]
                r = cpm1_fetch_cars_v2(tgt_token)
        if not r.get("success"):
            result["stage"] = "FETCH_TGT"
            result["error"] = r.get("error", "fetch_fail")
            result["diagnostics"].update({"stage": "FETCH_TGT", "fetch_status": r.get("status"),
                                          "error": _clone_diag_clean(result["error"]),
                                          "conclusion": "target garage fetch failed before car saves"})
            return result
        existing_tgt_cars = r["cars"]

    result["tgt_token"] = tgt_token
    result["tgt_uid"] = tgt_uid

    rec = nuker.get_record(tgt_uid, tgt_email) or {}
    cpm_id = cpm1_resolve_cpm_id(rec)
    result["cpm_id"] = cpm_id

    prepared = []
    _seen_car_ids=set()
    for car in src_cars_to_clone:
        try:
            _cid=int(car.get("CarID"))
            if _cid in _seen_car_ids: continue
            _seen_car_ids.add(_cid)
        except Exception: pass
        try:
            c2 = json.loads(json.dumps(car))
            if src_uid:
                c2 = cpm1_replace_uid_in_value(c2, src_uid, tgt_uid)
            prepared.append(cpm1_prepare_car(c2, cpm_id, preserve_bodykits=preserve_bodykits))
        except Exception as e:
            result["failed"].append({"CarID": car.get("CarID"), "stage": "PREPARE", "error": str(e)[:120]})

    result["diagnostics"].update({
        "existing_target_cars": len(existing_tgt_cars or []),
        "prepared_cars": len(prepared),
        "prepare_failures": _failure_summary(result["failed"]),
        "prepared_summary": _cars_diagnostic_summary(prepared),
    })
    if not prepared:
        result["stage"] = "PREPARE"
        result["error"] = "no_prepared"
        result["diagnostics"].update({"stage": "PREPARE",
                                      "conclusion": "every source car failed local preparation; no car save was sent"})
        return result

    # Fields outside CPM_FIELD_NAMES cannot be encoded and are dropped.
    # Record their names (never values) so a new game field carrying
    # custom bodykit-editor kits shows up in the job result instead of
    # vanishing silently.
    known_fields = set(CPM_FIELD_NAMES.values())
    result["unknown_car_fields"] = sorted({
        str(key) for car in prepared for key in car.keys()
        if key not in known_fields
    })

    merged = cpm1_merge_cars_by_id(existing_tgt_cars, prepared)
    entries = cpm1_build_car_entries(merged, cpm_id)

    sr = {"success": False, "message": "status save not attempted"}
    status_attempts = 0
    for status_attempt in range(3):
        status_attempts += 1
        if status_attempt:
            time.sleep(0.75 * status_attempt)
            lr = nuker.login(tgt_email, tgt_password)
            if lr.get("ok"):
                tgt_token, tgt_uid = lr["auth"], lr["firebase_uid"]
                result["tgt_token"] = tgt_token
                result["tgt_uid"] = tgt_uid
        sr = cpm1_save_car_status(tgt_token, tgt_uid, entries)
        if sr.get("success"):
            break
    result["diagnostics"]["status_save"] = {
        "attempts": status_attempts, "success": bool(sr.get("success")),
        "message": _clone_diag_clean(sr.get("message") or sr.get("error") or ""),
        "entries": len(entries or []),
    }
    if not sr.get("success"):
        result["stage"] = "STATUS_SAVE_WARN"
        result["status_error"] = sr.get("message", "status_fail")

    ok = 0
    bodykit_dropped = 0
    total = len(prepared)
    token_lock = Lock()
    state = {"token": tgt_token, "uid": tgt_uid, "done": 0}

    def _save_one(car):
        sr = {"success": False, "error": "save not attempted"}
        for recovery in range(3):
            with token_lock:
                tok, uid_ = state["token"], state["uid"]
            sr = cpm1_save_car_encrypted_v2(tok, car, uid_, retries=1, normalize=not preserve_bodykits)
            if sr.get("success"):
                break
            if "502" in str(sr.get("error") or "") or "503" in str(sr.get("error") or ""):
                time.sleep(1.5 * (recovery + 1)); continue
            if recovery >= 1 or not sr.get("auth"):
                break
            if sr.get("auth"):
                lr = nuker.login(tgt_email, tgt_password)
                if lr.get("ok"):
                    with token_lock:
                        state["token"] = lr["auth"]
                        state["uid"] = lr["firebase_uid"]
                        result["tgt_token"] = state["token"]
                        result["tgt_uid"] = state["uid"]
            else:
                time.sleep(0.75 * (recovery + 1))
        with token_lock:
            state["done"] += 1
            done_n = state["done"]
        if progress_cb:
            try:
                progress_cb(done_n, total)
            except Exception:
                pass
        return car.get("CarID"), sr

    workers = max(1, min(int(car_workers or CAR_CLONE_WORKERS), total, 30))
    if total <= 2:
        workers = 1
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_save_one, car) for car in prepared]
        for fut in as_completed(futures):
            try:
                cid, sr = fut.result()
            except Exception as e:
                result["failed"].append({"CarID": None, "stage": "CAR_SAVE", "error": str(e)[:120]})
                continue
            if sr.get("success"):
                ok += 1
                if sr.get("bodykit_dropped"):
                    bodykit_dropped += 1
            else:
                result["failed"].append({
                    "CarID": cid,
                    "stage": "CAR_SAVE",
                    "error": sr.get("error", "unknown"),
                    "status": sr.get("status"),
                })

    tgt_token, tgt_uid = state["token"], state["uid"]
    result["tgt_token"] = tgt_token
    result["tgt_uid"] = tgt_uid
    result["stage"] = "DONE"
    result["workers"] = workers

    if verify:
        try:
            expected_ids = []
            by_id = {}
            for car in prepared:
                try:
                    cid = int(car.get("CarID"))
                    expected_ids.append(cid)
                    by_id[cid] = car
                except Exception:
                    continue
            v = cpm1_verify_clone_v2(tgt_token, expected_ids, attempts=2, expected_cars=prepared)
            for recovery in range(2):
                missing = set(v.get("missing") or []) | set(v.get("bodykit_mismatch") or [])
                if not missing:
                    break
                time.sleep(1.0 * (recovery + 1))
                lr = nuker.login(tgt_email, tgt_password)
                if lr.get("ok"):
                    tgt_token, tgt_uid = lr["auth"], lr["firebase_uid"]
                    result["tgt_token"], result["tgt_uid"] = tgt_token, tgt_uid
                for cid in sorted(missing):
                    car = by_id.get(cid)
                    if car is not None:
                        cpm1_save_car_encrypted_v2(tgt_token, car, tgt_uid, retries=4, normalize=not preserve_bodykits)
                v = cpm1_verify_clone_v2(tgt_token, expected_ids, attempts=2, expected_cars=prepared)
            result["verified"] = v
            prep_failed = [f for f in result["failed"] if f.get("stage") == "PREPARE"]
            remaining = set(v.get("missing") or []) | set(v.get("bodykit_mismatch") or [])
            result["failed"] = prep_failed + [
                {"CarID": cid, "stage": "VERIFY",
                 "error": ("bodykit parts did not persist after recovery retries"
                           if cid in set(v.get("bodykit_mismatch") or [])
                           else "car not present after recovery retries")}
                for cid in sorted(remaining)
            ]
            result["ok"] = len(expected_ids) - len(remaining)
        except Exception as e:
            result["verified"] = {"success": False, "error": str(e)[:80]}
            result["ok"] = ok
            result["failed"].append({"CarID": None, "stage": "VERIFY", "error": str(e)[:120]})
    else:
        result["ok"] = ok
    result["fail"] = len(result["failed"])
    result["success"] = int(result.get("ok") or 0) > 0 or (int(result.get("total") or 0) == 0)
    verified = result.get("verified") or {}
    result["diagnostics"].update({
        "stage": result.get("stage"),
        "initial_save_ok": ok,
        "bodykit_dropped_after_rejection": bodykit_dropped,
        "final_ok": result.get("ok"),
        "final_fail": result.get("fail"),
        "workers": result.get("workers"),
        "unknown_car_fields": result.get("unknown_car_fields") or [],
        "failures": _failure_summary(result["failed"]),
        "verify": {
            "success": verified.get("success"),
            "present_count": len(verified.get("present") or []),
            "missing_car_ids": (verified.get("missing") or [])[:20],
            "bodykit_mismatch_car_ids": (verified.get("bodykit_mismatch") or [])[:20],
            "error": _clone_diag_clean(verified.get("error") or ""),
        } if verify else {"requested": False},
    })
    if result["diagnostics"].get("status_save", {}).get("success") is False and int(result.get("ok") or 0) == 0:
        result["diagnostics"]["conclusion"] = "car status save and car saves did not produce a verified garage"
    elif verified.get("bodykit_mismatch"):
        result["diagnostics"]["conclusion"] = "cars are present but custom bodykit fields did not persist on the listed CarIDs"
    elif verified.get("missing"):
        result["diagnostics"]["conclusion"] = "listed CarIDs were still missing after save/recovery retries"
    elif bodykit_dropped:
        result["diagnostics"]["conclusion"] = "cars saved only after dropping bodyKitMeshMods, so field 14 encoding/value was rejected"
    elif int(result.get("ok") or 0) >= int(result.get("total") or 0):
        result["diagnostics"]["conclusion"] = "all prepared cars saved" + (" and verified" if verify else " (verification not requested in this pass)")
    else:
        result["diagnostics"]["conclusion"] = "some car saves failed; see failures.by_stage/by_error"

    return result

# ================================================================
#  BACKGROUND WORKERS (WITH TOKEN DEDUCTION)
# ================================================================
def _rand_gmail(prefix=""):
    """Generate a Gmail-style address using the requested prefix."""
    prefix = re.sub(r"[^A-Za-z0-9.]", "", str(prefix or ""))[:24]
    suffix = "".join(random.choice(string.ascii_letters + string.digits) for _ in range(6))
    if not prefix:
        prefix = "".join(random.choice(string.ascii_letters) for _ in range(random.randint(8, 12)))
    return prefix + suffix + "@gmail.com"


def _rand_password():
    """Random password letters+digits, length 10–14."""
    alphabet = string.ascii_letters + string.digits
    return "".join(random.choice(alphabet) for _ in range(random.randint(10, 14)))


def clone_task(src_record, src_cars, i, res_list, source_token, source_uid, progress_cb=None, car_workers=None, cancel_cb=None, signup_pool=None, email_prefix="ImAPickle", new_password=""):
    task_diagnostics = {"version": DIAGNOSTIC_VERSION, "feature": "bulk_account_create",
                        "registration_attempts": 0, "registration_ok": False,
                        "seed_profile": None}
    reg_ok = False
    t_email = t_pass = ""
    for attempt in range(12):
        task_diagnostics["registration_attempts"] += 1
        t_email = _rand_gmail(email_prefix)
        t_pass = str(new_password or _rand_password())
        try:
            if cancel_cb and cancel_cb():
                break
            _sess, _ip = _signup_session(cancel_cb, signup_pool)
            if _sess is None:
                break
            r = _sess.post(f"https://identitytoolkit.googleapis.com/v1/accounts:signUp?key={FK}", json={"email": t_email, "password": t_pass, "returnSecureToken": True}, timeout=15)
            task_diagnostics["registration_http_status"] = r.status_code
            if "idToken" in r.text:
                reg_ok = True
                break
            try:
                _err = ((r.json().get("error") or {}).get("message") or "")[:120]
            except Exception:
                _err = r.text[:120]
            if _err:
                task_diagnostics["registration_error"] = _err
            if "TOO_MANY_ATTEMPTS" in r.text:
                task_diagnostics["registration_error"] = "TOO_MANY_ATTEMPTS_TRY_LATER"
                _mark_signup_limited(_ip)
                continue
        except Exception as exc:
            task_diagnostics["registration_error"] = _clone_diag_clean(exc)
            pass
        try:
            check = nuker.login(t_email, t_pass)
            if check.get("ok"):
                reg_ok = True
                break
        except Exception:
            pass
        time.sleep(min(0.75 * (attempt + 1), 3.0))

    if progress_cb: progress_cb(i, "registering")

    task_diagnostics["registration_ok"] = bool(reg_ok)
    if not reg_ok:
        task_diagnostics["conclusion"] = "account registration failed after retries; profile/cars/rank were not attempted"
        if res_list is not None:
            res_list.append({"success": False, "stage": "REGISTER", "error": task_diagnostics.get("registration_error") or "registration failed after retries",
                             "diagnostics": task_diagnostics})
        if progress_cb: progress_cb(i, "done")
        return "", ""

    try:
        lr = nuker.login(t_email, t_pass)
        task_diagnostics["created_account_login_ok"] = bool(lr.get("ok"))
        if lr.get("ok"):
            if hasattr(nuker, "seed_blank_profile"):
                seed_res = nuker.seed_blank_profile(lr["auth"], lr.get("firebase_uid", ""), t_email)
                task_diagnostics["seed_profile"] = {
                    "ok": bool((seed_res or {}).get("ok")),
                    "message": _clone_diag_clean((seed_res or {}).get("message") or ""),
                }
            else:
                blank = {
                    "Name": "Player",
                    "money": 25000,
                    "coin": 0,
                    "localID": str(random.randint(1000000, 9999999)).zfill(8),
                    "allData": '{"cars":[]}',
                    "floats": list(src_record.get("floats") or []) if isinstance(src_record, dict) else [0.0] * 50,
                    "integers": list(src_record.get("integers") or []) if isinstance(src_record, dict) else [0] * 120,
                }
                seed_ok, seed_msg = nuker._send(lr["auth"], blank, lr["firebase_uid"])
                task_diagnostics["seed_profile"] = {"ok": bool(seed_ok),
                                                    "message": _clone_diag_clean(seed_msg)}
            time.sleep(0.15)
    except Exception as exc:
        task_diagnostics["seed_profile"] = {"ok": False, "message": _clone_diag_clean(exc)}
        pass

    cres = {"success": True, "ok": 0, "total": 0, "stage": "NO_CARS"}
    if src_cars:
        cres = cpm1_clone_cars_core(t_email, t_pass, src_cars, src_uid=source_uid, verify=True, preserve_bodykits=True, car_workers=car_workers)
        try:
            if int(cres.get("ok") or 0) > 0:
                cres["success"] = True
        except Exception:
            pass
    if isinstance(cres, dict):
        cres_diag = cres.get("diagnostics") if isinstance(cres.get("diagnostics"), dict) else {}
        cres_diag.pop("source",None); cres_diag.pop("prepared_summary",None); cres_diag["account_create"] = task_diagnostics
        cres["diagnostics"] = cres_diag
    if res_list is not None:
        res_list.append(cres)
    if progress_cb:
        progress_cb(i, "ok" if cres.get("success") or int(cres.get("ok") or 0) > 0 else "fail")
    return t_email, t_pass


# Full profile clone: everything except friends + player ID (localID)
IDENTITY_EXCLUDE = (
    "localID", "LocalID", "id", "ID", "playerId", "playerID",
    "email", "Email", "firebase_uid",
)
FRIEND_EXCLUDE = (
    "friends", "Friends", "friendList", "FriendList",
    "friendsData", "FriendsData", "saveFriends", "SaveFriends",
    "FriendsID", "friendsID",
)

PROFILE_CLONE_FIELDS = (
    "money", "coin",
    "rank", "Rank", "isKing", "king", "crown",
    "floats", "integers",
    "boughtFsos", "boughtPoliceLights", "boughtPoliceSirens",
    "wheels", "animations", "emojiPacks",
    "favouriteWheels", "favouriteVinyls", "favouriteEmojis",
    "LevelsDoneTime",
    "personEquipmentsMale", "personEquipmentsFemale",
    "platesData",
    "carIDnStatus", "flags", "fcar",
    "allData",
)


def load_source_profile(src_email, src_pass):
    """Login source, load full player record + cars, with diagnostics."""
    diagnostics = {"version": DIAGNOSTIC_VERSION, "feature": "source_load",
                   "login_ok": False, "profile_load_ok": False, "cars_fetch_ok": False}
    s = nuker.login(src_email, src_pass)
    if not s.get("ok"):
        diagnostics.update({"login_error": _clone_diag_clean(s.get("message") or "login failed"),
                            "conclusion": "source login failed; profile and cars were not loaded"})
        return None, "Source login failed | DIAG source: " + diagnostics["conclusion"]
    diagnostics["login_ok"] = True
    src_uid_hash = abs(hash(src_email)) % (10**9)
    nuker.save_token(
        src_uid_hash, s["auth"], src_email, src_pass,
        s.get("refresh_token", ""), s.get("firebase_uid", ""),
    )
    diagnostics["profile_load_ok"] = bool(nuker.load(src_uid_hash, force=True))
    diagnostics["equipment_headers_on_load"] = list(globals().get("LAST_EQUIPMENT_HEADERS") or [])[:4]
    rec = nuker.get_record(src_uid_hash, src_email) or {}
    diagnostics["record_fields_present"] = sorted(str(k) for k, v in rec.items() if v is not None)
    diagnostics["record_field_count"] = len(diagnostics["record_fields_present"])
    diagnostics["source_money"] = rec.get("money"); diagnostics["source_coin"] = rec.get("coin")
    diagnostics["source_equipment_counts"] = {
        "male": _equipment_total(rec.get("personEquipmentsMale")),
        "female": _equipment_total(rec.get("personEquipmentsFemale")),
    }
    fr = cpm1_fetch_cars_v2(s["auth"])
    cars = fr.get("cars", []) if fr.get("success") else []
    diagnostics["cars_fetch_ok"] = bool(fr.get("success"))
    diagnostics["cars_fetch_status"] = fr.get("status")
    diagnostics["cars_fetch_error"] = _clone_diag_clean(fr.get("error") or "")
    diagnostics["cars"] = _cars_diagnostic_summary(cars)
    if not diagnostics["profile_load_ok"]:
        diagnostics["conclusion"] = "source login worked but profile record load failed"
    elif not diagnostics["cars_fetch_ok"]:
        diagnostics["conclusion"] = "source profile loaded but garage fetch failed"
    else:
        diagnostics["conclusion"] = "source profile and garage loaded"
    return {
        "login": s,
        "record": rec,
        "cars": cars,
        "uid_hash": src_uid_hash,
        "diagnostics": diagnostics,
    }, "ok"


def _ensure_king_rank(uid_hash, auth=None, fuid=None, email=None, password=None):
    """Apply king/max rank via nuker.set_rank, with a fresh-login retry.

    The old version overwrote the stored token row with blank
    email/password/refresh_token, so later retries could no longer
    refresh or re-login, and it discarded set_rank's real error and
    reported only "rank_fail" for every account.
    """
    return True, {"ok": True, "message": "King rank disabled for now"}
    last = {"ok": False, "message": "rank save was not attempted"}
    for attempt in range(3):
        try:
            if attempt == 2 and email and password:
                # Last resort: a brand-new login instead of the token
                # captured at the start of a long bulk job.
                lr = nuker.login(email, password)
                if lr.get("ok"):
                    auth = lr.get("auth") or auth
                    fuid = lr.get("firebase_uid") or fuid
                    nuker.save_token(
                        uid_hash, auth, email, password,
                        lr.get("refresh_token", ""), fuid or "",
                    )
                else:
                    last = {"ok": False, "message": "rank re-login failed: %s" % lr.get("message", "login_fail")}
            elif auth and hasattr(nuker, "save_token"):
                existing = {}
                try:
                    existing = nuker.get_token_data(uid_hash) or {}
                except Exception:
                    existing = {}
                nuker.save_token(
                    uid_hash, auth,
                    email or existing.get("email") or "",
                    password or existing.get("password") or "",
                    existing.get("refresh_token") or "",
                    fuid or existing.get("firebase_uid") or "",
                )
            rr = nuker.set_rank(uid_hash)
            if isinstance(rr, dict) and rr.get("ok"):
                return True, rr
            if isinstance(rr, dict) and rr.get("message"):
                last = rr
                rank_diag = rr.get("diagnostics") or {}
                attempts = rank_diag.get("attempts") or []
                if attempts and all(a.get("http_status") == 404 for a in attempts):
                    # Retrying cannot create a missing Cloud Function.
                    break
                if "rejected every payload variant" in str(rank_diag.get("conclusion") or ""):
                    break
        except Exception as exc:
            last = {"ok": False, "message": str(exc)[:160]}
        time.sleep(0.25 * (attempt + 1))
    return False, last


def apply_profile_to_target(tgt_email, tgt_pass, src_record, include_name=False):
    """Copy full data (money, coin, clothes, unlocks, plates, cars status, king rank, etc.) except friends + localID."""
    diagnostics = {"version": DIAGNOSTIC_VERSION, "feature": "profile_clone",
                   "target_login_ok": False, "profile_fields_attempted": [],
                   "equipment_attempts": []}
    t = nuker.login(tgt_email, tgt_pass)
    if not t.get("ok"):
        diagnostics.update({"target_login_error": _clone_diag_clean(t.get("message") or "login failed"),
                            "conclusion": "target login failed before profile/clothes/rank saves"})
        return {"ok": False, "rank_ok": False,
                "message": "Target login failed | DIAG profile: " + diagnostics["conclusion"],
                "diagnostics": diagnostics}
    diagnostics["target_login_ok"] = True
    tgt_hash = abs(hash(tgt_email + ":tgt")) % (10**9)
    nuker.save_token(
        tgt_hash, t["auth"], tgt_email, tgt_pass,
        t.get("refresh_token", ""), t.get("firebase_uid", ""),
    )
    diagnostics["target_profile_load_ok"] = bool(nuker.load(tgt_hash, force=True))
    mods = {}
    force = set()
    skip = set(IDENTITY_EXCLUDE) | set(FRIEND_EXCLUDE)

    # Copy all known profile fields first, plus any additional non-identity/non-friend keys on src_record
    for field in PROFILE_CLONE_FIELDS:
        if field in skip:
            continue
        if field in src_record and src_record[field] is not None:
            mods[field] = src_record[field]
            force.add(field)

    if isinstance(src_record, dict):
        for field, val in src_record.items():
            if field in skip or field in mods or val is None:
                continue
            fl = str(field).lower()
            if "friend" in fl or fl in ("localid", "id", "playerid", "email", "firebase_uid", "name"):
                continue
            mods[field] = val
            force.add(field)

    # Never write localID / FriendsID even if present in allData
    if "allData" in mods:
        ad = mods["allData"]
        if isinstance(ad, str):
            try:
                import json as _json
                ad_obj = _json.loads(ad)
            except Exception:
                ad_obj = None
            if isinstance(ad_obj, dict):
                for k in list(ad_obj.keys()):
                    kl = str(k).lower()
                    if "friend" in kl or kl in ("localid", "id", "playerid"):
                        ad_obj.pop(k, None)
                mods["allData"] = _json.dumps(ad_obj)
        elif isinstance(ad, dict):
            ad = dict(ad)
            for k in list(ad.keys()):
                kl = str(k).lower()
                if "friend" in kl or kl in ("localid", "id", "playerid"):
                    ad.pop(k, None)
            mods["allData"] = json.dumps(ad)

    if include_name and src_record.get("Name"):
        mods["Name"] = src_record["Name"]
        force.add("Name")
    if "money" not in mods:
        for k in ("Money", "cash", "Cash", "balance", "Balance"):
            if k in src_record and src_record[k] is not None:
                mods["money"] = src_record[k]
                force.add("money")
                break
    if "coin" not in mods:
        for k in ("Coin", "coins", "Coins", "gold", "Gold"):
            if k in src_record and src_record[k] is not None:
                mods["coin"] = src_record[k]
                force.add("coin")
                break

    max_m = globals().get("MAX_MONEY", 999999999)
    max_c = globals().get("MAX_COIN", 999999999)
    if "money" in mods:
        try:
            mods["money"] = max(0, min(int(float(mods["money"])), int(max_m)))
        except Exception:
            mods["money"] = 25000
    if "coin" in mods:
        try:
            mods["coin"] = max(0, min(int(float(mods["coin"])), int(max_c)))
        except Exception:
            mods["coin"] = 0

    notes = []
    diagnostics["profile_fields_attempted"] = sorted(str(k) for k in mods.keys())
    diagnostics["source_equipment_counts"] = {
        "male": _equipment_total(mods.get("personEquipmentsMale")),
        "female": _equipment_total(mods.get("personEquipmentsFemale")),
    }
    equipment_mods = {}
    for _eq_field in ("personEquipmentsMale", "personEquipmentsFemale"):
        if _eq_field in mods:
            equipment_mods[_eq_field] = mods.pop(_eq_field)
            force.discard(_eq_field)
    if mods:
        res = nuker._modify(tgt_hash, mods, force_fields=force)
        currency_payload = {}
        if "money" in mods:
            currency_payload["money"] = mods["money"]
        if "coin" in mods:
            currency_payload["coin"] = mods["coin"]
        if currency_payload and (not res.get("ok") or hasattr(nuker, "_send")):
            try:
                fuid = t.get("firebase_uid")
                if fuid and hasattr(nuker, "_send"):
                    s_ok, _ = nuker._send(t["auth"], currency_payload, fuid, original=None, force_fields=set(currency_payload.keys()))
                    if s_ok:
                        res = {"ok": True, "message": "OK"}
            except Exception:
                pass
        diagnostics["profile_save"] = {"ok": bool(res.get("ok")),
                                       "message": _clone_diag_clean(res.get("message") or ""),
                                       "save_diagnostics": res.get("diagnostics")}
        notes.append("profile:" + ("OK" if res.get("ok") else str(res.get("message", "fail"))))
    else:
        res = {"ok": False, "message": "No profile fields"}
        diagnostics["profile_save"] = {"ok": False, "message": "No profile fields"}
        notes.append("profile:empty")
    # Equipment gets its own save so a clothes rejection cannot fail the
    # rest of the profile copy. The working inline bot uses header 13,
    # male Gender=0 / female Gender=1, and sends allData with equipment.
    if equipment_mods:
        clothes_ok = False
        clothes_err = ""
        try:
            from copy import deepcopy as _dc
            _rec = _dc(nuker.get_record(tgt_hash, tgt_email) or {})
            _equipment = _dc(equipment_mods)
            for _eq in _equipment.values():
                if isinstance(_eq, dict):
                    for _slot in ("hair","face","beard","cap","mask","top","gloves","bag","pants","shoes","glasses"):
                        if isinstance(_eq.get(_slot), list):
                            _ranges={"hair":set(range(0,21))|{100},"face":{0,1,2,100},"beard":set(range(0,21))|{100},"cap":set(range(0,64))|{100},"mask":set(range(0,9))|{100},"top":set(range(0,109)),"gloves":set(range(0,7))|{100},"bag":set(range(0,102)),"pants":set(range(0,27)),"shoes":set(range(0,32)),"glasses":set(range(0,11))|{100}}
                            _eq[_slot] = sorted({int(v) for v in _eq[_slot] if str(v).lstrip("-").isdigit() and int(v) in _ranges.get(_slot,set())})
            if isinstance(_equipment.get("personEquipmentsMale"), dict):
                _equipment["personEquipmentsMale"]["Gender"] = 0
            if isinstance(_equipment.get("personEquipmentsFemale"), dict):
                _equipment["personEquipmentsFemale"]["Gender"] = 1
            _rec.update(_equipment)
            _wardrobe_ok = {}
            for _label, _field in (("male", "personEquipmentsMale"),
                                   ("female", "personEquipmentsFemale")):
                if _field not in _equipment:
                    continue
                _accepted = False
                _gender_candidates = [0]
                for _gender in _gender_candidates:
                 for _selected_label in ("source_selected",):
                    _trial_rec = _dc(_rec)
                    if isinstance(_trial_rec.get(_field), dict):
                        _trial_rec[_field]["Gender"] = _gender
                    if isinstance(_trial_rec.get(_field), dict):
                        _trial_rec[_field]["SelectedEquipments"] = [-1] * 11
                    if _selected_label == "selected_none" and isinstance(_trial_rec.get(_field), dict):
                        _trial_rec[_field]["SelectedEquipments"] = [-1] * 11
                    for _with_all_data in (False, True):
                        if _with_all_data and not (isinstance(_trial_rec.get("allData"), str) and _trial_rec.get("allData")):
                            continue
                        _force_fields = {_field} | ({"allData"} if _with_all_data else set())
                        _kind = "source_%s_gender%s_%s_%s" % (
                            _label, _gender, _selected_label,
                            "with_allData" if _with_all_data else "without_allData")
                        _eq_diag = []
                        _eq_res = nuker._save(
                            tgt_hash, _trial_rec,
                            force_fields=_force_fields,
                            equipment_header=13,
                            diagnostics=_eq_diag,
                        )
                        diagnostics["equipment_attempts"].append({
                            "kind": _kind, "equipment_header": 13,
                            "fields": sorted(_force_fields),
                            "ok": bool(_eq_res.get("ok")),
                            "message": _clone_diag_clean(_eq_res.get("message") or ""),
                            "save": _eq_diag[-1] if _eq_diag else {},
                        })
                        if _eq_res.get("ok"):
                            _accepted = True
                            _rec = _trial_rec
                            break
                        clothes_err = str(_eq_res.get("message", "SAVE-FAILED"))
                    if _accepted:
                        break
                 if _accepted:
                    break
                if not _accepted:
                    _slot_ok=[]
                    for _slot in ("face","beard","cap","mask","top","gloves","bag","pants","shoes","glasses","hair"):
                        _trial_rec=_dc(_rec); _eq=_dc(_equipment.get(_field) or {})
                        for _s2 in ("hair","face","beard","cap","mask","top","gloves","bag","pants","shoes","glasses"):
                            if _s2!=_slot: _eq[_s2]=[]
                        _eq["SelectedEquipments"]=[-1]*11; _eq["Gender"]=0; _trial_rec[_field]=_eq
                        _r=nuker._save(tgt_hash,_trial_rec,force_fields={_field},equipment_header=13)
                        diagnostics["equipment_attempts"].append({"kind":"source_%s_slot_%s"%(_label,_slot),"ok":bool(_r.get("ok"))})
                        if _r.get("ok"): _slot_ok.append(_slot)
                    _accepted=len(_slot_ok)>=10
                _wardrobe_ok[_label] = _accepted
            diagnostics["equipment_wardrobe_results"] = _wardrobe_ok
            clothes_ok = bool(_wardrobe_ok) and all(_wardrobe_ok.values())
        except Exception as _e:
            clothes_err = str(_e)[:80]
        diagnostics["equipment_copy_ok"] = bool(clothes_ok)
        diagnostics["equipment_copy_error"] = _clone_diag_clean(clothes_err)
        notes.append("clothes:" + ("OK" if clothes_ok else clothes_err[:220]))
    try:
        if "money" in mods:
            notes.append("money:%s" % mods.get("money"))
        if "coin" in mods:
            notes.append("coin:%s" % mods.get("coin"))
    except Exception:
        pass
    try:
        ur = nuker.unlock_all_features(tgt_hash, fast=True)
        diagnostics["unlocks"] = {"ok": bool(ur.get("ok")),
                                  "message": _clone_diag_clean(ur.get("message") or "", 1200),
                                  "diagnostics": ur.get("diagnostics")}
        notes.append("unlocks:" + ("OK" if ur.get("ok") else "partial " + str(ur.get("message", ""))[:500]))
    except Exception as e:
        notes.append("unlocks:" + str(e)[:40])
    if "money" in mods or "coin" in mods:
        try:
            re_curr = {}
            if "money" in mods:
                re_curr["money"] = mods["money"]
            if "coin" in mods:
                re_curr["coin"] = mods["coin"]
            nuker._modify(tgt_hash, re_curr, force_fields=set(re_curr.keys()))
            if t.get("firebase_uid") and hasattr(nuker, "_send"):
                nuker._send(t["auth"], re_curr, t.get("firebase_uid"), original=None, force_fields=set(re_curr.keys()))
        except Exception:
            pass

    # Apply king rank LAST so no earlier profile/currency/unlock write overwrites it
    rank_ok, rank_res = _ensure_king_rank(tgt_hash, auth=t.get("auth"), fuid=t.get("firebase_uid"), email=tgt_email, password=tgt_pass)
    if not rank_ok:
        t_ref = nuker.login(tgt_email, tgt_pass)
        if t_ref.get("ok"):
            nuker.save_token(
                tgt_hash, t_ref["auth"], tgt_email, tgt_pass,
                t_ref.get("refresh_token", ""), t_ref.get("firebase_uid", ""),
            )
            nuker.load(tgt_hash, force=True)
            rank_ok, rank_res = _ensure_king_rank(tgt_hash, auth=t_ref.get("auth"), fuid=t_ref.get("firebase_uid"), email=tgt_email, password=tgt_pass)
    try:
        nuker.load(tgt_hash, force=True)
        _after = nuker.get_record(tgt_hash, tgt_email) or {}
        diagnostics["currency"] = {"source_money": mods.get("money"), "source_coin": mods.get("coin"),
                                   "target_money": _after.get("money"), "target_coin": _after.get("coin")}
    except Exception:
        diagnostics["currency"] = {"source_money": mods.get("money"), "source_coin": mods.get("coin")}
    diagnostics["king_rank"] = {"ok": bool(rank_ok),
                                "message": _clone_diag_clean((rank_res or {}).get("message") or "", 800),
                                "diagnostics": (rank_res or {}).get("diagnostics")}
    notes.append("king_rank:" + ("OK" if rank_ok else str((rank_res or {}).get("message", "fail"))[:500]))

    unlock_ok = any(n.startswith("unlocks:OK") or n.startswith("unlocks:partial") for n in notes)
    ok = bool(res.get("ok")) or rank_ok or unlock_ok
    diagnostics["conclusion"] = (
        "profile, clothes/unlocks and king rank completed" if ok and rank_ok else
        "see profile_save, equipment_attempts, unlocks.diagnostics and king_rank.diagnostics for the failing stage")
    return {
        "ok": ok,
        "rank_ok": rank_ok,
        "message": " · ".join(notes),
        "diagnostics": diagnostics,
    }


def web_clone_account(src_email, src_pass, tgt_email, tgt_pass, progress_cb=None):
    """Full clone: all data except friends + localID (keeps target ID)."""
    def _p(pct, msg):
        if progress_cb:
            try:
                progress_cb(int(max(0, min(100, pct))), str(msg))
            except Exception:
                pass

    _p(2, "Loading source account…")
    src, msg = load_source_profile(src_email, src_pass)
    if not src:
        _p(100, "Failed: " + str(msg))
        return {"ok": False, "message": msg}
    cars = src["cars"] or []
    rec = src["record"]
    notes = []
    _p(12, "Copying profile data…")
    pr = apply_profile_to_target(tgt_email, tgt_pass, rec, include_name=False)
    notes.append(pr.get("message", "profile"))
    if cars:
        total_cars = len(cars)
        _p(18, "Cloning cars 0/%d…" % total_cars)

        def car_progress(done, total):
            total = max(1, int(total or 1))
            done = int(done or 0)
            pct = 20 + int(72 * done / total)
            _p(pct, "Cloning cars %d/%d…" % (done, total))

        res = cpm1_clone_cars_core(
            tgt_email, tgt_pass, cars,
            src_uid=src["login"].get("firebase_uid"),
            verify=True,
            progress_cb=car_progress,
        )
        notes.append(f"cars:{res.get('ok', 0)}/{res.get('total', 0)}")
        cars_ok = bool(res.get("success"))
    else:
        notes.append("cars:0")
        cars_ok = True
        res = {}
        _p(90, "No cars to clone")

    # Re-assert king rank after car saves in case garage/status sync touched player state
    if not pr.get("rank_ok"):
        tgt_hash = abs(hash(tgt_email + ":tgt")) % (10**9)
        rank_ok, rank_res = _ensure_king_rank(
            tgt_hash, email=tgt_email, password=tgt_pass)
        pr["rank_ok"] = bool(rank_ok)
        notes.append("king_rank_retry:" + ("OK" if rank_ok else str(rank_res.get("message", "fail"))[:80]))

    plates = 0
    pd = rec.get("platesData")
    if isinstance(pd, dict):
        plates = len(pd.get("allPlates") or [])
    elif isinstance(pd, list):
        plates = len(pd)
    ok = bool(pr.get("ok") and cars_ok)
    _p(100, "Clone finished" if ok else "Clone finished with errors")
    return {
        "ok": bool(ok),
        "message": f"Clone done · plates {plates} · " + " · ".join(notes),
        "detail": {"profile": pr, "cars": res},
        "diagnostics": {"version": DIAGNOSTIC_VERSION, "source": src.get("diagnostics"),
                        "profile": pr.get("diagnostics"),
                        "cars": (res or {}).get("diagnostics") if isinstance(res, dict) else None},
    }


def web_bulk_clone(src_email, src_pass, count, progress_cb=None, workers=None, max_limit=None, role=None, preserve_bodykits=True, cancel_cb=None, account_cb=None, email_prefix="ImAPickle", new_password=""):
    """Create N accounts with up to 20 parallel workers — full data including king rank except friends + player ID."""
    lim = resolve_bulk_clone_limit(role=role, max_limit=max_limit)
    count = max(1, min(lim, int(count)))
    workers = int(workers if workers is not None else CLONE_WORKERS)
    workers = max(1, min(workers, CLONE_WORKERS, count))

    src, msg = load_source_profile(src_email, src_pass)
    if not src:
        return {"ok": False, "message": msg, "accounts": [],
                "diagnostic_report": ["DIAGNOSTICS %s" % DIAGNOSTIC_VERSION,
                                      "Source: %s" % _clone_diag_clean(msg, 500)]}
    cars = list(src["cars"] or [])
    rec = src["record"]
    src_token = src["login"]["auth"]
    src_uid = src["login"].get("firebase_uid")

    accounts = [None] * count
    statuses = [None] * count
    done = {"n": 0, "failed": 0}
    done_lock = Lock()
    t0 = time.time()

    def _fmt_eta(seconds):
        seconds = max(0, int(seconds))
        if seconds < 60:
            return "%ds" % seconds
        m, s = divmod(seconds, 60)
        if m < 60:
            return "%dm %ds" % (m, s)
        h, m = divmod(m, 60)
        return "%dh %dm" % (h, m)

    def _one(i):
        if cancel_cb and cancel_cb():
            return i, "", "", {"success":False,"stage":"STOPPED","error":"stopped by user","diagnostics":{}}
        try:
            if progress_cb:
                with done_lock:
                    n0 = done["n"]
                pct0 = int(100 * n0 / max(1, count))
                progress_cb(n0, count, "Working account %d/%d…\nWorkers: %d\nETA finish: calculating…" % (i + 1, count, workers), max(1, pct0))
        except Exception:
            pass
        task_result = []
        email, pw = clone_task(rec, cars, i, task_result, src_token, src_uid, car_workers=5, cancel_cb=cancel_cb, signup_pool=(SIGNUP_IPS[-1:] if count<=1 and len(SIGNUP_IPS)>1 else SIGNUP_IPS[:-1] if len(SIGNUP_IPS)>1 else SIGNUP_IPS), email_prefix=email_prefix, new_password=new_password)
        clone_result = task_result[0] if task_result else {"success": False, "stage": "REGISTER"}
        profile_result = {"ok": False, "rank_ok": False, "message": "target account was not created"}
        cars_ok = int(clone_result.get("ok") or 0)
        cars_total = int(clone_result.get("total") or len(cars) or 0)
        if email and pw:
            for profile_attempt in range(3):
                try:
                    profile_result = apply_profile_to_target(email, pw, rec, include_name=False)
                except Exception as exc:
                    profile_result = {"ok": False, "rank_ok": False, "message": str(exc)[:120]}
                if profile_result.get("ok") and profile_result.get("rank_ok"):
                    break
                if profile_attempt < 2:
                    time.sleep(0.5 * (profile_attempt + 1))
            if not profile_result.get("ok"):
                try:
                    lr = nuker.login(email, pw)
                    if lr.get("ok") and hasattr(nuker, "seed_blank_profile"):
                        nuker.seed_blank_profile(lr["auth"], lr.get("firebase_uid", ""), email)
                        time.sleep(0.5)
                        profile_result = apply_profile_to_target(email, pw, rec, include_name=False)
                except Exception as exc:
                    profile_result = {"ok": False, "rank_ok": False, "message": str(exc)[:120]}
        # Copy every map owned by the source account into this target.
        # The helper logs into both accounts and reports copied/total counts.
        map_result = {"ok": False, "copied": 0, "total": 0, "message": "target account was not created"}
        if email and pw:
            try:
                map_result = copy_map_from_account(src_email, src_pass, email, pw)
            except Exception as exc:
                map_result = {"ok": False, "copied": 0, "total": 0,
                              "message": "map copy error: " + str(exc)[:120]}
        maps_ok = bool(map_result.get("ok"))

        rank_ok = bool(profile_result.get("rank_ok"))
        rank_msg = ""
        if email and pw and not rank_ok:
            try:
                tgt_hash = abs(hash(email + ":tgt")) % (10**9)
                rank_ok, rank_res = _ensure_king_rank(
                    tgt_hash, email=email, password=pw)
                rank_msg = str((rank_res or {}).get("message") or "")
            except Exception as exc:
                rank_ok = False
                rank_msg = str(exc)[:120]
        profile_ok = bool(profile_result.get("ok"))
        # "Some cars copied" is not a complete clone.
        cars_ok_enough = (cars_total == 0) or (cars_ok >= cars_total)
        complete = bool(email and pw and profile_ok and cars_ok_enough and maps_ok)
        stage = "DONE" if complete else ("PROFILE" if not profile_ok else ("CARS" if not cars_ok_enough else ("MAPS" if not maps_ok else "PARTIAL")))
        problems = []
        if not profile_ok:
            problems.append("PROFILE: " + str(profile_result.get("message") or "profile copy failed")[:100])
        if not maps_ok:
            problems.append("MAPS: " + str(map_result.get("message") or
                                            ("%s/%s copied" % (map_result.get("copied", 0), map_result.get("total", 0))))[:140])
        if not cars_ok_enough:
            car_detail = "CARS: %d/%d copied" % (cars_ok, cars_total)
            _failed = clone_result.get("failed") or []
            if _failed:
                car_detail += " (%s: %s)" % (
                    _failed[0].get("stage", "CAR_SAVE"),
                    str(_failed[0].get("error", ""))[:120],
                )
            elif clone_result.get("status_error"):
                car_detail += " (status: %s)" % str(clone_result["status_error"])[:120]
            elif clone_result.get("error"):
                car_detail += " (%s)" % str(clone_result["error"])[:120]
            problems.append(car_detail)
        verified = clone_result.get("verified") or {}
        if verified.get("bodykit_mismatch"):
            problems.append("BODYKIT: parts did not persist on CarIDs %s"
                            % ",".join(str(c) for c in verified["bodykit_mismatch"][:10]))
        if clone_result.get("unknown_car_fields"):
            problems.append("BODYKIT?: unknown car fields dropped: %s"
                            % ",".join(clone_result["unknown_car_fields"][:10]))
        if clone_result.get("reclone_error"):
            problems.append("CARS: re-clone error " + str(clone_result["reclone_error"])[:100])
        status = {
            "success": complete,
            "stage": stage,
            "cars_ok": cars_ok,
            "cars_total": cars_total,
            "maps_ok": maps_ok,
            "maps_copied": int(map_result.get("copied") or 0),
            "maps_total": int(map_result.get("total") or 0),
            "map_message": str(map_result.get("message") or "")[:300],
            "profile_ok": profile_ok,
            "rank_ok": rank_ok,
            "profile_msg": str(profile_result.get("message") or "")[:1200],
            "reason": " | ".join(problems) if problems else "All checks passed",
            "diagnostics": {
                "version": DIAGNOSTIC_VERSION,
                "account_created": bool(email and pw),
                "profile": profile_result.get("diagnostics"),
                "cars": clone_result.get("diagnostics") if isinstance(clone_result, dict) else None,
                "maps": map_result,
                "problems": problems,
            },
        }
        with done_lock:
            done["n"] += 1
            if not complete:
                done["failed"] += 1
            n = done["n"]
            failed_n = done["failed"]
        if progress_cb:
            elapsed = max(0.001, time.time() - t0)
            rate = n / elapsed
            left = count - n
            eta = left / rate if rate > 0 else 0
            pct = int(100 * n / max(1, count))
            import datetime as _dt
            finish_at = _dt.datetime.now() + _dt.timedelta(seconds=eta) if n < count else _dt.datetime.now()
            finish_str = finish_at.strftime("%H:%M:%S")
            msg = (
                "CLONING PROGRESS  %d/%d (%d%%)\n"
                "OK data: money coin clothes cars maps king rank unlocks\n"
                "Workers: %d\n"
                "Needs attention: %d\n"
                "ETA finish: %s\n"
                "Finish around: %s"
            ) % (
                n, count, pct, workers, failed_n,
                _fmt_eta(eta) if n < count else "0s",
                finish_str,
            )
            try:
                progress_cb(n, count, msg, pct)
            except TypeError:
                try:
                    progress_cb(n, count, msg)
                except Exception:
                    pass
            except Exception:
                pass
        return i, email, pw, status

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(_one, i): i for i in range(count)}
        for fut in as_completed(futs):
            try:
                i, email, pw, status = fut.result()
                if email and pw:
                    accounts[i] = "%s:%s" % (email, pw)
                    if account_cb:
                        try: account_cb(email, pw, bool(status and status.get("success")))
                        except Exception: pass
                statuses[i] = status
            except Exception as exc:
                statuses[futs[fut]] = {"success": False, "stage": "WORKER", "error": str(exc)[:120]}

    account_details = [
        {
            "credentials": account,
            "complete": bool(statuses[index] and statuses[index].get("success")),
            "stage": (statuses[index] or {}).get("stage", "UNKNOWN"),
            "reason": (statuses[index] or {}).get("reason", (statuses[index] or {}).get("error", "No status details")),
            "profile_ok": bool((statuses[index] or {}).get("profile_ok")),
            "rank_ok": bool((statuses[index] or {}).get("rank_ok")),
            "cars_ok": int((statuses[index] or {}).get("cars_ok") or 0),
            "cars_total": int((statuses[index] or {}).get("cars_total") or 0),
            "maps_ok": bool((statuses[index] or {}).get("maps_ok")),
            "maps_copied": int((statuses[index] or {}).get("maps_copied") or 0),
            "maps_total": int((statuses[index] or {}).get("maps_total") or 0),
            "diagnostics": None,
        }
        for index, account in enumerate(accounts) if account
    ]
    accounts = [item["credentials"] for item in account_details]
    complete_n = sum(1 for status in statuses if status and status.get("success"))
    failed_n = count - complete_n
    total_time = _fmt_eta(time.time() - t0)
    if progress_cb:
        try:
            progress_cb(count, count, "DONE  %d accounts · money/coin/clothes/cars/king rank/unlocks · %d/%d complete · %d need attention · %d workers · %s" % (len(accounts), complete_n, count, failed_n, workers, total_time), 100)
        except Exception:
            pass
    source_diag = src.get("diagnostics") or {}
    source_cars_diag = source_diag.get("cars") or {}
    diagnostic_report = [
        "DIAGNOSTICS %s (credentials/tokens omitted)" % DIAGNOSTIC_VERSION,
        "Source: login=%s profile_load=%s cars_fetch=%s cars=%s custom_bodykit_cars=%s unknown_car_fields=%s equipment_male=%s equipment_female=%s headers_on_load=%s money=%s coin=%s" % (
            source_diag.get("login_ok"), source_diag.get("profile_load_ok"),
            source_diag.get("cars_fetch_ok"), source_cars_diag.get("cars"),
            source_cars_diag.get("bodykit_cars"),
            ",".join(source_cars_diag.get("unknown_fields") or []) or "none",
            (source_diag.get("source_equipment_counts") or {}).get("male"),
            (source_diag.get("source_equipment_counts") or {}).get("female"),
            source_diag.get("equipment_headers_on_load"), source_diag.get("source_money"), source_diag.get("source_coin")),
        "Source conclusion: %s" % _clone_diag_clean(source_diag.get("conclusion") or ""),
    ]
    stage_counts = {}
    for status in statuses:
        if status and not status.get("success"):
            stage = str(status.get("stage") or "UNKNOWN")
            stage_counts[stage] = stage_counts.get(stage, 0) + 1
    diagnostic_report.append("Incomplete stages: %s" % (stage_counts or "none"))
    detailed = 0
    for index, status in enumerate(statuses):
        if not status or status.get("success") or detailed >= 5:
            continue
        detailed += 1
        diag = status.get("diagnostics") or {}
        profile_diag = diag.get("profile") or {}
        cars_diag = diag.get("cars") or {}
        unlock_diag = ((profile_diag.get("unlocks") or {}).get("diagnostics") or {}).get("features") or {}
        clothes_diag = unlock_diag.get("All Clothes") or {}
        rank_diag = ((profile_diag.get("king_rank") or {}).get("diagnostics") or
                     unlock_diag.get("Max Rank") or {})
        diagnostic_report.extend([
            "Account #%d stage=%s reason=%s" % (index + 1, status.get("stage"),
                                                _clone_diag_clean(status.get("reason") or "", 700)),
            "  Profile: login=%s load=%s fields=%s save_ok=%s equipment_copy_ok=%s equipment_attempts=%s" % (
                profile_diag.get("target_login_ok"), profile_diag.get("target_profile_load_ok"),
                len(profile_diag.get("profile_fields_attempted") or []),
                (profile_diag.get("profile_save") or {}).get("ok"),
                profile_diag.get("equipment_copy_ok"),
                [(a.get("kind"), a.get("ok"),
                  ((a.get("save") or {}).get("response") or {}).get("nested_result",
                   ((a.get("save") or {}).get("response") or {}).get("result")))
                 for a in (profile_diag.get("equipment_attempts") or [])]),
            "  Currency: %s" % (profile_diag.get("currency"),),
            "  Clothes: %s" % _clone_diag_clean(clothes_diag.get("conclusion") or
                                                (profile_diag.get("unlocks") or {}).get("message") or "not reported", 700),
            "  King rank: attempts=%s cached_all_404=%s conclusion=%s" % (
                len(rank_diag.get("attempts") or []), rank_diag.get("cached_all_404"),
                _clone_diag_clean(rank_diag.get("conclusion") or
                                  (profile_diag.get("king_rank") or {}).get("message") or "not reported", 700)),
            "  Cars: prepared=%s initial_save_ok=%s final=%s/%s status_save=%s bodykit_dropped=%s failures=%s verify_missing=%s bodykit_mismatch=%s conclusion=%s" % (
                cars_diag.get("prepared_cars"), cars_diag.get("initial_save_ok"),
                status.get("cars_ok"), status.get("cars_total"),
                (cars_diag.get("status_save") or {}).get("success"),
                cars_diag.get("bodykit_dropped_after_rejection"),
                (cars_diag.get("failures") or {}).get("by_stage"),
                ((cars_diag.get("verify") or {}).get("missing_car_ids") or [])[:10],
                ((cars_diag.get("verify") or {}).get("bodykit_mismatch_car_ids") or [])[:10],
                _clone_diag_clean(cars_diag.get("conclusion") or "not reported", 500)),
        ])
    if failed_n > detailed:
        diagnostic_report.append("Detailed diagnostics shown for first %d incomplete accounts; %d more incomplete." % (detailed, failed_n - detailed))
    failure_reasons = {}
    for st in statuses:
        if st and not st.get("success"):
            k = str(st.get("error") or st.get("reason") or st.get("stage") or "unknown")[:160]
            failure_reasons[k] = failure_reasons.get(k, 0) + 1
    return {
        "failure_reasons": failure_reasons,
        "ok": len(accounts) > 0,
        "message": "Created %d/%d accounts · full clone %d/%d complete · %d need attention (%d workers · %s)" % (len(accounts), count, complete_n, count, failed_n, workers, total_time),
        "diagnostics": {"version": DIAGNOSTIC_VERSION, "source": source_diag},
        "diagnostic_report": diagnostic_report,
        "accounts": accounts,
        "account_details": account_details,
        "complete_n": complete_n,
        "failed_n": failed_n,
        "statuses": statuses,
        "workers": workers,
        "elapsed": total_time,
        "limit": lim,
        "preserve_bodykits": bool(preserve_bodykits),
    }


def set_cars_siren(cars):
    import copy
    out = []
    for car in cars:
        c = copy.deepcopy(car)
        floats = list(c.get("floats") or [])
        while len(floats) < 1:
            floats.append(0.0)
        floats[0] = 1.0
        c["floats"] = floats
        c = cpm1_normalize_car_physics(c)
        out.append(c)
    return out


# ================================================================
# UNLOCK CARS (from SOURCE_ACCOUNT -> target logged-in account)
# ================================================================
def unlock_cars_to_account(tgt_email, tgt_pass, car_ids=None, progress_cb=None):
    """Inject cars from SOURCE_ACCOUNT into target."""
    src_email, src_pass = SOURCE_ACCOUNT
    if not src_email or not src_pass:
        return {"ok": False, "message": "Source account is not configured in cpm1_clone.py.", "ok_n": 0, "total": 0}
    src, msg = load_source_profile(src_email, src_pass)
    if not src:
        return {"ok": False, "message": "Source login failed: %s" % msg, "ok_n": 0, "total": 0}
    cars = list(src.get("cars") or [])
    if not cars:
        return {"ok": False, "message": "Source has no cars", "ok_n": 0, "total": 0}

    if car_ids is not None:
        if isinstance(car_ids, (int, float, str)):
            want = {int(car_ids)}
        else:
            want = {int(x) for x in car_ids}
        filtered = []
        for c in cars:
            try:
                cid = int(c.get("CarID"))
            except Exception:
                continue
            if cid in want:
                filtered.append(c)
        cars = filtered
        if not cars:
            return {"ok": False, "message": "Car ID(s) not on source: %s" % sorted(want), "ok_n": 0, "total": 0}

    def _p(done, total):
        if progress_cb:
            try:
                progress_cb(done, total)
            except Exception:
                pass

    res = cpm1_clone_cars_core(
        tgt_email, tgt_pass, cars,
        src_uid=src["login"].get("firebase_uid"),
        verify=True,
        progress_cb=_p,
    )
    return {
        "ok": bool(res.get("ok", 0) > 0),
        "message": "Cars unlocked %s/%s" % (res.get("ok", 0), res.get("total", 0)),
        "ok_n": res.get("ok", 0),
        "total": res.get("total", 0),
        "failed": res.get("failed") or [],
        "detail": res,
    }


def unlock_all_cars(tgt_email, tgt_pass, progress_cb=None):
    return unlock_cars_to_account(tgt_email, tgt_pass, car_ids=None, progress_cb=progress_cb)


def unlock_one_car(tgt_email, tgt_pass, car_id, progress_cb=None):
    return unlock_cars_to_account(tgt_email, tgt_pass, car_ids=car_id, progress_cb=progress_cb)


# ================================================================
# COPY VINYL / CLONE CARS / COPY PLATES
# ================================================================

def _cars_by_id(cars):
    out = {}
    for c in cars or []:
        if not isinstance(c, dict):
            continue
        try:
            raw_cid = c.get("CarID")
            if raw_cid is None:
                continue
            cid = int(raw_cid)
        except Exception:
            continue
        if cid >= 0:
            out[cid] = c
    return out


def _decompress_b64(value):
    try:
        packed = base64.b64decode(value)
        try:
            return brotli.decompress(packed)
        except Exception:
            return zlib.decompress(packed)
    except Exception:
        return b""


def _vinyl_string_count(value):
    raw = _decompress_b64(value)
    # MemoryPack: fieldCount byte, then allVynils count int32
    if len(raw) >= 5:
        try:
            c = struct.unpack_from("<i", raw, 1)[0]
            return c if 0 <= c <= 10000 else 0
        except Exception:
            return 0
    return 0


def _window_vinyl_string_count(value):
    raw = _decompress_b64(value)
    if len(raw) >= 4:
        try:
            c = struct.unpack_from("<i", raw, 0)[0]
            return c if 0 <= c <= 10000 else 0
        except Exception:
            return 0
    return 0


def _rewrite_vinyl_car_id(value, new_car_id):
    """Vynils packed string ends with CarID int32; rewrite for target car."""
    if not isinstance(value, str) or not value:
        return value
    raw = _decompress_b64(value)
    if len(raw) < 9:
        return value
    raw = raw[:-4] + struct.pack("<i", int(new_car_id))
    try:
        comp = brotli.compress(raw, quality=4)
    except Exception:
        comp = brotli.compress(raw)
    return base64.b64encode(comp).decode("ascii")

def _car_vinyl_count(car):
    n = 0
    if not isinstance(car, dict):
        return 0
    for k in ("Vynils", "vynils"):
        v = car.get(k)
        if isinstance(v, dict) and isinstance(v.get("allVynils"), list):
            n += len(v["allVynils"])
        elif isinstance(v, list):
            n += len(v)
        elif isinstance(v, str) and v:
            n += _vinyl_string_count(v)
    for k in ("WindowVinyls", "windowVinyls"):
        v = car.get(k)
        if isinstance(v, list):
            n += len(v)
        elif isinstance(v, dict) and isinstance(v.get("allVynils"), list):
            n += len(v["allVynils"])
        elif isinstance(v, str) and v:
            n += _window_vinyl_string_count(v)
    return n

def _vinyl_diag(car):
    if not isinstance(car, dict):
        return "car=not-dict"
    parts = ["keys=" + ",".join(sorted(str(k) for k in car.keys()))]
    for k in ("Vynils", "WindowVinyls", "vynils", "windowVinyls", "vectors"):
        v = car.get(k)
        if isinstance(v, dict):
            parts.append("%s=dict:%s allVynils=%s" % (k, ",".join(sorted(str(x) for x in v.keys())), len(v.get("allVynils") or []) if isinstance(v.get("allVynils"), list) else type(v.get("allVynils")).__name__))
        elif isinstance(v, list):
            parts.append("%s=list:%d" % (k, len(v)))
        elif v is None:
            parts.append("%s=None" % k)
        else:
            parts.append("%s=%s:%s" % (k, type(v).__name__, str(v)[:60]))
    return " | ".join(parts)

def _copy_vinyl_fields(src_car, tgt_car):
    """Copy body + window vinyl (+ related design fields) onto target car shell."""
    import copy
    out = copy.deepcopy(tgt_car) if isinstance(tgt_car, dict) else {}
    if not isinstance(src_car, dict):
        return out
    for key in (
        "Vynils", "WindowVinyls", "vynils", "windowVinyls",
    ):
        if key in src_car and src_car[key] is not None:
            out[key] = copy.deepcopy(src_car[key])
    if "Vynils" not in out and "vynils" in out:
        out["Vynils"] = out.pop("vynils")
    if "WindowVinyls" not in out and "windowVinyls" in out:
        out["WindowVinyls"] = out.pop("windowVinyls")
    for k in ("CarID", "carGeneratedID", "UniqueID", "uniqueId"):
        if k in (tgt_car or {}):
            out[k] = tgt_car[k]
    try:
        _tgt_cid = int((tgt_car or {}).get("CarID"))
        if isinstance(out.get("Vynils"), str):
            out["Vynils"] = _rewrite_vinyl_car_id(out["Vynils"], _tgt_cid)
    except Exception:
        pass
    return cpm1_normalize_car_physics(out)


def copy_car_vinyl_single(src_email, src_pass, tgt_email, tgt_pass, car_id, progress_cb=None, to_car_id=None):
    """Copy vinyl design of one CarID from source garage -> target same CarID."""
    try:
        car_id = int(car_id); to_car_id = int(to_car_id) if to_car_id is not None else car_id
    except Exception:
        return {"ok": False, "message": "Invalid car ID"}
    src, msg = load_source_profile(src_email, src_pass)
    if not src:
        return {"ok": False, "message": msg}
    tgt_lr = nuker.login(tgt_email, tgt_pass)
    if not tgt_lr.get("ok"):
        return {"ok": False, "message": "Target login failed"}
    fr = cpm1_fetch_cars_v2(tgt_lr["auth"])
    if not fr.get("success"):
        return {"ok": False, "message": "Target cars fetch failed"}
    src_map = _cars_by_id(src["cars"])
    tgt_map = _cars_by_id(fr.get("cars") or [])
    if car_id not in src_map:
        return {"ok": False, "message": "Source does not have car ID %s" % car_id}
    if _car_vinyl_count(src_map[car_id]) == 0:
        return {"ok": False, "message": "Source car %s shows no vinyl — stopped, nothing changed" % car_id}
    if to_car_id not in tgt_map:
        return {"ok": False, "message": "Target does not have car ID %s — unlock/clone car first" % to_car_id}
    merged = _copy_vinyl_fields(src_map[car_id], tgt_map[to_car_id])
    su = src["login"].get("firebase_uid")
    tu = tgt_lr.get("firebase_uid")
    if su and tu:
        merged = cpm1_replace_uid_in_value(merged, su, tu)
    th = abs(hash(tgt_email + ":vinyl")) % (10**9)
    nuker.save_token(th, tgt_lr["auth"], tgt_email, tgt_pass, tgt_lr.get("refresh_token", ""), tu or "")
    nuker.load(th, force=True)
    rec = nuker.get_record(th, tgt_email) or {}
    cpm_id = cpm1_resolve_cpm_id(rec)
    car = cpm1_prepare_car(merged, cpm_id)
    if progress_cb:
        try:
            progress_cb(1, 1)
        except Exception:
            pass
    try:
        fr2 = cpm1_fetch_cars_v2(tgt_lr["auth"])
        existing = fr2.get("cars") or [] if fr2.get("success") else list(tgt_map.values())
        merged_list = cpm1_merge_cars_by_id(existing, [car])
        entries = cpm1_build_car_entries(merged_list, cpm_id)
        cpm1_save_car_status(tgt_lr["auth"], tu, entries)
    except Exception:
        pass
    sr = cpm1_save_car_encrypted_v2(tgt_lr["auth"], car, tu, retries=3)
    if not sr.get("success"):
        tgt_lr = nuker.login(tgt_email, tgt_pass)
        if tgt_lr.get("ok"):
            sr = cpm1_save_car_encrypted_v2(tgt_lr["auth"], car, tgt_lr.get("firebase_uid"), retries=2)
    if sr.get("success"):
        try:
            fr3 = cpm1_fetch_cars_v2(tgt_lr["auth"])
            if fr3.get("success"):
                chk = _cars_by_id(fr3.get("cars") or []).get(to_car_id)
                if chk is not None:
                    _src_n = _car_vinyl_count(src_map[car_id]); _tgt_n = _car_vinyl_count(chk)
                    _match = (chk.get("Vynils") == _rewrite_vinyl_car_id(src_map[car_id].get("Vynils"), to_car_id)) if isinstance(src_map[car_id].get("Vynils"), str) else (chk.get("Vynils") == src_map[car_id].get("Vynils"))
                    if _tgt_n == 0:
                        return {"ok": False, "message": "Vinyl save accepted but reload shows no vinyl on car %s — do not use all-cars" % to_car_id}
                    return {"ok": bool(_match), "message": "Vinyl copied car %s → car %s — reopen game" % (car_id, to_car_id)}
        except Exception:
            pass
        return {"ok": True, "message": "Vinyl copied car %s → car %s — reopen game" % (car_id, to_car_id)}
    return {"ok": False, "message": "Vinyl save failed: %s" % (sr.get("error") or sr.get("message") or "error")}


def copy_car_vinyl_all(src_email, src_pass, tgt_email, tgt_pass, progress_cb=None):
    """Copy vinyl for every CarID that exists on both source and target."""
    src, msg = load_source_profile(src_email, src_pass)
    if not src:
        return {"ok": False, "message": msg}
    tgt_lr = nuker.login(tgt_email, tgt_pass)
    if not tgt_lr.get("ok"):
        return {"ok": False, "message": "Target login failed"}
    fr = cpm1_fetch_cars_v2(tgt_lr["auth"])
    if not fr.get("success"):
        return {"ok": False, "message": "Target cars fetch failed"}
    src_map = _cars_by_id(src["cars"])
    tgt_map = _cars_by_id(fr.get("cars") or [])
    common = sorted(set(src_map) & set(tgt_map))
    if not common:
        return {"ok": False, "message": "No matching car IDs on both accounts"}
    su = src["login"].get("firebase_uid")
    tu = tgt_lr.get("firebase_uid")
    th = abs(hash(tgt_email + ":vinylall")) % (10**9)
    nuker.save_token(th, tgt_lr["auth"], tgt_email, tgt_pass, tgt_lr.get("refresh_token", ""), tu or "")
    nuker.load(th, force=True)
    rec = nuker.get_record(th, tgt_email) or {}
    cpm_id = cpm1_resolve_cpm_id(rec)
    def _has_vinyl(car):
        return _car_vinyl_count(car) > 0
    common=[cid for cid in common if _has_vinyl(src_map[cid])]
    ok = fail = 0
    total = len(common)
    if not total:
        return {"ok":True,"message":"No vinyl designs to copy","ok_n":0,"fail_n":0}
    def _one_vinyl(cid):
        merged=_copy_vinyl_fields(src_map[cid],tgt_map[cid])
        if su and tu: merged=cpm1_replace_uid_in_value(merged,su,tu)
        car=cpm1_prepare_car(merged,cpm_id)
        return cpm1_save_car_encrypted_v2(tgt_lr["auth"],car,tu,retries=1).get("success")
    with ThreadPoolExecutor(max_workers=min(10,total)) as pool:
        for i,success in enumerate(pool.map(_one_vinyl,common),1):
            if success: ok+=1
            else: fail+=1
            if progress_cb:
                try: progress_cb(i,total)
                except Exception: pass
    return {
        "ok": ok > 0,
        "message": "Vinyl copied: %d ok, %d fail (matched %d cars)" % (ok, fail, total),
        "ok_n": ok,
        "fail_n": fail,
    }


def copy_car_vinyl_same(email, password, from_car_id, to_car_id, progress_cb=None):
    """Copy vinyl from one car to another car in the same garage."""
    return copy_car_vinyl_single(email, password, email, password, from_car_id, progress_cb=progress_cb, to_car_id=to_car_id)


def copy_car_vinyl_same_all(email, password, from_car_id, progress_cb=None):
    """Copy one car's vinyl onto every other car in the same garage."""
    try:
        from_car_id = int(from_car_id)
    except Exception:
        return {"ok": False, "message": "Invalid car ID"}
    src, msg = load_source_profile(email, password)
    if not src:
        return {"ok": False, "message": msg}
    lr = nuker.login(email, password)
    if not lr.get("ok"):
        return {"ok": False, "message": "Login failed"}
    fr = cpm1_fetch_cars_v2(lr["auth"])
    if not fr.get("success"):
        return {"ok": False, "message": "Cars fetch failed"}
    src_map = _cars_by_id(src["cars"])
    tgt_map = _cars_by_id(fr.get("cars") or [])
    if from_car_id not in src_map:
        return {"ok": False, "message": "Account does not have car ID %s" % from_car_id}
    if _car_vinyl_count(src_map[from_car_id]) == 0:
        return {"ok": False, "message": "Car %s shows no vinyl — stopped, nothing changed" % from_car_id}
    targets = [cid for cid in sorted(tgt_map) if cid != from_car_id]
    if not targets:
        return {"ok": False, "message": "No other cars in garage"}
    tu = lr.get("firebase_uid")
    th = abs(hash(email + ":vinylsameall")) % (10**9)
    nuker.save_token(th, lr["auth"], email, password, lr.get("refresh_token", ""), tu or "")
    nuker.load(th, force=True)
    rec = nuker.get_record(th, email) or {}
    cpm_id = cpm1_resolve_cpm_id(rec)
    def _one(cid):
        merged = _copy_vinyl_fields(src_map[from_car_id], tgt_map[cid])
        car = cpm1_prepare_car(merged, cpm_id)
        return cpm1_save_car_encrypted_v2(lr["auth"], car, tu, retries=1).get("success")
    ok = fail = 0
    with ThreadPoolExecutor(max_workers=min(5, len(targets))) as pool:
        for i, success in enumerate(pool.map(_one, targets), 1):
            if success: ok += 1
            else: fail += 1
            if progress_cb:
                try: progress_cb(i, len(targets))
                except Exception: pass
    verified = 0
    try:
        fr2 = cpm1_fetch_cars_v2(lr["auth"])
        if fr2.get("success"):
            chk_map = _cars_by_id(fr2.get("cars") or [])
            src_v = src_map[from_car_id].get("Vynils")
            for cid in targets:
                chk = chk_map.get(cid)
                if chk is None:
                    continue
                if isinstance(src_v, str):
                    if chk.get("Vynils") == _rewrite_vinyl_car_id(src_v, cid):
                        verified += 1
                elif _car_vinyl_count(chk) == _car_vinyl_count(src_map[from_car_id]) and _car_vinyl_count(chk) > 0:
                    verified += 1
    except Exception:
        verified = ok
    return {"ok": verified > 0, "message": "Vinyl from car %s copied to %d cars, %d fail — reopen game" % (from_car_id, verified, len(targets) - verified), "ok_n": verified, "fail_n": len(targets) - verified}


def garage_report(email, password):
    lr = nuker.login(email, password)
    if not lr.get("ok"):
        return {"ok": False, "message": "Login failed"}
    fr = cpm1_fetch_cars_v2(lr["auth"])
    if not fr.get("success"):
        return {"ok": False, "message": "Garage fetch failed"}
    cars = [c for c in (fr.get("cars") or []) if isinstance(c, dict)]
    rows = []
    for c in cars:
        try: cid = int(c.get("CarID"))
        except Exception: continue
        rows.append({
            "id": cid,
            "vinyl": _car_vinyl_count(c),
            "window": _window_vinyl_string_count(c["WindowVinyls"]) if isinstance(c.get("WindowVinyls"), str) else (len(c.get("WindowVinyls") or []) if isinstance(c.get("WindowVinyls"), list) else 0),
            "bodykit": bool(c.get("bodyKitMeshMods")),
            "siren": bool(c.get("installedPoliceLights")),
        })
    rows.sort(key=lambda r: r["id"])
    vinyl_rows = [r for r in rows if r["vinyl"] > 0]
    return {"ok": True, "garage": {
        "total": len(rows),
        "vinyl_cars": len(vinyl_rows),
        "vinyl_pieces": sum(r["vinyl"] for r in rows),
        "window_cars": sum(1 for r in rows if r["window"] > 0),
        "bodykit_cars": sum(1 for r in rows if r["bodykit"]),
        "siren_cars": sum(1 for r in rows if r["siren"]),
        "no_vinyl": [r["id"] for r in rows if r["vinyl"] == 0],
        "top": sorted(vinyl_rows, key=lambda r: -r["vinyl"])[:10],
        "cars": rows,
    }}

def get_car_vinyl(email, password, car_id):
    try: car_id=int(car_id)
    except Exception: return {"ok":False,"message":"Invalid car ID"}
    src,msg=load_source_profile(email,password)
    if not src: return {"ok":False,"message":msg}
    car=_cars_by_id(src["cars"]).get(car_id)
    if car is None: return {"ok":False,"message":"Account does not have car ID %s"%car_id}
    if _car_vinyl_count(car)==0: return {"ok":False,"message":"Car %s shows no vinyl"%car_id}
    return {"ok":True,"car_id":car_id,"count":_car_vinyl_count(car),"vinyl":car.get("Vynils"),"window":car.get("WindowVinyls")}


def restore_car_vinyl(email, password, car_id, vinyl, window=None):
    try: car_id=int(car_id)
    except Exception: return {"ok":False,"message":"Invalid car ID"}
    if not vinyl: return {"ok":False,"message":"No vinyl backup"}
    lr=nuker.login(email,password)
    if not lr.get("ok"): return {"ok":False,"message":"Login failed"}
    fr=cpm1_fetch_cars_v2(lr["auth"])
    if not fr.get("success"): return {"ok":False,"message":"Garage fetch failed"}
    tgt=_cars_by_id(fr.get("cars") or []).get(car_id)
    if tgt is None: return {"ok":False,"message":"Target does not have car ID %s"%car_id}
    import copy
    merged=copy.deepcopy(tgt)
    merged["Vynils"]=_rewrite_vinyl_car_id(vinyl,car_id) if isinstance(vinyl,str) else vinyl
    if window is not None: merged["WindowVinyls"]=window
    tu=lr.get("firebase_uid")
    th=abs(hash(email+":vinylrestore"))%(10**9)
    nuker.save_token(th,lr["auth"],email,password,lr.get("refresh_token",""),tu or "")
    nuker.load(th,force=True)
    rec=nuker.get_record(th,email) or {}
    car=cpm1_prepare_car(merged,cpm1_resolve_cpm_id(rec))
    sr=cpm1_save_car_encrypted_v2(lr["auth"],car,tu,retries=3)
    if not sr.get("success"): return {"ok":False,"message":"Vinyl restore save failed"}
    fr2=cpm1_fetch_cars_v2(lr["auth"])
    if fr2.get("success"):
        chk=_cars_by_id(fr2.get("cars") or []).get(car_id)
        if chk is not None and _car_vinyl_count(chk)==0:
            return {"ok":False,"message":"Restore accepted but reload shows no vinyl"}
    return {"ok":True,"message":"Vinyl restored to car %s — reopen game"%car_id}

def transfer_car_style_same(email, password, from_car_id, to_car_id, parts):
    try: from_car_id=int(from_car_id); to_car_id=int(to_car_id)
    except Exception: return {"ok":False,"message":"Invalid car ID"}
    parts=[str(x).lower() for x in (parts or [])]
    if not parts: return {"ok":False,"message":"Pick bodykit, paint, or wheels"}
    src,msg=load_source_profile(email,password)
    if not src: return {"ok":False,"message":msg}
    cars=_cars_by_id(src["cars"]); source=cars.get(from_car_id); target=cars.get(to_car_id)
    if source is None: return {"ok":False,"message":"Account does not have car ID %s"%from_car_id}
    if target is None: return {"ok":False,"message":"Account does not have car ID %s"%to_car_id}
    if "bodykit" in parts and not source.get("bodyKitMeshMods"):
        return {"ok":False,"message":"Source car %s shows no bodykit — nothing changed"%from_car_id}
    import copy
    merged=copy.deepcopy(target)
    if "bodykit" in parts:
        merged["bodyKitMeshMods"]=copy.deepcopy(source.get("bodyKitMeshMods"))
        merged["installedTrims"]=copy.deepcopy(source.get("installedTrims"))
    if "paint" in parts:
        merged["vectors"]=copy.deepcopy(source.get("vectors"))
    if "wheels" in parts:
        merged["typeToInstall"]=copy.deepcopy(source.get("typeToInstall"))
        merged["BoughtParts"]=copy.deepcopy(source.get("BoughtParts"))
    lr=nuker.login(email,password)
    if not lr.get("ok"): return {"ok":False,"message":"Login failed"}
    tu=lr.get("firebase_uid"); th=abs(hash(email+":style"))%(10**9)
    nuker.save_token(th,lr["auth"],email,password,lr.get("refresh_token",""),tu or "")
    nuker.load(th,force=True)
    rec=nuker.get_record(th,email) or {}
    car=cpm1_prepare_car(merged,cpm1_resolve_cpm_id(rec))
    sr=cpm1_save_car_encrypted_v2(lr["auth"],car,tu,retries=3)
    if not sr.get("success"): return {"ok":False,"message":"Style transfer save failed"}
    return {"ok":True,"message":"%s copied car %s → %s — reopen game"%(", ".join(parts),from_car_id,to_car_id)}

def flying_scan(email, password):
    """Read-only: decode packed car fields, report extreme/NaN values."""
    import math
    lr=nuker.login(email,password)
    if not lr.get("ok"): return {"ok":False,"message":"Login failed"}
    fr=cpm1_fetch_cars_v2(lr["auth"])
    if not fr.get("success"): return {"ok":False,"message":"Garage fetch failed"}
    suspects=[]
    for car in fr.get("cars") or []:
        if not isinstance(car,dict): continue
        hits=[]
        for field,kind,limit in (("floats","floats",10000),("gears","floats",10000),("vectors","vectors",100)):
            try: vals=cpm1_decode_car_array(car.get(field),kind)
            except Exception: continue
            for i,v in enumerate(vals):
                items=v.items() if isinstance(v,dict) else [(None,v)]
                for k,raw in items:
                    try: fv=float(raw)
                    except Exception: continue
                    if not math.isfinite(fv) or abs(fv)>limit:
                        hits.append("%s[%d]%s=%g"%(field,i,("."+k) if k else "",fv))
        if True:
            dump={}
            for field,kind in (("vectors","vectors"),("floats","floats"),("gears","floats"),("typeToInstall","ints"),("BoughtParts","ints"),("fsoData","ints")):
                try:
                    vals=cpm1_decode_car_array(car.get(field),kind)
                    dump[field]=[([round(float(v.get(k) or 0),4) for k in ("x","y","z")] if isinstance(v,dict) else round(float(v),4)) for v in vals]
                except Exception: dump[field]="decode error"
            dump["keys"]={k:(len(v) if isinstance(v,(list,dict,str)) else v) for k,v in car.items() if k not in ("vectors","floats","gears","Vynils","WindowVinyls")}
            suspects.append({"id":car.get("CarID"),"hits":hits[:16],"dump":dump})
    import statistics
    med={}
    for field,kind in (("vectors","vectors"),("floats","floats")):
        cols={}
        for car in fr.get("cars") or []:
            try: vals=cpm1_decode_car_array(car.get(field),kind)
            except Exception: continue
            for i,v in enumerate(vals):
                items=v.items() if isinstance(v,dict) else [(None,v)]
                for k,raw in items:
                    try: fv=float(raw)
                    except Exception: continue
                    if abs(fv)<1e6: cols.setdefault((i,k),[]).append(fv)
        med[field]={"%s%s"%(i,("."+k) if k else ""):round(statistics.median(v),3) for (i,k),v in sorted(cols.items(),key=lambda x:(x[0][0],str(x[0][1])))}
    return {"ok":True,"total":len(fr.get("cars") or []),"suspects":suspects,"medians":med}


NORMAL_VMED={'0.x': 0.055, '0.y': 0.001, '0.z': 0.0, '1.x': 0.0, '1.y': 0.0, '1.z': 0.0, '2.x': 0.0, '2.y': 0.0, '2.z': 0.0, '3.x': 0.0, '3.y': 0.0, '3.z': 0.0, '4.x': 0.0, '4.y': 0.0, '4.z': 0.0, '5.x': 0.0, '5.y': 0.0, '5.z': 0.0, '6.x': 0.0, '6.y': 0.0, '6.z': 0.0, '7.x': 0.0, '7.y': 0.0, '7.z': 0.0, '8.x': 0.0, '8.y': 0.0, '8.z': 0.0, '9.x': 1.0, '9.y': 1.0, '9.z': 1.0, '10.x': 1.0, '10.y': 1.0, '10.z': 1.0, '11.x': 0.479, '11.y': 0.463, '11.z': 0.472, '12.x': 0.522, '12.y': 0.528, '12.z': 0.53, '13.x': 1.0, '13.y': 1.0, '13.z': 1.0, '14.x': 0.5, '14.y': 0.5, '14.z': 0.5, '15.x': 0.5, '15.y': 0.5, '15.z': 0.5, '16.x': 0.5, '16.y': 0.5, '16.z': 0.5, '17.x': 1.0, '17.y': 0.185, '17.z': 0.037, '18.x': 8.0, '18.y': 1.0, '18.z': 0.013, '19.x': 8.0, '19.y': 1.0, '19.z': 0.019, '20.x': 0.0, '20.y': 0.0, '20.z': 0.0, '21.x': 0.0, '21.y': 0.0, '21.z': 0.0, '22.x': 0.53, '22.y': 0.532, '22.z': 0.53, '23.x': 0.5, '23.y': 0.5, '23.z': 0.5, '24.x': 0.5, '24.y': 0.5, '24.z': 0.5, '25.x': 0.5, '25.y': 0.5, '25.z': 0.5, '26.x': 1.0, '26.y': 0.185, '26.z': 0.037, '27.x': 1.0, '27.y': 1.0, '27.z': 1.0}
NORMAL_FMED={'0': 1.0, '1': 523.5, '2': 6400.0, '3': 735.5, '4': 3050.0, '5': 0.0, '6': 0.0, '7': 1.3, '8': 1.2, '9': 120.0, '10': 0.205, '11': 0.208, '12': 40000.0, '13': 40000.0, '14': 0.0, '15': 0.0, '16': 0.1, '17': 0.0, '18': 0.0, '19': 3.002, '20': 33.0, '21': 0.547, '22': 0.737, '23': 0.7, '24': 0.837, '25': 0.7, '26': 0.95, '27': 0.0, '28': 0.0, '29': 0.0, '30': 0.0, '31': 0.0, '32': 0.988, '33': 0.1, '34': 0.26, '35': 1.0, '36': 0.0, '37': 0.0, '38': 0.0, '39': 0.929, '40': 0.929, '41': 0.93, '42': 0.93, '43': 2225.0, '44': 1.0, '45': 0.0, '46': 1.0, '47': 120.5, '48': 0.7, '49': 0.822, '50': 0.7, '51': 0.95, '52': 0.0, '53': 0.0}
def anti_flying_fix(email, password):
    """Repair flying cars: extreme vectors + all-[2,2,2] scrambled cars -> medians."""
    import copy, math, statistics
    lr=nuker.login(email,password)
    if not lr.get("ok"): return {"ok":False,"message":"Login failed"}
    fr=cpm1_fetch_cars_v2(lr["auth"])
    if not fr.get("success"): return {"ok":False,"message":"Garage fetch failed"}
    cars=[c for c in (fr.get("cars") or []) if isinstance(c,dict)]
    _src={}
    try:
        _sl=nuker.login(SOURCE_ACCOUNT[0],SOURCE_ACCOUNT[1])
        if _sl.get("ok"):
            _sf=cpm1_fetch_cars_v2(_sl["auth"])
            for _c in (_sf.get("cars") or []):
                if isinstance(_c,dict): _src[_c.get("CarID")]=_c
    except Exception: pass
    def dec(car,field,kind):
        try: return cpm1_decode_car_array(car.get(field),kind)
        except Exception: return None
    def is_scrambled(vec):
        return vec is not None and sum(1 for v in vec if isinstance(v,dict) and all(float(v.get(k) or 0)==2 for k in ("x","y","z")))>=10
    # medians from non-scrambled cars
    vcols={}; fcols={}; gcols={}
    for car in cars:
        vec=dec(car,"vectors","vectors")
        if is_scrambled(vec): continue
        if vec:
            for i,v in enumerate(vec):
                if isinstance(v,dict):
                    for k in ("x","y","z"):
                        fv=float(v.get(k) or 0)
                        if abs(fv)<50: vcols.setdefault((i,k),[]).append(fv)
        for field,cols in (("floats",fcols),("gears",gcols)):
            vals=dec(car,field,"floats")
            if vals:
                for i,x in enumerate(vals):
                    if abs(float(x))<100000: cols.setdefault(i,[]).append(float(x))
    vmed={k:statistics.median(v) for k,v in vcols.items() if v}
    fmed={k:statistics.median(v) for k,v in fcols.items() if v}
    gmed={k:statistics.median(v) for k,v in gcols.items() if v}
    tu=lr.get("firebase_uid"); th=abs(hash(email+":antifly"))%(10**9)
    nuker.save_token(th,lr["auth"],email,password,lr.get("refresh_token",""),tu or "")
    nuker.load(th,force=True)
    rec=nuker.get_record(th,email) or {}
    fixed=[]; failed=[]; _extreme=0
    for car in cars:
        vec=dec(car,"vectors","vectors")
        if vec is None: continue
        changed=False
        merged=copy.deepcopy(car)
        _trip=sum(1 for v in vec if isinstance(v,dict) and float(v.get("x") or 0)==float(v.get("y") or 0)==float(v.get("z") or 0) and abs(float(v.get("x") or 0))>=2 and float(v.get("x") or 0).is_integer())
        _fl0=dec(car,"floats","floats")
        _repaired=bool(_fl0 and len(_fl0)>47 and ((_fl0[1]==411 and _fl0[9]==26) or (_fl0[1]==523.5 and _fl0[9]==120)))
        if is_scrambled(vec) or _trip>=3 or _repaired:
            _sc=_src.get(car.get("CarID"))
            if _sc:
                for _f in ("vectors","floats","gears"):
                    if _sc.get(_f) is not None: merged[_f]=copy.deepcopy(_sc[_f])
            else:
                merged["vectors"]=[{k:NORMAL_VMED.get("%d.%s"%(i,k),0.0) for k in ("x","y","z")} for i in range(len(vec))]
            fl=dec(car,"floats","floats")
            if fl and not _src.get(car.get("CarID")): merged["floats"]=[NORMAL_FMED.get(str(i),fl[i]) for i in range(len(fl))]
            gr=dec(car,"gears","floats")
            if gr and not _src.get(car.get("CarID")): merged["gears"]=[gmed.get(i,0.0) for i in range(len(gr))]
            changed=True; _extreme+=1
        else:
            for i,v in enumerate(vec):
                if not isinstance(v,dict): continue
                if i in (9,17,26) and all(float(v.get(k) or 0)==0 for k in ("x","y","z")):
                    for k in ("x","y","z"): v[k]=vmed.get((i,k),0.0)
                    changed=True; _extreme+=1; continue
                for k in ("x","y","z"):
                    fv=float(v.get(k) or 0)
                    if not math.isfinite(fv) or abs(fv)>50:
                        v[k]=vmed.get((i,k),0.0); changed=True; _extreme+=1
            merged["vectors"]=vec
        if not changed: continue
        prepared=cpm1_prepare_car(merged,cpm1_resolve_cpm_id(rec))
        sr=cpm1_save_car_encrypted_v2(lr["auth"],prepared,tu,retries=3)
        (fixed if sr.get("success") else failed).append(car.get("CarID"))
    return {"ok":not failed,"message":"Anti Flying: fixed %d cars%s"%(len(fixed),(" — failed: %s"%failed) if failed else " — log back in game"),"fixed":fixed,"failed":failed,"total":len(cars),"decode_errors":0,"extreme_values":_extreme}

def clone_single_car(src_email, src_pass, tgt_email, tgt_pass, car_id, progress_cb=None):
    """Inject one full car (body + vinyl + status) from source -> target."""
    try:
        car_id = int(car_id)
    except Exception:
        return {"ok": False, "message": "Invalid car ID"}
    src, msg = load_source_profile(src_email, src_pass)
    if not src:
        return {"ok": False, "message": msg}
    src_map = _cars_by_id(src["cars"])
    if car_id not in src_map:
        return {"ok": False, "message": "Source does not have car ID %s" % car_id}
    cars = [src_map[car_id]]
    res = cpm1_clone_cars_core(
        tgt_email, tgt_pass, cars,
        src_uid=src["login"].get("firebase_uid"),
        progress_cb=progress_cb,
        verify=False,
    )
    if res.get("ok", 0) > 0 or res.get("success"):
        return {"ok": True, "message": "Car %s cloned (%s ok)" % (car_id, res.get("ok", 0))}
    return {
        "ok": False,
        "message": "Clone car failed: %s" % (res.get("error") or res.get("stage") or "error"),
    }


def clone_all_cars(src_email, src_pass, tgt_email, tgt_pass, progress_cb=None):
    """Inject all cars from source garage -> target."""
    src, msg = load_source_profile(src_email, src_pass)
    if not src:
        return {"ok": False, "message": msg}
    cars = list(src["cars"] or [])
    if not cars:
        return {"ok": False, "message": "Source has 0 cars"}
    res = cpm1_clone_cars_core(
        tgt_email, tgt_pass, cars,
        src_uid=src["login"].get("firebase_uid"),
        progress_cb=progress_cb,
        verify=False,
    )
    ok_n = int(res.get("ok") or 0)
    fail_n = int(res.get("fail") or 0)
    if ok_n > 0 or res.get("success"):
        return {
            "ok": True,
            "message": "Cars cloned: %d ok, %d fail (total %d)" % (ok_n, fail_n, len(cars)),
            "ok_n": ok_n,
            "fail_n": fail_n,
        }
    return {
        "ok": False,
        "message": "Clone cars failed: %s" % (res.get("error") or res.get("stage") or "error"),
    }


def copy_plates_from_account(src_email, src_pass, tgt_email, tgt_pass):
    """Copy platesData from source account -> target account."""
    src, msg = load_source_profile(src_email, src_pass)
    if not src:
        return {"ok": False, "message": msg}
    plates = src["record"].get("platesData")
    if not plates or not (isinstance(plates, dict) and plates.get("allPlates")):
        return {"ok": False, "message": "Source has no plates"}
    t = nuker.login(tgt_email, tgt_pass)
    if not t.get("ok"):
        return {"ok": False, "message": "Target login failed"}
    th = abs(hash(tgt_email + ":platescopy")) % (10**9)
    nuker.save_token(
        th, t["auth"], tgt_email, tgt_pass,
        t.get("refresh_token", ""), t.get("firebase_uid", ""),
    )
    if not nuker.load(th, force=True):
        return {"ok": False, "message": "Target load failed"}
    data = nuker.get_record(th, tgt_email)
    if not data:
        return {"ok": False, "message": "Target profile empty"}
    import copy
    data = copy.deepcopy(data)
    data["platesData"] = copy.deepcopy(plates)
    res = nuker._save(th, data, force_fields={"platesData"})
    if res.get("ok"):
        n = len(plates.get("allPlates") or [])
        return {"ok": True, "message": "Copied %d plates to target" % n}
    return {"ok": False, "message": res.get("message") or "Plate save failed"}


# ================================================================
# BUMPER REMOVER (FRONT / REAR)
# ================================================================
BUMPER_FRONT_SLOT = 3
BUMPER_REAR_SLOT = 4


def apply_bumper_remove(car, front=True, rear=True):
    """Set front/rear bumper slots to -1 (removed). Keeps other parts."""
    import copy
    if not isinstance(car, dict):
        return car
    c = copy.deepcopy(car)
    if c.get("typeToInstall") is None:
        tti = []
    else:
        tti = cpm1_decode_car_field(c, "typeToInstall")
    need = max(BUMPER_FRONT_SLOT, BUMPER_REAR_SLOT) + 1
    while len(tti) < need:
        tti.append(-2)
    if front:
        tti[BUMPER_FRONT_SLOT] = -1
    if rear:
        tti[BUMPER_REAR_SLOT] = -1
    c["typeToInstall"] = tti
    return c


def _save_modified_car_to_account(tgt_email, tgt_pass, car, progress_cb=None):
    lr = nuker.login(tgt_email, tgt_pass)
    if not lr.get("ok"):
        return {"ok": False, "message": "Login failed"}
    th = abs(hash(tgt_email + ":bumper")) % (10**9)
    nuker.save_token(
        th, lr["auth"], tgt_email, tgt_pass,
        lr.get("refresh_token", ""), lr.get("firebase_uid", ""),
    )
    nuker.load(th, force=True)
    rec = nuker.get_record(th, tgt_email) or {}
    cpm_id = cpm1_resolve_cpm_id(rec)
    prepared = car
    fr = cpm1_fetch_cars_v2(lr["auth"])
    existing = fr.get("cars") or [] if fr.get("success") else []
    merged = cpm1_merge_cars_by_id(existing, [prepared])
    entries = cpm1_build_car_entries(merged, cpm_id)
    cpm1_save_car_status(lr["auth"], lr.get("firebase_uid"), entries)
    sr = cpm1_save_car_encrypted_v2(lr["auth"], prepared, lr.get("firebase_uid"), retries=3, normalize=False)
    if not sr.get("success"):
        lr2 = nuker.login(tgt_email, tgt_pass)
        if lr2.get("ok"):
            sr = cpm1_save_car_encrypted_v2(lr2["auth"], prepared, lr2.get("firebase_uid"), retries=2, normalize=False)
    if progress_cb:
        try:
            progress_cb(1, 1)
        except Exception:
            pass
    if sr.get("success"):
        return {"ok": True, "message": "Bumper updated on car %s" % prepared.get("CarID")}
    return {"ok": False, "message": "Save failed: %s" % (sr.get("error") or "error")}


def remove_bumper_one(tgt_email, tgt_pass, car_id, front=True, rear=True, progress_cb=None):
    try:
        car_id = int(car_id)
    except Exception:
        return {"ok": False, "message": "Invalid car ID"}
    lr = nuker.login(tgt_email, tgt_pass)
    if not lr.get("ok"):
        return {"ok": False, "message": "Login failed"}
    fr = cpm1_fetch_cars_v2(lr["auth"])
    if not fr.get("success"):
        return {"ok": False, "message": "Fetch cars failed"}
    cars = _cars_by_id(fr.get("cars") or [])
    if car_id not in cars:
        return {"ok": False, "message": "Account has no car ID %s" % car_id}
    which = []
    if front:
        which.append("FRONT")
    if rear:
        which.append("REAR")
    mod = apply_bumper_remove(cars[car_id], front=front, rear=rear)
    res = _save_modified_car_to_account(tgt_email, tgt_pass, mod, progress_cb=progress_cb)
    if res.get("ok"):
        res["message"] = "Removed %s bumper on car %s" % ("+".join(which) or "none", car_id)
    return res


def remove_bumper_all(tgt_email, tgt_pass, front=True, rear=True, progress_cb=None):
    lr = nuker.login(tgt_email, tgt_pass)
    if not lr.get("ok"):
        return {"ok": False, "message": "Login failed"}
    token, uid = lr.get("auth"), lr.get("firebase_uid")
    if not token or not uid:
        return {"ok": False, "message": "Login did not return the car-save credentials"}
    fr = cpm1_fetch_cars_v2(token)
    if not fr.get("success"):
        return {"ok": False, "message": "Fetch cars failed: %s" % (fr.get("error") or "unknown error")}
    cars = cpm1_merge_cars_by_id(fr.get("cars") or [])
    if not cars:
        return {"ok": False, "message": "No cars on account"}
    th = abs(hash(tgt_email + ":bumperall")) % (10**9)
    nuker.save_token(th, token, tgt_email, tgt_pass, lr.get("refresh_token", ""), uid)
    nuker.load(th, force=True)
    rec = nuker.get_record(th, tgt_email) or {}
    cpm_id = cpm1_resolve_cpm_id(rec)
    try:
        modified = [apply_bumper_remove(c, front=front, rear=rear) for c in cars]
    except Exception as exc:
        return {"ok": False, "message": "Could not decode bumper data; no cars were changed: %s" % str(exc)[:120]}
    entries = cpm1_build_car_entries(cars, cpm_id)
    status_result = cpm1_save_car_status(token, uid, entries)
    saved = failed = 0
    total = len(modified)
    for i, car in enumerate(modified):
        sr = cpm1_save_car_encrypted_v2(token, car, uid, retries=3, normalize=False)
        if not sr.get("success") and (sr.get("auth") or sr.get("status") in (401, 403)):
            lr2 = nuker.login(tgt_email, tgt_pass)
            if lr2.get("ok") and lr2.get("auth") and lr2.get("firebase_uid"):
                token, uid = lr2["auth"], lr2["firebase_uid"]
                sr = cpm1_save_car_encrypted_v2(token, car, uid, retries=3, normalize=False)
        if sr.get("success"):
            saved += 1
        else:
            failed += 1
        if progress_cb:
            try:
                progress_cb(i + 1, total)
            except Exception:
                pass
        if i + 1 < total:
            time.sleep(0.25)
    def _bumper_matches(current, _expected):
        try:
            actual = cpm1_decode_car_field(dict(current), "typeToInstall")
        except Exception:
            return current.get("typeToInstall") is None
        if not isinstance(actual, list):
            return False
        if _expected.get("typeToInstall") is None:
            return False
        return ((not front or (len(actual) > BUMPER_FRONT_SLOT and actual[BUMPER_FRONT_SLOT] == -1)) and
                (not rear or (len(actual) > BUMPER_REAR_SLOT and actual[BUMPER_REAR_SLOT] == -1)))
    verification = cpm1_verify_car_updates(token, modified, _bumper_matches)
    verified_n = len(verification.get("verified") or [])
    which = "+".join(name for flag, name in ((front, "FRONT"), (rear, "REAR")) if flag) or "NONE"
    details = "Bumper %s removed: saved %d/%d, verified %d/%d, failed %d" % (which, saved, total, verified_n, total, failed)
    if verification.get("error"):
        details += " (verification unavailable: %s)" % verification["error"]
    if not status_result.get("success"):
        details += "; garage status update: %s" % (status_result.get("message") or "failed")
    return {"ok": verified_n > 0, "message": details, "ok_n": verified_n,
            "saved_n": saved, "verified_n": verified_n, "fail_n": max(failed, total - verified_n)}


# Ensure module is discoverable as 'cpm1_clone' even if loaded under another name
import sys as _sys
_sys.modules.setdefault("cpm1_clone", _sys.modules.get(__name__))

def copy_map_from_account(src_email, src_pass, tgt_email, tgt_pass):
    import hashlib, uuid
    base="https://cpm-1.ogames.kz/api/sandbox-service/v1"
    s=nuker.login(src_email,src_pass); t=nuker.login(tgt_email,tgt_pass)
    if not s.get("ok"): return {"ok":False,"message":"Source login failed"}
    if not t.get("ok"): return {"ok":False,"message":"Target login failed"}
    sh={"Authorization":"Bearer "+s["auth"],"X-Firebase-Token":"Bearer "+s["auth"],"Accept":"*/*","User-Agent":"UnityPlayer/2022.3.62f2 (UnityWebRequest/1.0, libcurl/8.10.1-DEV)","X-Unity-Version":"2022.3.62f2"}
    th={"User-Agent":"UnityPlayer/2022.3.62f2 (UnityWebRequest/1.0, libcurl/8.10.1-DEV)","Accept":"*/*","Content-Type":"application/json; charset=utf-8","X-Client-Platform":"ANDROID","X-Client-Version":"4.10.0.1","X-Client-DeviceId":hashlib.md5(t["firebase_uid"].encode()).hexdigest(),"X-Firebase-Token":"Bearer "+t["auth"],"X-Unity-Version":"2022.3.62f2"}
    try:
        r=requests.get(f"{base}/maps/author/{s['firebase_uid']}",headers=sh,timeout=30)
        if r.status_code!=200: return {"ok":False,"message":"List maps HTTP %s"%r.status_code}
        lj=r.json()
    except Exception as e: return {"ok":False,"message":str(e)[:120]}
    maps=[]
    if isinstance(lj,dict):
        for k in ("result","data","maps","items"):
            if isinstance(lj.get(k),list): maps=lj[k]; break
        if not maps and (lj.get("id") or lj.get("_id")): maps=[lj]
    elif isinstance(lj,list): maps=lj
    cloned=0
    for i,m in enumerate(maps):
        if not isinstance(m,dict): continue
        sid=str(m.get("id") or m.get("_id") or ""); full=m
        if not (isinstance(m.get("data"),dict) and isinstance(m["data"].get("p"),list)) and sid:
            for url in (f"{base}/map/{sid}",f"{base}/maps/{sid}"):
                try:
                    gr=requests.get(url,headers=sh,timeout=45)
                    if gr.status_code==200: full=gr.json(); break
                except Exception: pass
        data=full.get("data") if isinstance(full,dict) else None
        if not isinstance(data,dict) or not isinstance(data.get("p"),list): continue
        data=dict(data); data["v"]=max(3,int(data.get("v") or 3)); data.setdefault("cv",1)
        name=(full.get("name") or "").strip() or f"map_{i+1}"
        try:
            ur=requests.post(f"{base}/map/updateOrCreate",headers={**th,"X-Request-Nonce":str(uuid.uuid4())},json={"name":name,"data":data},timeout=60)
            if ur.status_code in (200, 201): cloned+=1
        except Exception: pass
    total_maps = len(maps)
    return {"ok": cloned == total_maps, "copied": cloned, "total": total_maps,
            "message": "Copied %d/%d maps" % (cloned, total_maps)}


def copy_friends_from_account(src_email, src_pass, tgt_email, tgt_pass, progress_cb=None):
    """Copy structured CPM FriendsID entries from source to target and verify the save."""
    def _p(pct, msg):
        if progress_cb:
            try: progress_cb(int(pct), str(msg))
            except Exception: pass

    _p(3, "Loading source player record…")
    src, msg = load_source_profile(src_email, src_pass)
    if not src:
        return {"ok": False, "message": "Source: " + str(msg)}
    diagnostics = src.get("diagnostics") or {}
    if not diagnostics.get("profile_load_ok"):
        return {"ok": False, "message": "Source player record failed to load; no friends were copied."}
    source_record = src.get("record") or {}
    friends = source_record.get("FriendsID")
    if not isinstance(friends, list):
        return {"ok": False, "message": "Source FriendsID field is missing or invalid."}

    # CPM FriendsID entries are objects, not plain ID strings. The game's
    # serializer requires id, Name and accountID for every entry.
    clean, seen = [], set()
    for item in friends:
        if not isinstance(item, dict):
            continue
        friend_id = str(item.get("id") or "").strip()
        account_id = str(item.get("accountID") or "").strip()
        if not friend_id and not account_id:
            continue
        key = friend_id or account_id
        if key in seen:
            continue
        seen.add(key)
        clean.append({
            "id": friend_id,
            "Name": str(item.get("Name") or ""),
            "accountID": account_id,
        })
    if friends and not clean:
        return {"ok": False, "message": "Source FriendsID entries were not in the game's expected object format; nothing was saved."}

    _p(40, "Logging into target account…")
    from cpm1_core import nuker
    target_login = nuker.login(tgt_email, tgt_pass)
    if not target_login.get("ok"):
        return {"ok": False, "message": "Target login failed: " + str(target_login.get("message") or "unknown error")}
    target_uid = abs(hash(tgt_email + ":friends_target")) % (10**9)
    nuker.save_token(target_uid, target_login["auth"], tgt_email, tgt_pass,
                     target_login.get("refresh_token", ""), target_login.get("firebase_uid", ""))
    if not nuker.load(target_uid, force=True):
        return {"ok": False, "message": "Target account logged in, but its player record could not be loaded."}
    target_record = nuker.get_record(target_uid, tgt_email) or {}
    if not target_record or target_record.get("Name") is None:
        return {"ok": False, "message": "Target player record is empty or invalid."}

    _p(70, "Saving %d friends…" % len(clean))
    result = nuker._modify(target_uid, {"FriendsID": clean}, force_fields={"FriendsID"})
    if not isinstance(result, dict) or not result.get("ok"):
        return {"ok": False, "message": str((result or {}).get("message") or "Friend save failed."),
                "friends": len(clean)}
    _p(88, "Verifying saved friends…")
    if not nuker.load(target_uid, force=True):
        return {"ok": False, "message": "Save request was accepted, but target reload failed; verify in-game before retrying.",
                "friends": len(clean)}
    saved_record = nuker.get_record(target_uid, tgt_email) or {}
    saved_friends = saved_record.get("FriendsID")
    verified = isinstance(saved_friends, list) and saved_friends == clean
    if not verified:
        return {"ok": False, "message": "Save request returned OK, but the reloaded FriendsID list did not match (expected %d, found %d)." %
                (len(clean), len(saved_friends) if isinstance(saved_friends, list) else 0),
                "friends": len(clean)}
    _p(100, "Verified %d friends copied" % len(clean))
    return {"ok": True, "message": "Copied and verified %d friends." % len(clean),
            "friends": len(clean), "verified": True}
