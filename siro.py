import asyncio
import json
import os
import re
import time
from collections import deque
from datetime import datetime
from threading import Thread
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from flask import Flask, jsonify, make_response, request

try:
    from splusthon import SoroushClient
    from splusthon.sessions import StringSession
except Exception:
    SoroushClient = None
    StringSession = None

try:
    import psutil
except Exception:
    psutil = None

PORT = int(os.environ.get("PORT", 8080))
DEVICE_NAME = "Fonex server"
SERVER_URL = "https://soro-32h1.onrender.com"
STATE_DIR = (os.environ.get("SOROUSH_STATE_DIR") or "/tmp/soroush_state").strip() or "/tmp/soroush_state"
os.makedirs(STATE_DIR, exist_ok=True)

SESSIONS_FILE = os.path.join(STATE_DIR, "sessions.json")
JOBS_FILE = os.path.join(STATE_DIR, "jobs.json")
GROUPS_CACHE_FILE = os.path.join(STATE_DIR, "groups_cache.json")

MIN_SAFE_DELAY_SEC = 1.0
MAX_TARGETS_PER_JOB = 10
MAX_JOB_LIFETIME_SEC = 30 * 24 * 3600
KEEPALIVE_INTERVAL_SEC = 300
SERVER_LOG_LIMIT = 300

KICK_KEYWORDS = (
    "session_revoked",
    "auth_key_unregistered",
    "auth_key_duplicated",
    "key is not registered",
    "not registered in the system",
    "session expired",
    "session_expired",
    "user_deactivated",
    "logged out",
    "log out",
)

app = Flask(__name__)

accounts = []
active_acc_key = ""
groups_by_acc = {}
jobs = []
clients_by_acc = {}
auth_clients_by_acc = {}
pending_auth_by_acc = {}
conn_locks = {}
send_locks = {}
server_logs = deque(maxlen=SERVER_LOG_LIMIT)

job_seq = 100
event_seq = 1
_last_jobs_save = 0.0
_last_ping_at = 0.0
_started_at = time.monotonic()
bot_loop = None

state = {
    "ping": "14 ms",
    "cpu": "4",
    "ram": "18",
    "auth_msg": "آماده ورود شماره سروش",
    "phone": "",
    "soroush_connected": False,
    "kicked_out": False,
    "event_notice": "",
}


def create_soroush_client(session_obj):
    if SoroushClient is None:
        raise RuntimeError("splusthon نصب نیست.")
    kwargs_variants = [
        {"device_model": DEVICE_NAME, "system_version": DEVICE_NAME, "app_version": DEVICE_NAME},
        {"device_model": DEVICE_NAME},
        {},
    ]
    for kw in kwargs_variants:
        try:
            return SoroushClient(session_obj, **kw)
        except TypeError:
            continue
    return SoroushClient(session_obj)


@app.after_request
def add_cors(resp):
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/<path:subpath>", methods=["OPTIONS"])
def handle_options(subpath):
    return make_response("", 204)


def now_str():
    return datetime.now().strftime("%H:%M:%S")


def push_server_log(level, msg):
    server_logs.append(f"[{now_str()}] [{level}] {msg}")


def add_job_log(job, text):
    logs = job.get("logs")
    if not isinstance(logs, list):
        logs = []
    logs.append(f"[{now_str()}] {text}")
    job["logs"] = logs[-25:]
    push_server_log("JOB#" + str(job.get("id", "")), text)


def sample_metrics():
    active_cnt = sum(1 for j in jobs if j.get("running"))
    cpu_val = None
    ram_val = None
    if psutil:
        try:
            cpu_val = round(max(1.0, min(95.0, float(psutil.cpu_percent(interval=None)) + active_cnt * 0.8)), 1)
        except Exception:
            cpu_val = None
        try:
            ram_val = round(max(5.0, min(92.0, float(psutil.virtual_memory().percent))), 1)
        except Exception:
            ram_val = None
    if cpu_val is None:
        cpu_val = round(max(2.0, min(80.0, 4.0 + active_cnt * 1.8)), 1)
    if ram_val is None:
        ram_val = round(max(8.0, min(88.0, 18.0 + len(jobs) * 0.5)), 1)
    state["cpu"] = f"{cpu_val:g}"
    state["ram"] = f"{ram_val:g}"


def get_conn_lock(acc_key):
    if acc_key not in conn_locks:
        conn_locks[acc_key] = asyncio.Lock()
    return conn_locks[acc_key]


def get_send_lock(acc_key):
    if acc_key not in send_locks:
        send_locks[acc_key] = asyncio.Lock()
    return send_locks[acc_key]


def norm_acc_key(val):
    s = str(val or "").strip().replace("\u200f", "").replace("\u200e", "")
    return re.sub(r"[^\d+A-Za-z_-]", "", s)


def normalize_phone(raw_phone):
    p = str(raw_phone or "").strip().replace(" ", "").replace("-", "")
    if p.startswith("00"):
        p = "+" + p[2:]
    elif p.startswith("09") and len(p) == 11:
        p = "+98" + p[1:]
    return p


def get_active_account():
    global active_acc_key
    if active_acc_key:
        for a in accounts:
            if a.get("key") == active_acc_key:
                return a
    if accounts:
        active_acc_key = accounts[0]["key"]
        return accounts[0]
    active_acc_key = ""
    return None


def resolve_acc_key(raw_key=""):
    k = norm_acc_key(raw_key)
    if k:
        for a in accounts:
            if a.get("key") == k or norm_acc_key(a.get("phone")) == k:
                return a["key"]
    act = get_active_account()
    return act["key"] if act else ""


def get_acc_label(acc_key):
    for a in accounts:
        if a.get("key") == acc_key:
            return a.get("name") or a.get("phone") or acc_key
    return acc_key or "اکانت"


def parse_multi_texts(raw_val):
    if isinstance(raw_val, list):
        return [str(x).strip() for x in raw_val if str(x).strip()]
    s = str(raw_val or "").strip()
    if not s:
        return []
    if s.startswith("["):
        try:
            arr = json.loads(s)
            if isinstance(arr, list):
                return [str(x).strip() for x in arr if str(x).strip()]
        except Exception:
            pass
    parts = [p.strip() for p in re.split(r"\n?\|\|\|\n?", s) if p.strip()]
    return parts if parts else [s]


def parse_delay_seconds(raw_sec, raw_ms=None):
    if raw_sec is not None and str(raw_sec).strip() != "":
        try:
            val = float(str(raw_sec).strip())
            if val > 0:
                return max(MIN_SAFE_DELAY_SEC, min(3600.0, val))
        except Exception:
            pass
    if raw_ms is not None and str(raw_ms).strip() != "":
        try:
            ms_val = float(str(raw_ms).strip())
            if ms_val > 0:
                return max(MIN_SAFE_DELAY_SEC, min(3600.0, ms_val / 1000.0))
        except Exception:
            pass
    return 2.0


def _atomic_write_json(path, data):
    tmp = path + ".tmp"
    bak = path + ".bak"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as src, open(bak, "w", encoding="utf-8") as dst:
                    dst.write(src.read())
            except Exception:
                pass
        os.replace(tmp, path)
    except Exception:
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass


def _read_json(path, default):
    for cand in (path, path + ".bak"):
        if os.path.exists(cand):
            try:
                with open(cand, "r", encoding="utf-8") as f:
                    parsed = json.load(f)
                    if parsed is not None:
                        return parsed
            except Exception:
                continue
    return default


def save_sessions():
    _atomic_write_json(
        SESSIONS_FILE,
        {
            "active_acc_key": active_acc_key,
            "accounts": [
                {
                    "key": a.get("key", ""),
                    "phone": a.get("phone", ""),
                    "name": a.get("name", ""),
                    "session": a.get("session", ""),
                }
                for a in accounts
                if a.get("session")
            ],
        },
    )


def load_sessions():
    global active_acc_key
    out = []
    data = _read_json(SESSIONS_FILE, {})
    if isinstance(data, dict):
        active_acc_key = norm_acc_key(data.get("active_acc_key") or "")
        for item in data.get("accounts") or []:
            if not isinstance(item, dict):
                continue
            sess = str(item.get("session") or "").strip()
            phone = str(item.get("phone") or "").strip()
            key = norm_acc_key(item.get("key") or phone)
            if key and sess:
                out.append({
                    "key": key,
                    "phone": phone or key,
                    "name": str(item.get("name") or phone or key),
                    "session": sess,
                    "connected": False,
                    "kicked": False,
                })
    if not any(a.get("key") == active_acc_key for a in out):
        active_acc_key = out[0]["key"] if out else ""
    return out


def save_jobs(force=False):
    global _last_jobs_save
    now_m = time.monotonic()
    if not force and (now_m - _last_jobs_save) < 1.5:
        return
    _last_jobs_save = now_m
    _atomic_write_json(JOBS_FILE, jobs)


def normalize_numeric_id(raw_num):
    s = str(raw_num or "").strip().replace("\u200f", "").replace("\u200e", "")
    if s.endswith("-") and s[:-1].isdigit():
        s = "-" + s[:-1]
    digits = s.lstrip("-")
    if not digits.isdigit():
        return s
    if digits.startswith("100") and len(digits) > 5:
        return f"-100{digits[3:]}"
    return f"-100{digits}" if s.startswith("-") else digits


def clean_target(raw):
    if isinstance(raw, (list, tuple, dict)):
        raw = raw[0] if isinstance(raw, (list, tuple)) and raw else ""
    s = str(raw or "").strip().replace("\u200f", "").replace("\u200e", "")
    if not s:
        return ""
    if s.endswith("-") and s[:-1].isdigit():
        s = "-" + s[:-1]
    if "splus.ir" in s or s.startswith("http://") or s.startswith("https://"):
        url = s if s.startswith("http") else "https://" + s
        try:
            parts = [p for p in urlparse(url).path.split("/") if p]
            if parts:
                if parts[0] == "c" and len(parts) >= 2:
                    return normalize_numeric_id(parts[1].strip())
                if len(parts) >= 2 and parts[-1].isdigit():
                    return parts[-2].strip()
                return parts[0].strip()
        except Exception:
            pass
    m = re.search(r"(?:https?://)?(?:www\.)?splus\.ir/([^/\s?#]+)", s)
    if m:
        return m.group(1).strip()
    if s.startswith("@"):
        return s[1:].strip()
    if s.lstrip("-").isdigit():
        return normalize_numeric_id(s)
    return s


def dedup_targets(raw_list):
    seen = set()
    out = []
    for item in raw_list or []:
        ct = clean_target(item)
        if ct and ct not in seen:
            seen.add(ct)
            out.append(ct)
            if len(out) >= MAX_TARGETS_PER_JOB:
                break
    return out


def is_job_expired(job):
    exp_ts = float(job.get("expires_at_ts") or 0)
    return exp_ts > 0 and time.time() >= exp_ts


def load_jobs():
    global job_seq
    cleaned = []
    max_num = 100
    default_key = resolve_acc_key("")
    now_wall = time.time()
    arr = _read_json(JOBS_FILE, [])
    if isinstance(arr, list):
        for j in arr:
            if not isinstance(j, dict):
                continue
            jid_str = str(j.get("id") or "").strip()
            if jid_str.isdigit() and int(jid_str) > max_num:
                max_num = int(jid_str)
            mode = "forward" if j.get("mode") == "forward" else "spam"
            j["mode"] = mode
            acc_k = norm_acc_key(j.get("acc_key") or "") or default_key
            if not acc_k:
                continue
            j["acc_key"] = acc_k
            j["acc_label"] = get_acc_label(acc_k)
            j["targets"] = dedup_targets(j.get("targets") or [])
            texts = parse_multi_texts(j.get("texts") or j.get("payload") or "")
            j["texts"] = texts
            j["payload"] = texts[0] if texts else str(j.get("payload") or "")
            j["text_idx"] = max(0, int(j.get("text_idx") or 0))
            j["t_idx"] = max(0, int(j.get("t_idx") or 0))

            started_ts = float(j.get("started_at_ts") or now_wall)
            expires_ts = float(j.get("expires_at_ts") or (started_ts + MAX_JOB_LIFETIME_SEC))
            j["started_at_ts"] = started_ts
            j["expires_at_ts"] = expires_ts

            delay_sec = parse_delay_seconds(j.get("delay_sec"), j.get("speed_ms"))
            j["delay_sec"] = delay_sec
            j["speed_ms"] = int(round(delay_sec * 1000))

            max_c = max(0, int(j.get("max_count") or 0))
            ok_c = max(0, int(j.get("ok") or 0))
            if now_wall >= expires_ts:
                j["running"] = False
                j["heal_state"] = "expired (1 month)"
            elif max_c > 0 and ok_c >= max_c:
                j["running"] = False
                j["heal_state"] = "completed"
            else:
                rem_c = max(0, max_c - ok_c) if max_c > 0 else 0
                j["remaining_count"] = rem_c
                j["heal_state"] = (
                    f"هر {delay_sec:g} ثانیه (تا 1 ماه)" + (f" | باقی‌مانده: {rem_c}" if max_c > 0 else "")
                    if j.get("running")
                    else "paused"
                )
            j["max_count"] = max_c
            j["ok"] = ok_c
            j["fail"] = max(0, int(j.get("fail") or 0))
            j["remaining_count"] = max(0, max_c - ok_c) if max_c > 0 else 0
            j["last_error"] = ""
            j.setdefault("logs", [])
            if j.get("running"):
                add_job_log(j, f"RESUME -> ادامه روی سرور (هر {delay_sec:g}s | سقف 1 ماه)")
            cleaned.append(j)
    job_seq = max(max_num, 100 + len(cleaned))
    return cleaned


def parse_splus_link(link_raw):
    s = str(link_raw or "").strip().replace("\u200f", "").replace("\u200e", "")
    m_c = re.search(r"(?:https?://)?(?:www\.)?splus\.ir/c/([^/\s?#]+)/(\d+)", s)
    if m_c:
        return normalize_numeric_id(m_c.group(1).strip()), int(m_c.group(2)), s
    m_any = re.search(r"(?:https?://)?(?:www\.)?splus\.ir/([^/\s?#]+)/(\d+)", s)
    if m_any:
        return m_any.group(1).lstrip("@").strip(), int(m_any.group(2)), s
    if s:
        url = s if s.startswith("http") else "https://" + s
        parts = [p for p in urlparse(url).path.split("/") if p]
        if len(parts) >= 2 and parts[-1].isdigit():
            return parts[-2].lstrip("@").strip(), int(parts[-1]), s
        if s.isdigit():
            return "unknown_chat", int(s), s
    return "unknown_chat", 1, s


def peer_candidates(raw):
    base = clean_target(raw)
    if not base:
        return []
    out = []
    if base.lstrip("-").isdigit():
        digits = base.lstrip("-")
        core = digits[3:] if (digits.startswith("100") and len(digits) > 5) else digits
        for cand_s in (base, f"-100{core}", f"-{core}", core, f"-100{digits}", f"-{digits}", digits):
            if cand_s.lstrip("-").isdigit():
                val = int(cand_s)
                if val not in out:
                    out.append(val)
    else:
        out.append(base)
    return out


def extract_msg_text(obj):
    if obj is None:
        return ""
    if isinstance(obj, str):
        return obj.strip()
    if isinstance(obj, (list, tuple)):
        for item in obj:
            t = extract_msg_text(item)
            if t:
                return t
        return ""
    for attr in ("text", "message", "caption", "body", "content", "raw_text"):
        val = getattr(obj, attr, None)
        if isinstance(val, str) and val.strip():
            return val.strip()
    for inner in ("message_obj", "msg", "media"):
        sub = getattr(obj, inner, None)
        if sub is not None and sub is not obj and not isinstance(sub, list):
            t = extract_msg_text(sub)
            if t:
                return t
    return ""


async def maybe_await(res, timeout=14):
    if asyncio.iscoroutine(res):
        return await asyncio.wait_for(res, timeout=timeout)
    return res


def is_kicked_error(err):
    txt = str(err or "").lower()
    return any(k in txt for k in KICK_KEYWORDS)


def is_rate_limit_error(err):
    txt = str(err or "").lower()
    return any(k in txt for k in ("flood", "too many", "rate limit", "429", "slowmode"))


def mark_account_kicked(acc_key, reason="کلید نشست در سیستم سروش ثبت نشده یا باطل شده است."):
    for a in accounts:
        if a.get("key") == acc_key:
            a["connected"] = False
            a["kicked"] = True
            a["session"] = ""
    clients_by_acc.pop(acc_key, None)
    auth_clients_by_acc.pop(acc_key, None)
    pending_auth_by_acc.pop(acc_key, None)
    for j in jobs:
        if j.get("acc_key") == acc_key and j.get("running"):
            j["running"] = False
            j["heal_state"] = "paused (re-login needed)"
            j["last_error"] = "نشست باطل شد؛ دوباره کد بگیرید"
            add_job_log(j, "PAUSED -> نشست اکانت در سرور سروش نامعتبر شد (ورود مجدد لازم است)")
    save_jobs(force=True)
    save_sessions()
    push_server_log("AUTH", f"اکانت {acc_key} نیاز به ورود مجدد دارد: {reason}")
    if acc_key == active_acc_key:
        state["soroush_connected"] = False
        state["kicked_out"] = True
        state["auth_msg"] = "نشست اکانت باطل شد؛ شماره را وارد و کد تایید بگیرید."


def is_acc_ready(acc_key):
    if not acc_key:
        return False
    acc_obj = next((a for a in accounts if a.get("key") == acc_key), None)
    if not acc_obj or not acc_obj.get("session") or acc_obj.get("kicked"):
        return False
    info = clients_by_acc.get(acc_key)
    return bool(info and info.get("ready") and info.get("client") is not None)


def get_acc_client(acc_key):
    info = clients_by_acc.get(acc_key)
    return info.get("client") if info else None


async def disconnect_client_safe(c):
    if c is not None and hasattr(c, "disconnect"):
        try:
            await maybe_await(c.disconnect(), timeout=4)
        except Exception:
            pass


async def reset_acc_client(acc_key):
    info = clients_by_acc.pop(acc_key, None)
    if info and info.get("client"):
        await disconnect_client_safe(info["client"])
    auth_c = auth_clients_by_acc.pop(acc_key, None)
    if auth_c:
        await disconnect_client_safe(auth_c)
    pending_auth_by_acc.pop(acc_key, None)


async def purge_account_completely(acc_key):
    await reset_acc_client(acc_key)
    accounts[:] = [a for a in accounts if a.get("key") != acc_key]
    groups_by_acc.pop(acc_key, None)
    _atomic_write_json(GROUPS_CACHE_FILE, groups_by_acc)
    jobs[:] = [j for j in jobs if j.get("acc_key") != acc_key]
    save_jobs(force=True)
    save_sessions()


def run_async(coro, timeout=18):
    if bot_loop and not bot_loop.is_closed():
        try:
            fut = asyncio.run_coroutine_threadsafe(coro, bot_loop)
            return fut.result(timeout=timeout)
        except Exception as e:
            return {"ok": False, "msg": f"خطای اجرای سرور: {e}"}
    return {"ok": False, "msg": "حلقه سرور هنوز آماده نیست."}


def schedule_bg(coro):
    if bot_loop and not bot_loop.is_closed():
        try:
            return asyncio.run_coroutine_threadsafe(coro, bot_loop)
        except Exception:
            return None
    return None


def pick_next_job_text(job):
    texts = parse_multi_texts(job.get("texts") or job.get("payload") or "")
    if not texts:
        return str(job.get("payload") or "")
    try:
        idx = int(job.get("text_idx") or 0) % len(texts)
        chosen = texts[idx]
        job["text_idx"] = (idx + 1) % len(texts)
        job["payload"] = chosen
        return chosen
    except Exception:
        job["text_idx"] = 0
        job["payload"] = texts[0]
        return texts[0]


def classify_dialog(d, entity):
    if getattr(d, "is_group", False) or getattr(d, "is_channel", False):
        return "group"
    if getattr(entity, "megagroup", False) or getattr(entity, "broadcast", False):
        return "group"
    did_s = str(getattr(d, "id", None) or getattr(entity, "id", None) or "").strip()
    if did_s.startswith("-"):
        return "group"
    return "private"


async def connect_single_account(acc_obj, force_new=False):
    if not SoroushClient or not StringSession:
        return False
    acc_key = acc_obj["key"]
    sess = (acc_obj.get("session") or "").strip()
    if not sess and not force_new:
        return False

    lock = get_conn_lock(acc_key)
    async with lock:
        if not force_new and is_acc_ready(acc_key):
            return True

        old_info = clients_by_acc.pop(acc_key, None)
        if old_info and old_info.get("client"):
            await disconnect_client_safe(old_info["client"])

        for attempt in range(2):
            try:
                c = create_soroush_client(StringSession(sess) if sess else StringSession())
                t0 = time.perf_counter()
                await maybe_await(c.connect(), timeout=14)
                if sess:
                    if hasattr(c, "is_user_authorized"):
                        try:
                            auth_ok = await maybe_await(c.is_user_authorized(), timeout=7)
                            if auth_ok is False:
                                mark_account_kicked(acc_key, "نشست سروش نامعتبر است")
                                return False
                        except Exception as e:
                            if is_kicked_error(e):
                                mark_account_kicked(acc_key, str(e)[:80])
                                return False
                    if hasattr(c, "get_me"):
                        me = await maybe_await(c.get_me(), timeout=9)
                        if me is None and attempt == 0:
                            await asyncio.sleep(0.5)
                            continue
                        fname = getattr(me, "first_name", None) or ""
                        lname = getattr(me, "last_name", None) or ""
                        acc_obj["name"] = f"{fname} {lname}".strip() or acc_obj.get("name") or acc_obj.get("phone") or acc_key

                acc_obj["connected"] = True
                acc_obj["kicked"] = False
                clients_by_acc[acc_key] = {"client": c, "ready": bool(sess)}
                if acc_key == active_acc_key:
                    state["ping"] = f"{max(1, int((time.perf_counter() - t0) * 1000))} ms"
                    state["kicked_out"] = False
                    state["soroush_connected"] = bool(sess)
                if sess:
                    save_sessions()
                    push_server_log("CONN", f"اتصال [{DEVICE_NAME}] برای {acc_obj.get('name') or acc_key} برقرار شد")
                    if not groups_by_acc.get(acc_key):
                        asyncio.create_task(refresh_groups(acc_key, force_alive=False))
                return True
            except Exception as e:
                if is_kicked_error(e):
                    mark_account_kicked(acc_key, str(e)[:80])
                    return False
                prev = clients_by_acc.pop(acc_key, None)
                if prev and prev.get("client"):
                    await disconnect_client_safe(prev["client"])
                if attempt == 0:
                    await asyncio.sleep(0.8)
                    continue
                return False
        return False


async def ensure_accounts_connected(force_health=False):
    if not SoroushClient or not StringSession:
        return
    for a in list(accounts):
        if not a.get("session") or a.get("kicked"):
            continue
        k = a["key"]
        if not is_acc_ready(k):
            await connect_single_account(a)
        elif force_health:
            c = get_acc_client(k)
            if c and hasattr(c, "get_me"):
                try:
                    await maybe_await(c.get_me(), timeout=8)
                except Exception as e:
                    if is_kicked_error(e):
                        mark_account_kicked(k, str(e)[:80])
                    else:
                        push_server_log("HEAL", f"بازسازی اتصال {get_acc_label(k)} ({type(e).__name__})")
                        await connect_single_account(a, force_new=True)


async def refresh_groups(acc_key="", force_alive=True, kind="all"):
    target_key = resolve_acc_key(acc_key)
    if not target_key:
        return []
    if force_alive and not is_acc_ready(target_key):
        acc_obj = next((a for a in accounts if a.get("key") == target_key), None)
        if acc_obj and acc_obj.get("session") and not acc_obj.get("kicked"):
            await connect_single_account(acc_obj)

    c = get_acc_client(target_key)
    if c and hasattr(c, "get_dialogs"):
        try:
            dlgs = await maybe_await(c.get_dialogs(limit=150), timeout=10)
            items = []
            seen = set()
            for d in list(dlgs or []):
                ent = getattr(d, "entity", None) or d
                did = str(getattr(d, "id", None) or getattr(ent, "id", None) or "").strip()
                if not did or did in seen:
                    continue
                seen.add(did)
                name = getattr(d, "name", None) or getattr(d, "title", None) or getattr(ent, "title", None) or getattr(ent, "first_name", None) or did
                items.append({"id": did, "name": str(name), "kind": classify_dialog(d, ent)})
            groups_by_acc[target_key] = items
            _atomic_write_json(GROUPS_CACHE_FILE, groups_by_acc)
            push_server_log("CHATS", f"دریافت {len(items)} چت برای {get_acc_label(target_key)}")
        except Exception as e:
            if is_kicked_error(e):
                mark_account_kicked(target_key, str(e)[:80])

    cached = groups_by_acc.get(target_key, [])
    if kind == "group":
        return [x for x in cached if x.get("kind") == "group"]
    if kind == "private":
        return [x for x in cached if x.get("kind") == "private"]
    return cached


async def _invoke_send_code(c, phone):
    attempts = [
        lambda: c.send_code_request(phone) if hasattr(c, "send_code_request") else None,
        lambda: c.send_code(phone) if hasattr(c, "send_code") else None,
        lambda: c.request_code(phone) if hasattr(c, "request_code") else None,
        lambda: c.sign_in(phone=phone) if hasattr(c, "sign_in") else None,
    ]
    last_err = None
    for fn in attempts:
        coro = fn()
        if coro is None:
            continue
        try:
            res = await maybe_await(coro, timeout=14)
            return True, res
        except TypeError as te:
            last_err = te
            continue
        except Exception as e:
            return False, e
    return False, (last_err or RuntimeError("متد ارسال کد در splusthon یافت نشد."))


async def do_send_code(raw_phone):
    global active_acc_key
    phone = normalize_phone(raw_phone)
    if not phone:
        msg = "شماره تلفن معتبر نیست."
        state["auth_msg"] = msg
        return {"ok": False, "msg": msg}

    if not SoroushClient or not StringSession:
        msg = "کتابخانه splusthon روی سرور نصب نیست."
        state["auth_msg"] = msg
        return {"ok": False, "msg": msg}

    acc_key = norm_acc_key(phone) or f"acc_{int(time.time())}"
    active_acc_key = acc_key
    state["phone"] = phone
    state["kicked_out"] = False
    state["auth_msg"] = f"در حال ارسال کد برای {phone}..."
    push_server_log("AUTH", f"درخواست کد برای {phone} [{DEVICE_NAME}]")

    acc_obj = next((a for a in accounts if a.get("key") == acc_key), None)
    if not acc_obj:
        accounts.append({"key": acc_key, "phone": phone, "name": phone, "session": "", "connected": False, "kicked": False})
    else:
        acc_obj["phone"] = phone
        acc_obj["kicked"] = False

    prev_auth = auth_clients_by_acc.pop(acc_key, None)
    if prev_auth:
        await disconnect_client_safe(prev_auth)

    try:
        c = create_soroush_client(StringSession())
        await maybe_await(c.connect(), timeout=14)
        ok, res_or_err = await _invoke_send_code(c, phone)
        if not ok:
            await disconnect_client_safe(c)
            msg = f"خطا در ارسال کد: {res_or_err}"
            state["auth_msg"] = msg
            push_server_log("ERR", f"ارسال کد {phone}: {res_or_err}")
            return {"ok": False, "msg": msg}

        auth_clients_by_acc[acc_key] = c
        code_hash = ""
        if isinstance(res_or_err, dict):
            code_hash = str(res_or_err.get("phone_code_hash") or res_or_err.get("hash") or res_or_err.get("code_hash") or "").strip()
        elif res_or_err is not None:
            for attr in ("phone_code_hash", "hash", "code_hash"):
                val = getattr(res_or_err, attr, None)
                if val:
                    code_hash = str(val).strip()
                    break

        pending_auth_by_acc[acc_key] = {"phone": phone, "phone_code_hash": code_hash}
        msg = f"کد برای {phone} ارسال شد؛ کد را وارد کنید."
        state["auth_msg"] = msg
        push_server_log("AUTH", f"کد برای {phone} ارسال شد")
        return {"ok": True, "msg": msg, "phone": phone}
    except Exception as e:
        msg = f"خطا در ارسال کد: {e}"
        state["auth_msg"] = msg
        push_server_log("ERR", f"ارسال کد {phone}: {e}")
        return {"ok": False, "msg": msg}


async def do_verify_code(code):
    global active_acc_key
    code = str(code or "").strip()
    if not code:
        return {"ok": False, "msg": "کد تایید را وارد کنید."}

    acc_key = active_acc_key or norm_acc_key(state.get("phone"))
    if not acc_key:
        return {"ok": False, "msg": "ابتدا شماره تلفن را وارد و کد دریافت کنید."}

    pend = pending_auth_by_acc.get(acc_key) or {}
    phone = pend.get("phone") or normalize_phone(state.get("phone", ""))
    code_hash = pend.get("phone_code_hash") or ""
    state["auth_msg"] = "در حال تایید کد..."

    try:
        c = auth_clients_by_acc.get(acc_key) or get_acc_client(acc_key)
        if not c:
            c = create_soroush_client(StringSession())
            await maybe_await(c.connect(), timeout=14)

        calls = []
        if code_hash:
            calls.extend([
                lambda: c.sign_in(phone=phone, code=code, phone_code_hash=code_hash),
                lambda: c.sign_in(phone, code, code_hash),
                lambda: c.sign_in(phone=phone, phone_code=code, phone_code_hash=code_hash),
            ])
        calls.extend([
            lambda: c.sign_in(phone=phone, code=code),
            lambda: c.sign_in(phone, code),
            lambda: c.sign_in(code=code),
            lambda: c.sign_in(code),
        ])

        signed_in = False
        last_err = None
        for fn in calls:
            try:
                await maybe_await(fn(), timeout=14)
                signed_in = True
                break
            except TypeError as te:
                last_err = te
                continue
            except Exception as e:
                last_err = e
                break

        if not signed_in:
            raise (last_err or RuntimeError("تایید کد ناموفق بود."))

        sess = ""
        if getattr(c, "session", None) and hasattr(c.session, "save"):
            sess = str(c.session.save() or "").strip()
        if not sess and hasattr(c, "export_session"):
            try:
                sess = str(await maybe_await(c.export_session(), timeout=6) or "").strip()
            except Exception:
                pass
        if not sess:
            sess = f"soroush_active:{phone}:{int(time.time())}"

        auth_clients_by_acc.pop(acc_key, None)
        old_c = clients_by_acc.pop(acc_key, None)
        if old_c and old_c.get("client") and old_c.get("client") is not c:
            await disconnect_client_safe(old_c["client"])
        clients_by_acc[acc_key] = {"client": c, "ready": True}
        pending_auth_by_acc.pop(acc_key, None)

        name = phone
        if hasattr(c, "get_me"):
            try:
                me = await maybe_await(c.get_me(), timeout=8)
                if me:
                    name = f"{getattr(me, 'first_name', '') or ''} {getattr(me, 'last_name', '') or ''}".strip() or name
            except Exception:
                pass

        found = False
        for a in accounts:
            if a.get("key") == acc_key:
                a["phone"] = phone
                a["name"] = name
                a["session"] = sess
                a["connected"] = True
                a["kicked"] = False
                found = True
                break
        if not found:
            accounts.append({
                "key": acc_key,
                "phone": phone,
                "name": name,
                "session": sess,
                "connected": True,
                "kicked": False,
            })

        active_acc_key = acc_key
        save_sessions()
        state["kicked_out"] = False
        state["soroush_connected"] = True
        msg = f"اکانت {name} با نام [{DEVICE_NAME}] متصل شد."
        state["auth_msg"] = msg
        push_server_log("AUTH", f"اکانت {name} ({phone}) وارد شد")
        asyncio.create_task(refresh_groups(acc_key, force_alive=False))
        return {"ok": True, "msg": msg}
    except Exception as e:
        msg = f"خطا در تایید کد: {e}"
        state["auth_msg"] = msg
        push_server_log("ERR", f"تایید کد {phone}: {e}")
        return {"ok": False, "msg": msg}


async def lookup_message_in_account(acc_key, link_raw):
    if not is_acc_ready(acc_key):
        acc_obj = next((a for a in accounts if a.get("key") == acc_key), None)
        if acc_obj and acc_obj.get("session") and not acc_obj.get("kicked"):
            await connect_single_account(acc_obj)

    raw_chat, msg_id, clean_link = parse_splus_link(link_raw)
    c = get_acc_client(acc_key)
    peer_cands = peer_candidates(raw_chat)
    resolved_chat = str(peer_cands[0]) if peer_cands else clean_target(raw_chat)
    channel_name = resolved_chat
    found_text = ""

    if is_acc_ready(acc_key) and c is not None:
        if hasattr(c, "get_dialogs"):
            try:
                dlgs = await maybe_await(c.get_dialogs(limit=150), timeout=9)
                s_abs = raw_chat.lstrip("-")
                s_core = s_abs[3:] if (s_abs.startswith("100") and len(s_abs) > 5) else s_abs
                for d in list(dlgs or []):
                    ent = getattr(d, "entity", None) or d
                    did_str = str(getattr(d, "id", None) or getattr(ent, "id", None) or "").strip()
                    did_abs = did_str.lstrip("-")
                    did_core = did_abs[3:] if (did_abs.startswith("100") and len(did_abs) > 5) else did_abs
                    uname = str(getattr(ent, "username", None) or "").lstrip("@").strip()
                    title = str(getattr(d, "name", None) or getattr(d, "title", None) or getattr(ent, "title", None) or getattr(ent, "first_name", None) or "").strip()
                    if (s_abs and (s_abs == did_abs or (s_core and s_core == did_core))) or (uname and raw_chat.lstrip("@").lower() == uname.lower()):
                        if title:
                            channel_name = title
                        if did_str.lstrip("-").isdigit():
                            for pv in peer_candidates(did_str):
                                if pv not in peer_cands:
                                    peer_cands.insert(0, pv)
                            resolved_chat = str(peer_cands[0])
                        break
            except Exception as e:
                if is_kicked_error(e):
                    mark_account_kicked(acc_key, str(e)[:80])

        if is_acc_ready(acc_key) and hasattr(c, "get_messages"):
            for peer in peer_cands:
                try:
                    res = await maybe_await(c.get_messages(peer, ids=int(msg_id)), timeout=8)
                    if res is not None:
                        item = res[0] if isinstance(res, (list, tuple)) and len(res) > 0 else res
                        found_text = extract_msg_text(item)
                        resolved_chat = str(peer)
                        if found_text:
                            break
                except Exception as e:
                    if is_kicked_error(e):
                        mark_account_kicked(acc_key, str(e)[:80])
                        break
                    continue

    return {
        "ok": True,
        "chat_id": resolved_chat,
        "channel_name": channel_name or resolved_chat,
        "msg_id": int(msg_id),
        "link": clean_link,
        "source_label": f"پیام #{msg_id} از «{channel_name or resolved_chat}» پیدا شد" if found_text else f"پیام #{msg_id} در «{channel_name or resolved_chat}» (متن را بررسی و تایید کنید)",
        "text": found_text,
    }


async def execute_job_step(job, raw_target, text_payload):
    acc_key = job.get("acc_key") or ""
    if not acc_key:
        raise RuntimeError("اکانت تسک مشخص نیست")
    lock = get_send_lock(acc_key)

    async with lock:
        acc_obj = next((a for a in accounts if a.get("key") == acc_key), None)
        if not acc_obj or not acc_obj.get("session") or acc_obj.get("kicked"):
            raise RuntimeError("نشست اکانت باطل شده؛ دوباره کد بگیرید")
        c = get_acc_client(acc_key)
        if not is_acc_ready(acc_key) or c is None:
            await connect_single_account(acc_obj)
            c = get_acc_client(acc_key)
        if not is_acc_ready(acc_key) or c is None:
            raise RuntimeError("اتصال مجدد در حال انجام است")

        mode = "forward" if job.get("mode") == "forward" else "spam"
        dst_cands = peer_candidates(raw_target)
        if not dst_cands:
            raise ValueError("مقصد نامعتبر است")
        dst_p = dst_cands[0]

        if mode == "forward":
            src_cands = peer_candidates(job.get("source_chat")) if job.get("source_chat") else []
            msg_id = int(job.get("msg_id") or 0)
            last_err = None
            if src_cands and msg_id > 0:
                src_p = src_cands[0]
                for fn_name in ("forward_messages", "forward_message"):
                    fn = getattr(c, fn_name, None)
                    if not callable(fn):
                        continue
                    for call_fn in (
                        lambda: fn(dst_p, msg_id, from_peer=src_p),
                        lambda: fn(dst_p, [msg_id], from_peer=src_p),
                    ):
                        try:
                            await maybe_await(call_fn(), timeout=10)
                            add_job_log(job, f"FWD OK -> {clean_target(raw_target)} (#{msg_id})")
                            return
                        except TypeError:
                            continue
                        except Exception as e:
                            last_err = e
                            if is_kicked_error(e):
                                raise
            if str(text_payload or "").strip():
                try:
                    await maybe_await(c.send_message(dst_p, str(text_payload)), timeout=10)
                    add_job_log(job, f"FWD OK -> {clean_target(raw_target)} (#{msg_id})")
                    return
                except Exception as e:
                    last_err = e
                    if is_kicked_error(e):
                        raise
            raise last_err or RuntimeError("فوروارد انجام نشد")

        if not str(text_payload or "").strip():
            raise ValueError("متن پیام خالی است")
        await maybe_await(c.send_message(dst_p, str(text_payload)), timeout=10)
        add_job_log(job, f"SEND OK -> {clean_target(raw_target)}")


async def run_job_worker(job):
    next_due = time.monotonic()

    while job in jobs:
        if is_job_expired(job):
            job["running"] = False
            job["remaining_count"] = 0
            job["heal_state"] = "expired (1 month)"
            add_job_log(job, "EXPIRED -> مهلت 1 ماهه تسک به پایان رسید")
            save_jobs(force=True)
            break

        if not job.get("running"):
            next_due = time.monotonic()
            await asyncio.sleep(0.15)
            continue

        acc_key = job.get("acc_key") or ""
        acc_obj = next((a for a in accounts if a.get("key") == acc_key), None)
        if not acc_obj or not acc_obj.get("session") or acc_obj.get("kicked"):
            job["running"] = False
            job["heal_state"] = "paused (re-login needed)"
            job["last_error"] = "نشست باطل شد؛ دوباره کد بگیرید"
            save_jobs(force=True)
            continue

        delay_sec = parse_delay_seconds(job.get("delay_sec"), job.get("speed_ms"))
        job["delay_sec"] = delay_sec
        job["speed_ms"] = int(round(delay_sec * 1000))

        max_c = max(0, int(job.get("max_count") or 0))
        ok_c = max(0, int(job.get("ok") or 0))
        if max_c > 0 and ok_c >= max_c:
            job["running"] = False
            job["remaining_count"] = 0
            job["heal_state"] = "completed"
            save_jobs(force=True)
            continue

        now_m = time.monotonic()
        if now_m < next_due:
            await asyncio.sleep(min(0.15, next_due - now_m))
            continue

        if not is_acc_ready(acc_key):
            await connect_single_account(acc_obj)
            if not is_acc_ready(acc_key):
                if acc_obj.get("kicked") or not acc_obj.get("session"):
                    job["running"] = False
                    job["heal_state"] = "paused (re-login needed)"
                    job["last_error"] = "نشست باطل شد؛ دوباره کد بگیرید"
                    save_jobs(force=True)
                else:
                    job["heal_state"] = "reconnecting"
                    job["last_error"] = "در حال اتصال مجدد..."
                    next_due = time.monotonic() + max(2.0, delay_sec)
                continue

        targets = dedup_targets(job.get("targets") or [])
        if not targets:
            job["running"] = False
            save_jobs(force=True)
            continue

        try:
            idx = max(0, int(job.get("t_idx") or 0)) % len(targets)
            target = targets[idx]
        except Exception:
            idx = 0
            target = targets[0]

        chosen_text = pick_next_job_text(job)

        try:
            await execute_job_step(job, target, chosen_text)
            ok_c = int(job.get("ok") or 0) + 1
            rem_c = max(0, max_c - ok_c) if max_c > 0 else 0
            job["ok"] = ok_c
            job["remaining_count"] = rem_c
            job["t_idx"] = (idx + 1) % len(targets)
            job["last_error"] = ""
            job["heal_state"] = f"هر {delay_sec:g} ثانیه (تا 1 ماه)" + (f" | باقی‌مانده: {rem_c}" if max_c > 0 else "")
            next_due = time.monotonic() + delay_sec

            if max_c > 0 and ok_c >= max_c:
                job["running"] = False
                job["remaining_count"] = 0
                job["heal_state"] = "completed"
                add_job_log(job, f"DONE -> به 0 رسید ({max_c} ارسال)")
                save_jobs(force=True)
            else:
                save_jobs(force=False)
        except Exception as e:
            err_txt = (str(e) or type(e).__name__).strip()
            if is_kicked_error(err_txt):
                mark_account_kicked(acc_key, err_txt[:80])
                continue
            if "list index out of range" in err_txt.lower():
                if acc_obj and acc_obj.get("session") and not acc_obj.get("kicked"):
                    await connect_single_account(acc_obj, force_new=True)
            job["fail"] = int(job.get("fail") or 0) + 1
            job["last_error"] = err_txt[:90]
            job["t_idx"] = (idx + 1) % len(targets)
            cooldown = max(4.0, delay_sec * 2.0) if is_rate_limit_error(err_txt) else delay_sec
            next_due = time.monotonic() + cooldown
            add_job_log(job, f"RETRY ({cooldown:g}s) -> {err_txt[:70]}")
            save_jobs(force=False)


def _keepalive_ping_once():
    global _last_ping_at
    now_m = time.monotonic()
    if _last_ping_at > 0 and (now_m - _last_ping_at) < (KEEPALIVE_INTERVAL_SEC - 10):
        return
    _last_ping_at = now_m
    target_url = (os.environ.get("RENDER_EXTERNAL_URL") or SERVER_URL).strip().rstrip("/")
    if not target_url:
        return
    try:
        req = Request(f"{target_url}/health", headers={"User-Agent": "FonexServer/1.0"})
        with urlopen(req, timeout=8) as resp:
            _ = resp.read(32)
    except Exception:
        pass


async def supervisor():
    active_tasks = {}
    tick = 0
    try:
        await ensure_accounts_connected(force_health=False)
    except Exception:
        pass

    while True:
        try:
            for j in list(jobs):
                if j.get("running") and is_job_expired(j):
                    j["running"] = False
                    j["remaining_count"] = 0
                    j["heal_state"] = "expired (1 month)"
                    add_job_log(j, "EXPIRED -> مهلت 1 ماهه تسک به پایان رسید")
                    save_jobs(force=True)

            current_ids = {j["id"] for j in jobs}
            for jid in list(active_tasks.keys()):
                if jid not in current_ids or active_tasks[jid].done():
                    active_tasks.pop(jid, None)
            for j in list(jobs):
                if j["id"] not in active_tasks:
                    active_tasks[j["id"]] = asyncio.create_task(run_job_worker(j))

            tick += 1
            if tick % 160 == 0:
                await ensure_accounts_connected(force_health=True)
            if tick % 240 == 0:
                save_sessions()
                save_jobs(force=True)
            if tick % 1200 == 0:
                await asyncio.to_thread(_keepalive_ping_once)
        except Exception as ex:
            push_server_log("ERR", f"supervisor: {ex}")
        await asyncio.sleep(0.25)


def start_bot_thread():
    global bot_loop
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    bot_loop = loop
    push_server_log("SYS", f"{DEVICE_NAME} آماده شد (سقف اجرا: 1 ماه) | {SERVER_URL}")
    while True:
        try:
            loop.run_until_complete(supervisor())
        except Exception as ex:
            push_server_log("ERR", f"ریست حلقه: {ex}")
            time.sleep(0.5)


@app.route("/")
@app.route("/health")
def health():
    uptime_sec = int(time.monotonic() - _started_at)
    return jsonify({
        "ok": True,
        "device": DEVICE_NAME,
        "engine": "Flask+splusthon",
        "uptime_sec": uptime_sec,
        "accounts": len(accounts),
        "jobs": len(jobs),
    }), 200


@app.route("/api/send_phone")
def api_send_phone():
    phone = (request.args.get("phone") or "").strip()
    if not phone:
        return jsonify({"ok": False, "msg": "شماره تلفن را وارد کنید."})
    res = run_async(do_send_code(phone), timeout=18)
    if not isinstance(res, dict):
        res = {"ok": False, "msg": "پاسخ نامعتبر از سرور"}
    return jsonify({**res, "auth_msg": state["auth_msg"], "active_acc_key": active_acc_key, "event_seq": event_seq})


@app.route("/api/verify_code")
def api_verify_code():
    code = (request.args.get("code") or "").strip()
    if not code:
        return jsonify({"ok": False, "msg": "کد تایید را وارد کنید."})
    res = run_async(do_verify_code(code), timeout=18)
    if not isinstance(res, dict):
        res = {"ok": False, "msg": "پاسخ نامعتبر از سرور"}
    return jsonify({**res, "auth_msg": state["auth_msg"], "active_acc_key": active_acc_key, "event_seq": event_seq})


@app.route("/api/switch_account")
def api_switch_account():
    global active_acc_key
    key = norm_acc_key(request.args.get("key") or "")
    for a in accounts:
        if a.get("key") == key and a.get("session"):
            active_acc_key = key
            state["phone"] = a.get("phone", "")
            state["kicked_out"] = bool(a.get("kicked"))
            state["soroush_connected"] = is_acc_ready(key)
            state["auth_msg"] = f"اکانت فعال: {a.get('name') or a.get('phone')}"
            push_server_log("ACC", f"سوییچ به اکانت {a.get('name') or a.get('phone')}")
            save_sessions()
            if not is_acc_ready(key) and not a.get("kicked"):
                schedule_bg(connect_single_account(a))
            if not groups_by_acc.get(key):
                schedule_bg(refresh_groups(key))
            return jsonify({"ok": True, "active_acc_key": active_acc_key, "groups": groups_by_acc.get(key, []), "event_seq": event_seq})
    return jsonify({"ok": False, "msg": "اکانت پیدا نشد."})


@app.route("/api/del_account")
def api_del_account():
    global active_acc_key
    raw_key = norm_acc_key(request.args.get("key") or "")
    idx = int(request.args.get("index", -1))

    target_acc = None
    if raw_key:
        target_acc = next((a for a in accounts if a.get("key") == raw_key), None)
    if target_acc is None and 0 <= idx < len(accounts):
        target_acc = accounts[idx]

    if target_acc:
        rkey = target_acc["key"]
        rlabel = target_acc.get("name") or target_acc.get("phone") or rkey
        res = run_async(purge_account_completely(rkey), timeout=10)
        if isinstance(res, dict) and res.get("ok") is False:
            accounts[:] = [a for a in accounts if a.get("key") != rkey]
            groups_by_acc.pop(rkey, None)
            _atomic_write_json(GROUPS_CACHE_FILE, groups_by_acc)
            jobs[:] = [j for j in jobs if j.get("acc_key") != rkey]
            save_jobs(force=True)
            save_sessions()
        push_server_log("ACC", f"اکانت {rlabel} به‌طور کامل حذف شد")

    valid_accs = [a for a in accounts if a.get("session")]
    if active_acc_key not in {a.get("key") for a in valid_accs}:
        active_acc_key = valid_accs[0]["key"] if valid_accs else ""
        save_sessions()

    if active_acc_key:
        cur = next((a for a in valid_accs if a.get("key") == active_acc_key), None)
        state["phone"] = cur.get("phone", "") if cur else ""
        state["soroush_connected"] = is_acc_ready(active_acc_key)
        state["kicked_out"] = bool(cur.get("kicked")) if cur else False
        state["auth_msg"] = f"اکانت فعال: {cur.get('name') or cur.get('phone')}" if cur else "آماده ورود شماره سروش"
    else:
        state["phone"] = ""
        state["soroush_connected"] = False
        state["kicked_out"] = False
        state["auth_msg"] = "همه اکانت‌ها حذف شدند؛ شماره جدید وارد کنید."

    return jsonify({
        "ok": True,
        "active_acc_key": active_acc_key,
        "auth_msg": state["auth_msg"],
        "event_seq": event_seq,
    })


@app.route("/api/groups")
def api_groups():
    acc_key = resolve_acc_key(request.args.get("acc_key") or "")
    kind = (request.args.get("kind") or "all").strip().lower()
    if kind not in ("all", "group", "private"):
        kind = "all"
    if not acc_key:
        return jsonify([])
    res = run_async(refresh_groups(acc_key, force_alive=True, kind=kind), timeout=14)
    if isinstance(res, list):
        return jsonify(res)
    cached = groups_by_acc.get(acc_key, [])
    return jsonify([x for x in cached if kind == "all" or x.get("kind") == kind])


@app.route("/api/fetch_msg")
def api_fetch_msg():
    link = (request.args.get("link") or "").strip()
    acc_key = resolve_acc_key(request.args.get("acc_key") or "")
    if not link:
        return jsonify({"ok": False, "msg": "لینک پیام را وارد کنید."})
    res = run_async(lookup_message_in_account(acc_key, link), timeout=14)
    if isinstance(res, dict) and res.get("ok"):
        return jsonify(res)
    raw_chat, msg_id, clean_link = parse_splus_link(link)
    return jsonify({
        "ok": True,
        "chat_id": clean_target(raw_chat),
        "channel_name": clean_target(raw_chat),
        "msg_id": msg_id,
        "link": clean_link,
        "source_label": f"پیام #{msg_id} از {clean_target(raw_chat)}",
        "text": "",
    })


@app.route("/api/add_job")
def api_add_job():
    global job_seq
    acc_key = resolve_acc_key(request.args.get("acc_key") or "")
    if not acc_key:
        return jsonify({"ok": False, "msg": "ابتدا یک اکانت متصل کنید."})
    if not is_acc_ready(acc_key):
        acc_obj = next((a for a in accounts if a.get("key") == acc_key), None)
        if acc_obj and acc_obj.get("session") and not acc_obj.get("kicked"):
            run_async(connect_single_account(acc_obj), timeout=12)
        if not is_acc_ready(acc_key):
            return jsonify({"ok": False, "msg": "اکانت انتخاب‌شده متصل نیست؛ شماره را وارد و کد تایید بگیرید."})

    mode = "forward" if (request.args.get("mode") or "spam").strip().lower() == "forward" else "spam"

    texts = parse_multi_texts(request.args.get("texts") or request.args.get("payload") or "")
    payload = texts[0] if texts else (request.args.get("payload") or "")
    raw_link = (request.args.get("link") or "").strip()
    raw_targets = (request.args.get("targets") or "").strip()

    parsed_chat, parsed_msg_id = ("", 0)
    if raw_link:
        parsed_chat, parsed_msg_id, _ = parse_splus_link(raw_link)

    msg_id = int(request.args.get("msg_id") or parsed_msg_id or 0)
    src_chat = clean_target(request.args.get("source_chat") or parsed_chat or "")
    targets = dedup_targets(re.split(r"[,\n]+", raw_targets))

    if not targets:
        return jsonify({"ok": False, "msg": "مقصد را وارد کنید."})
    if mode == "spam" and not payload.strip():
        return jsonify({"ok": False, "msg": "متن پیام خالی است."})
    if mode == "forward" and not payload.strip() and msg_id <= 0:
        return jsonify({"ok": False, "msg": "ابتدا لینک پیام را پیدا و تایید کنید."})

    job_seq += 1
    delay_sec = parse_delay_seconds(request.args.get("delay_sec"), request.args.get("speed_ms"))
    max_c = max(0, int(request.args.get("max_count") or 0))
    now_wall = time.time()

    job = {
        "id": str(job_seq),
        "acc_key": acc_key,
        "acc_label": get_acc_label(acc_key),
        "mode": mode,
        "source_chat": src_chat,
        "msg_id": msg_id,
        "link": raw_link,
        "texts": texts if texts else ([payload] if payload else []),
        "payload": payload,
        "text_idx": 0,
        "targets": targets,
        "t_idx": 0,
        "delay_sec": delay_sec,
        "speed_ms": int(round(delay_sec * 1000)),
        "started_at_ts": now_wall,
        "expires_at_ts": now_wall + MAX_JOB_LIFETIME_SEC,
        "max_count": max_c,
        "remaining_count": max_c,
        "running": True,
        "heal_state": f"هر {delay_sec:g} ثانیه (تا 1 ماه)" + (f" | باقی‌مانده: {max_c}" if max_c > 0 else ""),
        "last_error": "",
        "ok": 0,
        "fail": 0,
        "logs": [f"[{now_str()}] start ({mode}) [{get_acc_label(acc_key)}] | {delay_sec:g}s | 1 month"],
    }
    jobs.append(job)
    save_jobs(force=True)
    push_server_log("JOB", f"تسک #{job['id']} ({mode}) روی {get_acc_label(acc_key)} | هر {delay_sec:g}s (تا 1 ماه)")
    return jsonify({"ok": True, "msg": f"تسک #{job['id']} روی سرور شروع شد (تا 1 ماه پایدار)."})


@app.route("/api/job_ctrl")
def api_job_ctrl():
    jid = (request.args.get("id") or "").strip()
    act = (request.args.get("act") or "").strip()
    for j in jobs:
        if j["id"] == jid:
            if act == "toggle":
                if not j.get("running"):
                    now_wall = time.time()
                    if is_job_expired(j):
                        j["started_at_ts"] = now_wall
                        j["expires_at_ts"] = now_wall + MAX_JOB_LIFETIME_SEC
                    max_c = max(0, int(j.get("max_count") or 0))
                    ok_c = max(0, int(j.get("ok") or 0))
                    if max_c > 0 and ok_c >= max_c:
                        j["max_count"] = ok_c + max_c
                        j["remaining_count"] = max_c
                    j_acc = j.get("acc_key") or ""
                    acc_obj = next((a for a in accounts if a.get("key") == j_acc), None)
                    if not acc_obj or not acc_obj.get("session") or acc_obj.get("kicked"):
                        j["last_error"] = "نشست باطل شده؛ ابتدا شماره را وارد و کد بگیرید"
                        break
                    if not is_acc_ready(j_acc):
                        schedule_bg(connect_single_account(acc_obj))
                j["running"] = not j.get("running", False)
                d_sec = parse_delay_seconds(j.get("delay_sec"), j.get("speed_ms"))
                rem = max(0, int(j.get("max_count") or 0) - int(j.get("ok") or 0)) if int(j.get("max_count") or 0) > 0 else 0
                j["heal_state"] = (f"هر {d_sec:g} ثانیه (تا 1 ماه)" + (f" | باقی‌مانده: {rem}" if int(j.get("max_count") or 0) > 0 else "")) if j["running"] else "paused"
                push_server_log("JOB", f"تسک #{jid}: {'فعال' if j['running'] else 'متوقف'}")
            elif act == "delete":
                jobs.remove(j)
                push_server_log("JOB", f"تسک #{jid} حذف شد")
            break
    save_jobs(force=True)
    return jsonify({"ok": True})


@app.route("/api/clear_logs")
def api_clear_logs():
    server_logs.clear()
    push_server_log("SYS", "ترمینال پاک شد")
    return jsonify({"ok": True})


@app.route("/api/state")
def api_state():
    sample_metrics()
    valid_accs = [a for a in accounts if a.get("session")]
    cur_acc = get_active_account()
    cur_key = cur_acc["key"] if cur_acc else ""
    cur_ready = is_acc_ready(cur_key) if cur_key else False
    cur_kicked = bool(cur_acc.get("kicked")) if cur_acc else False
    cur_groups = groups_by_acc.get(cur_key, []) if cur_key else []

    if cur_key and not cur_ready and not cur_kicked:
        schedule_bg(ensure_accounts_connected(force_health=False))
    if cur_key and not cur_groups and cur_ready:
        schedule_bg(refresh_groups(cur_key, force_alive=False))

    acc_out = [
        {
            "key": a["key"],
            "name": a["name"],
            "phone": a["phone"],
            "connected": is_acc_ready(a["key"]),
            "kicked": bool(a.get("kicked")),
            "active": a["key"] == cur_key,
        }
        for a in valid_accs
    ]

    jobs_out = []
    for j in jobs:
        item = dict(j)
        max_c = max(0, int(item.get("max_count") or 0))
        ok_c = max(0, int(item.get("ok") or 0))
        d_sec = parse_delay_seconds(item.get("delay_sec"), item.get("speed_ms"))
        item["delay_sec"] = d_sec
        item["remaining_count"] = max(0, max_c - ok_c) if max_c > 0 else 0
        jobs_out.append(item)

    return jsonify({
        "ping": state["ping"],
        "cpu": state["cpu"],
        "ram": state["ram"],
        "soroush_connected": cur_ready,
        "kicked_out": cur_kicked,
        "auth_msg": state["auth_msg"],
        "event_seq": event_seq,
        "event_notice": state["event_notice"],
        "active_acc_key": cur_key,
        "accounts": acc_out,
        "groups": cur_groups,
        "jobs": jobs_out,
        "server_logs": list(server_logs),
    })


accounts[:] = load_sessions()
g_cache = _read_json(GROUPS_CACHE_FILE, {})
if isinstance(g_cache, dict):
    valid_keys = {a["key"] for a in accounts}
    groups_by_acc.update({k: v for k, v in g_cache.items() if k in valid_keys})
jobs[:] = load_jobs()
if psutil:
    try:
        psutil.cpu_percent(interval=None)
    except Exception:
        pass
push_server_log("SYS", f"{DEVICE_NAME} آماده | اکانت: {len(accounts)} | تسک: {len(jobs)}")

Thread(target=start_bot_thread, daemon=True).start()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT, threaded=True)
