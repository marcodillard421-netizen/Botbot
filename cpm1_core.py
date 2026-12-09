import os, re, time, json, hashlib, zlib, sqlite3, secrets, html, threading, struct, base64
from copy import deepcopy
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime, timedelta
import requests, urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
try:
    import brotli
    HAS_BROTLI = True
except ImportError:
    brotli = None
    HAS_BROTLI = False
try:
    from Crypto.Cipher import AES
    from Crypto.Util.Padding import pad, unpad
    HAS_CRYPTO = True
except ImportError:
    HAS_CRYPTO = False

FK = "AIzaSyBW1ZbMiUeDZHYUO2bY8Bfnf5rRgrQGPTM"
LOAD_URL = "https://europe-west1-cp-multiplayer.cloudfunctions.net/GetPlayerRecords3"
SAVE_URL = "https://europe-west1-cp-multiplayer.cloudfunctions.net/SavePlayerRecordsPartially8"
# The rating function is SetUserRating4 in us-central1. SetUserRating5
# does not exist in either region (Google HTML 404 in both, confirmed
# live), so 4 comes first and the 5s are only last-resort fallbacks.
# SetUserRating4 and SetUserRating5 both 404 in both regions (confirmed
# live 2026-12-08), so probe the neighbouring versions/names in order.
# The first endpoint that answers non-404 is cached for the process, so
# bulk clone does not re-probe for every account.
_RANK_NAMES = [
    "SetUserRating6", "SetUserRating7", "SetUserRating8",
    "SetUserRating9", "SetUserRating10", "SetUserRating3",
    "SetUserRating", "UpdateUserRating", "SaveUserRating",
    "SetUserRating4", "SetUserRating5",
]
RANK_URLS = [
    "https://%s-cp-multiplayer.cloudfunctions.net/%s" % (region, name)
    for name in _RANK_NAMES
    for region in ("us-central1", "europe-west1")
]
RANK_URL = RANK_URLS[0]
_WORKING_RANK_URL = None
DIAGNOSTIC_VERSION = "diag-v1"
_RANK_DIAG_LOCK = threading.Lock()
_RANK_404_CACHE_UNTIL = 0.0
_RANK_404_ATTEMPTS = []
_WORKING_RANK_VARIANT = None
_RANK_REJECT_CACHE_UNTIL = 0.0
_RANK_REJECT_ATTEMPTS = []

def _diag_clean(value, limit=180):
    """Clean server text for diagnostics without copying credentials."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", str(value or "")))
    text = " ".join(text.split())
    # Defence in depth: diagnostics must never echo bearer tokens or
    # email/password-looking pairs if a server reflects request data.
    text = re.sub(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+", "Bearer <redacted>", text)
    text = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}:\S+", "<redacted-credentials>", text)
    return text[:limit]

def _diag_response(result):
    """Summarise a game API response using status/result/keys only."""
    if not isinstance(result, dict):
        return {"type": type(result).__name__}
    out = {
        "http_status": result.get("_http_status"),
        "response_keys": sorted(str(k) for k in result.keys() if k != "_http_status")[:20],
    }
    for key in ("result", "ok", "success"):
        if key in result and isinstance(result.get(key), (bool, int, float, str)):
            out[key] = _diag_clean(result.get(key), 80)
        elif key == "result" and isinstance(result.get(key), dict):
            nested = result[key]
            out["result_keys"] = sorted(str(k) for k in nested.keys())[:20]
            for nested_key in ("result", "ok", "success"):
                if isinstance(nested.get(nested_key), (bool, int, float, str)):
                    out["nested_" + nested_key] = _diag_clean(nested.get(nested_key), 80)
    detail = result.get("message") or result.get("error") or result.get("raw") or ""
    if detail:
        out["detail"] = _diag_clean(detail)
    return out

def _equipment_counts(equipment):
    slots = ["hair", "face", "beard", "cap", "mask", "top", "gloves", "bag", "pants", "shoes", "glasses"]
    equipment = equipment if isinstance(equipment, dict) else {}
    counts = {}
    for slot in slots:
        value = equipment.get(slot)
        counts[slot] = len(value) if isinstance(value, list) else 0
    selected = equipment.get("SelectedEquipments")
    counts["SelectedEquipments"] = len(selected) if isinstance(selected, list) else 0
    try:
        counts["Gender"] = int(equipment.get("Gender", 0))
    except Exception:
        counts["Gender"] = None
    counts["total_items"] = sum(counts[slot] for slot in slots)
    return counts

def _payload_diagnostics(record, force_fields=None, equipment_header=13, original=None):
    """Field IDs/names and byte lengths only; never payload values."""
    fields = []
    forced = set(force_fields or [])
    for fid, key in FIELD_MAPPING:
        value = (record or {}).get(key)
        if value is None:
            continue
        if forced:
            if key not in forced:
                continue
        elif original is not None and not _field_modified(value, original.get(key)):
            continue
        if key == "allData" and not (isinstance(value, (str, dict)) and len(value) > 0):
            continue
        try:
            raw = serialize_field(fid, value, equipment_header=equipment_header, key=key)
        except Exception as exc:
            fields.append({"id": fid, "name": key, "serialize_error": _diag_clean(exc, 100)})
            continue
        if raw is not None:
            item = {"id": fid, "name": key, "bytes": len(raw)}
            if fid in (41, 42):
                item["equipment_header"] = equipment_header
                item["equipment_counts"] = _equipment_counts(value)
            fields.append(item)
    return {"fields": fields, "field_count": len(fields),
            "raw_field_bytes": sum(int(f.get("bytes") or 0) for f in fields)}
MAX_MONEY = 50_000_000
MAX_COIN = 500_000
GAME_HEADERS = {
    "Accept": "*/*",
    "Accept-Encoding": "gzip",
    "Content-Type": "application/json",
    "User-Agent": "UnityPlayer/2022.3.62f2 (UnityWebRequest/1.0, libcurl/8.10.1-DEV)",
    "X-Unity-Version": "2022.3.62f2",
}
http_session = requests.Session()
adapter = requests.adapters.HTTPAdapter(pool_connections=50, pool_maxsize=400, max_retries=3)
http_session.mount("https://", adapter)

USE_MONGO = False
db_path = "cpm_web.db"
tokens_col = users_col = premium_col = admins_col = user_data_col = None

with sqlite3.connect(db_path, timeout=30.0) as c:
    c.execute("CREATE TABLE IF NOT EXISTS tokens (user_id INTEGER PRIMARY KEY, auth_token TEXT, email TEXT, password TEXT, refresh_token TEXT, firebase_uid TEXT, token_expires_at REAL)")
    c.execute("CREATE TABLE IF NOT EXISTS user_data (cache_key TEXT PRIMARY KEY, email TEXT, data_json TEXT, saved_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
    c.execute("""CREATE TABLE IF NOT EXISTS license_keys (
        key_code TEXT PRIMARY KEY, max_devices INTEGER DEFAULT 1, devices TEXT DEFAULT '[]',
        expires_at REAL DEFAULT 0, created_at REAL, created_by TEXT, active INTEGER DEFAULT 1)""")
    c.execute("CREATE TABLE IF NOT EXISTS user_keys (session_id TEXT PRIMARY KEY, key_code TEXT, activated_at REAL)")
    c.execute("CREATE TABLE IF NOT EXISTS admins (username TEXT PRIMARY KEY, password TEXT)")
    c.commit()

def make_xor_key(uid: str) -> bytes:
    chars = list(str(uid or ""))
    if len(chars) >= 9: chars[1], chars[8] = chars[8], chars[1]
    if len(chars) >= 3: chars.pop(2)
    if len(chars) >= 5: chars.append(chars[4])
    return "".join(chars).encode("utf-8") or b"0"

def xor_bytes(data: bytes, key: bytes) -> bytes: return bytes(data[i] ^ key[i % len(key)] for i in range(len(data)))

def decompress(data: bytes):
    if HAS_BROTLI:
        try: return brotli.decompress(data)
        except: pass
    for args in ((zlib.MAX_WBITS | 16,), tuple()):
        try: return zlib.decompress(data, *args)
        except: pass
    return None

def decrypt_aes(data: bytes, key: bytes):
    if not HAS_CRYPTO: return None
    try: return unpad(AES.new(key[:16], AES.MODE_CBC, b"\x00" * 16).decrypt(data), 16)
    except: return None

def _md5(text: str) -> bytes: return hashlib.md5(str(text).encode()).digest()
def _sha1(text: str) -> bytes: return hashlib.sha1(str(text).encode()).digest()[:16]
def build_aes_keys(uid: str, password: str = None, email: str = None) -> list:
    keys = [_md5("olzhas_carparking")]
    if password: keys.extend([_md5(password), _sha1(password)])
    if uid: keys.extend([_md5(uid), _sha1(uid)])
    if email: keys.append(_md5(email))
    return keys

class Reader:
    def __init__(self, data: bytes): self.buf, self.pos = data, 0
    def has_bytes(self, n: int) -> bool: return self.pos + n <= len(self.buf)
    def read_byte(self) -> int:
        if not self.has_bytes(1): return 0
        v = self.buf[self.pos]; self.pos += 1; return v
    def read_int(self) -> int:
        if not self.has_bytes(4): self.pos = len(self.buf); return 0
        v = struct.unpack_from("<i", self.buf, self.pos)[0]; self.pos += 4; return v
    def read_float(self) -> float:
        if not self.has_bytes(4): self.pos = len(self.buf); return 0.0
        v = struct.unpack_from("<f", self.buf, self.pos)[0]; self.pos += 4; return v
    def read_string(self) -> str:
        marker = self.read_int()
        if marker in (0, -1): return ""
        length = (-marker) - 1 if marker < -1 else marker
        if marker < -1: self.read_int()
        length = max(0, min(length, 1000000))
        if not self.has_bytes(length): return ""
        text = self.buf[self.pos:self.pos + length].decode("utf-8", errors="replace")
        self.pos += length
        return text.replace("\x00", "").strip()
    def read_list(self, item_fn):
        count = self.read_int()
        if count <= 0 or count > 1000000: return []
        res = []
        for _ in range(count):
            if self.pos >= len(self.buf): break
            val = item_fn()
            if val is not None: res.append(val)
        return res
    def read_dict(self) -> dict:
        count = self.read_int()
        if count <= 0 or count > 1000000: return {}
        return {self.read_int(): self.read_int() for _ in range(count) if self.pos < len(self.buf)}
    def read_equipment(self, extra_byte=False):
        _start = self.pos
        header = self.read_byte()
        LAST_EQUIPMENT_HEADERS.append(header)
        if header == 0: return None
        _eq = {k: self.read_list(self.read_int) for k in ["hair", "face", "beard", "cap", "mask", "top", "gloves", "bag", "pants", "shoes", "glasses"]}
        _n = self.read_int()
        if extra_byte: self.read_byte()
        _eq["SelectedEquipments"] = [self.read_int() for _ in range(max(0, min(_n, 100)) - (1 if extra_byte else 0))] + ([self.read_byte()] if extra_byte and _n else [])
        _eq["Gender"] = (self.read_byte(), self.read_byte(), self.read_int())[2] if extra_byte else self.read_int()
        LAST_EQUIPMENT_RAW.append(self.buf[_start:self.pos][-90:].hex())
        return _eq

LAST_EQUIPMENT_HEADERS = []
LAST_EQUIPMENT_RAW = []
LAST_AFTER_FEMALE_RAW = []
LAST_RECORD_DIAG = []

def parse_player(buf: bytes) -> dict:
    LAST_EQUIPMENT_HEADERS.clear(); LAST_EQUIPMENT_RAW.clear(); LAST_AFTER_FEMALE_RAW.clear(); LAST_RECORD_DIAG.clear(); LAST_RECORD_DIAG.append({"len": len(buf), "head": buf[:80].hex()})
    r = Reader(buf)
    if r.read_byte() == 0: return None
    player = {"Name": r.read_string(), "money": r.read_int(), "coin": r.read_int(), "localID": r.read_string(), "boughtFsos": r.read_list(r.read_int)}
    player["FriendsID"] = r.read_list(lambda: (r.read_byte(), {"id": r.read_string(), "Name": r.read_string(), "accountID": r.read_string()})[1])
    player.update({"LevelsDoneTime": r.read_list(r.read_float), "floats": r.read_list(r.read_float), "integers": r.read_list(r.read_int), "fcar": r.read_list(r.read_int), "favouriteWheels": r.read_list(r.read_int), "favouriteVinyls": r.read_list(r.read_int), "favouriteEmojis": r.read_list(r.read_int), "personEquipmentsMale": r.read_equipment(), "personEquipmentsFemale": r.read_equipment(extra_byte=True)})
    LAST_AFTER_FEMALE_RAW.append(r.buf[r.pos:r.pos+140].hex())
    if r.read_byte() == 0: player["platesData"] = None
    else:
        def read_vinyl(): r.read_byte(); return {"vectors": r.read_list(lambda: {"x": r.read_float(), "y": r.read_float(), "z": r.read_float()}), "v": r.read_list(r.read_string), "floats": r.read_list(r.read_float), "text": r.read_string()}
        def read_plate(): r.read_byte(); return {"plateId": r.read_int(), "frontCarId": r.read_int(), "rearCarId": r.read_int(), "vinyls": r.read_list(read_vinyl)}
        player["platesData"] = {"allPlates": r.read_list(read_plate)}

    if r.read_byte() == 0: player["carIDnStatus"] = None
    else: player["carIDnStatus"] = {"carGeneratedIDs": r.read_list(r.read_string), "carStatus": r.read_list(r.read_int)}
    
    player["allData"] = r.read_string()
    player["flags"] = r.read_dict()
    player["animations"] = r.read_list(r.read_int)
    player["emojiPacks"] = r.read_list(r.read_int)
    player["wheels"] = r.read_list(r.read_int)
    player["boughtPoliceLights"] = r.read_list(r.read_int)
    player["boughtPoliceSirens"] = r.read_list(r.read_int)
    LAST_RECORD_DIAG.append({"end_pos": r.pos, "remaining": len(buf)-r.pos, "tail": buf[r.pos:r.pos+160].hex()})
    return player

def try_parse(buf: bytes) -> dict:
    candidates = [buf, decompress(buf)]
    if candidates[1]: candidates.append(decompress(candidates[1]))
    for candidate in filter(None, candidates):
        if candidate[0] in (17, 23, 24):
            try:
                p = parse_player(candidate)
                if p and p.get("Name") is not None: return p
            except: pass
        try:
            clean = candidate[3:] if len(candidate) >= 3 and candidate[:2] == b"\xef\xbb" else candidate
            if clean and clean[0] == 123: return json.loads(clean.decode("utf-8"))
        except: pass
    return None

def decrypt_player_record(base64_text: str, uid: str, password: str = None, email: str = None) -> dict:
    try: buf = base64.b64decode(base64_text)
    except: return {"success": False, "message": "Bad base64"}
    if len(buf) < 10: return {"success": False, "message": "Too small"}
    direct = try_parse(buf)
    if direct: return {"success": True, "record": direct}
    if uid:
        try:
            decoded = decompress(xor_bytes(buf, make_xor_key(uid)))
            if decoded:
                parsed = try_parse(decoded)
                if parsed: return {"success": True, "record": parsed}
        except: pass
    for key in build_aes_keys(uid or "", password, email):
        plain = decrypt_aes(buf, key)
        if not plain: continue
        parsed = try_parse(plain)
        if parsed: return {"success": True, "record": parsed}
    return {"success": False, "message": "Could not decrypt"}

class Writer:
    def __init__(self): self._p: List[bytes] = []
    def write_byte(self, v): self._p.append(bytes([int(v or 0) & 0xFF]))
    def write_int(self, v):
        if v is None: v = 0
        self._p.append(struct.pack("<i", int(v)))
    def write_float(self, v): self._p.append(struct.pack("<f", float(v or 0.0)))
    def write_string(self, s):
        if s is None: self._p.append(struct.pack("<i", -1)); return
        s = str(s)
        if s == "": self._p.append(struct.pack("<i", 0)); return
        enc = s.encode("utf-8")
        self._p.append(struct.pack("<ii", -(len(enc)) - 1, len(s)) + enc)
    def write_list(self, lst, fn):
        if lst is None: self._p.append(struct.pack("<i", -1)); return
        self._p.append(struct.pack("<i", len(lst)))
        for item in lst: fn(item)
    def write_equipment(self, data, header=13, extra_byte=False):
        if not data:
            self.write_byte(0)
            return
        # MemoryPack object header = number of fields that follow:
        # 11 wardrobe slots + SelectedEquipments + Gender = 13.
        # Writing 1 here made the server reject every equipment save
        # with HTTP 200 {"result": 0} (clothes unlock / profile clone).
        self.write_byte(header if header else 13)
        for key in (["hair", "face", "beard", "cap", "mask", "top", "gloves", "bag", "pants", "shoes", "glasses", "extra1", "extra2", "SelectedEquipments"] if header == 15 else ["hair", "face", "beard", "cap", "mask", "top", "gloves", "bag", "pants", "shoes", "glasses", "extra1", "SelectedEquipments"] if header == 14 else ["hair", "face", "beard", "cap", "mask", "top", "gloves", "bag", "pants", "shoes", "glasses", "SelectedEquipments"]):
            vals = data.get(key, []) if isinstance(data, dict) else []
            if not isinstance(vals, list):
                vals = []
            clean = []
            for v in vals:
                try:
                    clean.append(int(v))
                except Exception:
                    continue
            if key == "SelectedEquipments":
                while len(clean) < 11:
                    clean.append(-1)
                clean = clean[:15]
            if key == "SelectedEquipments" and extra_byte:
                self.write_int(len(clean)); self.write_byte(0)
                for v in clean[:-1]: self.write_int(v)
                if clean: self.write_byte(clean[-1])
            else:
                self.write_list(clean, self.write_int)
        try:
            _g = int((data or {}).get("Gender", 0))
        except Exception:
            _g = 0
        if extra_byte: self.write_byte(0); self.write_byte(0); self.write_int(_g)
        else: self.write_int(_g)
    def write_plates(self, data):
        if not data: self.write_byte(0); return
        self.write_byte(1)
        plates = data.get("allPlates", [])
        self._p.append(struct.pack("<i", len(plates)))
        for plate in plates:
            self.write_byte(4); self.write_int(plate.get("plateId", 0)); self.write_int(plate.get("frontCarId", 0)); self.write_int(plate.get("rearCarId", 0))
            vinyls = plate.get("vinyls", [])
            self._p.append(struct.pack("<i", len(vinyls)))
            for vinyl in vinyls:
                self.write_byte(4)
                vecs = vinyl.get("vectors", [])
                self._p.append(struct.pack("<i", len(vecs)))
                for vec in vecs: self._p.append(struct.pack("<fff", vec.get("x", 0), vec.get("y", 0), vec.get("z", 0)))
                self.write_list(vinyl.get("v", []), self.write_string)
                self.write_list(vinyl.get("floats", []), self.write_float)
                self.write_string(vinyl.get("text", ""))
    def write_car_id_status(self, data):
        if not data: self.write_byte(0); return
        self.write_byte(2)
        self.write_list(data.get("carGeneratedIDs", []), self.write_string)
        self.write_list(data.get("carStatus", []), self.write_int)
    def to_bytes(self): return b"".join(self._p)

FIELD_MAPPING = [(1, "localID"), (2, "money"), (3, "Name"), (4, "coin"), (5, "allData"), (6, "boughtFsos"), (7, "boughtPoliceLights"), (8, "boughtPoliceSirens"), (9, "FriendsID"), (10, "LevelsDoneTime"), (11, "floats"), (12, "integers"), (13, "fcar"), (14, "favouriteWheels"), (15, "favouriteVinyls"), (16, "favouriteEmojis"), (18, "emojiPacks"), (51, "personEquipmentsMale"), (52, "personEquipmentsFemale"), (43, "platesData"), (44, "carIDnStatus"), (45, "flags"), (46, "animations"), (47, "animations47"), (48, "wheels")]
INT_LIST_FIELDS = {6, 7, 8, 12, 13, 14, 15, 16, 18, 46, 47, 48}
FLOAT_LIST_FIELDS = {10, 11}

def _field_modified(new_value, old_value) -> bool:
    if new_value is None and old_value is None: return False
    if new_value is None or old_value is None: return True
    if type(new_value) != type(old_value): return True
    if isinstance(new_value, (dict, list)): return json.dumps(new_value, sort_keys=True) != json.dumps(old_value, sort_keys=True)
    return new_value != old_value

def serialize_field(fid: int, value: Any, equipment_header: int = 13, key: str = "") -> Optional[bytes]:
    w = Writer()
    if fid in (1, 3, 5): w.write_string(value); return w.to_bytes()
    if fid in (2, 4): w.write_int(value or 0); return w.to_bytes()
    if fid == 9:
        friends = value or []
        w._p.append(struct.pack("<i", len(friends)))
        for friend in friends: w.write_byte(3); w.write_string(friend.get("id", "")); w.write_string(friend.get("Name", "")); w.write_string(friend.get("accountID", ""))
        return w.to_bytes()
    if fid in INT_LIST_FIELDS: w.write_list(value or [], w.write_int); return w.to_bytes()
    if fid in FLOAT_LIST_FIELDS: w.write_list(value or [], w.write_float); return w.to_bytes()
    if key in ("personEquipmentsMale", "personEquipmentsFemale"): w.write_equipment(value, header=equipment_header, extra_byte=(key == "personEquipmentsFemale")); return w.to_bytes()
    if fid == 43: w.write_plates(value); return w.to_bytes()
    if fid == 44: w.write_car_id_status(value); return w.to_bytes()
    if fid == 45:
        w._p.append(struct.pack("<i", len(value or {})))
        for key, val in (value or {}).items(): w.write_int(int(key)); w.write_int(int(val))
        return w.to_bytes()
    return None

def build_payload(record: Dict[str, Any], uid: str, original: Optional[Dict[str, Any]] = None, force_fields: Optional[set] = None, equipment_header: int = 13) -> str:
    force_fields = set(force_fields or [])
    fields = []
    for fid, key in FIELD_MAPPING:
        value = record.get(key)
        if value is None: continue
        if key == "allData" and isinstance(value, dict):
            value = json.dumps(value)
        # allData must follow the same rule as every other field. It used to
        # be resent on *every* partial save (clothes, money, rank-adjacent
        # writes, ...), so a stale/oversized allData could make an unrelated
        # save fail and could overwrite newer garage state.
        if force_fields: should_send = key in force_fields
        elif original is not None: should_send = _field_modified(value, original.get(key))
        else: should_send = True
        if key == "allData" and should_send:
            should_send = isinstance(value, str) and len(value) > 0
        if not should_send: continue
        raw = serialize_field(fid, value, equipment_header=equipment_header, key=key)
        if raw is not None: fields.append((fid, raw))
    parts = [struct.pack("<i", len(fields))]
    for fid, raw in fields: parts.extend([struct.pack("<hi", fid, len(raw)), raw])
    combined = b"".join(parts)
    compressed = brotli.compress(combined) if HAS_BROTLI else zlib.compress(combined)
    encrypted = xor_bytes(compressed, make_xor_key(uid))
    return base64.b64encode(encrypted).decode("ascii")

class SyncCPMNuker:
    def __init__(self):
        self.cache = {}
        self._cache_lock = threading.Lock()
        self._db_timeout = 30.0

    def _ck(self, uid: int, email: Optional[str] = None) -> str:
        td = self.get_token_data(uid)
        return f"{uid}_{email or (td.get('email') if td else '')}"

    def save_token(self, uid: int, auth: str, email: str, pw: Optional[str] = None, rt: Optional[str] = None, fuid: Optional[str] = None):
        if USE_MONGO:
            try:
                tokens_col.update_one({"user_id": uid}, {"$set": {"auth_token": auth, "email": email, "password": pw, "refresh_token": rt, "firebase_uid": fuid, "token_expires_at": time.time() + 300}}, upsert=True)
            except: pass
        else:
            with sqlite3.connect(db_path, timeout=30.0) as c:
                c.execute("INSERT OR REPLACE INTO tokens (user_id, auth_token, email, password, refresh_token, firebase_uid, token_expires_at) VALUES (?, ?, ?, ?, ?, ?, ?)", (uid, auth, email, pw, rt, fuid, time.time() + 300))
                c.commit()

    def get_token_data(self, uid: int) -> Optional[Dict[str, Any]]:
        if USE_MONGO:
            try:
                row = tokens_col.find_one({"user_id": uid})
                if not row: return None
                return row
            except: return None
        else:
            with sqlite3.connect(db_path, timeout=30.0) as c:
                row = c.execute("SELECT auth_token, email, password, refresh_token, firebase_uid, token_expires_at FROM tokens WHERE user_id=?", (uid,)).fetchone()
            if not row: return None
            return {"auth_token": row[0], "email": row[1], "password": row[2], "refresh_token": row[3], "firebase_uid": row[4], "token_expires_at": row[5]}

    def update_token(self, uid: int, auth: str, rt: Optional[str] = None):
        if USE_MONGO:
            try:
                update_data = {"auth_token": auth, "token_expires_at": time.time() + 300}
                if rt: update_data["refresh_token"] = rt
                tokens_col.update_one({"user_id": uid}, {"$set": update_data})
            except: pass
        else:
            with sqlite3.connect(db_path, timeout=30.0) as c:
                if rt: c.execute("UPDATE tokens SET auth_token=?, refresh_token=?, token_expires_at=? WHERE user_id=?", (auth, rt, time.time() + 300, uid))
                else: c.execute("UPDATE tokens SET auth_token=?, token_expires_at=? WHERE user_id=?", (auth, time.time() + 300, uid))
                c.commit()

    def delete_token(self, uid: int):
        if USE_MONGO:
            try: tokens_col.delete_one({"user_id": uid})
            except: pass
        else:
            with sqlite3.connect(db_path, timeout=30.0) as c:
                c.execute("DELETE FROM tokens WHERE user_id=?", (uid,))
                c.commit()
        for key in list(self.cache.keys()):
            if key.startswith(str(uid)): del self.cache[key]

    def is_expired(self, uid: int) -> bool:
        td = self.get_token_data(uid)
        return not td or not td.get("token_expires_at") or td.get("token_expires_at") < time.time()

    def get_record(self, uid: int, email: Optional[str] = None) -> Dict[str, Any]:
        ck = self._ck(uid, email)
        if ck not in self.cache:
            if USE_MONGO:
                try:
                    doc = user_data_col.find_one({"cache_key": ck})
                    if doc and "data_json" in doc: self.cache[ck] = json.loads(doc["data_json"])
                except: pass
            else:
                with sqlite3.connect(db_path, timeout=30.0) as c:
                    row = c.execute("SELECT data_json FROM user_data WHERE cache_key=?", (ck,)).fetchone()
                if row:
                    try: self.cache[ck] = json.loads(row[0])
                    except: pass
        return self.cache.get(ck, {})

    def set_record(self, uid: int, data: Dict[str, Any], email: Optional[str] = None):
        ck = self._ck(uid, email)
        self.cache[ck] = data
        if USE_MONGO:
            try:
                user_data_col.update_one({"cache_key": ck}, {"$set": {"email": email, "data_json": json.dumps(data), "saved_at": datetime.now()}}, upsert=True)
            except: pass
        else:
            with sqlite3.connect(db_path, timeout=30.0) as c:
                c.execute("INSERT OR REPLACE INTO user_data (cache_key, email, data_json) VALUES (?, ?, ?)", (ck, email, json.dumps(data)))
                c.commit()

    def _post(self, url: str, payload: Dict[str, Any], headers: Dict[str, str]) -> Dict[str, Any]:
        try:
            clean_headers = {k: v for k, v in headers.items() if k.lower() != "host"}
            resp = http_session.post(url, json=payload, headers=clean_headers, timeout=15)
            try:
                body = resp.json()
                if isinstance(body, dict):
                    body["_http_status"] = resp.status_code
                    return body
                return {"data": body, "_http_status": resp.status_code, "ok": resp.ok}
            except Exception:
                return {"raw": resp.text, "_http_status": resp.status_code, "ok": False}
        except Exception as e:
            return {"ok": False, "message": "CONNECTION FAILED."}

    def login(self, email: str, password: str) -> Dict[str, Any]:
        url = f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={FK}"
        payload = {"email": email, "password": password, "returnSecureToken": True, "clientType": "CLIENT_TYPE_ANDROID"}
        result = self._post(url, payload, GAME_HEADERS)
        if result.get("ok") is False: return result
        if "idToken" in result: return {"ok": True, "message": "OK", "auth": result["idToken"], "refresh_token": result.get("refreshToken", ""), "firebase_uid": result.get("localId", "")}
        err = "INVALID_CREDENTIALS"
        try:
            if isinstance(result.get("error"), dict): err = str(result["error"].get("message", "INVALID_CREDENTIALS"))
            elif isinstance(result.get("error"), str): err = result["error"]
        except: pass
        return {"ok": False, "message": err.upper()[:80]}

    def register(self, email: str, password: str) -> Dict[str, Any]:
        email = (email or "").strip()
        password = password or ""
        if not email or "@" not in email or "." not in email.split("@")[-1]:
            return {"ok": False, "message": "INVALID_EMAIL"}
        if len(password) < 6:
            return {"ok": False, "message": "WEAK_PASSWORD (min 6 chars)"}
        url = f"https://identitytoolkit.googleapis.com/v1/accounts:signUp?key={FK}"
        payload = {
            "email": email,
            "password": password,
            "returnSecureToken": True,
            "clientType": "CLIENT_TYPE_ANDROID",
        }
        result = self._post(url, payload, GAME_HEADERS)
        if result.get("ok") is False:
            return {"ok": False, "message": result.get("message", "CONNECTION FAILED")}
        if "idToken" in result:
            return {
                "ok": True,
                "message": "OK",
                "auth": result["idToken"],
                "refresh_token": result.get("refreshToken", ""),
                "firebase_uid": result.get("localId", ""),
            }
        err = "REGISTRATION_FAILED"
        try:
            if isinstance(result.get("error"), dict):
                err = str(result["error"].get("message", "FAILED"))
            elif isinstance(result.get("error"), str):
                err = result["error"]
        except Exception:
            pass
        el = err.upper()
        if "EMAIL_EXISTS" in el:
            err = "EMAIL_EXISTS — use Login"
        elif "INVALID_EMAIL" in el:
            err = "INVALID_EMAIL"
        elif "WEAK_PASSWORD" in el:
            err = "WEAK_PASSWORD — min 6 characters"
        elif "OPERATION_NOT_ALLOWED" in el:
            err = "SIGNUP_DISABLED on Firebase"
        elif "TOO_MANY_ATTEMPTS" in el:
            err = "TOO_MANY_ATTEMPTS — try later"
        return {"ok": False, "message": err[:100]}

    def _refresh(self, uid: int) -> Tuple[bool, str]:
        td = self.get_token_data(uid)
        if not td: return False, "NO_TOKEN"
        rt, em, pw = td.get("refresh_token"), td.get("email"), td.get("password")
        if rt:
            res = self._post(f"https://securetoken.googleapis.com/v1/token?key={FK}", {"grant_type": "refresh_token", "refresh_token": rt}, {"Content-Type": "application/json"})
            if res.get("id_token"):
                self.update_token(uid, res["id_token"], res.get("refresh_token", rt))
                return True, "OK"
        if em and pw:
            res = self.login(em, pw)
            if res.get("ok"):
                self.save_token(uid, res["auth"], em, pw, res.get("refresh_token", ""), res.get("firebase_uid", ""))
                return True, "OK"
        return False, "REFRESH_FAILED"

    def get_auth(self, uid: int) -> Tuple[bool, str, str]:
        if self.is_expired(uid):
            ok, msg = self._refresh(uid)
            if not ok: return False, msg, ""
        td = self.get_token_data(uid)
        if td and td.get("auth_token"): return True, "OK", td.get("auth_token")
        return False, "NO_TOKEN", ""

    def load(self, uid: int, force: bool = False, load_url: Optional[str] = None) -> bool:
        td = self.get_token_data(uid)
        if not td: return False
        if not force and self._ck(uid) in self.cache: return True
        ok, msg, auth = self.get_auth(uid)
        if not ok: return False
        res = self._post(load_url or LOAD_URL, {"data": None}, {**GAME_HEADERS, "Authorization": f"Bearer {auth}"})
        if res.get("ok") is False or not res.get("result"): return False
        dec = decrypt_player_record(res["result"], td.get("firebase_uid", ""), td.get("password", ""), td.get("email", ""))
        if dec.get("success") and dec.get("record"):
            self.set_record(uid, dec["record"], td.get("email", ""))
            return True
        return False

    def _ok(self, value: Any) -> bool:
        if value in (1, True, "1"): return True
        if value in (0, False, None, "0"): return False
        if isinstance(value, str):
            try: return self._ok(json.loads(value.strip()))
            except: return False
        if isinstance(value, dict):
            for k in ("result", "ok", "success"):
                if k in value: return self._ok(value[k])
        return False

    def _send(self, auth: str, record: Dict[str, Any], fuid: str, original: Optional[Dict[str, Any]] = None, force_fields: Optional[set] = None, equipment_header: int = 13, diagnostics: Optional[list] = None, save_url: Optional[str] = None) -> Tuple[bool, str]:
        diag = {
            "version": DIAGNOSTIC_VERSION,
            "endpoint": "europe-west1/SavePlayerRecordsPartially8",
            "auth_present": bool(auth),
            "firebase_uid_present": bool(fuid),
            "payload": _payload_diagnostics(record, force_fields, equipment_header, original),
        }
        if diagnostics is not None:
            diagnostics.append(diag)
        if not fuid:
            diag["conclusion"] = "missing Firebase UID; request was not sent"
            return False, "NO_FIREBASE_UID"
        try:
            payload = build_payload(record, fuid, original, force_fields=force_fields, equipment_header=equipment_header)
            diag["encoded_payload_chars"] = len(payload)
            res = self._post(save_url or SAVE_URL, {"data": {"data": payload, "deviceId": fuid[:8]}}, {**GAME_HEADERS, "Authorization": f"Bearer {auth}", "Connection": "Keep-Alive", "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 12; Pixel 6 Build/SD1A.210817.036)"})
            diag["response"] = _diag_response(res)
            if res and self._ok(res):
                diag["accepted"] = True
                return True, "OK"
            diag["accepted"] = False
            # Keep the server's actual answer, including result=0. The old
            # ``or`` chain skipped a numeric zero and hid the rejection code.
            detail = ""
            if isinstance(res, dict):
                if "result" in res:
                    result_value = res.get("result")
                    if isinstance(result_value, dict) and "result" in result_value:
                        result_value = result_value.get("result")
                    detail = '{"result":%s}' % _diag_clean(result_value, 40)
                else:
                    detail = _diag_clean(res.get("message") or res.get("error") or res.get("raw") or "", 160)
                status = res.get("_http_status")
                if status is not None:
                    detail = ("HTTP %s %s" % (status, detail)).strip()
            return False, ("SAVE-FAILED: " + detail) if detail else "SAVE-FAILED"
        except Exception as e:
            diag["accepted"] = False
            diag["exception"] = _diag_clean(e)
            return False, str(e)

    def _save(self, uid: int, data: Dict[str, Any], force_fields: Optional[set] = None, equipment_header: int = 13, diagnostics: Optional[list] = None, save_url: Optional[str] = None) -> Dict[str, Any]:
        save_diag = diagnostics if diagnostics is not None else []
        ok, msg, auth = self.get_auth(uid)
        if not ok:
            save_diag.append({"version": DIAGNOSTIC_VERSION, "stage": "auth", "accepted": False,
                              "detail": _diag_clean(msg)})
            return {"ok": False, "message": msg, "diagnostics": save_diag}
        td = self.get_token_data(uid)
        fuid = td.get("firebase_uid", "") if td else ""
        email = td.get("email", "") if td else ""
        original = self.get_record(uid, email) or None
        ok2, msg2 = self._send(auth, data, fuid, original, force_fields=force_fields,
                               equipment_header=equipment_header, diagnostics=save_diag, save_url=save_url)
        if ok2:
            self.set_record(uid, data, email)
            return {"ok": True, "message": "OK", "diagnostics": save_diag}
        return {"ok": False, "message": msg2, "diagnostics": save_diag}

    def _modify(self, uid: int, mods: Dict[str, Any], force_fields: Optional[set] = None) -> Dict[str, Any]:
        if not self.load(uid): return {"ok": False, "message": "ACCOUNT LOAD FAILED. CHECK CREDENTIALS."}
        td = self.get_token_data(uid)
        data = deepcopy(self.get_record(uid, td.get("email") if td else None))
        if not data or data.get("Name") is None: return {"ok": False, "message": "PROFILE DATA CORRUPTED."}
        for k, v in mods.items():
            if k == "money": v = min(int(v), MAX_MONEY)
            if k == "coin": v = min(int(v), MAX_COIN)
            data[k] = v
        return self._save(uid, data, force_fields=set(force_fields or mods.keys()))


    def _unlock_result(self, uid: int, name: str, result: Dict[str, Any],
                       expected: Dict[str, Any]) -> Dict[str, Any]:
        """Reload the profile and verify an unlock actually persisted."""
        td = self.get_token_data(uid)
        email = td.get("email") if td else None
        reload_ok = bool(self.load(uid, force=True)) if result.get("ok") else False
        record = self.get_record(uid, email) or {}
        checks = {}
        verified = bool(result.get("ok") and reload_ok)
        for field, want in expected.items():
            actual = record.get(field)
            if field in ("floats", "integers"):
                actual_map = {}
                for idx, value in want.items():
                    got = actual[idx] if isinstance(actual, list) and idx < len(actual) else None
                    actual_map[idx] = got
                    if got != value:
                        verified = False
                checks[field] = {"expected": want, "actual": actual_map}
            elif field in ("animations", "wheels"):
                actual_set = set(actual or [])
                missing = sorted(set(want) - actual_set)
                checks[field] = {"expected_count": len(want),
                                 "actual_count": len(actual_set),
                                 "missing_count": len(missing),
                                 "missing_sample": missing[:20]}
                if missing:
                    verified = False
            elif field == "LevelsDoneTime":
                actual_list = actual if isinstance(actual, list) else []
                checks[field] = {"expected_count": len(want),
                                 "actual_count": len(actual_list),
                                 "nonzero_count": sum(1 for v in actual_list if v)}
                if actual_list != want:
                    verified = False
            else:
                checks[field] = {"expected": want, "actual": actual}
                if actual != want:
                    verified = False
        diagnostics = {"version": DIAGNOSTIC_VERSION, "feature": name,
                       "save_ok": bool(result.get("ok")), "reload_ok": reload_ok,
                       "verified": verified, "checks": checks}
        message = str(result.get("message") or ("OK" if result.get("ok") else "FAILED"))
        message += " | DIAG %s: save_ok=%s reload_ok=%s verified=%s checks=%s" % (
            name, diagnostics["save_ok"], reload_ok, verified, checks)
        return {"ok": bool(result.get("ok") and verified),
                "message": message[:2500], "diagnostics": diagnostics}

    def _set_floats(self, uid: int, indices_values: List[Tuple[int, float]], name: str = "floats") -> Dict[str, Any]:
        if not self.load(uid): return {"ok": False, "message": "ACCOUNT LOAD FAILED."}
        td = self.get_token_data(uid)
        data = deepcopy(self.get_record(uid, td.get("email") if td else None))
        if not data or data.get("Name") is None: return {"ok": False, "message": "PROFILE DATA CORRUPTED."}
        floats = data.get("floats", [])
        max_idx = max(idx for idx, _ in indices_values)
        while len(floats) <= max_idx: floats.append(0.0)
        for idx, val in indices_values: floats[idx] = float(val)
        data["floats"] = floats
        result = self._save(uid, data, force_fields={"floats"})
        return self._unlock_result(uid, name, result,
                                   {"floats": {idx: float(val) for idx, val in indices_values}})

    def _set_integers(self, uid: int, indices_values: List[Tuple[int, int]], name: str = "integers") -> Dict[str, Any]:
        if not self.load(uid): return {"ok": False, "message": "ACCOUNT LOAD FAILED."}
        td = self.get_token_data(uid)
        data = deepcopy(self.get_record(uid, td.get("email") if td else None))
        if not data or data.get("Name") is None: return {"ok": False, "message": "PROFILE DATA CORRUPTED."}
        integers = data.get("integers", [])
        max_idx = max(idx for idx, _ in indices_values)
        while len(integers) <= max_idx: integers.append(0)
        for idx, val in indices_values: integers[idx] = int(val)
        data["integers"] = integers
        result = self._save(uid, data, force_fields={"integers"})
        return self._unlock_result(uid, name, result,
                                   {"integers": {idx: int(val) for idx, val in indices_values}})

    def set_money(self, uid: int, amount: int) -> Dict[str, Any]: return self._modify(uid, {"money": min(int(amount), MAX_MONEY)}, force_fields={"money"})
    def set_coin(self, uid: int, amount: int) -> Dict[str, Any]: return self._modify(uid, {"coin": min(int(amount), MAX_COIN)}, force_fields={"coin"})

    def change_player_id(self, uid: int, new_id: str) -> Dict[str, Any]:
        clean_id = str(new_id or "").strip()
        if not clean_id:
            return {"ok": False, "message": "New CPM ID cannot be empty."}
        if len(clean_id) > 200:
            return {"ok": False, "message": "CPM ID is too long (max 200 chars)."}
        if not self.load(uid, force=True):
            return {"ok": False, "message": "ACCOUNT LOAD FAILED."}
        td = self.get_token_data(uid)
        data = deepcopy(self.get_record(uid, td.get("email") if td else None))
        if not data or data.get("Name") is None:
            return {"ok": False, "message": "PROFILE DATA CORRUPTED."}
        data["localID"] = clean_id
        result = self._save(uid, data, force_fields={"localID"})
        if result.get("ok"):
            self.load(uid, force=True)
            return {"ok": True, "message": f"CPM ID updated to {clean_id}", "new_id": clean_id}
        return {"ok": False, "message": result.get("message", "SAVE FAILED")}

    def change_player_name(self, uid: int, new_name: str) -> Dict[str, Any]:
        if not self.load(uid, force=True): return {"ok": False, "message": "ACCOUNT LOAD FAILED."}
        td = self.get_token_data(uid)
        data = deepcopy(self.get_record(uid, td.get("email") if td else None))
        data["Name"] = new_name
        return self._save(uid, data, force_fields={"Name"})

    def change_email(self, uid: int, new_email: str) -> Dict[str, Any]:
        new_email = str(new_email or "").strip()
        if not new_email or "@" not in new_email or "." not in new_email.split("@")[-1]:
            return {"ok": False, "message": "Enter a valid email address"}
        td = self.get_token_data(uid)
        if not td:
            return {"ok": False, "message": "Not logged in"}
        ok, msg, auth = self.get_auth(uid)
        if not ok or not auth:
            return {"ok": False, "message": msg or "Auth token unavailable"}
        url = f"https://identitytoolkit.googleapis.com/v1/accounts:update?key={FK}"
        payload = {"idToken": auth, "email": new_email, "returnSecureToken": True}
        res = self._post(url, payload, GAME_HEADERS)
        if res.get("ok") is False:
            return {"ok": False, "message": res.get("message", "Email update failed")}
        if res.get("email"):
            updated_auth = res.get("idToken") or auth
            updated_rt = res.get("refreshToken") or td.get("refresh_token", "")
            updated_fuid = res.get("localId") or td.get("firebase_uid", "")
            old_email = td.get("email")
            old_ck = self._ck(uid, old_email)
            cached = self.cache.pop(old_ck, None)
            self.save_token(uid, updated_auth, res["email"], td.get("password"), updated_rt, updated_fuid)
            if cached is not None:
                self.set_record(uid, cached, res["email"])
            return {"ok": True, "message": f"Email updated to {res['email']}", "email": res["email"], "auth": updated_auth}
        return {"ok": False, "message": "EMAIL_CHANGE_FAILED"}

    def change_password(self, uid: int, new_password: str) -> Dict[str, Any]:
        new_password = str(new_password or "")
        if len(new_password) < 6:
            return {"ok": False, "message": "Password must be at least 6 characters"}
        td = self.get_token_data(uid)
        if not td:
            return {"ok": False, "message": "Not logged in"}
        ok, msg, auth = self.get_auth(uid)
        if not ok or not auth:
            return {"ok": False, "message": msg or "Auth token unavailable"}
        url = f"https://identitytoolkit.googleapis.com/v1/accounts:update?key={FK}"
        payload = {"idToken": auth, "password": new_password, "returnSecureToken": True}
        res = self._post(url, payload, GAME_HEADERS)
        if res.get("ok") is False:
            return {"ok": False, "message": res.get("message", "Password update failed")}
        if res.get("idToken") or res.get("localId"):
            updated_auth = res.get("idToken") or auth
            updated_rt = res.get("refreshToken") or td.get("refresh_token", "")
            updated_fuid = res.get("localId") or td.get("firebase_uid", "")
            self.save_token(uid, updated_auth, td.get("email", ""), new_password, updated_rt, updated_fuid)
            return {"ok": True, "message": "Password updated", "auth": updated_auth}
        return {"ok": False, "message": "PASSWORD_CHANGE_FAILED"}

    def unlock_w16(self, uid: int) -> Dict[str, Any]: return self._set_floats(uid, [(32, 1.0)], "W16 Engine")
    def unlock_horns(self, uid: int) -> Dict[str, Any]: return self._set_floats(uid, [(27, 1.0), (28, 1.0), (29, 1.0), (30, 1.0), (31, 1.0)], "Horns")
    def disable_damage(self, uid: int) -> Dict[str, Any]: return self._set_floats(uid, [(34, 1.0)], "No Damage")
    def unlimited_fuel(self, uid: int) -> Dict[str, Any]: return self._set_floats(uid, [(3, 1.0)], "Unlimited Fuel")
    def unlock_smoke(self, uid: int) -> Dict[str, Any]: return self._set_floats(uid, [(33, 1.0)], "Rainbow Smoke")


    def _unlock_id_list(self, uid: int, name: str, field: str,
                        target_ids, extra_mods=None) -> Dict[str, Any]:
        """Save an ID list in chunks, verifying persistence after each chunk."""
        if not self.load(uid, force=True):
            return {"ok": False, "message": "ACCOUNT LOAD FAILED."}
        td = self.get_token_data(uid)
        email = td.get("email") if td else None
        target = sorted(set(int(v) for v in target_ids))
        attempts = []
        accepted = []
        # Try the full list first (with allData, matching the inline bot),
        # then 25-ID chunks merged into whatever persisted.
        chunks = [target] + [target[i:i + 25] for i in range(0, len(target), 25)]
        for index, chunk in enumerate(chunks):
            if index and set(target) <= set(accepted):
                break
            self.load(uid, force=True)
            data = deepcopy(self.get_record(uid, email) or {})
            current = sorted(set(data.get(field) or []))
            trial_ids = sorted(set(current) | set(chunk if index else target))
            data[field] = trial_ids
            force_fields = {field}
            if isinstance(data.get("allData"), str) and data.get("allData"):
                force_fields.add("allData")
            if extra_mods:
                for key, value in extra_mods.items():
                    if key == "integers":
                        integers = list(data.get("integers") or [])
                        while len(integers) < 113:
                            integers.append(0)
                        for idx in value:
                            integers[idx] = 1
                        data["integers"] = integers
                        force_fields.add("integers")
            result = self._save(uid, data, force_fields=force_fields)
            reload_ok = bool(self.load(uid, force=True))
            after = self.get_record(uid, email) or {}
            persisted = sorted(set(after.get(field) or []))
            accepted = sorted(set(persisted) & set(target))
            attempts.append({
                "kind": "full" if index == 0 else "chunk_%d" % index,
                "chunk_sample": chunk[:5], "chunk_count": len(chunk),
                "save_ok": bool(result.get("ok")), "reload_ok": reload_ok,
                "persisted_target_count": len(accepted),
            })
            if index == 0 and set(target) <= set(accepted):
                break
        missing = sorted(set(target) - set(accepted))
        diagnostics = {"version": DIAGNOSTIC_VERSION, "feature": name,
                       "save_ok": bool(attempts and attempts[-1]["save_ok"]),
                       "reload_ok": bool(attempts and attempts[-1]["reload_ok"]),
                       "verified": not missing, "attempts": attempts,
                       "checks": {field: {"expected_count": len(target),
                                          "actual_count": len(accepted),
                                          "missing_count": len(missing),
                                          "missing_sample": missing[:20]}}}
        return {"ok": not missing,
                "message": "%s %s | DIAG %s: verified=%s persisted=%d/%d attempts=%s" % (
                    name, "unlocked" if not missing else "not fully persisted",
                    name, not missing, len(accepted), len(target), attempts),
                "diagnostics": diagnostics}

    def unlock_animations(self, uid: int) -> Dict[str, Any]:
        if not self.load(uid, force=True):
            return {"ok": False, "message": "ACCOUNT LOAD FAILED."}
        td = self.get_token_data(uid); email = td.get("email") if td else None
        ids = list(range(301)); attempts = []; best = 0
        combos = [("animations_without_allData", False), ("animations_with_allData", True),
                  ("animations_emojiPacks_with_allData", True), ("favouriteEmojis_with_allData", True), ("animations47_with_allData", True)]
        for kind, with_all in combos:
            self.load(uid, force=True)
            data = deepcopy(self.get_record(uid, email) or {})
            data["animations"] = sorted(set(data.get("animations") or []) | set(ids))
            if len(data.get("floats") or []) < 55: data["floats"] = list(data.get("floats") or []) + [0.0]*(55-len(data.get("floats") or []))
            if len(data.get("integers") or []) < 138: data["integers"] = list(data.get("integers") or []) + [0]*(138-len(data.get("integers") or []))
            force_fields = {"animations", "floats", "integers"}
            if "emojiPacks" in kind:
                data["emojiPacks"] = sorted(set(data.get("emojiPacks") or []) | set(ids))
                force_fields.add("emojiPacks")
            if "animations47" in kind:
                data["animations47"] = sorted(set(data.get("animations47") or []) | set(ids))
                force_fields.add("animations47")
            if "favouriteEmojis" in kind:
                data["favouriteEmojis"] = sorted(set(data.get("favouriteEmojis") or []) | set(ids))
                force_fields.add("favouriteEmojis")
            if with_all and isinstance(data.get("allData"), str) and data.get("allData"):
                force_fields.add("allData")
            result = self._save(uid, data, force_fields=force_fields)
            reload_ok = bool(self.load(uid, force=True))
            after = self.get_record(uid, email) or {}
            persisted = max(len(set(after.get("animations") or []) & set(ids)), len(set(after.get("favouriteEmojis") or []) & set(ids)))
            best = max(best, persisted)
            attempts.append({"kind": kind, "save_ok": bool(result.get("ok")),
                             "reload_ok": reload_ok, "persisted": persisted,
                             "emojiPacks_count": len(after.get("emojiPacks") or []), "list_counts": {k: len(after.get(k) or []) for k in ("animations","emojiPacks","favouriteEmojis","favouriteWheels","wheels","boughtPoliceLights","boughtPoliceSirens")}})
            if best >= 301: break
        verified = best >= 301
        diagnostics = {"version": DIAGNOSTIC_VERSION, "feature": "Animations",
                       "verified": verified, "attempts": attempts,
                       "checks": {"animations": {"expected_count": 301, "actual_count": best}}}
        return {"ok": verified,
                "message": "Animations %s | DIAG Animations: verified=%s persisted=%d/301 attempts=%s" % (
                    "unlocked" if verified else "not fully persisted", verified, best, attempts),
                "diagnostics": diagnostics}

    def unlock_wheels(self, uid: int) -> Dict[str, Any]:
        """Wheels field 48 is stripped on reload; probe field/range combos."""
        if not self.load(uid, force=True):
            return {"ok": False, "message": "ACCOUNT LOAD FAILED."}
        td = self.get_token_data(uid); email = td.get("email") if td else None
        attempts = []
        combos = [
            ("wheels+favouriteWheels_73_220", ["wheels", "favouriteWheels"], list(range(73, 221))),
            ("favouriteWheels_73_220", ["favouriteWheels"], list(range(73, 221))),
            ("wheels+favouriteWheels_0_147", ["wheels", "favouriteWheels"], list(range(148))),
            ("wheels_0_220", ["wheels"], list(range(221))),
        ]
        best = 0
        for kind, fields, ids in combos:
            self.load(uid, force=True)
            data = deepcopy(self.get_record(uid, email) or {})
            for field in fields:
                data[field] = sorted(set(data.get(field) or []) | set(ids))
            integers = list(data.get("integers") or [])
            while len(integers) < 113: integers.append(0)
            for idx in [0,1,2,3,4,5,110,111,112]: integers[idx] = 1
            data["integers"] = integers
            force_fields = set(fields) | {"integers"}
            if isinstance(data.get("allData"), str) and data.get("allData"):
                force_fields.add("allData")
            result = self._save(uid, data, force_fields=force_fields)
            reload_ok = bool(self.load(uid, force=True))
            after = self.get_record(uid, email) or {}
            counts = {f: len(set(after.get(f) or []) & set(ids)) for f in fields}
            best = max(best, max(counts.values()) if counts else 0)
            attempts.append({"kind": kind, "save_ok": bool(result.get("ok")),
                             "reload_ok": reload_ok, "persisted": counts})
            if best >= len(ids):
                break
        verified = best >= 148
        diagnostics = {"version": DIAGNOSTIC_VERSION, "feature": "Wheels",
                       "verified": verified, "attempts": attempts,
                       "checks": {"wheels": {"expected_count": 148, "actual_count": best}}}
        return {"ok": verified,
                "message": "Wheels %s | DIAG Wheels: verified=%s persisted=%d/148 attempts=%s" % (
                    "unlocked" if verified else "not fully persisted", verified, best, attempts),
                "diagnostics": diagnostics}

    def unlock_houses(self, uid: int) -> Dict[str, Any]: return self._set_integers(uid, [(8, 1), (110, 1), (111, 1), (112, 1)], "Houses")
    def complete_all_levels(self, uid: int) -> Dict[str, Any]:
        levels = [0] + [120 if i == 43 else 1 for i in range(1, 110)]
        result = self._modify(uid, {"LevelsDoneTime": levels}, force_fields={"LevelsDoneTime"})
        return self._unlock_result(uid, "All Levels", result, {"LevelsDoneTime": levels})

    def set_rank(self, uid: int) -> Dict[str, Any]:
        """Set king rank through the live europe-west1/SetUserRating6 API.

        Diagnostics proved SetUserRating6 exists in europe-west1 (HTTP 200),
        unlike SetUserRating5 in the older bots, which 404s and was hidden by
        an unconditional OK. The first payload shape returned result=0, so
        try the plausible Firebase callable payload shapes/caps in order and
        stop on an explicit positive result. Attempts are serialised/cached
        so bulk clone does not repeat rejected probes for every account.
        """
        load_ok = bool(self.load(uid, force=True))
        ok, msg, auth = self.get_auth(uid)
        td = self.get_token_data(uid) or {}
        fuid = td.get("firebase_uid", "") if isinstance(td, dict) else ""
        diagnostics = {
            "version": DIAGNOSTIC_VERSION,
            "feature": "king_rank",
            "profile_load_ok": load_ok,
            "auth_present": bool(auth),
            "auth_error": None if ok else _diag_clean(msg),
            "endpoint": "europe-west1/SetUserRating7",
            "attempts": [],
            "cached_all_404": False,
            "cached_rejection": False,
        }
        if not ok or not auth:
            diagnostics["conclusion"] = "no valid authorization; rank endpoint was not called"
            return {"ok": False, "message": "No valid account authorization for rank save | DIAG rank: " + diagnostics["conclusion"],
                    "diagnostics": diagnostics}
        fields = {"time": 1e22, "cars": 1e16, "car_fix": 1e13, "car_collided": 1e12, "car_exchange": 1e13, "car_trade": 1e13, "car_wash": 1e13, "slicer_cut": 1e13, "drift_max": 1e14, "drift": 1e14, "cargo": 1e5, "delivery": 1e5, "race_win": 3e20, "taxi": 1e10, "levels": 10000990000, "gifts": 1e9, "fuel": 1e10, "offroad": 1e10, "speed_banner": 1e9, "reactions": 1e17, "run": 1e9, "real_estate": 1e9, "t_distance": 1e10, "treasure": 1e10, "block_post": 1e10, "push_ups": 1e12, "burnt_tire": 1e10, "passanger_distance": 1e8}
        capped = {key: min(float(value), 1e12) for key, value in fields.items()}
        capped["levels"] = fields["levels"]
        modest = {key: 1000000.0 for key in fields}
        modest["levels"] = 10000
        modest["cargo"] = 100000.0
        modest["delivery"] = 100000.0
        int_fields = {key: int(min(float(value), 2147483647)) for key, value in fields.items()}
        record = self.get_record(uid, td.get("email")) or {}
        local_id = str(record.get("localID") or "")
        try:
            all_data = json.loads(record.get("allData") or "{}")
        except Exception:
            all_data = {}
        diagnostics["profile_shape"] = {
            "allData_keys": sorted(all_data.keys())[:50] if isinstance(all_data, dict) else type(all_data).__name__,
            "floats_len": len(record.get("floats") or []),
            "floats_nonzero": {i: v for i, v in enumerate(record.get("floats") or []) if v},
            "integers_len": len(record.get("integers") or []),
            "integers_nonzero": {i: v for i, v in enumerate(record.get("integers") or []) if v},
            "flags_keys": sorted(str(k) for k in (record.get("flags") or {}).keys())[:50], "record_keys": sorted(record.keys())[:60], "name_present": bool(record.get("Name")), "money": record.get("money"), "localID_present": bool(record.get("localID")), "is_blank_seeded": record.get("money")==25000 and not any(record.get("floats") or []) and not any(record.get("integers") or []),
        }
        diagnostics["rating_field_count"] = len(fields)
        variants = [
            ("json_data_RatingData_callback", {"data": json.dumps({"data":{"RatingData":fields},"callback":None,"battlepass":{"daily":{"finished":[]}}})}),
            ("json_data_fields_callback", {"data": json.dumps({"data":fields,"callback":None,"battlepass":{"daily":{"finished":[]}}})}),
            ("json_RatingData_callback", {"data": json.dumps({"RatingData":fields,"callback":None,"battlepass":{"daily":{"finished":[]}}})}),
            ("json_RatingData", {"data": json.dumps({"RatingData": fields})}),
            ("object_RatingData", {"data": {"RatingData": fields}}),
            ("json_fields", {"data": json.dumps(fields)}),
            ("object_fields", {"data": fields}),
            ("json_RatingData_capped", {"data": json.dumps({"RatingData": capped})}),
            ("object_RatingData_capped", {"data": {"RatingData": capped}}),
            ("json_ratingData", {"data": json.dumps({"ratingData": fields})}),
            ("json_RatingData_modest", {"data": json.dumps({"RatingData": modest})}),
            ("object_RatingData_modest", {"data": {"RatingData": modest}}),
            ("json_RatingData_int32", {"data": json.dumps({"RatingData": int_fields})}),
            ("json_RatingData_pascal", {"data": json.dumps({"RatingData": {
                key[:1].upper() + key[1:]: value for key, value in fields.items()}})}),
            ("object_RatingData_string", {"data": {"RatingData": json.dumps(fields)}}),
            ("json_nested_data_string", {"data": json.dumps({
                "data": json.dumps({"RatingData": fields})})}),
            ("json_RatingData_string_values", {"data": json.dumps({"RatingData": {
                key: str(value) for key, value in fields.items()}})}),
            ("json_RatingData_with_localID", {"data": json.dumps({
                "RatingData": fields, "localID": local_id})}),
            ("json_RatingData_with_uid", {"data": json.dumps({
                "RatingData": fields, "uid": fuid})}),
        ]
        if fuid:
            variants.extend([
                ("json_RatingData_device", {
                    "data": json.dumps({"RatingData": fields, "deviceId": fuid[:8]})}),
                ("object_data_device", {
                    "data": {"data": json.dumps({"RatingData": fields}),
                             "deviceId": fuid[:8]}}),
                ("json_RatingData_account", {
                    "data": json.dumps({"RatingData": fields,
                                        "accountID": local_id,
                                        "deviceId": fuid[:8]})}),
            ])
            _rating_json = json.dumps({"RatingData": fields}).encode("utf-8")
            _compressed = brotli.compress(_rating_json) if HAS_BROTLI else zlib.compress(_rating_json)
            _encrypted = base64.b64encode(
                xor_bytes(_compressed, make_xor_key(fuid))).decode("ascii")
            variants.extend([
                ("encrypted_RatingData", {"data": _encrypted}),
                ("encrypted_RatingData_device", {
                    "data": {"data": _encrypted, "deviceId": fuid[:8]}}),
            ])
        if local_id:
            _rj=json.dumps({"RatingData": fields}).encode("utf-8")
            _comp=brotli.compress(_rj) if HAS_BROTLI else zlib.compress(_rj)
            _enc=base64.b64encode(xor_bytes(_comp, make_xor_key(local_id))).decode("ascii")
            variants.extend([("encrypted_RatingData_localID", {"data": _enc}), ("encrypted_RatingData_localID_device", {"data": {"data": _enc, "deviceId": local_id[:8]}})])
        if fuid:
            for _name,_obj in [("encrypted_fields_only",fields),("encrypted_RatingData_string",{"RatingData":json.dumps(fields)})]:
                _b=json.dumps(_obj).encode(); _c=brotli.compress(_b) if HAS_BROTLI else zlib.compress(_b)
                _e=base64.b64encode(xor_bytes(_c,make_xor_key(fuid))).decode()
                variants.append((_name,{"data":{"data":_e,"deviceId":fuid[:8]}}))
            variants.append(("object_fields_device",{"data":{"data":fields,"deviceId":fuid[:8]}}))
        variants.extend([
            ("json_RatingData_profile_shape", {"data": json.dumps({"RatingData": fields, "floats_len": len(record.get("floats") or []), "integers_len": len(record.get("integers") or [])})}),
            ("json_RatingData_allData", {"data": json.dumps({"RatingData": fields, "allData": record.get("allData") or ""})}),
        ])
        realistic={k:10000.0 for k in fields}; realistic["levels"]=10000; realistic["time"]=1000000.0
        variants.append(("json_RatingData_realistic",{"data":json.dumps({"RatingData":realistic})}))
        if HAS_CRYPTO and fuid:
            _b=json.dumps({"RatingData":realistic}).encode(); _c=brotli.compress(_b) if HAS_BROTLI else zlib.compress(_b)
            for _k in build_aes_keys(fuid):
                _e=base64.b64encode(AES.new(_k[:16],AES.MODE_CBC,b"\x00"*16).encrypt(pad(_c,16))).decode()
                variants.append(("aes_RatingData_realistic",{"data":{"data":_e,"deviceId":fuid[:8]}}))
        for _rv in (8, 9, 10, 11):
            variants.insert(0, ("probe_SetUserRating%d" % _rv, {"data": json.dumps({"RatingData": fields, "callback": fields})}, "https://europe-west1-cp-multiplayer.cloudfunctions.net/SetUserRating%d" % _rv))
        rank_urls = ["https://europe-west1-cp-multiplayer.cloudfunctions.net/SetUserRating7","https://europe-west1-cp-multiplayer.cloudfunctions.net/SetUserRating6","https://us-central1-cp-multiplayer.cloudfunctions.net/SetUserRating6"]
        rank_url = rank_urls[0]
        global _WORKING_RANK_URL, _WORKING_RANK_VARIANT
        global _RANK_REJECT_CACHE_UNTIL, _RANK_REJECT_ATTEMPTS
        with _RANK_DIAG_LOCK:
            if _WORKING_RANK_VARIANT:
                variants = [item for item in variants if item[0] == _WORKING_RANK_VARIANT] + \
                           [item for item in variants if item[0] != _WORKING_RANK_VARIANT]
            elif _RANK_REJECT_ATTEMPTS and len(_RANK_REJECT_ATTEMPTS)>=len(variants) and time.time() < _RANK_REJECT_CACHE_UNTIL:
                diagnostics["attempts"] = list(_RANK_REJECT_ATTEMPTS)
                diagnostics["cached_rejection"] = True
                diagnostics["conclusion"] = ("europe-west1/SetUserRating7 exists but rejected every payload variant "
                                              "with result=0 (cached); payload/validation needs the game's current format")
                return {"ok": False,
                        "message": "Rank API europe-west1/SetUserRating7 rejected payload variants (cached) | DIAG rank: " + diagnostics["conclusion"],
                        "diagnostics": diagnostics}
            for _item in variants:
                variant, payload = _item[0], _item[1]
                _url = _item[2] if len(_item)>2 else rank_url
                result = self._post(_url, payload,
                                    {**GAME_HEADERS, "Authorization": f"Bearer {auth}"})
                status = result.get("_http_status") if isinstance(result, dict) else None
                response = _diag_response(result)
                diagnostics["attempts"].append({
                    "region": "europe-west1", "function": _url.rsplit("/",1)[-1],
                    "variant": variant, "http_status": status, "response": response,
                })
                _cb_ok=False
                try:
                    _r=result.get("result") if isinstance(result,dict) else None
                    _parsed=json.loads(_r) if isinstance(_r,str) else _r
                    _cb=_parsed.get("callback") if isinstance(_parsed,dict) else None
                    _cb_ok=isinstance(_cb,dict) and "time" in _cb and "cars" in _cb
                except Exception: pass
                if isinstance(result, dict) and (self._ok(result) or _cb_ok):
                    _WORKING_RANK_URL = rank_url
                    _WORKING_RANK_VARIANT = variant
                    _RANK_REJECT_CACHE_UNTIL = 0.0
                    _RANK_REJECT_ATTEMPTS = []
                    diagnostics["conclusion"] = "SetUserRating7 explicitly accepted variant %s; in-game rank still needs verification" % variant
                    return {"ok": True,
                            "message": "King rank accepted by europe-west1/SetUserRating7 (%s) | DIAG rank: %s" % (variant, diagnostics["conclusion"]),
                            "diagnostics": diagnostics}
                if status == 404 and _url == rank_url:
                    break
            attempts = diagnostics["attempts"]
            if attempts and all(a.get("http_status") == 200 for a in attempts):
                _RANK_REJECT_ATTEMPTS = list(attempts)
                _RANK_REJECT_CACHE_UNTIL = time.time() + 300
                diagnostics["conclusion"] = ("europe-west1/SetUserRating7 exists but rejected every payload variant "
                                              "with result=0; payload/validation needs the game's current format")
                return {"ok": False,
                        "message": "Rank API europe-west1/SetUserRating7 HTTP 200 result=0 for %d payload variants | DIAG rank: %s profile_shape=%s" % (len(attempts), diagnostics["conclusion"], diagnostics.get("profile_shape")),
                        "diagnostics": diagnostics}
            diagnostics["conclusion"] = "SetUserRating7 did not return an explicit success response"
            return {"ok": False,
                    "message": "Rank API europe-west1/SetUserRating7 failed | DIAG rank: attempts=%s; %s" % (
                        [(a.get("variant"), a.get("http_status"), a.get("response")) for a in attempts[:6]], diagnostics["conclusion"]),
                    "diagnostics": diagnostics}
    def _normalize_equipment(self, equipment: Dict[str, Any], gender: int) -> Dict[str, Any]:
        list_fields = ["hair", "face", "beard", "cap", "mask", "top", "gloves", "bag", "pants", "shoes", "glasses", "SelectedEquipments"]
        normalized = {key: [int(v) for v in (equipment.get(key, []) if isinstance(equipment, dict) else [])] for key in list_fields}
        normalized["Gender"] = int(gender)
        return normalized

    def unlock_all_clothes(self, uid: int, probe_hair: bool = True) -> Dict[str, Any]:
        """Unlock clothes using the working inline bot's equipment values.

        Comparison with the working bot showed three differences that matter:
        male Gender=0 / female Gender=1 (not the player's gender in both),
        bounded valid ID ranges instead of the 508/354-item catalog, and
        both wardrobes saved together with header 13 while allData is also
        sent. Diagnostics had already proved header 13 and field 42 work,
        while catalog hair IDs and the male gender value were rejected.
        """
        diagnostics = {
            "version": DIAGNOSTIC_VERSION,
            "feature": "clothes",
            "profile_load_ok": False,
            "equipment_headers_on_load": [],
            "attempts": [],
            "source": "working_inline_bot_ranges",
        }
        if not self.load(uid, force=True):
            diagnostics["conclusion"] = "profile load failed before any clothes save"
            return {"ok": False, "message": "ACCOUNT LOAD FAILED. Login again. | DIAG clothes: " + diagnostics["conclusion"],
                    "diagnostics": diagnostics}
        diagnostics["profile_load_ok"] = True
        diagnostics["equipment_headers_on_load"] = list(LAST_EQUIPMENT_HEADERS[:4])
        td = self.get_token_data(uid)
        if not td:
            diagnostics["conclusion"] = "no session token; clothes save was not attempted"
            return {"ok": False, "message": "No session token. Login again. | DIAG clothes: " + diagnostics["conclusion"],
                    "diagnostics": diagnostics}
        email = td.get("email")
        data = deepcopy(self.get_record(uid, email))
        if not data or data.get("Name") is None:
            diagnostics["conclusion"] = "loaded profile record was empty/corrupt; clothes save was not attempted"
            return {"ok": False, "message": "PROFILE DATA CORRUPTED. Re-login. | DIAG clothes: " + diagnostics["conclusion"],
                    "diagnostics": diagnostics}
        diagnostics["current_counts"] = {
            "male": _equipment_counts(data.get("personEquipmentsMale")),
            "female": _equipment_counts(data.get("personEquipmentsFemale")),
        }
        original_equipment = {
            "male": deepcopy(data.get("personEquipmentsMale")),
            "female": deepcopy(data.get("personEquipmentsFemale")),
        }
        diagnostics["current_gender"] = {
            label: (equipment.get("Gender") if isinstance(equipment, dict) else None)
            for label, equipment in original_equipment.items()
        }
        diagnostics["current_selected"] = {
            label: (equipment.get("SelectedEquipments") if isinstance(equipment, dict) else None)
            for label, equipment in original_equipment.items()
        }
        eq_male = {"Gender": 0, "bag": list(range(101)), "beard": list(range(6,21)) + [100], "cap": list(range(3,64)), "face": [0,1,2,100], "glasses": list(range(10)) + [100], "gloves": list(range(6)) + [100], "hair": list(range(3,20)) + [100], "mask": list(range(3,9)) + [100], "pants": list(range(26)), "shoes": list(range(31)), "top": list(range(2,109)), "SelectedEquipments": [-1,10,19,41,100,4,20,9,22,21,74]}
        eq_female = {"Gender": 1, "bag": list(range(6)), "beard": [], "cap": list(range(3,41)), "face": [0], "glasses": list(range(10)), "gloves": [1], "hair": [0,7,8,9,10], "mask": list(range(3,8)), "pants": list(range(12)), "shoes": list(range(3,15)), "top": list(range(5,80)), "SelectedEquipments": [0,0,-1,-1,-1,-1,-1,-1,0,-1,-1]}
        for _eq, _orig in ((eq_male, original_equipment.get("male")), (eq_female, original_equipment.get("female"))):
            if isinstance(_orig, dict):
                for _k in ("hair","face","beard","cap","mask","top","gloves","bag","pants","shoes","glasses"):
                    _eq[_k] = sorted(set(_eq.get(_k) or []) | set(_orig.get(_k) or []))
                _eq["SelectedEquipments"] = list(_orig.get("SelectedEquipments") or _eq.get("SelectedEquipments") or [])
                _eq["Gender"] = _orig.get("Gender", _eq.get("Gender", 0))
        data["personEquipmentsMale"] = self._normalize_equipment(eq_male, eq_male.get("Gender", 0))
        data["personEquipmentsFemale"] = self._normalize_equipment(eq_female, eq_female.get("Gender", 1))
        diagnostics["target_counts"] = {
            "male": _equipment_counts(data["personEquipmentsMale"]),
            "female": _equipment_counts(data["personEquipmentsFemale"]),
        }
        # Female source equipment copy is accepted separately with allData,
        # while male and full working-range wardrobes are rejected. Start
        # from each current wardrobe, find a Gender value the server accepts
        # on a no-op save, then merge working-range IDs slot by slot so one
        # invalid slot cannot block the rest.
        save_probe = []
        for _ver in ():
            _url = "https://europe-west1-cp-multiplayer.cloudfunctions.net/SavePlayerRecordsPartially%d" % _ver
            _res = self._save(uid, data, force_fields={"personEquipmentsMale", "personEquipmentsFemale", "allData"}, save_url=_url)
            _entry = {"version": _ver, "ok": bool(_res.get("ok")), "message": _diag_clean(_res.get("message"), 120)}
            if _res.get("ok") and self.load(uid, force=True):
                _after = self.get_record(uid, email) or {}
                _counts = {"male": _equipment_counts(_after.get("personEquipmentsMale")), "female": _equipment_counts(_after.get("personEquipmentsFemale"))}
                _entry["after_counts"] = _counts
                save_probe.append(_entry)
                if _counts["male"]["total_items"] >= 300 and _counts["female"]["total_items"] >= 150:
                    diagnostics["save_probe"] = save_probe
                    return {"ok": True, "message": "All clothes unlocked | DIAG clothes: save_version=%s after_counts=%s" % (_ver, _counts), "diagnostics": diagnostics}
            else:
                save_probe.append(_entry)
        diagnostics["save_probe"] = save_probe
        # Full-profile save is the only path that persisted male 505; slot saves revert.
        _full_counts = {}
        for _label, _field in (("both", "personEquipmentsMale"),):
            _rec = deepcopy(data)
            if _label == "male":
                _rec["personEquipmentsFemale"] = deepcopy(original_equipment.get("female"))
            _res = self._save(uid, _rec, force_fields={"personEquipmentsMale", "personEquipmentsFemale", "allData"}, save_url="https://europe-west1-cp-multiplayer.cloudfunctions.net/SavePlayerRecordsPartially8")
            diagnostics["attempts"].append({"kind": "full_profile_" + _label, "ok": bool(_res.get("ok")), "message": _diag_clean(_res.get("message"), 180)})
            if self.load(uid, force=True):
                _after = self.get_record(uid, email) or {}
                _full_counts = {"male": _equipment_counts(_after.get("personEquipmentsMale")), "female": _equipment_counts(_after.get("personEquipmentsFemale"))}
                data = deepcopy(_after)
        if _full_counts.get("male", {}).get("hair", 0) < 10 or _full_counts.get("female", {}).get("total_items", 0) < 100:
            _slots = ("hair", "face", "beard", "cap", "mask", "top", "gloves", "bag", "pants", "shoes", "glasses")
            for _label, _field, _target in (("male", "personEquipmentsMale", eq_male), ("female", "personEquipmentsFemale", eq_female)):
                for _slot in _slots:
                    _rec = deepcopy(data)
                    _cur = deepcopy(_rec.get(_field) or {})
                    _cur[_slot] = sorted(set(_cur.get(_slot) or []) | set(_target.get(_slot) or []))
                    _rec[_field] = self._normalize_equipment(_cur, _cur.get("Gender", _target.get("Gender", 0)))
                    _r = self._save(uid, _rec, force_fields={_field, "allData"}, save_url="https://europe-west1-cp-multiplayer.cloudfunctions.net/SavePlayerRecordsPartially8")
                    if self.load(uid, force=True):
                        _after = self.get_record(uid, email) or {}
                        _full_counts = {"male": _equipment_counts(_after.get("personEquipmentsMale")), "female": _equipment_counts(_after.get("personEquipmentsFemale"))}
                        diagnostics["attempts"].append({"kind": "slot_%s_%s" % (_label, _slot), "ok": bool(_r.get("ok")), "count": _full_counts[_label].get(_slot)})
                        data = deepcopy(_after)
        _orig_mapping = list(FIELD_MAPPING)
        for _fid in list(range(17, 71)):
            if _fid in (18, 41, 42, 43, 44, 45, 46, 47, 48, 51, 52):
                continue
            FIELD_MAPPING[:] = [(fid, key) for fid, key in _orig_mapping if key != "personEquipmentsMale"] + [(_fid, "personEquipmentsMale")]
            _rec = deepcopy(data)
            _cur = deepcopy(_rec.get("personEquipmentsMale") or {})
            _cur["hair"] = sorted(set(_cur.get("hair") or []) | set(eq_male.get("hair") or []))
            _rec["personEquipmentsMale"] = self._normalize_equipment(_cur, _cur.get("Gender", 0))
            _r = self._save(uid, _rec, force_fields={"personEquipmentsMale", "allData"}, save_url="https://europe-west1-cp-multiplayer.cloudfunctions.net/SavePlayerRecordsPartially8")
            if self.load(uid, force=True):
                _after = self.get_record(uid, email) or {}
                _hc = _equipment_counts(_after.get("personEquipmentsMale")).get("hair")
                diagnostics["attempts"].append({"kind": "field_%d" % _fid, "ok": bool(_r.get("ok")), "hair": _hc})
                if _hc and _hc > 9:
                    _full_counts = {"male": _equipment_counts(_after.get("personEquipmentsMale")), "female": _equipment_counts(_after.get("personEquipmentsFemale"))}
                    data = deepcopy(_after)
                    break
        FIELD_MAPPING[:] = _orig_mapping
        diagnostics["after_counts"] = _full_counts
        diagnostics["equipment_headers_on_reload"] = list(LAST_EQUIPMENT_HEADERS[:4])
        if _full_counts:
            return {"ok": _full_counts.get("female", {}).get("total_items", 0) >= 100, "message": "Clothes full-profile save | DIAG clothes: after_counts=%s headers=%s current_counts=%s integers_nonzero=%s floats_nonzero=%s flags=%s record=%s selected=%s raw=%s raw2=%s attempts=%s record_diag=%s" % (_full_counts, diagnostics["equipment_headers_on_reload"], diagnostics.get("current_counts"), {i: v for i, v in enumerate(data.get("integers") or []) if v}, {i: v for i, v in enumerate(data.get("floats") or []) if v}, data.get("flags"), {k: (len(v) if isinstance(v,(list,dict,str)) else type(v).__name__) for k,v in data.items()}, diagnostics.get("current_selected"), LAST_EQUIPMENT_RAW[:2], LAST_AFTER_FEMALE_RAW[:1], diagnostics.get("attempts"), LAST_RECORD_DIAG), "diagnostics": diagnostics}
        wardrobe_results = {}
        slots = ("hair", "face", "beard", "cap", "mask", "top",
                 "gloves", "bag", "pants", "shoes", "glasses")
        for label, field, gender in (("male", "personEquipmentsMale", 0),
                                     ("female", "personEquipmentsFemale", 1)):
            target = deepcopy(data[field])
            original = original_equipment.get(label)
            if isinstance(original, dict):
                base = self._normalize_equipment(original, original.get("Gender", gender))
                for _slot in slots:
                    base[_slot] = sorted(set(base.get(_slot) or []) & set(target.get(_slot) or []))
                base["SelectedEquipments"] = [-1] * 11
            else:
                base = {slot: [] for slot in slots}
                base["SelectedEquipments"] = [-1] * 11
                base["Gender"] = gender
            gender_candidates = []
            for candidate in (1, 0, base.get("Gender"), gender, 2):
                try:
                    candidate = int(candidate)
                except Exception:
                    continue
                if candidate not in gender_candidates:
                    gender_candidates.append(candidate)
            accepted_gender = None
            for candidate in gender_candidates:
                trial = deepcopy(base)
                trial["Gender"] = candidate
                record = deepcopy(data)
                record[field] = self._normalize_equipment(trial, candidate)
                force_fields = {field}
                if isinstance(data.get("allData"), str) and data.get("allData"):
                    force_fields.add("allData")
                save_diag = []
                res = self._save(uid, record, force_fields=force_fields,
                                 equipment_header=13, diagnostics=save_diag, save_url="https://europe-west1-cp-multiplayer.cloudfunctions.net/SavePlayerRecordsPartially8")
                diagnostics["attempts"].append({
                    "kind": "%s_noop_gender%s" % (label, candidate),
                    "wardrobe": label, "fields": sorted(force_fields),
                    "equipment_header": 13, "ok": bool(res.get("ok")),
                    "message": _diag_clean(res.get("message"), 180),
                    "save": save_diag[-1] if save_diag else {},
                })
                if res.get("ok"):
                    accepted_gender = candidate
                    base = record[field]
                    break
            if accepted_gender is None:
                _empty = {s2: [] for s2 in slots}; _empty["SelectedEquipments"] = [-1]*11
                for candidate in (0, gender):
                    trial = deepcopy(_empty); trial["Gender"] = candidate
                    record = deepcopy(data); record[field] = self._normalize_equipment(trial, candidate)
                    res = self._save(uid, record, force_fields={field}, equipment_header=13, save_url="https://europe-west1-cp-multiplayer.cloudfunctions.net/SavePlayerRecordsPartially8")
                    diagnostics["attempts"].append({"kind": "%s_noop_empty_gender%s" % (label, candidate), "ok": bool(res.get("ok"))})
                    if res.get("ok"):
                        accepted_gender = candidate; base = record[field]; break
            if accepted_gender is None:
                wardrobe_results[label] = None
                continue
            accepted_slots, rejected_slots = [], []
            for slot in slots:
                merged = sorted(set(target.get(slot) or [])) if slot=="hair" else sorted(set(base.get(slot) or []) | set(target.get(slot) or []))
                if merged == sorted(set(base.get(slot) or [])):
                    accepted_slots.append(slot)
                    continue
                trial = deepcopy(base)
                trial[slot] = merged
                if slot == "hair":
                    trial["SelectedEquipments"] = list(target.get("SelectedEquipments") or [-1]*11)
                record = deepcopy(data)
                record[field] = self._normalize_equipment(trial, target.get("Gender", accepted_gender) if slot=="hair" else accepted_gender)
                force_fields = {field}
                if isinstance(data.get("allData"), str) and data.get("allData"):
                    force_fields.add("allData")
                save_diag = []
                res = self._save(uid, record, force_fields=force_fields,
                                 equipment_header=13, diagnostics=save_diag, save_url="https://europe-west1-cp-multiplayer.cloudfunctions.net/SavePlayerRecordsPartially8")
                diagnostics["attempts"].append({
                    "kind": "%s_slot_%s" % (label, slot),
                    "wardrobe": label, "fields": sorted(force_fields),
                    "equipment_header": 13, "ok": bool(res.get("ok")),
                    "message": _diag_clean(res.get("message"), 180),
                    "save": save_diag[-1] if save_diag else {},
                })
                if res.get("ok"):
                    base = record[field]
                    accepted_slots.append(slot)
                elif slot == "hair":
                    # Bulk/new accounts accept hair from an empty base; retry that way.
                    _empty = {s2: [] for s2 in slots}; _empty["SelectedEquipments"] = [-1]*11; _empty["Gender"] = accepted_gender
                    _empty["hair"] = list(target.get("hair") or [])
                    _rec2 = deepcopy(data); _rec2[field] = self._normalize_equipment(_empty, accepted_gender)
                    _res2 = self._save(uid, _rec2, force_fields=force_fields, equipment_header=13, save_url="https://europe-west1-cp-multiplayer.cloudfunctions.net/SavePlayerRecordsPartially8")
                    diagnostics["attempts"].append({"kind": "%s_hair_empty_base" % label, "ok": bool(_res2.get("ok"))})
                    if _res2.get("ok"):
                        base = _rec2[field]; accepted_slots.append(slot); continue
                    accepted_hair, rejected_hair = [], []
                    for hair_id in (sorted((set(target.get(slot) or []) | set(range(31))) - set(base.get(slot) or [])) if probe_hair else []):
                        trial = deepcopy(base)
                        trial[slot] = sorted(set(base.get(slot) or []) | {hair_id})
                        record = deepcopy(data)
                        record[field] = self._normalize_equipment(trial, accepted_gender)
                        save_diag = []
                        res = self._save(uid, record, force_fields=force_fields,
                                         equipment_header=13, diagnostics=save_diag, save_url="https://europe-west1-cp-multiplayer.cloudfunctions.net/SavePlayerRecordsPartially8")
                        diagnostics["attempts"].append({
                            "kind": "%s_hair_id_%s" % (label, hair_id),
                            "wardrobe": label, "fields": sorted(force_fields),
                            "equipment_header": 13, "ok": bool(res.get("ok")),
                            "message": _diag_clean(res.get("message"), 180),
                            "save": save_diag[-1] if save_diag else {},
                        })
                        if res.get("ok"):
                            base = record[field]
                            accepted_hair.append(hair_id)
                        else:
                            rejected_hair.append(hair_id)
                    if probe_hair and not accepted_hair:
                        for hair_id in range(31):
                            trial = deepcopy(base)
                            trial[slot] = sorted(set(base.get(slot) or []) | {hair_id})
                            selected = list(trial.get("SelectedEquipments") or [])
                            while len(selected) < 11: selected.append(0)
                            selected[0] = hair_id
                            trial["SelectedEquipments"] = selected
                            record = deepcopy(data)
                            record[field] = self._normalize_equipment(trial, accepted_gender)
                            res = self._save(uid, record, force_fields=force_fields, equipment_header=13, save_url="https://europe-west1-cp-multiplayer.cloudfunctions.net/SavePlayerRecordsPartially8")
                            if res.get("ok"):
                                base = record[field]; accepted_hair.append(hair_id); break
                    diagnostics.setdefault("hair_results", {})[label] = {
                        "accepted_ids": accepted_hair,
                        "rejected_ids": rejected_hair,
                        "final_ids": list(base.get("hair") or []),
                    }
                    if rejected_hair:
                        rejected_slots.append(slot)
                    else:
                        accepted_slots.append(slot)
                else:
                    rejected_slots.append(slot)
            data[field] = base
            wardrobe_results[label] = {
                "gender": accepted_gender,
                "accepted_slots": accepted_slots,
                "rejected_slots": rejected_slots,
                "total_items": _equipment_counts(base)["total_items"],
            }
        diagnostics["wardrobe_results"] = wardrobe_results
        reload_ok = bool(self.load(uid, force=True))
        diagnostics["reload_ok"] = reload_ok
        diagnostics["equipment_headers_on_reload"] = list(LAST_EQUIPMENT_HEADERS[:4])
        if reload_ok:
            after = self.get_record(uid, email) or {}
            diagnostics["after_counts"] = {
                "male": _equipment_counts(after.get("personEquipmentsMale")),
                "female": _equipment_counts(after.get("personEquipmentsFemale")),
            }
        if all(isinstance(v, dict) and not v.get("rejected_slots")
               for v in wardrobe_results.values()):
            diagnostics["conclusion"] = "working ranges accepted slot by slot: %s" % wardrobe_results
            return {"ok": True,
                    "message": "All clothes unlocked | DIAG clothes: male=%s female=%s; %s" % (
                        diagnostics["target_counts"]["male"]["total_items"],
                        diagnostics["target_counts"]["female"]["total_items"],
                        diagnostics["conclusion"]),
                    "diagnostics": diagnostics}
        field_probe = []
        _orig_mapping = list(FIELD_MAPPING)
        try:
            for _pair in ():
                FIELD_MAPPING[:] = [(fid, key) for fid, key in _orig_mapping if key not in ("personEquipmentsMale", "personEquipmentsFemale")] + [(_pair[0], "personEquipmentsMale"), (_pair[1], "personEquipmentsFemale")]
                _res = self._save(uid, data, force_fields={"personEquipmentsMale", "personEquipmentsFemale", "allData"}, save_url="https://europe-west1-cp-multiplayer.cloudfunctions.net/SavePlayerRecordsPartially8")
                _entry = {"pair": _pair, "ok": bool(_res.get("ok"))}
                if _res.get("ok") and self.load(uid, force=True):
                    _rec = self.get_record(uid, email) or {}
                    _entry["counts"] = {"male": _equipment_counts(_rec.get("personEquipmentsMale"))["total_items"], "female": _equipment_counts(_rec.get("personEquipmentsFemale"))["total_items"]}
                field_probe.append(_entry)
                if _entry.get("counts", {}).get("male", 0) >= 300 and _entry.get("counts", {}).get("female", 0) >= 100:
                    break
        finally:
            FIELD_MAPPING[:] = _orig_mapping
        diagnostics["field_probe"] = field_probe
        _ad = data.get("allData")
        try:
            _ad_obj = json.loads(_ad) if isinstance(_ad, str) and _ad else _ad
        except Exception:
            _ad_obj = None
        diagnostics["alldata_diag"] = {"type": type(_ad).__name__, "len": len(_ad) if isinstance(_ad, (str, dict, list)) else None, "keys": sorted(_ad_obj.keys())[:30] if isinstance(_ad_obj, dict) else None, "list_counts": {k: len(data.get(k) or []) for k in ("animations", "emojiPacks", "wheels", "boughtPoliceLights", "boughtPoliceSirens", "floats", "integers", "favouriteEmojis", "favouriteWheels")}, "integers_nonzero": {i: v for i, v in enumerate(data.get("integers") or []) if v}, "floats_nonzero": {i: v for i, v in enumerate(data.get("floats") or []) if v}, "flags": data.get("flags")}
        load_probe = []
        for _ver in ():
            _url = "https://europe-west1-cp-multiplayer.cloudfunctions.net/GetPlayerRecords%d" % _ver
            _ok = bool(self.load(uid, force=True, load_url=_url))
            _entry = {"version": _ver, "ok": _ok}
            if _ok:
                _rec = self.get_record(uid, email) or {}
                _entry["counts"] = {"male": _equipment_counts(_rec.get("personEquipmentsMale"))["total_items"], "female": _equipment_counts(_rec.get("personEquipmentsFemale"))["total_items"]}
            load_probe.append(_entry)
        diagnostics["load_probe"] = load_probe
        diagnostics["conclusion"] = "wardrobe results: %s; hair_results=%s after_counts=%s headers=%s save_probe=%s load_probe=%s field_probe=%s alldata=%s" % (wardrobe_results, diagnostics.get("hair_results"), diagnostics.get("after_counts"), diagnostics.get("equipment_headers_on_reload"), diagnostics.get("save_probe"), diagnostics.get("load_probe"), diagnostics.get("field_probe"), diagnostics.get("alldata_diag"))
        return {"ok": False,
                "message": "Clothes save failed | DIAG clothes: %s" % diagnostics["conclusion"],
                "diagnostics": diagnostics}
    def unlock_all_features(self, uid: int, fast: bool = False) -> Dict[str, Any]:
        feature_calls = [("Animations", self.unlock_animations), ("W16 Engine", self.unlock_w16), ("Horns", self.unlock_horns), ("No Damage", self.disable_damage), ("Unlimited Fuel", self.unlimited_fuel), ("Smoke", self.unlock_smoke), ("Wheels", self.unlock_wheels), ("Houses", self.unlock_houses), ("All Levels", self.complete_all_levels), ("All Clothes", lambda u: self.unlock_all_clothes(u, probe_hair=not fast)), ("Max Rank", self.set_rank)]
        if not self.load(uid, force=True): return {"ok": False, "message": "ACCOUNT LOAD FAILED."}
        results, failed, feature_diagnostics = [], [], {}
        for name, fn in feature_calls:
            res = fn(uid)
            if isinstance(res, dict) and res.get("diagnostics") is not None:
                feature_diagnostics[name] = res.get("diagnostics")
            if res.get("ok"): results.append(name)
            else: failed.append(f"{name}: {res.get('message', 'Failed')}")
        verified = [name for name, diag in feature_diagnostics.items()
                    if isinstance(diag, dict) and diag.get("verified")]
        msg = f"Unlocked {len(results)}/{len(feature_calls)} features; verified after reload: {verified}"
        if failed:
            msg += "; failed: " + "; ".join(failed)
        return {"ok": not failed, "message": msg[:3000],
                "diagnostics": {"version": DIAGNOSTIC_VERSION, "features": feature_diagnostics}}

    def fix_account(self, uid: int) -> Dict[str, Any]:
        if not self.load(uid, force=True): return {"ok": False, "message": "ACCOUNT LOAD FAILED."}
        td = self.get_token_data(uid)
        data = deepcopy(self.get_record(uid, td.get("email") if td else None))
        if data.get("money", 0) > MAX_MONEY: data["money"] = MAX_MONEY
        if data.get("coin", 0) > MAX_COIN: data["coin"] = MAX_COIN
        flags = data.get("flags", {})
        if isinstance(flags, dict):
            for bad_flag in [0, 1, 2, "0", "1", "2"]:
                flags.pop(bad_flag, None)
            data["flags"] = flags
        return self._save(uid, data, force_fields={"money", "coin", "flags"})

    def seed_blank_profile(self, auth: str, fuid: str, email: str = "") -> Dict[str, Any]:
        if not auth or not fuid:
            return {"ok": False, "message": "NO_AUTH_OR_UID"}
        import random as _rnd
        blank = {
            "Name": "Player",
            "money": 25000,
            "coin": 0,
            "localID": str(_rnd.randint(1000000, 9999999)).zfill(8),
            "allData": '{"cars":[]}',
            "floats": [0.0] * 50,
            "integers": [0] * 120,
            "LevelsDoneTime": [0.0] * 110,
            "wheels": [],
            "animations": [],
            "boughtFsos": [],
            "boughtPoliceLights": [],
            "boughtPoliceSirens": [],
            "favouriteWheels": [],
            "favouriteVinyls": [],
            "favouriteEmojis": [],
            "emojiPacks": [],
            "fcar": [],
            "flags": {},
            "personEquipmentsMale": {"Gender": 0, "SelectedEquipments": [-1] * 11},
            "personEquipmentsFemale": {"Gender": 1, "SelectedEquipments": [-1] * 11},
        }
        force = {
            "Name", "money", "coin", "localID", "allData",
            "floats", "integers", "LevelsDoneTime",
            "personEquipmentsMale", "personEquipmentsFemale",
        }
        ok, msg = self._send(auth, blank, fuid, original=None, force_fields=force)
        if ok:
            return {"ok": True, "message": "PROFILE_SEEDED", "localID": blank["localID"]}
        return {"ok": False, "message": msg or "SEED_FAILED"}

    def get_account_info(self, uid: int, force_refresh: bool = False) -> Dict[str, Any]:
        if not self.load(uid, force=force_refresh):
            return {"ok": False}
        td = self.get_token_data(uid)
        if not td:
            return {"ok": False}
        data = self.get_record(uid, td.get("email"))
        if not data or data.get("Name") is None:
            return {"ok": False}
        cars_count = 0
        try:
            c_status = data.get("carIDnStatus")
            if isinstance(c_status, dict):
                c_list = c_status.get("carStatus", [])
                if isinstance(c_list, list):
                    cars_count = len(c_list)
        except Exception:
            pass
        if cars_count == 0:
            try:
                ad = data.get("allData", "{}")
                if isinstance(ad, str):
                    ad_json = json.loads(ad)
                    if isinstance(ad_json, dict):
                        cars_count = len(ad_json.get("cars", []))
            except Exception:
                pass
        return {
            "ok": True,
            "name": data.get("Name", "Unknown"),
            "money": data.get("money", 0),
            "coin": data.get("coin", 0),
            "localID": data.get("localID", "Unknown"),
            "email": td.get("email"),
            "cars": cars_count,
        }

nuker = SyncCPMNuker()
