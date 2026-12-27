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
    """Upstream রেসপন্স থেকে লিংক ও ব্র্যান্ডিং ফিল্ড মুছে দেয়।"""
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
                "key": k,
                "credit": 0,
                "initialCredit": 0,
                "lastResetDate": today_ist(),
                "expiresAt": None,
                "createdAt": now,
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
                "lastResetDate": today_ist(), "expiresAt": None,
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

    # ===== Call upstream =====
    try:
        r = requests.get(
            UPSTREAM_BASE,
            params={"key": upstream_key, "number": number},
            timeout=30,
        )
        result = r.json()
    except Exception as e:
        return jsonify({"error": f"Upstream error: {e}"}), 500

    # ===== 🔥 Strip links / branding =====
    result = sanitize_response(result)

    # ===== Force developer = prime_07 =====
    if isinstance(result, dict):
        result["developer"] = "prime_07"
    else:
        result = {"developer": "prime_07", "data": result}

    # ===== Deduct credit =====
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

# ---------- ADMIN API ----------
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
<title>prime_07 Admin</title>
<style>
  body{font-family:system-ui,Arial,sans-serif;max-width:900px;margin:20px auto;padding:0 14px;background:#0d1117;color:#e6edf3}
  h1{color:#58a6ff;margin-bottom:4px}
  h3{margin-bottom:6px}
  small{color:#8b949e;display:block;margin-bottom:6px}
  input,button{padding:10px 12px;margin:4px 0;border-radius:6px;border:1px solid #30363d;background:#161b22;color:#e6edf3;font-size:14px;box-sizing:border-box}
  input{width:100%;max-width:420px}
  button{background:#238636;border:none;cursor:pointer;font-weight:600}
  button:hover{background:#2ea043}
  button.del{background:#da3633}
  button.test{background:#1f6feb}
  button.ghost{background:#21262d}
  .row{border:1px solid #30363d;padding:10px;border-radius:8px;margin:8px 0;font-family:monospace;font-size:12px;word-break:break-all;background:#161b22}
  .ok{color:#3fb950}
  .err{color:#f85149}
  hr{border-color:#30363d;margin:18px 0}
  code{background:#161b22;padding:2px 6px;border-radius:4px;color:#79c0ff}
  .login-wrap{max-width:400px;margin:90px auto;border:1px solid #30363d;border-radius:12px;padding:26px;background:#161b22}
  .login-wrap h2{margin:0 0 6px;color:#58a6ff}
  .login-wrap p{margin:0 0 14px;color:#8b949e;font-size:13px}
  .flex{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}
  .hidden{display:none !important}
  pre{background:#0d1117;border:1px solid #30363d;border-radius:6px;padding:10px;font-size:12px;overflow-x:auto;white-space:pre-wrap;word-break:break-all;margin:8px 0 0}
</style>
</head>
<body>

<!-- ============ LOGIN GATE ============ -->
<div id="loginBox" class="login-wrap">
  <h2>🔐 prime_07 Admin</h2>
  <p>প্রবেশ করতে পাসওয়ার্ড দিন।</p>

  <div style="position:absolute; left:-9999px; top:-9999px;" aria-hidden="true">
    <input type="text" name="fake_user_9931" autocomplete="username" readonly>
    <input type="password" name="fake_pass_9931" autocomplete="current-password" readonly>
  </div>

  <input id="loginPwd" type="password" name="admin_pwd_9931" placeholder="Password"
         autocomplete="new-password" autocorrect="off" autocapitalize="off" spellcheck="false"
         onfocus="this.value=''">
  <button onclick="doLogin()" style="width:100%;margin-top:10px">🔓 Login</button>
  <p id="loginMsg" style="margin-top:12px;font-size:13px"></p>
</div>

<!-- ============ ADMIN PANEL ============ -->
<div id="panel" class="hidden">

  <div class="flex">
    <div>
      <h1>prime_07 API Admin</h1>
      <small>Logged in ✅</small>
    </div>
    <button class="ghost" onclick="logout()">🚪 Logout</button>
  </div>

  <hr>
  <h3>🔑 Upstream API Key (dataleaker)</h3>
  <input id="upstream" type="text" placeholder="ADITYA-LIFE-USER-..." autocomplete="off">
  <button onclick="saveUpstream()">💾 Save Upstream Key</button>
  <div id="upstreamStatus"></div>

  <hr>
  <h3>➕ Create User API Key</h3>
  <input id="credit" type="number" placeholder="Credit (0 = permanent)" value="0" min="0">
  <input id="expires" type="date">
  <button onclick="createKey()">Create User Key</button>
  <small>credit = 0 → permanent • credit = N → দিনে N কল (রাত ১২টা IST এ রিসেট)</small>

  <hr>
  <h3>📋 User Keys</h3>
  <button onclick="loadKeys()">🔄 Refresh</button>
  <div id="keys"></div>

  <hr>
  <h3>📡 Test API</h3>
  <input id="testNumber" type="text" value="8527512383" placeholder="Number" autocomplete="off">
  <input id="testKey" type="text" value="ad63c7a10327e5001fb03e6dfbbdf463" placeholder="User Key" autocomplete="off">
  <button class="test" onclick="testApi()">▶ Test Call</button>
  <pre id="testResult" class="row"></pre>

</div>

<script>
const $ = id => document.getElementById(id);
let secret = sessionStorage.getItem("prime07_secret") || "";

function getSecret(){ return secret; }
function setSecret(v){ secret = v; sessionStorage.setItem("prime07_secret", v); }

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
  if (!pwd){ $("loginMsg").innerHTML = '<span class="err">পাসওয়ার্ড দিন</span>'; return; }
  const r = await fetch("/admin/verify", {
    method: "POST",
    headers: {"x-admin-secret": pwd, "Content-Type": "application/json"},
    body: "{}"
  });
  if (r.status === 200){
    setSecret(pwd);
    $("loginMsg").innerHTML = '<span class="ok">✅ সফল</span>';
    showPanel();
  } else {
    $("loginMsg").innerHTML = '<span class="err">❌ ভুল পাসওয়ার্ড</span>';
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
  const el = $("upstreamStatus");
  if (status !== 200){ logout(); return; }
  el.innerHTML = data.upstreamKeySet
    ? `<p class="ok">✅ Upstream key সেট: <code>${data.upstreamKeyMasked}</code> ${data.persistent ? '(Cloud Persistent)' : '(Local only — JSONBin সেট করলে রিস্টার্টেও থাকবে)'}</p>`
    : `<p class="err">❌ Upstream key সেট নেই</p>`;
  loadKeys();
}

async function saveUpstream(){
  const key = $("upstream").value.trim();
  if (!key){ alert("Upstream key লিখুন"); return; }
  const {status, data} = await api("/admin/config", {
    method: "POST", body: JSON.stringify({upstreamKey: key})
  });
  if (status !== 200){ alert("Error: " + JSON.stringify(data)); return; }
  alert("✅ Upstream key সেভ হয়েছে");
  $("upstream").value = "";
  loadConfig();
}

async function loadKeys(){
  const {status, data} = await api("/admin/keys");
  if (status !== 200){
    $("keys").innerHTML = `<p class="err">❌ ${data.error || "Error"}</p>`;
    return;
  }
  if (!data.length){ $("keys").innerHTML = "<p>কোনো key নেই।</p>"; return; }
  $("keys").innerHTML = data.map(k => `
    <div class="row">
      <b>Key:</b> ${k.key}<br>
      <b>Credit:</b> ${k.credit} / ${k.initialCredit} ${k.credit === 0 ? '<span class="ok">(permanent)</span>' : ''}<br>
      <b>Last Reset:</b> ${k.lastResetDate}<br>
      <b>Expires:</b> ${k.expiresAt || 'never'}<br>
      <button class="del" onclick="delKey('${k.key}')">🗑 Delete</button>
    </div>
  `).join("");
}

async function createKey(){
  const credit = Number($("credit").value || 0);
  const expires = $("expires").value || null;
  const {status, data} = await api("/admin/keys", {
    method: "POST", body: JSON.stringify({credit, expiresAt: expires})
  });
  if (status !== 200){ alert("Error: " + JSON.stringify(data)); return; }
  alert("✅ Key তৈরি হয়েছে:\n\n" + data.key);
  loadKeys();
}

async function delKey(key){
  if (!confirm("Delete this key?")) return;
  await api("/admin/keys/" + encodeURIComponent(key), {method: "DELETE"});
  loadKeys();
}

async function testApi(){
  const num = $("testNumber").value.trim();
  const key = $("testKey").value.trim();
  $("testResult").textContent = "Loading...";
  try {
    const r = await fetch(`/api/number?key=${encodeURIComponent(key)}&number=${encodeURIComponent(num)}`);
    const t = await r.text();
    $("testResult").textContent = "HTTP " + r.status + "\n" + t;
  } catch(e){ $("testResult").textContent = "Error: " + e; }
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
