import os
import json
import secrets
from datetime import datetime, timezone, timedelta
from pathlib import Path

import requests
from flask import Flask, request, jsonify

# ============ CONFIG ============
ADMIN_SECRET = os.environ.get("ADMIN_SECRET", "prime07")
DEFAULT_UPSTREAM_KEY = os.environ.get("UPSTREAM_KEY", "ADITYA-LIFE-USER-BKEN8YL7")
UPSTREAM_BASE = "https://dataleaker.vercel.app/api/number"
PORT = int(os.environ.get("PORT", 5000))
DATA_FILE = Path("data.json")

# ============ STORAGE ============
def load_data():
    if DATA_FILE.exists():
        try:
            d = json.loads(DATA_FILE.read_text())
            if not d.get("upstreamKey"):
                d["upstreamKey"] = DEFAULT_UPSTREAM_KEY
            if "userKeys" not in d:
                d["userKeys"] = []
            return d
        except Exception:
            pass
    return {
        "upstreamKey": DEFAULT_UPSTREAM_KEY,
        "userKeys": [
            {
                "key": "prime07-default",
                "credit": 0,
                "initialCredit": 0,
                "lastResetDate": today_ist(),
                "expiresAt": None,
                "createdAt": datetime.now(timezone.utc).isoformat()
            }
        ]
    }

def save_data(data):
    try:
        DATA_FILE.write_text(json.dumps(data, indent=2))
    except Exception as e:
        print("Save error:", e)

def today_ist():
    return datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d")

def is_admin():
    s = request.headers.get("x-admin-secret") or request.args.get("secret") or ""
    return s.strip() == ADMIN_SECRET.strip()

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
    upstream_key = data.get("upstreamKey") or DEFAULT_UPSTREAM_KEY

    uk = None
    if user_key:
        uk = next((k for k in data["userKeys"] if k["key"] == user_key), None)
        if not uk:
            return jsonify({"error": "Invalid API key"}), 403

        # Expiry check
        if uk.get("expiresAt"):
            try:
                exp = datetime.fromisoformat(uk["expiresAt"]).replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) > exp:
                    return jsonify({"error": "API key expired"}), 403
            except Exception:
                pass

        # Daily credit reset + check
        if uk["credit"] > 0:
            today = today_ist()
            if uk.get("lastResetDate") != today:
                uk["credit"] = uk["initialCredit"]
                uk["lastResetDate"] = today
                save_data(data)
            if uk["credit"] <= 0:
                return jsonify({"error": "Daily credit limit exceeded. Try again tomorrow."}), 429

    # Call upstream
    try:
        r = requests.get(
            UPSTREAM_BASE,
            params={"key": upstream_key, "number": number},
            timeout=30
        )
        result = r.json()
    except Exception as e:
        return jsonify({"error": f"Upstream error: {e}"}), 500

    # Replace developer Aditya -> prime_07
    if isinstance(result, dict):
        if result.get("developer") == "Aditya":
            result["developer"] = "prime_07"
        elif "developer" in result:
            result["developer"] = "prime_07"

    # Deduct credit if > 0
    if uk and uk["credit"] > 0:
        uk["credit"] -= 1
        save_data(data)

    return jsonify(result)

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
        "userKeysCount": len(data["userKeys"])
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
        "createdAt": datetime.now(timezone.utc).isoformat()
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
  .row{border:1px solid #30363d;padding:10px;border-radius:8px;margin:8px 0;font-family:monospace;font-size:12px;word-break:break-all;background:#161b22}
  .ok{color:#3fb950}
  .err{color:#f85149}
  hr{border-color:#30363d;margin:18px 0}
  code{background:#161b22;padding:2px 6px;border-radius:4px;color:#79c0ff}
</style>
</head>
<body>
<h1>prime_07 API Admin</h1>
<small>Admin Password: <b>prime07</b> (Render env <code>ADMIN_SECRET</code> দিলে সেটাই লাগবে)</small>

<hr>
<h3>🔐 Admin Login</h3>
<input id="secret" type="password" placeholder="Admin Password (prime07)" autocomplete="off" autocorrect="off" spellcheck="false">
<span id="authStatus"></span>

<hr>
<h3>🔑 Upstream API Key (dataleaker)</h3>
<small>ডিফল্টভাবে আপনার key সেট করা আছে। চাইলে বদলাতে পারবেন।</small>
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
<input id="testNumber" type="text" value="8527512383" placeholder="Number">
<input id="testKey" type="text" value="prime07-default" placeholder="User Key">
<button class="test" onclick="testApi()">▶ Test Call</button>
<pre id="testResult" class="row"></pre>

<script>
const $ = id => document.getElementById(id);

// প্রতিবার সরাসরি ইনপুট বক্স থেকে পাসওয়ার্ড নেওয়া হবে (Save ভুলে গেলেও কাজ করবে)
function getSecret(){
  return ($("secret").value || localStorage.getItem("prime07_secret") || "prime07").trim();
}
$("secret").addEventListener("input", e => {
  localStorage.setItem("prime07_secret", e.target.value.trim());
});

async function api(path, opts={}){
  opts.headers = Object.assign({}, opts.headers, {
    "x-admin-secret": getSecret(),
    "Content-Type": "application/json"
  });
  const r = await fetch(path, opts);
  const t = await r.text();
  let data;
  try { data = JSON.parse(t); } catch { data = t; }
  return {status: r.status, data};
}

async function loadConfig(){
  const {status, data} = await api("/admin/config");
  const el = $("upstreamStatus");
  if (status !== 200){
    el.innerHTML = `<p class="err">❌ ${data.error || JSON.stringify(data)} — পাসওয়ার্ড চেক করুন (prime07)</p>`;
    return;
  }
  el.innerHTML = data.upstreamKeySet
    ? `<p class="ok">✅ Upstream key সেট আছে: <code>${data.upstreamKeyMasked}</code></p>`
    : `<p class="err">❌ Upstream key সেট নেই</p>`;
  loadKeys();
}

async function saveUpstream(){
  const key = $("upstream").value.trim();
  if (!key){ alert("Upstream key লিখুন"); return; }
  const {status, data} = await api("/admin/config", {
    method: "POST",
    body: JSON.stringify({upstreamKey: key})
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
  if (!data.length){
    $("keys").innerHTML = "<p>কোনো key নেই।</p>";
    return;
  }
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
    method: "POST",
    body: JSON.stringify({credit, expiresAt: expires})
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
  } catch(e){
    $("testResult").textContent = "Error: " + e;
  }
}

// init
const saved = localStorage.getItem("prime07_secret");
if (saved) $("secret").value = saved;
loadConfig();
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
