import os
import json
import secrets
from datetime import datetime, timezone, timedelta
from pathlib import Path

import requests
from flask import Flask, request, jsonify

# ============ CONFIG ============
ADMIN_SECRET = os.environ.get("ADMIN_SECRET", "prime07_secret_change_me")
DEFAULT_UPSTREAM_KEY = os.environ.get("UPSTREAM_KEY", "")  # fallback
UPSTREAM_BASE = "https://dataleaker.vercel.app/api/number"
PORT = int(os.environ.get("PORT", 5000))
DATA_FILE = Path("data.json")

# ============ STORAGE (JSON FILE) ============
def load_data():
    if DATA_FILE.exists():
        try:
            return json.loads(DATA_FILE.read_text())
        except Exception:
            pass
    return {
        "upstreamKey": DEFAULT_UPSTREAM_KEY,
        "userKeys": []
    }

def save_data(data):
    try:
        DATA_FILE.write_text(json.dumps(data, indent=2))
    except Exception as e:
        print("Save error:", e)

def today_ist():
    return datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d")

def is_admin():
    s = request.headers.get("x-admin-secret") or request.args.get("secret")
    return s == ADMIN_SECRET

# ============ APP ============
app = Flask(__name__)

# ---------- PUBLIC API ----------
@app.route("/api/number")
def api_number():
    user_key = request.args.get("key")
    number = request.args.get("number")

    if not number:
        return jsonify({"error": "Missing number parameter"}), 400

    data = load_data()
    upstream_key = data.get("upstreamKey") or DEFAULT_UPSTREAM_KEY

    if not upstream_key:
        return jsonify({"error": "Upstream key not configured. Save it from admin panel."}), 500

    # Validate user key (if provided)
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

        # Credit check + daily reset
        if uk["credit"] > 0:
            today = today_ist()
            if uk.get("lastResetDate") != today:
                uk["credit"] = uk["initialCredit"]
                uk["lastResetDate"] = today
                save_data(data)
            if uk["credit"] <= 0:
                return jsonify({"error": "Daily credit limit exceeded. Try again tomorrow."}), 429

    # ===== CALL UPSTREAM (dataleaker.vercel.app) =====
    try:
        r = requests.get(
            UPSTREAM_BASE,
            params={"key": upstream_key, "number": number},
            timeout=30
        )
        result = r.json()
    except Exception as e:
        return jsonify({"error": f"Upstream error: {e}"}), 500

    # Replace developer
    if result.get("developer") == "Aditya":
        result["developer"] = "prime_07"

    # Deduct credit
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
        if "upstreamKey" in body:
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
        "key": secrets.token_hex(24),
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

# ---------- ADMIN PANEL (HTML) ----------
ADMIN_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>prime_07 Admin</title>
<style>
  body{font-family:system-ui,Arial,sans-serif;max-width:900px;margin:30px auto;padding:0 16px;background:#0d1117;color:#e6edf3}
  h1{color:#58a6ff;margin-bottom:4px}
  small{color:#8b949e}
  input,button{padding:8px 12px;margin:4px;border-radius:6px;border:1px solid #30363d;background:#161b22;color:#e6edf3;font-size:14px}
  button{background:#238636;border:none;cursor:pointer}
  button:hover{background:#2ea043}
  button.del{background:#da3633}
  button.del:hover{background:#f85149}
  .row{border:1px solid #30363d;padding:10px;border-radius:8px;margin:8px 0;font-family:monospace;font-size:13px;word-break:break-all;background:#161b22}
  .ok{color:#3fb950}
  .err{color:#f85149}
  hr{border-color:#30363d;margin:20px 0}
  code{background:#161b22;padding:2px 6px;border-radius:4px;color:#79c0ff}
  .warn{background:#3d2a00;border:1px solid #9e6a03;padding:10px;border-radius:8px;margin:10px 0}
</style>
</head>
<body>
<h1>prime_07 API Admin</h1>
<small>No database • JSON file storage • Render free tier</small>

<hr>
<h3>🔐 Admin Login</h3>
<input id="secret" type="password" placeholder="Admin Secret" size="40">
<button onclick="saveSecret()">Save</button>
<span id="authStatus"></span>

<hr>
<h3>🔑 Upstream API Key (dataleaker)</h3>
<p><small>এই key দিয়ে তোমার সার্ভার <code>dataleaker.vercel.app</code>-এ কল করবে।</small></p>
<input id="upstream" type="text" placeholder="ADITYA-LIFE-USER-..." size="50">
<button onclick="saveUpstream()">💾 Save Upstream Key</button>
<div id="upstreamStatus"></div>

<hr>
<h3>➕ Create User API Key</h3>
<input id="credit" type="number" placeholder="Credit (0 = permanent)" value="0" min="0">
<input id="expires" type="date" title="Expiry (optional)">
<button onclick="createKey()">Create User Key</button>
<p><small>credit = 0 → permanent/unlimited • credit = N → দিনে N কল, রাত ১২টা (IST) এ রিসেট</small></p>

<hr>
<h3>📋 User Keys</h3>
<button onclick="loadKeys()">🔄 Refresh</button>
<div id="keys"></div>

<hr>
<h3>📡 API Usage</h3>
<p><code>/api/number?key=USER_KEY&amp;number=8527512383</code></p>
<p><small>ইউজার শুধু তোমার URL-এ কল করবে। Upstream key কখনো দেখবে না।</small></p>

<script>
let secret = localStorage.getItem("prime07_secret") || "";

function saveSecret(){
  secret = document.getElementById("secret").value.trim();
  localStorage.setItem("prime07_secret", secret);
  document.getElementById("authStatus").innerHTML =
    secret ? '<span class="ok">✓ Saved</span>' : '<span class="err">Empty</span>';
  loadConfig();
}

async function api(path, opts={}){
  opts.headers = Object.assign({}, opts.headers, {"x-admin-secret": secret});
  const r = await fetch(path, opts);
  const t = await r.text();
  try { return {status:r.status, data:JSON.parse(t)}; }
  catch { return {status:r.status, data:t}; }
}

async function loadConfig(){
  const {status, data} = await api("/admin/config");
  const s = document.getElementById("upstreamStatus");
  if (status !== 200){ s.innerHTML = `<p class="err">Error: ${JSON.stringify(data)}</p>`; return; }
  s.innerHTML = data.upstreamKeySet
    ? `<p class="ok">✓ Upstream key configured: <code>${data.upstreamKeyMasked}</code></p>`
    : `<p class="err">✗ Upstream key not set. Paste ADITYA-LIFE-... above and save.</p>`;
}

async function saveUpstream(){
  const key = document.getElementById("upstream").value.trim();
  if (!key){ alert("Key is empty"); return; }
  const {status, data} = await api("/admin/config", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({upstreamKey: key})
  });
  if (status !== 200){ alert("Error: " + JSON.stringify(data)); return; }
  document.getElementById("upstream").value = "";
  loadConfig();
}

async function loadKeys(){
  const {status, data} = await api("/admin/keys");
  if (status !== 200){
    document.getElementById("keys").innerHTML = `<p class="err">Error: ${JSON.stringify(data)}</p>`;
    return;
  }
  document.getElementById("keys").innerHTML = data.map(k => `
    <div class="row">
      <b>Key:</b> ${k.key}<br>
      <b>Credit:</b> ${k.credit} / ${k.initialCredit}
        ${k.credit === 0 ? '<span class="ok">(permanent)</span>' : ''}<br>
      <b>Last Reset:</b> ${k.lastResetDate}<br>
      <b>Expires:</b> ${k.expiresAt || 'never'}<br>
      <button class="del" onclick="delKey('${k.key}')">🗑 Delete</button>
    </div>
  `).join("") || "<p>No user keys yet.</p>";
}

async function createKey(){
  const credit = Number(document.getElementById("credit").value || 0);
  const expires = document.getElementById("expires").value || null;
  const {status, data} = await api("/admin/keys", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({credit, expiresAt: expires})
  });
  if (status !== 200){ alert("Error: " + JSON.stringify(data)); return; }
  alert("✅ Created!\n\nKey: " + data.key + "\nCredit: " + data.credit);
  loadKeys();
}

async function delKey(key){
  if (!confirm("Delete this key?")) return;
  await api("/admin/keys/" + key, {method: "DELETE"});
  loadKeys();
}

if (secret){
  document.getElementById("secret").value = secret;
  loadConfig();
  loadKeys();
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