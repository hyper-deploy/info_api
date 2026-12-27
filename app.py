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
DEFAULT_UPSTREAM_KEY = os.environ.get("UPSTREAM_KEY", "ADITYA-LIFE-USER-BKEN8YL7").strip()
UPSTREAM_BASE = "https://dataleaker.vercel.app/api/number"
PORT = int(os.environ.get("PORT", 5000))
DATA_FILE = Path("data.json")

JSONBIN_ID = os.environ.get("JSONBIN_ID", "").strip()
JSONBIN_KEY = os.environ.get("JSONBIN_KEY", "").strip()

DEFAULT_PERMANENT_KEYS = [
    "prime07-default",
    "db9e4dfe95c868b814981b845ac543fe",
    "ad63c7a10327e5001fb03e6dfbbdf463",
    "765652387affd3ea9a4406b2624b72ad",
]

# ============ RESPONSE SANITIZER ============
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

def default_data():
    now = datetime.now(timezone.utc).isoformat()
    return {
        "upstreamKey": DEFAULT_UPSTREAM_KEY,
        "userKeys": [
            {
                "key": k, "credit": 0, "initialCredit": 0,
                "lastResetDate": today_ist(), "expiresAt": None,
                "createdAt": now, "isDefault": True,
            }
            for k in DEFAULT_PERMANENT_KEYS
        ],
    }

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
                    if not rec.get("upstreamKey"):
                        rec["upstreamKey"] = DEFAULT_UPSTREAM_KEY
                    if not isinstance(rec.get("userKeys"), list):
                        rec["userKeys"] = []
                    existing = {k["key"] for k in rec["userKeys"]}
                    for dk in DEFAULT_PERMANENT_KEYS:
                        if dk not in existing:
                            rec["userKeys"].append({
                                "key": dk, "credit": 0, "initialCredit": 0,
                                "lastResetDate": today_ist(),
                                "expiresAt": None,
                                "createdAt": datetime.now(timezone.utc).isoformat(),
                                "isDefault": True,
                            })
                    return rec
        except Exception as e:
            print("JSONBin load error:", e)

    if DATA_FILE.exists():
        try:
            d = json.loads(DATA_FILE.read_text())
            if not d.get("upstreamKey"):
                d["upstreamKey"] = DEFAULT_UPSTREAM_KEY
            if not isinstance(d.get("userKeys"), list):
                d["userKeys"] = []
            existing = {k["key"] for k in d["userKeys"]}
            for dk in DEFAULT_PERMANENT_KEYS:
                if dk not in existing:
                    d["userKeys"].append({
                        "key": dk, "credit": 0, "initialCredit": 0,
                        "lastResetDate": today_ist(),
                        "expiresAt": None,
                        "createdAt": datetime.now(timezone.utc).isoformat(),
                        "isDefault": True,
                    })
            return d
        except Exception:
            pass

    return default_data()

def save_data(data):
    try:
        DATA_FILE.write_text(json.dumps(data, indent=2))
    except Exception as e:
        print("Local save error:", e)

    if jsonbin_enabled():
        try:
            requests.put(
                f"https://api.jsonbin.io/v3/b/{JSONBIN_ID}",
                headers={
                    "X-Master-Key": JSONBIN_KEY,
                    "Content-Type": "application/json",
                },
                json=data,
                timeout=10,
            )
        except Exception as e:
            print("JSONBin save error:", e)

def is_admin():
    s = request.headers.get("x-admin-secret") or request.args.get("secret") or ""
    return s.strip() == ADMIN_SECRET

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
    upstream_key = (data.get("upstreamKey") or DEFAULT_UPSTREAM_KEY).strip()

    uk = None
    if user_key:
        uk = next((k for k in data["userKeys"] if k["key"] == user_key), None)

        if not uk and user_key in DEFAULT_PERMANENT_KEYS:
            uk = {
                "key": user_key, "credit": 0, "initialCredit": 0,
                "lastResetDate": today_ist(), "expiresAt": None, "isDefault": True,
            }

        if not uk:
            return jsonify({"error": "Invalid API key"}), 403

        if uk.get("expiresAt"):
            try:
                exp = datetime.fromisoformat(uk["expiresAt"]).replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) > exp:
                    return jsonify({"error": "API key expired"}), 403
            except Exception:
                pass

        if uk["credit"] > 0:
            today = today_ist()
            if uk.get("lastResetDate") != today:
                uk["credit"] = uk["initialCredit"]
                uk["lastResetDate"] = today
                save_data(data)
            if uk["credit"] <= 0:
                return jsonify({"error": "Daily credit limit exceeded. Try again tomorrow."}), 429

    try:
        r = requests.get(
            UPSTREAM_BASE,
            params={"key": upstream_key, "number": number},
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

    if uk and uk.get("credit", 0) > 0:
        uk["credit"] -= 1
        save_data(data)

    return jsonify(result)

# ---------- ADMIN AUTH ----------
@app.route("/admin/verify", methods=["POST"])
def admin_verify():
    if not is_admin():
        return jsonify({"ok": False, "error": "Wrong password"}), 401
    return jsonify({"ok": True})

# ---------- ADMIN: KEY LOOKUP ----------
@app.route("/admin/lookup", methods=["GET"])
def admin_lookup():
    if not is_admin():
        return jsonify({"error": "Unauthorized"}), 401

    q = (request.args.get("key") or "").strip()
    if not q:
        return jsonify({"found": False, "error": "Key required"}), 400

    data = load_data()
    uk = next((k for k in data["userKeys"] if k["key"] == q), None)
    is_default = q in DEFAULT_PERMANENT_KEYS

    if not uk and not is_default:
        return jsonify({"found": False, "error": "Key not found"}), 404

    if not uk:
        uk = {
            "key": q, "credit": 0, "initialCredit": 0,
            "lastResetDate": today_ist(), "expiresAt": None,
            "createdAt": None, "isDefault": True,
        }

    initial = int(uk.get("initialCredit") or 0)
    credit = int(uk.get("credit") or 0)

    # determine base status
    if initial == 0:
        status = "PERMANENT"
    elif credit <= 0:
        status = "EXHAUSTED"
    else:
        status = "ACTIVE"

    expires_in = None
    expired = False
    if uk.get("expiresAt"):
        try:
            exp = datetime.fromisoformat(uk["expiresAt"]).replace(tzinfo=timezone.utc)
            now = datetime.now(timezone.utc)
            if now > exp:
                expired = True
                status = "EXPIRED"
                expires_in = 0
            else:
                delta = exp - now
                expires_in = delta.days
                if expires_in == 0:
                    expires_in_hours = int(delta.total_seconds() // 3600)
                else:
                    expires_in_hours = None
        except Exception:
            pass

    # was it generated by admin or default?
    if is_default or uk.get("isDefault"):
        ktype = "DEFAULT (system permanent)"
        source = "hardcoded in DEFAULT_PERMANENT_KEYS"
    else:
        ktype = "GENERATED (admin panel)"
        source = "created via /admin/keys"

    # daily reset info
    reset_info = None
    if initial > 0:
        reset_info = "resets daily at 00:00 IST"

    return jsonify({
        "found": True,
        "key": uk["key"],
        "type": ktype,
        "source": source,
        "status": status,
        "permanent": initial == 0,
        "credit_remaining": credit,
        "credit_daily_limit": initial,
        "credit_used_today": max(initial - credit, 0) if initial > 0 else None,
        "reset_info": reset_info,
        "last_reset_date": uk.get("lastResetDate"),
        "today_ist": today_ist(),
        "created_at": uk.get("createdAt"),
        "expires_at": uk.get("expiresAt"),
        "expires_in_days": expires_in,
        "expired": expired,
    })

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
    })

# ---------- ADMIN: KEYS ----------
@app.route("/admin/keys", methods=["GET"])
def admin_list_keys():
    if not is_admin():
        return jsonify({"error": "Unauthorized"}), 401
    return jsonify(load_data()["userKeys"])

@app.route("/admin/keys", methods=["POST"])
def admin_create_key():
    if not is_admin():
        return jsonify({"error": "Unauthorized"}), 401
    body = request.get_json(silent=True) or {}
    credit = int(body.get("credit", 0) or 0)
    exp_raw = body.get("expiresAt")

    exp = None
    if exp_raw:
        try:
            exp = datetime.fromisoformat(exp_raw).replace(tzinfo=timezone.utc).isoformat()
        except Exception:
            exp = None

    uk = {
        "key": secrets.token_hex(16),
        "credit": credit,
        "initialCredit": credit,
        "lastResetDate": today_ist(),
        "expiresAt": exp,
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "isDefault": False,
    }
    data = load_data()
    data["userKeys"].append(uk)
    save_data(data)
    return jsonify(uk)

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

# ---------- ADMIN PANEL HTML (HACKER THEME) ----------
ADMIN_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>PRIME_07 // API CONTROL</title>
<style>
  *{box-sizing:border-box;margin:0;padding:0}
  html,body{min-height:100%}
  body{
    background:#000;
    color:#00ff41;
    font-family:'Courier New',Consolas,Monaco,monospace;
    padding:20px 14px 40px;
    position:relative;
    overflow-x:hidden;
    text-shadow:0 0 3px rgba(0,255,65,0.4);
  }
  /* scanlines overlay */
  body::before{
    content:'';
    position:fixed;
    inset:0;
    background:repeating-linear-gradient(
      0deg,
      rgba(0,255,65,0.04) 0px,
      rgba(0,255,65,0.04) 1px,
      transparent 1px,
      transparent 3px
    );
    pointer-events:none;
    z-index:1000;
    animation:scan 6s linear infinite;
  }
  body::after{
    content:'';
    position:fixed;
    inset:0;
    background:radial-gradient(circle at 50% 50%, transparent 40%, rgba(0,0,0,0.7) 100%);
    pointer-events:none;
    z-index:999;
  }
  @keyframes scan{from{transform:translateY(0)}to{transform:translateY(3px)}}

  .wrap{max-width:900px;margin:0 auto;position:relative;z-index:2}

  /* Glitch title */
  .glitch{
    position:relative;
    font-size:26px;
    font-weight:700;
    letter-spacing:3px;
    color:#00ff41;
    text-shadow:0 0 10px #00ff41,0 0 24px rgba(0,255,65,0.6);
    margin-bottom:2px;
    display:inline-block;
  }
  .glitch::before,.glitch::after{
    content:attr(data-text);
    position:absolute;
    top:0;left:0;
    width:100%;
    overflow:hidden;
  }
  .glitch::before{
    color:#ff005c;
    text-shadow:2px 0 #ff005c;
    animation:g1 2.5s infinite linear alternate-reverse;
    clip-path:polygon(0 0,100% 0,100% 45%,0 45%);
  }
  .glitch::after{
    color:#00fff0;
    text-shadow:-2px 0 #00fff0;
    animation:g2 3s infinite linear alternate-reverse;
    clip-path:polygon(0 55%,100% 55%,100% 100%,0 100%);
  }
  @keyframes g1{
    0%,100%{transform:translate(0,0)}
    20%{transform:translate(-2px,-1px)}
    40%{transform:translate(2px,1px)}
    60%{transform:translate(-1px,2px)}
    80%{transform:translate(1px,-2px)}
  }
  @keyframes g2{
    0%,100%{transform:translate(0,0)}
    25%{transform:translate(2px,1px)}
    50%{transform:translate(-2px,-1px)}
    75%{transform:translate(1px,2px)}
  }

  /* Terminal window */
  .term{
    background:rgba(0,20,8,0.55);
    border:1px solid #00aa2c;
    border-radius:3px;
    padding:16px;
    margin:14px 0;
    box-shadow:0 0 22px rgba(0,255,65,0.15),inset 0 0 30px rgba(0,255,65,0.04);
    position:relative;
  }
  .term::before{
    content:'';
    position:absolute;
    top:-1px;left:14px;
    width:60px;height:2px;
    background:#00ff41;
    box-shadow:0 0 8px #00ff41;
  }
  .term-title{
    color:#00ff41;
    font-size:13px;
    font-weight:700;
    letter-spacing:2px;
    margin-bottom:10px;
    padding-bottom:6px;
    border-bottom:1px dashed #00aa2c;
  }
  .term-title::before{content:'> ';color:#00fff0}

  .muted{color:#00aa2c;font-size:12px;line-height:1.5;margin-bottom:8px}
  .prompt{color:#00fff0}
  .prompt::before{content:'root@prime07:~$ ';color:#00aa2c}

  /* Inputs */
  input,select{
    background:#000;
    border:1px solid #00aa2c;
    color:#00ff41;
    padding:10px 12px;
    border-radius:3px;
    font-family:inherit;
    font-size:13px;
    width:100%;
    outline:none;
    transition:all 0.15s;
    text-shadow:0 0 3px rgba(0,255,65,0.4);
  }
  input:focus,select:focus{
    border-color:#00ff41;
    box-shadow:0 0 12px rgba(0,255,65,0.5),inset 0 0 8px rgba(0,255,65,0.1);
  }
  input::placeholder{color:#006622}

  /* Buttons */
  button{
    background:transparent;
    border:1px solid #00ff41;
    color:#00ff41;
    padding:10px 16px;
    font-family:inherit;
    font-size:12px;
    font-weight:700;
    cursor:pointer;
    border-radius:3px;
    text-transform:uppercase;
    letter-spacing:1.5px;
    transition:all 0.15s;
    text-shadow:0 0 4px #00ff41;
    margin-top:8px;
    margin-right:6px;
  }
  button:hover{
    background:rgba(0,255,65,0.15);
    box-shadow:0 0 18px rgba(0,255,65,0.7);
    transform:translateY(-1px);
  }
  button:active{transform:translateY(0)}
  button.del{border-color:#ff005c;color:#ff005c;text-shadow:0 0 4px #ff005c}
  button.del:hover{background:rgba(255,0,92,0.15);box-shadow:0 0 18px rgba(255,0,92,0.7)}
  button.blue{border-color:#00fff0;color:#00fff0;text-shadow:0 0 4px #00fff0}
  button.blue:hover{background:rgba(0,255,240,0.15);box-shadow:0 0 18px rgba(0,255,240,0.7)}
  button.ghost{border-color:#00aa2c;color:#00aa2c;text-shadow:none}
  button.ghost:hover{background:rgba(0,170,44,0.1);box-shadow:0 0 10px rgba(0,170,44,0.5)}

  /* Layout helpers */
  .flex{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}
  .row-btns{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
  .field{margin:8px 0}
  .field label{
    display:block;color:#00aa2c;font-size:11px;letter-spacing:1px;
    margin-bottom:4px;text-transform:uppercase;
  }
  .grid-2{display:grid;grid-template-columns:1fr 1fr;gap:10px}
  @media(max-width:600px){.grid-2{grid-template-columns:1fr}}

  /* Card list */
  .card{
    background:rgba(0,15,6,0.7);
    border:1px solid #00aa2c;
    border-left:3px solid #00ff41;
    border-radius:3px;
    padding:10px 12px;
    margin:8px 0;
    font-size:12px;
    line-height:1.7;
    word-break:break-all;
  }
  .card b{color:#00fff0}
  .card .keyval{color:#00ff41;font-weight:700}

  /* Status badges */
  .badge{
    display:inline-block;
    padding:2px 8px;
    font-size:10px;
    font-weight:700;
    letter-spacing:1px;
    border-radius:2px;
    border:1px solid;
    margin-left:6px;
    text-transform:uppercase;
  }
  .badge.perm{border-color:#00ff41;color:#00ff41;background:rgba(0,255,65,0.1)}
  .badge.active{border-color:#00fff0;color:#00fff0;background:rgba(0,255,240,0.1)}
  .badge.exhausted{border-color:#ff8800;color:#ff8800;background:rgba(255,136,0,0.1)}
  .badge.expired{border-color:#ff005c;color:#ff005c;background:rgba(255,0,92,0.1)}
  .badge.gen{border-color:#9d4edd;color:#9d4edd;background:rgba(157,78,221,0.1)}
  .badge.dft{border-color:#00aa2c;color:#00aa2c;background:rgba(0,170,44,0.1)}

  /* Login box */
  .login-wrap{max-width:440px;margin:80px auto 0;position:relative;z-index:2}
  .login-wrap .term{background:rgba(0,15,6,0.85)}
  .login-wrap h2{font-size:22px;margin-bottom:4px;color:#00ff41}
  .login-sub{color:#00aa2c;font-size:11px;letter-spacing:2px;margin-bottom:18px}
  .blink{animation:blink 1s steps(2,start) infinite}
  @keyframes blink{to{visibility:hidden}}

  /* Lookup result box */
  .lookup-box{
    background:#000;
    border:1px solid #00aa2c;
    padding:12px;
    margin-top:10px;
    font-size:12px;
    line-height:1.8;
    word-break:break-all;
    border-radius:3px;
  }
  .lookup-box .lbl{color:#00aa2c;display:inline-block;min-width:150px}
  .lookup-box .val{color:#00ff41;font-weight:700}
  .lookup-box .val.big{font-size:18px;color:#00fff0;text-shadow:0 0 8px #00fff0}

  code{background:rgba(0,255,65,0.08);color:#00fff0;padding:1px 5px;border-radius:2px;font-size:12px}
  hr{border:none;border-top:1px dashed #00aa2c;margin:14px 0}

  pre{background:#000;border:1px solid #00aa2c;border-radius:3px;padding:10px;font-size:11px;
      overflow-x:auto;white-space:pre-wrap;word-break:break-all;margin-top:8px;color:#00ff41}

  .hidden{display:none !important}

  /* Warning */
  .warn{
    background:rgba(255,136,0,0.08);
    border:1px solid #ff8800;
    color:#ff8800;
    padding:10px;
    border-radius:3px;
    margin:10px 0;
    font-size:12px;
  }

  /* Blinking cursor at bottom */
  .cursor{
    display:inline-block;
    width:9px;height:16px;
    background:#00ff41;
    box-shadow:0 0 6px #00ff41;
    animation:blink 1s steps(2,start) infinite;
    vertical-align:middle;
    margin-left:4px;
  }

  .status-line{
    font-size:11px;
    color:#00aa2c;
    letter-spacing:1px;
    margin-top:4px;
  }
</style>
</head>
<body>

<!-- ============ LOGIN GATE ============ -->
<div id="loginBox" class="login-wrap">
  <div class="term">
    <div class="glitch" data-text="PRIME_07 // ADMIN">PRIME_07 // ADMIN</div>
    <div class="login-sub">[ SECURE TERMINAL ACCESS ]</div>

    <div class="muted"><span class="prompt">enter password below</span></div>

    <div style="position:absolute;left:-9999px;top:-9999px" aria-hidden="true">
      <input type="text" name="fake_user_9931" autocomplete="username" readonly>
      <input type="password" name="fake_pass_9931" autocomplete="current-password" readonly>
    </div>

    <input id="loginPwd" type="password" name="admin_pwd_9931" placeholder="password..."
           autocomplete="new-password" autocorrect="off" autocapitalize="off" spellcheck="false"
           onfocus="this.value=''" onkeydown="if(event.key==='Enter')doLogin()">
    <button onclick="doLogin()">→ access</button>
    <div id="loginMsg" style="margin-top:12px;font-size:12px"></div>
    <div class="status-line">AUTHORIZED PERSONNEL ONLY <span class="cursor"></span></div>
  </div>
</div>

<!-- ============ ADMIN PANEL ============ -->
<div id="panel" class="wrap hidden">

  <div class="flex">
    <div>
      <div class="glitch" data-text="PRIME_07 // CONTROL">PRIME_07 // CONTROL</div>
      <div class="status-line">[ SESSION ACTIVE ] <span class="cursor"></span></div>
    </div>
    <button class="ghost" onclick="logout()">⏻ logout</button>
  </div>

  <div id="persistWarn" class="warn hidden">
    ⚠ Local storage only. Render restart এ data মুছে যাবে। <code>JSONBIN_ID</code> + <code>JSONBIN_KEY</code> env দিলে সব permanent থাকবে।
  </div>

  <!-- UPSTREAM KEY -->
  <div class="term">
    <div class="term-title">UPSTREAM KEY</div>
    <div class="muted">যে key দিয়ে সার্ভার dataleaker.vercel.app এ কল করবে। এটা কাউকে দেবেন না।</div>
    <div id="upstreamStatus"></div>
    <div class="field">
      <label>paste upstream key</label>
      <input id="upstream" type="text" placeholder="ADITYA-LIFE-USER-..." autocomplete="off">
    </div>
    <button onclick="saveUpstream()">💾 save key</button>
  </div>

  <!-- LOOKUP -->
  <div class="term">
    <div class="term-title">KEY LOOKUP / SEARCH</div>
    <div class="muted">যেকোনো API key দিয়ে সার্চ করলে দেখাবে কখন তৈরি, কত credit বাকি, কখন expire।</div>
    <div class="field">
      <label>enter api key</label>
      <input id="lookupKey" type="text" placeholder="paste any key..." autocomplete="off"
             onkeydown="if(event.key==='Enter')doLookup()">
    </div>
    <button class="blue" onclick="doLookup()">🔍 scan key</button>
    <div id="lookupResult"></div>
  </div>

  <!-- CREATE KEY -->
  <div class="term">
    <div class="term-title">CREATE USER KEY</div>
    <div class="grid-2">
      <div class="field">
        <label>credit (0 = permanent)</label>
        <input id="credit" type="number" value="0" min="0">
      </div>
      <div class="field">
        <label>expiry (optional)</label>
        <input id="expires" type="date">
      </div>
    </div>
    <button onclick="createKey()">+ generate key</button>
    <div class="muted" style="margin-top:8px">
      credit=0 → permanent ∞ &nbsp;|&nbsp; credit=N → দিনে N কল, 00:00 IST এ রিসেট
    </div>
  </div>

  <!-- USER KEYS -->
  <div class="term">
    <div class="flex">
      <div class="term-title" style="flex:1">USER KEYS</div>
      <button class="ghost" onclick="loadKeys()" style="margin:0">↻ refresh</button>
    </div>
    <div id="keys"></div>
  </div>

  <!-- TEST API -->
  <div class="term">
    <div class="term-title">TEST API</div>
    <div class="grid-2">
      <div class="field">
        <label>number</label>
        <input id="testNumber" type="text" value="8527512383" autocomplete="off">
      </div>
      <div class="field">
        <label>user key</label>
        <input id="testKey" type="text" value="765652387affd3ea9a4406b2624b72ad" autocomplete="off">
      </div>
    </div>
    <button class="blue" onclick="testApi()">▶ test call</button>
    <pre id="testResult" style="display:none"></pre>
  </div>

</div>

<script>
const $ = id => document.getElementById(id);
let secret = sessionStorage.getItem("prime07_secret") || "";
const getSecret = () => secret;
const setSecret = v => { secret = v; sessionStorage.setItem("prime07_secret", v); };

async function api(path, opts={}){
  opts.headers = Object.assign({}, opts.headers, {
    "x-admin-secret": getSecret(),
    "Content-Type": "application/json"
  });
  const r = await fetch(path, opts);
  const t = await r.text();
  let data; try { data = JSON.parse(t); } catch { data = t; }
  return {status: r.status, data};
}

async function doLogin(){
  const pwd = $("loginPwd").value.trim();
  if (!pwd){ $("loginMsg").innerHTML = '<span style="color:#ff005c">✗ empty password</span>'; return; }
  const r = await fetch("/admin/verify", {
    method: "POST",
    headers: {"x-admin-secret": pwd, "Content-Type": "application/json"},
    body: "{}"
  });
  if (r.status === 200){
    setSecret(pwd);
    $("loginMsg").innerHTML = '<span style="color:#00ff41">✓ access granted</span>';
    showPanel();
  } else {
    $("loginMsg").innerHTML = '<span style="color:#ff005c">✗ access denied</span>';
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

  $("persistWarn").classList.toggle("hidden", data.persistent);

  const el = $("upstreamStatus");
  el.innerHTML = data.upstreamKeySet
    ? `<div class="card" style="border-left-color:#00fff0"><b>STATUS:</b> <span style="color:#00fff0">CONNECTED</span> <span class="badge active">active</span><br><b>KEY:</b> <span class="keyval">${data.upstreamKeyMasked}</span></div>`
    : `<div class="card" style="border-left-color:#ff005c"><b>STATUS:</b> <span style="color:#ff005c">NOT CONFIGURED</span> — উপরে paste করে Save করুন</div>`;

  loadKeys();
}

async function saveUpstream(){
  const key = $("upstream").value.trim();
  if (!key){ alert("Upstream key লিখুন"); return; }
  const {status, data} = await api("/admin/config", {
    method: "POST", body: JSON.stringify({upstreamKey: key})
  });
  if (status !== 200){ alert("Error: " + JSON.stringify(data)); return; }
  $("upstream").value = "";
  loadConfig();
}

/* ===== KEY LOOKUP ===== */
async function doLookup(){
  const key = $("lookupKey").value.trim();
  const box = $("lookupResult");
  if (!key){ box.innerHTML = '<div class="card" style="border-left-color:#ff005c">✗ key required</div>'; return; }
  box.innerHTML = '<div class="card">⟳ scanning key...</div>';

  const {status, data} = await api("/admin/lookup?key=" + encodeURIComponent(key));

  if (!data.found){
    box.innerHTML = `<div class="card" style="border-left-color:#ff005c">
      ✗ <b>NOT FOUND</b><br>
      <span style="color:#ff005c">${data.error || "Key not found in database"}</span>
    </div>`;
    return;
  }

  const badgeClass = {
    "PERMANENT": "perm", "ACTIVE": "active",
    "EXHAUSTED": "exhausted", "EXPIRED": "expired"
  }[data.status] || "active";

  const typeBadge = data.type.includes("DEFAULT") ? "dft" : "gen";

  const creditLine = data.permanent
    ? `<span class="val big">∞ PERMANENT</span>`
    : `<span class="val big">${data.credit_remaining} / ${data.credit_daily_limit}</span> <span class="muted" style="display:inline">remaining today</span>`;

  const expiryLine = data.expires_at
    ? `${data.expires_at} ${data.expired
        ? '<span class="badge expired">expired</span>'
        : `<span class="badge active">in ${data.expires_in_days} days</span>`}`
    : `<span class="val">NEVER</span> <span class="badge perm">∞</span>`;

  const createdLine = data.created_at || "system default";

  box.innerHTML = `
    <div class="lookup-box">
      <div><span class="lbl">STATUS:</span> <span class="badge ${badgeClass}">${data.status}</span></div>
      <hr>
      <div><span class="lbl">KEY:</span> <span class="val">${data.key}</span></div>
      <div><span class="lbl">TYPE:</span> <span class="badge ${typeBadge}">${data.type}</span></div>
      <div><span class="lbl">SOURCE:</span> <span class="val">${data.source}</span></div>
      <hr>
      <div><span class="lbl">CREDIT:</span> ${creditLine}</div>
      ${data.credit_used_today !== null ? `<div><span class="lbl">USED TODAY:</span> <span class="val">${data.credit_used_today}</span></div>` : ''}
      ${data.reset_info ? `<div><span class="lbl">RESET:</span> <span class="val">${data.reset_info}</span></div>` : ''}
      ${data.last_reset_date ? `<div><span class="lbl">LAST RESET:</span> <span class="val">${data.last_reset_date}</span></div>` : ''}
      <hr>
      <div><span class="lbl">CREATED:</span> <span class="val">${createdLine}</span></div>
      <div><span class="lbl">EXPIRES:</span> ${expiryLine}</div>
      <div><span class="lbl">TODAY (IST):</span> <span class="val">${data.today_ist}</span></div>
    </div>
  `;
}

/* ===== KEYS LIST ===== */
async function loadKeys(){
  const {status, data} = await api("/admin/keys");
  if (status !== 200){
    $("keys").innerHTML = `<div class="card" style="border-left-color:#ff005c">✗ ${data.error || "error"}</div>`;
    return;
  }
  if (!data.length){ $("keys").innerHTML = '<div class="muted">[ no keys found ]</div>'; return; }

  $("keys").innerHTML = data.map(k => {
    const isPerm = (k.initialCredit || 0) === 0;
    const isExpired = k.expiresAt && new Date(k.expiresAt) < new Date();
    const isExhausted = !isPerm && (k.credit || 0) <= 0;
    let badge = isExpired ? '<span class="badge expired">expired</span>'
              : isPerm ? '<span class="badge perm">permanent ∞</span>'
              : isExhausted ? '<span class="badge exhausted">exhausted</span>'
              : '<span class="badge active">active</span>';
    return `
      <div class="card">
        <div class="flex">
          <span><b>KEY:</b> <span class="keyval">${k.key}</span> ${badge}</span>
          <button class="del" onclick="delKey('${k.key}')">✗ del</button>
        </div>
        <div><b>CREDIT:</b> ${isPerm ? '∞' : `${k.credit}/${k.initialCredit}`}</div>
        <div><b>LAST RESET:</b> ${k.lastResetDate}</div>
        <div><b>EXPIRES:</b> ${k.expiresAt || 'NEVER'}</div>
        <button class="ghost" onclick="lookupFromList('${k.key}')" style="font-size:10px;padding:4px 8px">🔍 inspect</button>
      </div>
    `;
  }).join("");
}

function lookupFromList(key){
  $("lookupKey").value = key;
  doLookup();
  $("lookupResult").scrollIntoView({behavior:"smooth", block:"center"});
}

async function createKey(){
  const credit = Number($("credit").value || 0);
  const expires = $("expires").value || null;
  const {status, data} = await api("/admin/keys", {
    method: "POST", body: JSON.stringify({credit, expiresAt: expires})
  });
  if (status !== 200){ alert("Error: " + JSON.stringify(data)); return; }
  alert("✅ KEY GENERATED\n\n" + data.key + "\n\nCredit: " + (data.credit === 0 ? "PERMANENT ∞" : data.credit + "/day"));
  loadKeys();
}

async function delKey(key){
  if (!confirm("Delete this key?\n\n" + key)) return;
  await api("/admin/keys/" + encodeURIComponent(key), {method: "DELETE"});
  loadKeys();
}

async function testApi(){
  const num = $("testNumber").value.trim();
  const key = $("testKey").value.trim();
  const box = $("testResult");
  box.style.display = "block";
  box.textContent = "[ connecting... ]";
  try {
    const r = await fetch(`/api/number?key=${encodeURIComponent(key)}&number=${encodeURIComponent(num)}`);
    const t = await r.text();
    box.textContent = "[ HTTP " + r.status + " ]\n\n" + t;
  } catch(e){ box.textContent = "[ ERROR ] " + e; }
}

// auto-login check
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
