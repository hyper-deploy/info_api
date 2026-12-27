import os
import json
import re
import secrets
from datetime import datetime, timezone, timedelta
from pathlib import Path

import requests
from flask import Flask, request, jsonify

# ============ CONFIG ============
ADMIN_SECRET = os.environ.get("ADMIN_SECRET", "admin555").strip()
UPSTREAM_KEY = os.environ.get("UPSTREAM_KEY", "ADITYA-LIFE-USER-BKEN8YL7").strip()
UPSTREAM_BASE = "https://dataleaker.vercel.app/api/number"
PORT = int(os.environ.get("PORT", 5000))
DATA_FILE = Path("data.json")

JSONBIN_ID = os.environ.get("JSONBIN_ID", "").strip()
JSONBIN_KEY = os.environ.get("JSONBIN_KEY", "").strip()

# Hardcoded BOOTSTRAP keys — always permanent, never shown in admin list
BOOTSTRAP_KEYS = {
    "prime07-default",
    "db9e4dfe95c868b814981b845ac543fe",
    "ad63c7a10327e5001fb03e6dfbbdf463",
    "765652387affd3ea9a4406b2624b72ad",
    "4b4e8f1721315727826538fd333e1e85",
    "7fc1e2f50dc330c8182ffd89dbbf81c5",
}

# ============ SANITIZER ============
_LINK_KEYWORDS = (
    "link", "url", "uri", "href", "website", "site", "domain",
    "telegram", "channel", "group", "whatsapp", "wa.me", "t.me",
    "instagram", "insta", "facebook", "fb", "youtube", "yt", "twitter",
    "contact", "support", "join", "subscribe", "follow",
    "owner", "author", "creator", "credit", "powered",
    "source", "api_by", "brand", "company",
)
_URL_RE = re.compile(r"(https?://|www\.|t\.me/|wa\.me/|telegram\.me/)", re.I)

def sanitize_response(obj):
    if isinstance(obj, dict):
        clean = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if any(kw in kl for kw in _LINK_KEYWORDS):
                continue
            if isinstance(v, str) and _URL_RE.search(v):
                continue
            clean[k] = sanitize_response(v)
        return clean
    if isinstance(obj, list):
        return [sanitize_response(x) for x in obj]
    return obj

# ============ HELPERS ============
def today_ist():
    return datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d")

def jsonbin_enabled():
    return bool(JSONBIN_ID and JSONBIN_KEY)

def load_data():
    if jsonbin_enabled():
        try:
            r = requests.get(
                f"https://api.jsonbin.io/v3/b/{JSONBIN_ID}/latest",
                headers={"X-Master-Key": JSONBIN_KEY},
                timeout=10,
            )
            if r.status_code == 200:
                rec = r.json().get("record")
                if isinstance(rec, dict):
                    rec.setdefault("upstreamKey", UPSTREAM_KEY)
                    rec.setdefault("userKeys", [])
                    return rec
        except Exception as e:
            print("JSONBin load error:", e)

    if DATA_FILE.exists():
        try:
            d = json.loads(DATA_FILE.read_text())
            d.setdefault("upstreamKey", UPSTREAM_KEY)
            d.setdefault("userKeys", [])
            return d
        except Exception:
            pass

    return {"upstreamKey": UPSTREAM_KEY, "userKeys": []}

def save_data(data):
    status = {"file": False, "cloud": False, "error": None}
    try:
        DATA_FILE.write_text(json.dumps(data, indent=2))
        status["file"] = True
    except Exception as e:
        status["error"] = f"file: {e}"

    if jsonbin_enabled():
        try:
            r = requests.put(
                f"https://api.jsonbin.io/v3/b/{JSONBIN_ID}",
                headers={
                    "X-Master-Key": JSONBIN_KEY,
                    "Content-Type": "application/json",
                },
                json=data,
                timeout=10,
            )
            status["cloud"] = (r.status_code == 200)
        except Exception as e:
            status["error"] = (status["error"] or "") + f" cloud: {e}"

    return status

def is_admin():
    s = request.headers.get("x-admin-secret") or request.args.get("secret") or ""
    return s.strip() == ADMIN_SECRET

def parse_expiry_to_iso(exp_str):
    """YYYY-MM-DD → সেই দিনের শেষ (23:59:59 IST) → UTC ISO"""
    if not exp_str:
        return None
    try:
        d = datetime.fromisoformat(exp_str)
        ist = timezone(timedelta(hours=5, minutes=30))
        d = d.replace(hour=23, minute=59, second=59, tzinfo=ist)
        return d.astimezone(timezone.utc).isoformat()
    except Exception:
        return None

def build_key_info(uk, is_bootstrap=False):
    initial = int(uk.get("initialCredit") or 0)
    credit = int(uk.get("credit") or 0)
    has_expiry = bool(uk.get("expiresAt")) and not is_bootstrap

    expired = False
    expires_in_days = None
    expires_in_hours = None
    if has_expiry:
        try:
            exp = datetime.fromisoformat(uk["expiresAt"]).replace(tzinfo=timezone.utc)
            diff = exp - datetime.now(timezone.utc)
            if diff.total_seconds() <= 0:
                expired = True
                expires_in_days = 0
                expires_in_hours = 0
            else:
                expires_in_days = diff.days
                expires_in_hours = int(diff.total_seconds() // 3600)
        except Exception:
            pass

    unlimited_credit = (initial == 0) or is_bootstrap
    permanent = unlimited_credit and not has_expiry

    if expired:
        status = "EXPIRED"
    elif permanent:
        status = "PERMANENT"
    elif unlimited_credit and has_expiry:
        status = "UNLIMITED"
    elif credit <= 0:
        status = "EXHAUSTED"
    else:
        status = "ACTIVE"

    return {
        "status": status,
        "permanent": permanent,
        "bootstrap": is_bootstrap,
        "unlimited_credit": unlimited_credit,
        "has_expiry": has_expiry,
        "credit_remaining": None if unlimited_credit else credit,
        "credit_limit_per_day": None if unlimited_credit else initial,
        "credit_used_today": None if unlimited_credit else max(initial - credit, 0),
        "expires_at": uk.get("expiresAt") if not is_bootstrap else None,
        "expires_in_days": expires_in_days,
        "expires_in_hours": expires_in_hours,
        "expired": expired,
        "resets_daily_at": None if unlimited_credit else "00:00 IST",
        "today_ist": today_ist(),
    }

# ============ APP ============
app = Flask(__name__)

# ---------- PUBLIC API ----------
@app.route("/api/number")
def api_number():
    user_key = (request.args.get("key") or "").strip()
    number = (request.args.get("number") or "").strip()

    if not number:
        return jsonify({"error": "Missing number parameter"}), 400

    data = load_data()
    upstream = (data.get("upstreamKey") or UPSTREAM_KEY).strip()

    uk = None
    is_bootstrap = False

    if user_key:
        if user_key in BOOTSTRAP_KEYS:
            # Always permanent, no checks
            is_bootstrap = True
            uk = {"key": user_key, "credit": 0, "initialCredit": 0,
                  "expiresAt": None, "lastResetDate": today_ist()}
        else:
            uk = next((k for k in data["userKeys"] if k["key"] == user_key), None)
            if not uk:
                return jsonify({
                    "error": "Invalid API key",
                    "key_info": {"status": "INVALID"}
                }), 403

            # ===== 🔥 THE REAL FIX: check expiry first =====
            if uk.get("expiresAt"):
                try:
                    exp = datetime.fromisoformat(uk["expiresAt"]).replace(tzinfo=timezone.utc)
                    if datetime.now(timezone.utc) > exp:
                        return jsonify({
                            "error": f"API key expired on {uk['expiresAt'][:10]}",
                            "code": "EXPIRED",
                            "key_info": build_key_info(uk)
                        }), 403
                except Exception:
                    pass

            # ===== 🔥 THE REAL FIX: use initialCredit (not credit!) =====
            initial = int(uk.get("initialCredit") or 0)
            if initial > 0:
                today = today_ist()
                # daily reset if new day
                if uk.get("lastResetDate") != today:
                    uk["credit"] = initial
                    uk["lastResetDate"] = today
                    save_data(data)

                # check exhausted
                if int(uk.get("credit") or 0) <= 0:
                    return jsonify({
                        "error": f"Daily credit limit ({initial}) exceeded. Resets at 00:00 IST.",
                        "code": "CREDIT_EXHAUSTED",
                        "key_info": build_key_info(uk)
                    }), 429

    # Call upstream
    try:
        r = requests.get(
            UPSTREAM_BASE,
            params={"key": upstream, "number": number},
            timeout=30,
        )
        result = r.json()
    except Exception as e:
        return jsonify({"error": f"Upstream error: {e}"}), 500

    result = sanitize_response(result)

    if isinstance(result, dict):
        result["developer"] = "prime_07"
    else:
        result = {"developer": "prime_07", "data": result}

    # Decrement credit (only if non-bootstrap AND has daily limit)
    if uk and not is_bootstrap:
        initial = int(uk.get("initialCredit") or 0)
        if initial > 0:
            uk["credit"] = max(0, int(uk.get("credit") or 0) - 1)
            st = save_data(data)
            if not (st["cloud"] or st["file"]):
                result["warning"] = "Failed to save credit change"

    result["key_info"] = build_key_info(uk, is_bootstrap) if uk else {"status": "NO_KEY"}

    return jsonify(result)

# ---------- ADMIN AUTH ----------
@app.route("/admin/verify", methods=["POST"])
def admin_verify():
    if not is_admin():
        return jsonify({"ok": False, "error": "Wrong password"}), 401
    return jsonify({"ok": True})

# ---------- ADMIN: CONFIG ----------
@app.route("/admin/config", methods=["GET", "POST"])
def admin_config():
    if not is_admin():
        return jsonify({"error": "Unauthorized"}), 401

    data = load_data()
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        if body.get("upstreamKey"):
            data["upstreamKey"] = body["upstreamKey"].strip()
            save_data(data)

    uk = data.get("upstreamKey", "")
    masked = (uk[:10] + "..." + uk[-4:]) if len(uk) > 16 else uk
    return jsonify({
        "upstreamKeySet": bool(uk),
        "upstreamKeyMasked": masked,
        "userKeysCount": len(data["userKeys"]),
        "persistent": jsonbin_enabled(),
        "bootstrap_count": len(BOOTSTRAP_KEYS),
    })

# ---------- ADMIN: KEYS ----------
@app.route("/admin/keys", methods=["GET"])
def admin_list_keys():
    if not is_admin():
        return jsonify({"error": "Unauthorized"}), 401
    data = load_data()
    result = []
    for k in data["userKeys"]:
        info = build_key_info(k)
        result.append({
            "key": k["key"],
            "credit": k.get("credit", 0),
            "initialCredit": k.get("initialCredit", 0),
            "lastResetDate": k.get("lastResetDate"),
            "expiresAt": k.get("expiresAt"),
            "createdAt": k.get("createdAt"),
            "info": info,
        })
    return jsonify(result)

@app.route("/admin/keys", methods=["POST"])
def admin_create_key():
    if not is_admin():
        return jsonify({"error": "Unauthorized"}), 401
    body = request.get_json(silent=True) or {}
    credit = int(body.get("credit", 0) or 0)
    exp = parse_expiry_to_iso(body.get("expiresAt"))

    uk = {
        "key": secrets.token_hex(16),
        "credit": credit,
        "initialCredit": credit,
        "lastResetDate": today_ist(),
        "expiresAt": exp,
        "createdAt": datetime.now(timezone.utc).isoformat(),
    }
    data = load_data()
    data["userKeys"].append(uk)
    st = save_data(data)
    return jsonify({"key_obj": uk, "save_status": st})

@app.route("/admin/keys/<key>", methods=["PATCH"])
def admin_edit_key(key):
    if not is_admin():
        return jsonify({"error": "Unauthorized"}), 401
    body = request.get_json(silent=True) or {}
    data = load_data()
    uk = next((k for k in data["userKeys"] if k["key"] == key), None)
    if not uk:
        return jsonify({"error": "Key not found"}), 404

    if "credit" in body:
        c = int(body["credit"] or 0)
        uk["initialCredit"] = c
        uk["credit"] = c
        uk["lastResetDate"] = today_ist()
    if "expiresAt" in body:
        uk["expiresAt"] = parse_expiry_to_iso(body["expiresAt"]) if body["expiresAt"] else None

    st = save_data(data)
    return jsonify({"key_obj": uk, "save_status": st})

@app.route("/admin/keys/<key>", methods=["DELETE"])
def admin_delete_key(key):
    if not is_admin():
        return jsonify({"error": "Unauthorized"}), 401
    data = load_data()
    data["userKeys"] = [k for k in data["userKeys"] if k["key"] != key]
    save_data(data)
    return jsonify({"deleted": True})

@app.route("/healthz")
def healthz():
    return "OK"

# ---------- ADMIN PANEL HTML (CLEAN UI) ----------
ADMIN_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>prime_07 Admin</title>
<style>
  *{box-sizing:border-box;margin:0;padding:0}
  body{
    font-family:-apple-system,system-ui,'Segoe UI',Roboto,sans-serif;
    background:#0f172a;color:#e2e8f0;
    padding:20px;min-height:100vh;font-size:14px;line-height:1.5;
  }
  .wrap{max-width:850px;margin:0 auto}
  h1{font-size:22px;color:#f1f5f9;margin-bottom:2px}
  h2{font-size:16px;color:#cbd5e1;margin-bottom:12px}
  h3{font-size:14px;color:#cbd5e1;margin-bottom:10px}
  .muted{color:#94a3b8;font-size:12px}

  .card{
    background:#1e293b;border:1px solid #334155;
    border-radius:10px;padding:18px;margin-bottom:14px;
  }

  .field{margin-bottom:12px}
  .field label{
    display:block;color:#94a3b8;font-size:11px;
    text-transform:uppercase;letter-spacing:0.5px;
    font-weight:600;margin-bottom:5px;
  }
  input{
    background:#0f172a;border:1px solid #475569;color:#e2e8f0;
    padding:10px 12px;border-radius:6px;font-size:14px;
    width:100%;font-family:inherit;
  }
  input:focus{border-color:#38bdf8;outline:none;box-shadow:0 0 0 2px rgba(56,189,248,0.2)}
  input::placeholder{color:#64748b}

  button{
    background:#22c55e;color:#052e16;border:none;
    padding:9px 16px;border-radius:6px;font-size:13px;font-weight:600;
    cursor:pointer;transition:all 0.15s;font-family:inherit;
    margin-right:6px;margin-top:6px;
  }
  button:hover{background:#16a34a}
  button.secondary{background:#334155;color:#e2e8f0}
  button.secondary:hover{background:#475569}
  button.danger{background:#ef4444;color:white}
  button.danger:hover{background:#dc2626}
  button.small{padding:5px 10px;font-size:11px;margin:0 4px 0 0}
  button.blue{background:#3b82f6;color:white}
  button.blue:hover{background:#2563eb}

  .grid-2{display:grid;grid-template-columns:1fr 1fr;gap:12px}
  @media(max-width:600px){.grid-2{grid-template-columns:1fr}}

  .badge{
    display:inline-block;padding:2px 8px;border-radius:10px;
    font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:0.3px;
  }
  .badge.green{background:#22c55e;color:#052e16}
  .badge.blue{background:#3b82f6;color:white}
  .badge.red{background:#ef4444;color:white}
  .badge.yellow{background:#eab308;color:#422006}
  .badge.purple{background:#a855f7;color:white}
  .badge.gray{background:#64748b;color:white}

  .key-card{
    background:#0f172a;border:1px solid #334155;
    border-radius:8px;padding:14px;margin-bottom:10px;
  }
  .key-card .key-text{
    font-family:'Courier New',monospace;color:#38bdf8;
    font-size:13px;word-break:break-all;font-weight:600;
  }
  .key-row{
    display:flex;justify-content:space-between;
    align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:8px;
  }
  .info-grid{
    display:grid;grid-template-columns:auto 1fr;gap:4px 12px;
    font-size:13px;margin-top:8px;
  }
  .info-grid .lbl{color:#94a3b8;font-size:12px}
  .info-grid .val{color:#e2e8f0;font-weight:600}

  .alert{padding:12px 14px;border-radius:6px;margin-bottom:12px;font-size:13px;line-height:1.5}
  .alert.warning{background:#78350f;color:#fef3c7;border:1px solid #f59e0b}
  .alert.success{background:#14532d;color:#dcfce7;border:1px solid #22c55e}
  .alert.error{background:#7f1d1d;color:#fee2e2;border:1px solid #ef4444}
  .alert.info{background:#1e3a8a;color:#dbeafe;border:1px solid #3b82f6}

  pre{
    background:#0f172a;border:1px solid #334155;border-radius:6px;
    padding:12px;font-size:12px;overflow-x:auto;
    white-space:pre-wrap;word-break:break-all;margin-top:10px;
    font-family:'Courier New',monospace;color:#e2e8f0;
  }
  code{
    background:#0f172a;padding:2px 6px;border-radius:4px;
    color:#38bdf8;font-size:12px;font-family:'Courier New',monospace;
  }
  .hidden{display:none !important}

  .login-screen{
    display:flex;align-items:center;justify-content:center;
    min-height:90vh;
  }
  .login-box{
    max-width:380px;width:100%;background:#1e293b;
    border:1px solid #334155;border-radius:12px;padding:32px;
    box-shadow:0 20px 60px rgba(0,0,0,0.4);
  }
  .login-box h2{font-size:20px;color:#f1f5f9;margin-bottom:6px}
  .login-box .muted{margin-bottom:20px}
  .login-box input{margin-bottom:12px}
  .login-box button{width:100%;margin:0;padding:11px}

  .top-bar{
    display:flex;justify-content:space-between;
    align-items:center;margin-bottom:16px;
  }
  .warning-big{
    background:#7f1d1d;color:#fee2e2;border:1px solid #ef4444;
    padding:14px;border-radius:8px;margin-bottom:14px;font-size:13px;
  }
  hr{border:none;border-top:1px solid #334155;margin:14px 0}
</style>
</head>
<body>

<!-- LOGIN -->
<div id="loginBox" class="login-screen">
  <div class="login-box">
    <h2>🔐 Admin Login</h2>
    <div class="muted">পাসওয়ার্ড দিন: <code>admin555</code></div>
    <input id="loginPwd" type="password" placeholder="Password"
           autocomplete="new-password" onfocus="this.value=''"
           onkeydown="if(event.key==='Enter')doLogin()">
    <button onclick="doLogin()">🔓 Login</button>
    <div id="loginMsg" style="margin-top:12px;font-size:13px"></div>
  </div>
</div>

<!-- PANEL -->
<div id="panel" class="wrap hidden">

  <div class="top-bar">
    <div>
      <h1>prime_07 Admin</h1>
      <div class="muted" id="persistBadge">loading...</div>
    </div>
    <button class="secondary" onclick="logout()">Logout</button>
  </div>

  <div id="persistWarn" class="warning-big hidden">
    ⚠️ <b>স্থায়ী স্টোরেজ নেই!</b> Render রিস্টার্ট হলে আপনার সব key ও credit মুছে যাবে।<br>
    সমাধান: Render → Environment-এ <code>JSONBIN_ID</code> ও <code>JSONBIN_KEY</code> যোগ করুন।
  </div>

  <!-- UPSTREAM -->
  <div class="card">
    <h2>🔑 Upstream Key (dataleaker)</h2>
    <div class="muted" style="margin-bottom:10px">এই key দিয়ে আপনার সার্ভার upstream API-তে কল করবে। কাউকে দেবেন না।</div>
    <div id="upstreamStatus" style="margin-bottom:12px"></div>
    <div class="field">
      <label>নতুন Upstream Key</label>
      <input id="upstream" type="text" placeholder="ADITYA-LIFE-USER-..." autocomplete="off">
    </div>
    <button onclick="saveUpstream()">💾 Save</button>
  </div>

  <!-- CREATE -->
  <div class="card">
    <h2>➕ নতুন User Key তৈরি</h2>
    <div class="grid-2">
      <div class="field">
        <label>Credit / দিন (0 = permanent)</label>
        <input id="credit" type="number" value="0" min="0">
      </div>
      <div class="field">
        <label>Expiry তারিখ (ফাঁকা = কখনো নয়)</label>
        <input id="expires" type="date">
      </div>
    </div>
    <button onclick="createKey()">➕ Create Key</button>
    <div class="muted" style="margin-top:10px">
      • <b>Credit=0 + Expiry নেই</b> → PERMANENT (∞)<br>
      • <b>Credit=0 + Expiry আছে</b> → UNLIMITED (সময়সীমা পর্যন্ত)<br>
      • <b>Credit=N</b> → দিনে N বার, রাত ১২টা IST এ রিসেট
    </div>
  </div>

  <!-- KEYS -->
  <div class="card">
    <div class="key-row">
      <h2 style="margin:0">📋 আপনার তৈরি করা Keys</h2>
      <button class="secondary small" onclick="loadKeys()">🔄 Refresh</button>
    </div>
    <div id="keys"></div>
  </div>

  <!-- BOOTSTRAP INFO -->
  <div class="card">
    <h2>⚡ Hardcoded Bootstrap Keys</h2>
    <div class="muted" style="margin-bottom:10px">এগুলো কোডে hardcode করা, সবসময় permanent, কখনো expire হয় না। Admin Panel থেকে edit করা যায় না।</div>
    <div id="bootstrapList"></div>
  </div>

  <!-- TEST -->
  <div class="card">
    <h2>📡 API Test</h2>
    <div class="muted" style="margin-bottom:10px">নিচের বক্সে key ও number দিয়ে টেস্ট করুন। রেসপন্সে <code>key_info</code> ব্লকে সব তথ্য দেখাবে।</div>
    <div class="grid-2">
      <div class="field">
        <label>Number</label>
        <input id="testNumber" type="text" value="8527512383" autocomplete="off">
      </div>
      <div class="field">
        <label>User Key</label>
        <input id="testKey" type="text" placeholder="key..." autocomplete="off">
      </div>
    </div>
    <button class="blue" onclick="testApi()">▶ Test Call</button>
    <pre id="testResult" class="hidden"></pre>
  </div>

</div>

<script>
const $ = id => document.getElementById(id);
let secret = sessionStorage.getItem("prime07_secret") || "";
const setSecret = v => { secret = v; sessionStorage.setItem("prime07_secret", v); };

async function api(path, opts={}){
  opts.headers = Object.assign({}, opts.headers, {
    "x-admin-secret": secret,
    "Content-Type": "application/json"
  });
  const r = await fetch(path, opts);
  const t = await r.text();
  let data; try { data = JSON.parse(t); } catch { data = t; }
  return {status: r.status, data};
}

async function doLogin(){
  const pwd = $("loginPwd").value.trim();
  if (!pwd){ $("loginMsg").innerHTML = '<span style="color:#ef4444">পাসওয়ার্ড দিন</span>'; return; }
  const r = await fetch("/admin/verify", {
    method: "POST",
    headers: {"x-admin-secret": pwd, "Content-Type": "application/json"},
    body: "{}"
  });
  if (r.status === 200){
    setSecret(pwd);
    $("loginMsg").innerHTML = '<span style="color:#22c55e">✓ সফল</span>';
    setTimeout(showPanel, 300);
  } else {
    $("loginMsg").innerHTML = '<span style="color:#ef4444">✗ ভুল পাসওয়ার্ড</span>';
  }
}

function showPanel(){
  $("loginBox").classList.add("hidden");
  $("panel").classList.remove("hidden");
  loadConfig();
}

function logout(){
  setSecret("");
  $("loginPwd").value = "";
  $("loginMsg").innerHTML = "";
  $("panel").classList.add("hidden");
  $("loginBox").classList.remove("hidden");
}

async function loadConfig(){
  const {status, data} = await api("/admin/config");
  if (status !== 200){ logout(); return; }

  // persist badge
  if (data.persistent) {
    $("persistBadge").innerHTML = '<span class="badge green">☁️ Cloud Storage Active</span>';
    $("persistWarn").classList.add("hidden");
  } else {
    $("persistBadge").innerHTML = '<span class="badge red">⚠️ Local Only</span>';
    $("persistWarn").classList.remove("hidden");
  }

  // upstream status
  $("upstreamStatus").innerHTML = data.upstreamKeySet
    ? `<div class="alert success"><b>✓ সেট আছে:</b> <code>${data.upstreamKeyMasked}</code></div>`
    : `<div class="alert error">✗ Upstream key সেট নেই — নিচে paste করে Save করুন</div>`;

  loadKeys();
}

async function saveUpstream(){
  const key = $("upstream").value.trim();
  if (!key){ alert("Key দিন"); return; }
  const {status, data} = await api("/admin/config", {
    method: "POST", body: JSON.stringify({upstreamKey: key})
  });
  if (status !== 200){ alert("Error: " + JSON.stringify(data)); return; }
  $("upstream").value = "";
  loadConfig();
}

async function loadKeys(){
  const {status, data} = await api("/admin/keys");
  if (status !== 200){
    $("keys").innerHTML = `<div class="alert error">✗ ${data.error || "error"}</div>`;
    return;
  }
  if (!data.length){
    $("keys").innerHTML = '<div class="muted">কোনো key নেই। উপরে থেকে তৈরি করুন।</div>';
    return;
  }

  $("keys").innerHTML = data.map(k => {
    const i = k.info;
    const badgeClass = {
      "PERMANENT":"green", "ACTIVE":"blue", "EXHAUSTED":"yellow",
      "EXPIRED":"red", "UNLIMITED":"purple"
    }[i.status] || "gray";

    let creditLine;
    if (i.unlimited_credit) creditLine = "∞ unlimited";
    else creditLine = `${i.credit_remaining} / ${i.credit_limit_per_day} বাকি (আজ ${i.credit_used_today} ব্যবহৃত)`;

    let expiryLine;
    if (!i.expires_at) expiryLine = "কখনো নয় (PERMANENT)";
    else if (i.expired) expiryLine = `<span style="color:#ef4444">EXPIRED হয়েছে (${i.expires_at.slice(0,10)})</span>`;
    else expiryLine = `${i.expires_at.slice(0,10)} — ${i.expires_in_days} দিন ${i.expires_in_hours % 24} ঘন্টা বাকি`;

    return `
      <div class="key-card">
        <div class="key-row">
          <span class="key-text">${k.key}</span>
          <span class="badge ${badgeClass}">${i.status}</span>
        </div>
        <div class="info-grid">
          <span class="lbl">Credit:</span><span class="val">${creditLine}</span>
          <span class="lbl">Expiry:</span><span class="val">${expiryLine}</span>
          <span class="lbl">তৈরি:</span><span class="val">${k.createdAt || '-'}</span>
        </div>
        <div style="margin-top:10px">
          <button class="blue small" onclick="copyKey('${k.key}')">📋 Copy</button>
          <button class="secondary small" onclick="editKey('${k.key}', ${k.initialCredit}, '${k.expiresAt ? k.expiresAt.slice(0,10) : ''}')">✏️ Edit</button>
          <button class="danger small" onclick="delKey('${k.key}')">🗑 Delete</button>
        </div>
      </div>
    `;
  }).join("");
}

async function createKey(){
  const credit = Number($("credit").value || 0);
  const expires = $("expires").value || null;
  const {status, data} = await api("/admin/keys", {
    method: "POST", body: JSON.stringify({credit, expiresAt: expires})
  });
  if (status !== 200){ alert("Error: " + JSON.stringify(data)); return; }

  const saved = data.save_status.cloud || data.save_status.file;
  let msg = "✅ Key তৈরি হয়েছে:\n\n" + data.key_obj.key + "\n\n";
  if (credit === 0 && !expires) msg += "Type: PERMANENT ∞";
  else if (credit === 0 && expires) msg += "Type: UNLIMITED (expires " + expires + ")";
  else msg += "Type: " + credit + "/day" + (expires ? " (expires " + expires + ")" : "");
  msg += "\n\nSaved: " + (saved ? "✓" : "✗ FAILED");
  alert(msg);
  loadKeys();
}

async function editKey(key, currentCredit, currentExpiry){
  const newCredit = prompt("নতুন daily credit (0 = permanent/unlimited):", currentCredit);
  if (newCredit === null) return;
  const newExpiry = prompt("নতুন expiry (YYYY-MM-DD, ফাঁকা = কখনো নয়):", currentExpiry || "");
  if (newExpiry === null) return;

  const {status, data} = await api("/admin/keys/" + encodeURIComponent(key), {
    method: "PATCH",
    body: JSON.stringify({
      credit: Number(newCredit),
      expiresAt: newExpiry.trim() || null
    })
  });
  if (status !== 200){ alert("Error: " + JSON.stringify(data)); return; }
  loadKeys();
}

async function delKey(key){
  if (!confirm("Delete this key?\n\n" + key)) return;
  await api("/admin/keys/" + encodeURIComponent(key), {method: "DELETE"});
  loadKeys();
}

function copyKey(k){
  navigator.clipboard.writeText(k).then(() => alert("✅ Copy হয়েছে:\n" + k))
    .catch(() => prompt("Copy করুন:", k));
}

async function testApi(){
  const num = $("testNumber").value.trim();
  const key = $("testKey").value.trim();
  const box = $("testResult");
  box.classList.remove("hidden");
  box.textContent = "[ connecting... ]";
  try {
    const r = await fetch(`/api/number?key=${encodeURIComponent(key)}&number=${encodeURIComponent(num)}`);
    const t = await r.text();
    let pretty = t;
    try { pretty = JSON.stringify(JSON.parse(t), null, 2); } catch {}
    box.textContent = "[ HTTP " + r.status + " ]\n\n" + pretty;
  } catch(e){ box.textContent = "[ ERROR ] " + e; }
}

if (secret){
  fetch("/admin/verify", {
    method: "POST",
    headers: {"x-admin-secret": secret, "Content-Type": "application/json"},
    body: "{}"
  }).then(r => {
    if (r.status === 200) showPanel();
    else logout();
  }).catch(() => logout());
}
</script>
</body>
</html>
"""

@app.route("/")
def admin_panel():
    return ADMIN_HTML

# ============ RUN ============
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT)
