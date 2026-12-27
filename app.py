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

def build_key_info(uk):
    """API রেসপন্সে দেখানোর জন্য key-এর সম্পূর্ণ তথ্য।"""
    initial = int(uk.get("initialCredit") or 0)
    credit = int(uk.get("credit") or 0)
    permanent = (initial == 0)

    expired = False
    expires_in_days = None
    if uk.get("expiresAt"):
        try:
            exp = datetime.fromisoformat(uk["expiresAt"]).replace(tzinfo=timezone.utc)
            now = datetime.now(timezone.utc)
            if now > exp:
                expired = True
                expires_in_days = 0
            else:
                expires_in_days = (exp - now).days
        except Exception:
            pass

    if expired:
        status = "EXPIRED"
    elif permanent:
        status = "PERMANENT"
    elif credit <= 0:
        status = "EXHAUSTED"
    else:
        status = "ACTIVE"

    return {
        "status": status,
        "permanent": permanent,
        "credit_remaining": None if permanent else credit,
        "credit_limit_per_day": None if permanent else initial,
        "credit_used_today": None if permanent else max(initial - credit, 0),
        "expires_at": uk.get("expiresAt"),
        "expires_in_days": expires_in_days,
        "expired": expired,
        "resets_daily_at": None if permanent else "00:00 IST",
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
            return jsonify({
                "error": "Invalid API key",
                "key_info": {"status": "INVALID"}
            }), 403

        if uk.get("expiresAt"):
            try:
                exp = datetime.fromisoformat(uk["expiresAt"]).replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) > exp:
                    return jsonify({
                        "error": "API key expired",
                        "key_info": build_key_info(uk)
                    }), 403
            except Exception:
                pass

        if uk["credit"] > 0:
            today = today_ist()
            if uk.get("lastResetDate") != today:
                uk["credit"] = uk["initialCredit"]
                uk["lastResetDate"] = today
                save_data(data)
            if uk["credit"] <= 0:
                return jsonify({
                    "error": "Daily credit limit exceeded. Try again tomorrow.",
                    "key_info": build_key_info(uk)
                }), 429

    # Call upstream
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

    # Deduct credit (before building info so "remaining" reflects post-call)
    if uk and uk.get("credit", 0) > 0:
        uk["credit"] -= 1
        save_data(data)

    # 🔥 API রেসপন্সে key-এর তথ্য যোগ (expiry, credit, status সব)
    if uk:
        result["key_info"] = build_key_info(uk)
    else:
        result["key_info"] = {"status": "NO_KEY_PROVIDED"}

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

# ---------- ADMIN PANEL HTML ----------
ADMIN_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>PRIME_07 ADMIN</title>
<style>
  *{box-sizing:border-box;margin:0;padding:0}
  body{
    background:#000;color:#00ff41;
    font-family:'Courier New',Consolas,monospace;
    padding:18px 14px 40px;min-height:100vh;
    text-shadow:0 0 3px rgba(0,255,65,0.35);
  }
  .wrap{max-width:900px;margin:0 auto}
  h1{font-size:22px;letter-spacing:2px;margin-bottom:2px}
  .muted{color:#00aa2c;font-size:12px;line-height:1.5}
  .term{
    background:rgba(0,20,8,0.5);border:1px solid #00aa2c;border-radius:3px;
    padding:14px;margin:12px 0;
    box-shadow:0 0 15px rgba(0,255,65,0.12);
  }
  .term-title{color:#00ff41;font-size:12px;font-weight:700;letter-spacing:2px;margin-bottom:8px;padding-bottom:5px;border-bottom:1px dashed #00aa2c}
  .term-title::before{content:'> ';color:#00fff0}
  input{
    background:#000;border:1px solid #00aa2c;color:#00ff41;
    padding:9px 11px;border-radius:3px;font-family:inherit;font-size:13px;
    width:100%;outline:none;
  }
  input:focus{border-color:#00ff41;box-shadow:0 0 10px rgba(0,255,65,0.4)}
  input::placeholder{color:#006622}
  button{
    background:transparent;border:1px solid #00ff41;color:#00ff41;
    padding:9px 16px;font-family:inherit;font-size:12px;font-weight:700;
    cursor:pointer;border-radius:3px;letter-spacing:1.5px;
    text-transform:uppercase;transition:all 0.15s;margin-top:8px;margin-right:6px;
  }
  button:hover{background:rgba(0,255,65,0.15);box-shadow:0 0 15px rgba(0,255,65,0.6)}
  button.del{border-color:#ff005c;color:#ff005c}
  button.del:hover{background:rgba(255,0,92,0.15);box-shadow:0 0 15px rgba(255,0,92,0.6)}
  button.blue{border-color:#00fff0;color:#00fff0}
  button.blue:hover{background:rgba(0,255,240,0.15);box-shadow:0 0 15px rgba(0,255,240,0.6)}
  button.ghost{border-color:#00aa2c;color:#00aa2c}
  .flex{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}
  .field{margin:6px 0}
  .field label{display:block;color:#00aa2c;font-size:11px;letter-spacing:1px;margin-bottom:4px;text-transform:uppercase}
  .grid-2{display:grid;grid-template-columns:1fr 1fr;gap:10px}
  @media(max-width:600px){.grid-2{grid-template-columns:1fr}}
  .card{
    background:rgba(0,15,6,0.7);border:1px solid #00aa2c;border-left:3px solid #00ff41;
    border-radius:3px;padding:9px 11px;margin:6px 0;font-size:12px;line-height:1.7;word-break:break-all;
  }
  .card b{color:#00fff0}
  .badge{display:inline-block;padding:1px 7px;font-size:10px;font-weight:700;border-radius:2px;border:1px solid;margin-left:6px;text-transform:uppercase}
  .badge.perm{border-color:#00ff41;color:#00ff41;background:rgba(0,255,65,0.1)}
  .badge.active{border-color:#00fff0;color:#00fff0;background:rgba(0,255,240,0.1)}
  .badge.exhausted{border-color:#ff8800;color:#ff8800;background:rgba(255,136,0,0.1)}
  .badge.expired{border-color:#ff005c;color:#ff005c;background:rgba(255,0,92,0.1)}
  pre{background:#000;border:1px solid #00aa2c;border-radius:3px;padding:10px;font-size:11px;overflow-x:auto;white-space:pre-wrap;word-break:break-all;margin-top:8px;color:#00ff41}
  code{background:rgba(0,255,65,0.08);color:#00fff0;padding:1px 5px;border-radius:2px;font-size:12px}
  hr{border:none;border-top:1px dashed #00aa2c;margin:12px 0}
  .hidden{display:none !important}

  /* Simple login box */
  .login-wrap{max-width:380px;margin:100px auto 0}
  .login-wrap .term{padding:22px}
  .login-wrap h2{font-size:18px;letter-spacing:2px;margin-bottom:14px;color:#00ff41}
  .login-wrap input{margin-bottom:10px}
  .login-wrap button{width:100%;margin:4px 0 0 0}
</style>
</head>
<body>

<!-- ============ LOGIN ============ -->
<div id="loginBox" class="login-wrap">
  <div class="term">
    <h2>🔐 PRIME_07 LOGIN</h2>
    <div class="muted" style="margin-bottom:10px">Enter admin password</div>
    <input id="loginPwd" type="password" placeholder="password..."
           autocomplete="new-password" autocorrect="off" autocapitalize="off" spellcheck="false"
           onfocus="this.value=''" onkeydown="if(event.key==='Enter')doLogin()">
    <button onclick="doLogin()">→ LOGIN</button>
    <div id="loginMsg" style="margin-top:10px;font-size:12px"></div>
  </div>
</div>

<!-- ============ PANEL ============ -->
<div id="panel" class="wrap hidden">

  <div class="flex" style="margin-bottom:8px">
    <div>
      <h1>PRIME_07 ADMIN</h1>
      <div class="muted">[ logged in ]</div>
    </div>
    <button class="ghost" onclick="logout()">⏻ logout</button>
  </div>

  <!-- Upstream -->
  <div class="term">
    <div class="term-title">UPSTREAM KEY</div>
    <div class="muted" style="margin-bottom:8px">dataleaker.vercel.app এ কল করার জন্য গোপন key।</div>
    <div id="upstreamStatus" style="margin-bottom:8px"></div>
    <div class="field">
      <label>paste upstream key</label>
      <input id="upstream" type="text" placeholder="ADITYA-LIFE-USER-..." autocomplete="off">
    </div>
    <button onclick="saveUpstream()">💾 SAVE</button>
  </div>

  <!-- Create -->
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
    <button onclick="createKey()">+ GENERATE</button>
    <div class="muted" style="margin-top:8px">credit=0 → permanent ∞ | credit=N → দিনে N কল, 00:00 IST এ রিসেট</div>
  </div>

  <!-- Keys list -->
  <div class="term">
    <div class="flex">
      <div class="term-title" style="flex:1;border:none;margin:0;padding:0">USER KEYS</div>
      <button class="ghost" onclick="loadKeys()" style="margin:0">↻ REFRESH</button>
    </div>
    <div id="keys" style="margin-top:10px"></div>
  </div>

  <!-- Test -->
  <div class="term">
    <div class="term-title">TEST API</div>
    <div class="muted" style="margin-bottom:8px">রেসপন্সে <code>key_info</code> ব্লকে expiry ও credit দেখাবে।</div>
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
    <button class="blue" onclick="testApi()">▶ TEST CALL</button>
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
  if (!pwd){ $("loginMsg").innerHTML = '<span style="color:#ff005c">✗ empty</span>'; return; }
  const r = await fetch("/admin/verify", {
    method: "POST",
    headers: {"x-admin-secret": pwd, "Content-Type": "application/json"},
    body: "{}"
  });
  if (r.status === 200){
    setSecret(pwd);
    $("loginMsg").innerHTML = '<span style="color:#00ff41">✓ access granted</span>';
    setTimeout(showPanel, 300);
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
  const el = $("upstreamStatus");
  el.innerHTML = data.upstreamKeySet
    ? `<div class="card"><b>STATUS:</b> <span style="color:#00fff0">CONNECTED</span><br><b>KEY:</b> ${data.upstreamKeyMasked}</div>`
    : `<div class="card" style="border-left-color:#ff005c"><b>STATUS:</b> <span style="color:#ff005c">NOT SET</span> — উপরে paste করুন</div>`;
  loadKeys();
}

async function saveUpstream(){
  const key = $("upstream").value.trim();
  if (!key){ alert("Key required"); return; }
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
    $("keys").innerHTML = `<div class="card" style="border-left-color:#ff005c">✗ ${data.error || "error"}</div>`;
    return;
  }
  if (!data.length){ $("keys").innerHTML = '<div class="muted">[ no keys ]</div>'; return; }

  $("keys").innerHTML = data.map(k => {
    const isPerm = (k.initialCredit || 0) === 0;
    const isExpired = k.expiresAt && new Date(k.expiresAt) < new Date();
    const isExhausted = !isPerm && (k.credit || 0) <= 0;
    let badge = isExpired ? '<span class="badge expired">expired</span>'
              : isPerm ? '<span class="badge perm">∞ permanent</span>'
              : isExhausted ? '<span class="badge exhausted">exhausted</span>'
              : '<span class="badge active">active</span>';
    return `
      <div class="card">
        <div class="flex">
          <span><b>KEY:</b> ${k.key} ${badge}</span>
          <button class="del" onclick="delKey('${k.key}')" style="margin:0;padding:4px 10px;font-size:10px">✗ DEL</button>
        </div>
        <div><b>CREDIT:</b> ${isPerm ? '∞' : `${k.credit}/${k.initialCredit}`}</div>
        <div><b>LAST RESET:</b> ${k.lastResetDate}</div>
        <div><b>EXPIRES:</b> ${k.expiresAt || 'NEVER'}</div>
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
