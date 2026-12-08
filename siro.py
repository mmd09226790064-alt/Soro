cd ~/render-panel-app && mkdir -p app/src/main/assets app/src/main/res/mipmap-mdpi app/src/main/res/mipmap-hdpi app/src/main/res/mipmap-xhdpi app/src/main/res/mipmap-xxhdpi app/src/main/res/mipmap-xxxhdpi

LATEST_IMG=$(find /sdcard/DCIM /sdcard/Pictures /sdcard/Download -maxdepth 3 -type f \( -iname "*.jpg" -o -iname "*.jpeg" -o -iname "*.png" -o -iname "*.webp" \) 2>/dev/null | xargs ls -t 2>/dev/null | head -n 1)

if [ -n "$LATEST_IMG" ]; then
  rm -f app/src/main/res/mipmap-*/ic_launcher*
  rm -rf app/src/main/res/mipmap-anydpi-v26

  python3 -c '
import os, sys, shutil
src = sys.argv[1]
sizes = {
    "mipmap-mdpi": 48,
    "mipmap-hdpi": 72,
    "mipmap-xhdpi": 96,
    "mipmap-xxhdpi": 144,
    "mipmap-xxxhdpi": 192,
}
try:
    from PIL import Image
    im = Image.open(src).convert("RGBA")
    w, h = im.size
    side = min(w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    im = im.crop((left, top, left + side, top + side))
    for folder, px in sizes.items():
        out_dir = os.path.join("app/src/main/res", folder)
        os.makedirs(out_dir, exist_ok=True)
        im.resize((px, px), Image.LANCZOS).save(os.path.join(out_dir, "ic_launcher.png"), "PNG")
        im.resize((px, px), Image.LANCZOS).save(os.path.join(out_dir, "ic_launcher_round.png"), "PNG")
except Exception:
    for folder in sizes:
        out_dir = os.path.join("app/src/main/res", folder)
        os.makedirs(out_dir, exist_ok=True)
        shutil.copy2(src, os.path.join(out_dir, "ic_launcher.png"))
        shutil.copy2(src, os.path.join(out_dir, "ic_launcher_round.png"))
' "$LATEST_IMG"
fi

if [ -f "app/src/main/res/values/strings.xml" ]; then
  python3 -c '
import re, pathlib
p = pathlib.Path("app/src/main/res/values/strings.xml")
txt = p.read_text(encoding="utf-8")
if re.search(r"<string\s+name=\"app_name\">.*?</string>", txt):
    txt = re.sub(r"<string\s+name=\"app_name\">.*?</string>", "<string name=\"app_name\">Server on</string>", txt)
else:
    txt = txt.replace("</resources>", "    <string name=\"app_name\">Server on</string>\n</resources>")
p.write_text(txt, encoding="utf-8")
'
fi

cat << 'EOF' > app/src/main/assets/panel.html
<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Server on</title>
  <style>
    :root {
      --bg: #050505;
      --card: #0c0b07;
      --card-2: #14120a;
      --border: #2e2509;
      --yellow: #f5b800;
      --yellow-bright: #ffd426;
      --yellow-dim: #241c05;
      --text: #f7f4e8;
      --muted: #a69b74;
      --danger: #e53948;
      --warn: #ff9f1c;
    }
    * { box-sizing: border-box; font-family: "Segoe UI", Tahoma, sans-serif; }
    body { margin: 0; padding: 12px; background: var(--bg); color: var(--text); -webkit-tap-highlight-color: transparent; }
    .box { max-width: 520px; margin: 0 auto 10px; background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 12px; }
    h3.panel-title { margin: 0 0 10px; font-size: 14px; font-weight: 800; color: var(--yellow); border-bottom: 1px solid #261e07; padding-bottom: 7px; }
    label { display: block; font-size: 12px; color: var(--muted); margin: 10px 0 5px; }
    input, textarea { width: 100%; background: #070603; color: var(--text); border: 1px solid #33290b; border-radius: 9px; padding: 9px 11px; font-size: 13px; outline: none; }
    input:focus, textarea:focus { border-color: var(--yellow); }
    textarea.txt-box { min-height: 52px; margin-top: 6px; resize: vertical; }
    button { border: 0; border-radius: 8px; padding: 8px 12px; font-size: 12px; font-weight: bold; cursor: pointer; color: #120d00; background: var(--yellow); }
    .btn-dark { background: #141108; color: var(--text); border: 1px solid #33290b; }
    .btn-yellow { background: var(--yellow); color: #120d00; }
    .btn-warn { background: var(--warn); color: #120d00; }
    .btn-red { background: var(--danger); color: #fff; }
    .mini { width: auto; padding: 5px 10px; font-size: 11px; margin-top: 0; }
    .row { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; margin-top: 6px; }
    .grid-3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; }
    .stat { background: var(--card-2); border: 1px solid #2a2108; border-radius: 8px; padding: 8px; text-align: center; }
    .stat .v { font-size: 15px; font-weight: 800; color: var(--yellow); }
    .stat .k { font-size: 11px; color: var(--muted); margin-top: 2px; }
    .item { background: var(--card-2); border: 1px solid #2a2108; border-radius: 8px; padding: 8px; margin-top: 8px; font-size: 12px; line-height: 1.7; }
    .item.active-acc { border-color: var(--yellow); background: var(--yellow-dim); }
    .small { font-size: 12px; color: var(--muted); margin-top: 6px; word-break: break-word; }
    .ok-txt { color: var(--yellow-bright); font-size: 12px; margin-top: 6px; }
    .dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-left: 6px; background: var(--warn); }
    .dot.on { background: var(--yellow); }
    .top-tab { flex: 1; background: #100d05; color: var(--muted); border: 1px solid #2c2309; }
    .top-tab.active { background: var(--yellow); color: #120d00; border-color: var(--yellow); }
    .chat-list { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 6px; max-height: 105px; overflow-y: auto; }
    .cbtn { background: #141108; color: var(--text); border: 1px solid #33290b; padding: 4px 8px; font-size: 11px; }
    .preview-box { background: #080703; border: 1px dashed #4a3b0d; border-radius: 8px; padding: 8px; margin-top: 8px; font-size: 12px; display: none; }
    .terminal-box { background: #040403; border: 1px solid #3a2e0a; border-radius: 9px; padding: 9px; font-family: Consolas, "Courier New", monospace; font-size: 11px; line-height: 1.6; color: var(--yellow-bright); max-height: 220px; overflow-y: auto; white-space: pre-wrap; word-break: break-word; direction: ltr; text-align: left; }
  </style>
</head>
<body>
  <div id="mainPanel">
    <div class="box">
      <div class="row" style="justify-content:space-between;">
        <div>
          <div style="font-weight:800; font-size:15px; color:var(--yellow);">Server on</div>
          <div id="connStatus" class="small"><span id="connDot" class="dot"></span>در حال اتصال به سرور...</div>
        </div>
        <div class="small">پینگ: <b id="pingVal" style="color:var(--yellow);">-</b></div>
      </div>
      <div class="small">سرور: <span id="apiUrlLabel" dir="ltr" style="color:var(--yellow);">-</span></div>
      <div class="row">
        <input id="apiBaseInp" type="text" dir="ltr" placeholder="https://..." style="flex:1;" />
        <button type="button" class="mini btn-yellow" onclick="saveApiBase()">ذخیره سرور</button>
      </div>
      <div class="grid-3" style="margin-top:8px;">
        <div class="stat"><div id="runCnt" class="v">0</div><div class="k">فعال روی سرور</div></div>
        <div class="stat"><div id="okCnt" class="v">0</div><div class="k">ارسال موفق</div></div>
        <div class="stat"><div id="replyCnt" class="v">0</div><div class="k">ریپلای فعال</div></div>
      </div>
    </div>

    <div class="box">
      <h3 class="panel-title">اتصال اکانت سروش به سرور</h3>
      <label>شماره تلفن:</label>
      <input id="phoneInp" type="text" placeholder="+98912..." dir="ltr" />
      <button type="button" id="sendCodeBtn" onclick="sendPhone()">ارسال کد</button>
      <div id="codeWrap" style="display:none; margin-top:8px;">
        <label>کد تایید:</label>
        <input id="codeInp" type="text" placeholder="کد را وارد کنید" dir="ltr" />
        <button type="button" id="verifyCodeBtn" class="btn-yellow" onclick="verifyCode()">تایید کد</button>
      </div>
      <div id="authMsg" class="small">-</div>
      <div class="small" style="margin-top:10px; color:var(--yellow);">اکانت‌های ثبت‌شده:</div>
      <div id="accList"><div class="small">اکانتی ثبت نشده است.</div></div>
    </div>

    <div class="box">
      <div class="row" style="margin-top:0;">
        <button type="button" id="tabSpam" class="top-tab active" onclick="setMode('spam')">ارسال پیام</button>
        <button type="button" id="tabForward" class="top-tab" onclick="setMode('forward')">فوروارد</button>
        <button type="button" id="tabReply" class="top-tab" onclick="setMode('reply')">ریپلای</button>
      </div>

      <div class="row">
        <button type="button" class="mini btn-dark" onclick="fetchChats('group')">دریافت گروه</button>
        <button type="button" class="mini btn-dark" onclick="fetchChats('private')">دریافت شخصی</button>
      </div>
      <div id="chatsBox" class="chat-list"></div>

      <div id="spamSection">
        <label>مقصد ارسال پیام:</label>
        <input id="spamTargetInp" type="text" placeholder="گروه یا پی‌وی را انتخاب یا وارد کنید" />
        <div class="row" style="justify-content:space-between;">
          <label style="margin:0;">متن‌ها:</label>
          <button type="button" class="mini btn-dark" onclick="addTextField('spamTextsList')">+ افزودن متن جدید</button>
        </div>
        <div id="spamTextsList"><textarea class="txt-box" placeholder="متن را وارد کنید..."></textarea></div>
        <div class="row">
          <div style="flex:1;"><label>فاصله زمانی (ثانیه):</label><input id="spamSecInp" type="number" value="1" min="0.05" step="0.1" /></div>
          <div style="flex:1;"><label>تعداد کل (0 = نامحدود):</label><input id="spamMaxInp" type="number" value="10" min="0" /></div>
        </div>
        <div class="row" style="margin-top:10px;">
          <button type="button" class="btn-yellow" style="flex:1;" onclick="addSpamJob()">شروع ارسال پیام</button>
          <button type="button" class="btn-dark" onclick="resetSpamForm()">فرم جدید</button>
        </div>
        <div id="spamMsg" class="small"></div>
      </div>

      <div id="forwardSection" style="display:none;">
        <label>مقصد فوروارد:</label>
        <input id="fwdTargetInp" type="text" placeholder="مقصد را انتخاب یا وارد کنید" />
        <label>لینک پیام سروش پلاس:</label>
        <div class="row">
          <input id="fwdLinkInp" type="text" placeholder="https://splus.ir/..." dir="ltr" style="flex:1;" />
          <button type="button" class="mini btn-yellow" onclick="findFwdMsg()">پیدا کردن پیام</button>
        </div>
        <div id="fwdPreview" class="preview-box">
          <div><b>چت:</b> <span id="fwdChatName">-</span> (<span id="fwdChatId">-</span>) | <b>پیام:</b> #<span id="fwdMsgId">-</span></div>
          <label>محتوای پیام (قابل ویرایش قبل از تایید):</label>
          <textarea id="fwdMsgText" class="txt-box"></textarea>
          <div class="row">
            <button type="button" class="mini btn-yellow" onclick="confirmFwdMsg()">تایید محتوای پیام</button>
            <span id="fwdConfirmStatus" class="ok-txt" style="margin-top:0;"></span>
          </div>
        </div>
        <div class="row">
          <div style="flex:1;"><label>فاصله زمانی (ثانیه):</label><input id="fwdSecInp" type="number" value="1" min="0.05" step="0.1" /></div>
          <div style="flex:1;"><label>تعداد کل (0 = نامحدود):</label><input id="fwdMaxInp" type="number" value="0" min="0" /></div>
        </div>
        <div class="row" style="margin-top:10px;">
          <button type="button" class="btn-yellow" style="flex:1;" onclick="addForwardJob()">شروع فوروارد</button>
          <button type="button" class="btn-dark" onclick="resetForwardForm()">فرم جدید</button>
        </div>
        <div id="fwdMsg" class="small"></div>
      </div>

      <div id="replySection" style="display:none;">
        <label>لینک پیام سروش پلاس:</label>
        <div class="row">
          <input id="replyLinkInp" type="text" placeholder="https://splus.ir/..." dir="ltr" style="flex:1;" />
          <button type="button" class="mini btn-yellow" onclick="findReplyMsg()">پیدا کردن پیام</button>
        </div>
        <div id="replyPreview" class="preview-box">
          <div><b>چت:</b> <span id="replyChatName">-</span> (<span id="replyChatId">-</span>) | <b>پیام:</b> #<span id="replyMsgId">-</span></div>
          <label>محتوای پیام پیدا‌شده:</label>
          <textarea id="replySourceText" class="txt-box" placeholder="محتوای پیام..."></textarea>
          <div class="row">
            <button type="button" class="mini btn-yellow" onclick="confirmReplySource()">تایید محتوای پیام</button>
            <span id="replySourceStatus" class="ok-txt" style="margin-top:0;"></span>
          </div>
        </div>
        <div class="row" style="justify-content:space-between;">
          <label style="margin:0;">متن ریپلای:</label>
          <button type="button" class="mini btn-dark" onclick="addTextField('replyTextsList')">+ افزودن متن جدید</button>
        </div>
        <div id="replyTextsList"><textarea class="txt-box" placeholder="متن ریپلای را وارد کنید..."></textarea></div>
        <div class="row">
          <div style="flex:1;"><label>فاصله زمانی (ثانیه):</label><input id="replySecInp" type="number" value="1" min="0.05" step="0.1" /></div>
          <div style="flex:1;"><label>تعداد کل (0 = نامحدود):</label><input id="replyMaxInp" type="number" value="0" min="0" /></div>
        </div>
        <div class="row" style="margin-top:10px;">
          <button type="button" class="btn-yellow" style="flex:1;" onclick="addReplyJob()">شروع ریپلای</button>
          <button type="button" class="btn-dark" onclick="resetReplyForm()">فرم جدید</button>
        </div>
        <div id="replyMsg" class="small"></div>
      </div>
    </div>

    <div class="box">
      <h3 class="panel-title">لیست تسک‌های ثبت‌شده روی سرور</h3>
      <div id="jobsList"><div class="small">تسکی ثبت نشده است.</div></div>
    </div>

    <div class="box">
      <div class="row" style="justify-content:space-between; margin-top:0;">
        <h3 class="panel-title" style="border-bottom:0; margin-bottom:0; padding-bottom:0;">ترمینال زنده سرور</h3>
        <button type="button" class="mini btn-dark" onclick="clearServerLogs()">پاک کردن ترمینال</button>
      </div>
      <div id="serverTerminal" class="terminal-box" style="margin-top:8px;">[boot] connecting terminal...</div>
    </div>
  </div>

  <script>
    const DEFAULT_API = "https://soro-32h1.onrender.com";
    let API_BASE = localStorage.getItem("soroush_api_base") || DEFAULT_API;
    let mode = "spam";
    let isPolling = false;
    let lastState = { accounts: [], active_acc_key: "", jobs: [], server_logs: [] };
    let fwdConfirmed = false;
    let fwdMeta = { chat_id: "", channel_name: "", msg_id: 0, text: "", link: "" };
    let replyConfirmed = false;
    let replyMeta = { chat_id: "", channel_name: "", msg_id: 0, text: "", link: "" };

    function esc(s) {
      return String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
    }

    function syncApiLabels() {
      document.getElementById("apiUrlLabel").innerText = API_BASE;
      document.getElementById("apiBaseInp").value = API_BASE;
    }

    function saveApiBase() {
      const val = document.getElementById("apiBaseInp").value.trim().replace(/\/+$/, "");
      if (!val) return;
      API_BASE = val;
      localStorage.setItem("soroush_api_base", API_BASE);
      syncApiLabels();
      pollState();
    }

    async function api(path, timeoutMs = 15000) {
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), timeoutMs);
      try {
        const res = await fetch(API_BASE + path, { cache: "no-store", signal: ctrl.signal });
        if (!res.ok) throw new Error("HTTP " + res.status);
        return await res.json();
      } finally {
        clearTimeout(timer);
      }
    }

    function addTextField(containerId) {
      const box = document.getElementById(containerId);
      const ta = document.createElement("textarea");
      ta.className = "txt-box";
      ta.placeholder = "متن جدید را وارد کنید...";
      box.appendChild(ta);
    }

    function collectTexts(containerId) {
      return Array.from(document.querySelectorAll(`#${containerId} textarea`)).map(el => el.value.trim()).filter(Boolean);
    }

    function resetSingleFieldList(containerId, ph) {
      document.getElementById(containerId).innerHTML = `<textarea class="txt-box" placeholder="${esc(ph)}"></textarea>`;
    }

    function setMode(m) {
      mode = m;
      document.getElementById("tabSpam").className = "top-tab" + (m === "spam" ? " active" : "");
      document.getElementById("tabForward").className = "top-tab" + (m === "forward" ? " active" : "");
      document.getElementById("tabReply").className = "top-tab" + (m === "reply" ? " active" : "");
      document.getElementById("spamSection").style.display = m === "spam" ? "block" : "none";
      document.getElementById("forwardSection").style.display = m === "forward" ? "block" : "none";
      document.getElementById("replySection").style.display = m === "reply" ? "block" : "none";
    }

    function fillTargetInput(val) {
      if (mode === "forward") document.getElementById("fwdTargetInp").value = val;
      else if (mode === "spam") document.getElementById("spamTargetInp").value = val;
      else if (mode === "reply") {
        replyMeta.chat_id = val;
        document.getElementById("replyChatId").innerText = val;
        document.getElementById("replyPreview").style.display = "block";
      }
    }

    async function sendPhone() {
      const p = document.getElementById("phoneInp").value.trim();
      if (!p) return;
      const btn = document.getElementById("sendCodeBtn");
      btn.disabled = true;
      document.getElementById("authMsg").innerText = "در حال ارسال کد...";
      try {
        const out = await api("/api/send_phone?phone=" + encodeURIComponent(p), 20000);
        document.getElementById("authMsg").innerText = out.auth_msg || out.msg || "";
        if (out.ok !== false) {
          document.getElementById("codeWrap").style.display = "block";
        }
      } catch (e) {
        document.getElementById("authMsg").innerText = "خطا در ارتباط با سرور: " + e.message;
      } finally {
        btn.disabled = false;
        await pollState();
      }
    }

    async function verifyCode() {
      const c = document.getElementById("codeInp").value.trim();
      if (!c) return;
      const btn = document.getElementById("verifyCodeBtn");
      btn.disabled = true;
      document.getElementById("authMsg").innerText = "در حال تایید کد...";
      try {
        const out = await api("/api/verify_code?code=" + encodeURIComponent(c), 20000);
        document.getElementById("authMsg").innerText = out.auth_msg || out.msg || "";
        if (out.ok) {
          document.getElementById("codeInp").value = "";
          document.getElementById("codeWrap").style.display = "none";
        }
      } catch (e) {
        document.getElementById("authMsg").innerText = "خطا در تایید کد: " + e.message;
      } finally {
        btn.disabled = false;
        await pollState();
      }
    }

    async function switchAcc(key) {
      await api("/api/switch_account?key=" + encodeURIComponent(key));
      await pollState();
    }

    async function delAcc(idx) {
      await api("/api/del_account?index=" + encodeURIComponent(idx));
      await pollState();
    }

    async function fetchChats(kind) {
      const box = document.getElementById("chatsBox");
      box.innerHTML = '<span class="small">در حال دریافت...</span>';
      try {
        const arr = await api(`/api/groups?acc_key=${encodeURIComponent(lastState.active_acc_key || "")}&kind=${encodeURIComponent(kind)}`);
        if (!Array.isArray(arr) || !arr.length) {
          box.innerHTML = '<span class="small">موردی یافت نشد</span>';
          return;
        }
        box.innerHTML = arr.slice(0, 35).map(ch => {
          const idVal = String(ch.id || "").replace(/'/g, "\\'");
          const lbl = `${kind === "group" ? "[گروه]" : "[پی‌وی]"} ${ch.name || ch.id}`;
          return `<button type="button" class="cbtn" onclick="fillTargetInput('${idVal}')">${esc(lbl)}</button>`;
        }).join("");
      } catch (e) {
        box.innerHTML = '<span class="small">خطا در دریافت لیست</span>';
      }
    }

    function resetSpamForm() {
      document.getElementById("spamTargetInp").value = "";
      resetSingleFieldList("spamTextsList", "متن را وارد کنید...");
      document.getElementById("spamMaxInp").value = "10";
      document.getElementById("spamMsg").innerText = "فرم آماده است.";
    }

    function resetForwardForm() {
      document.getElementById("fwdTargetInp").value = "";
      document.getElementById("fwdLinkInp").value = "";
      document.getElementById("fwdMsgText").value = "";
      document.getElementById("fwdMaxInp").value = "0";
      document.getElementById("fwdPreview").style.display = "none";
      document.getElementById("fwdConfirmStatus").innerText = "";
      fwdConfirmed = false;
      fwdMeta = { chat_id: "", channel_name: "", msg_id: 0, text: "", link: "" };
      document.getElementById("fwdMsg").innerText = "فرم آماده است.";
    }

    function resetReplyForm() {
      document.getElementById("replyLinkInp").value = "";
      document.getElementById("replySourceText").value = "";
      document.getElementById("replyChatName").innerText = "-";
      document.getElementById("replyChatId").innerText = "-";
      document.getElementById("replyMsgId").innerText = "-";
      document.getElementById("replyPreview").style.display = "none";
      document.getElementById("replySourceStatus").innerText = "";
      resetSingleFieldList("replyTextsList", "متن ریپلای را وارد کنید...");
      document.getElementById("replyMaxInp").value = "0";
      replyConfirmed = false;
      replyMeta = { chat_id: "", channel_name: "", msg_id: 0, text: "", link: "" };
      document.getElementById("replyMsg").innerText = "فرم آماده است.";
    }

    async function findFwdMsg() {
      const link = document.getElementById("fwdLinkInp").value.trim();
      if (!link) return;
      fwdConfirmed = false;
      document.getElementById("fwdConfirmStatus").innerText = "";
      document.getElementById("fwdPreview").style.display = "block";
      document.getElementById("fwdChatName").innerText = "در حال جستجو...";
      const data = await api(`/api/fetch_msg?link=${encodeURIComponent(link)}&acc_key=${encodeURIComponent(lastState.active_acc_key || "")}`);
      fwdMeta = { chat_id: data.chat_id || "", channel_name: data.channel_name || data.chat_id || "", msg_id: data.msg_id || 0, text: data.text || "", link: data.link || link };
      document.getElementById("fwdChatName").innerText = fwdMeta.channel_name;
      document.getElementById("fwdChatId").innerText = fwdMeta.chat_id;
      document.getElementById("fwdMsgId").innerText = fwdMeta.msg_id;
      document.getElementById("fwdMsgText").value = fwdMeta.text;
      document.getElementById("fwdConfirmStatus").innerText = data.source_label || "";
    }

    function confirmFwdMsg() {
      fwdMeta.text = document.getElementById("fwdMsgText").value.trim();
      fwdConfirmed = true;
      document.getElementById("fwdConfirmStatus").innerText = "تایید شد ✓";
    }

    async function findReplyMsg() {
      const link = document.getElementById("replyLinkInp").value.trim();
      if (!link) return;
      replyConfirmed = false;
      document.getElementById("replySourceStatus").innerText = "";
      document.getElementById("replyPreview").style.display = "block";
      document.getElementById("replyChatName").innerText = "در حال جستجو...";
      const data = await api(`/api/fetch_msg?link=${encodeURIComponent(link)}&acc_key=${encodeURIComponent(lastState.active_acc_key || "")}`);
      replyMeta = { chat_id: data.chat_id || "", channel_name: data.channel_name || data.chat_id || "", msg_id: data.msg_id || 0, text: data.text || "", link: data.link || link };
      document.getElementById("replyChatName").innerText = replyMeta.channel_name;
      document.getElementById("replyChatId").innerText = replyMeta.chat_id;
      document.getElementById("replyMsgId").innerText = replyMeta.msg_id;
      document.getElementById("replySourceText").value = replyMeta.text;
      document.getElementById("replySourceStatus").innerText = data.source_label || "";
    }

    function confirmReplySource() {
      replyMeta.text = document.getElementById("replySourceText").value.trim();
      replyConfirmed = true;
      document.getElementById("replySourceStatus").innerText = "تایید شد ✓";
    }

    async function addSpamJob() {
      const msgEl = document.getElementById("spamMsg");
      const target = document.getElementById("spamTargetInp").value.trim();
      const delaySec = Math.max(0.05, Number(document.getElementById("spamSecInp").value || 1));
      const maxCount = Math.max(0, Number(document.getElementById("spamMaxInp").value || 0));
      const texts = collectTexts("spamTextsList");
      if (!target || !texts.length) { msgEl.innerText = "مقصد و متن را وارد کنید."; return; }
      const out = await api(`/api/add_job?mode=spam&acc_key=${encodeURIComponent(lastState.active_acc_key || "")}&targets=${encodeURIComponent(target)}&delay_sec=${encodeURIComponent(delaySec)}&max_count=${encodeURIComponent(maxCount)}&texts=${encodeURIComponent(JSON.stringify(texts))}`);
      msgEl.innerText = out.msg || "ثبت شد.";
      await pollState();
    }

    async function addForwardJob() {
      const msgEl = document.getElementById("fwdMsg");
      const target = document.getElementById("fwdTargetInp").value.trim();
      const linkVal = document.getElementById("fwdLinkInp").value.trim();
      const delaySec = Math.max(0.05, Number(document.getElementById("fwdSecInp").value || 1));
      const maxCount = Math.max(0, Number(document.getElementById("fwdMaxInp").value || 0));
      if (!target || !linkVal) { msgEl.innerText = "مقصد و لینک را وارد کنید."; return; }
      if (!fwdConfirmed) { msgEl.innerText = "ابتدا پیام را پیدا و تایید کنید."; return; }
      const payload = document.getElementById("fwdMsgText").value.trim() || fwdMeta.text || "";
      const out = await api(`/api/add_job?mode=forward&acc_key=${encodeURIComponent(lastState.active_acc_key || "")}&targets=${encodeURIComponent(target)}&delay_sec=${encodeURIComponent(delaySec)}&max_count=${encodeURIComponent(maxCount)}&link=${encodeURIComponent(linkVal)}&source_chat=${encodeURIComponent(fwdMeta.chat_id)}&msg_id=${encodeURIComponent(fwdMeta.msg_id)}&payload=${encodeURIComponent(payload)}`);
      msgEl.innerText = out.msg || "ثبت شد.";
      await pollState();
    }

    async function addReplyJob() {
      const msgEl = document.getElementById("replyMsg");
      const linkVal = document.getElementById("replyLinkInp").value.trim();
      const delaySec = Math.max(0.05, Number(document.getElementById("replySecInp").value || 1));
      const maxCount = Math.max(0, Number(document.getElementById("replyMaxInp").value || 0));
      const texts = collectTexts("replyTextsList");
      if (!linkVal) { msgEl.innerText = "لینک پیام را وارد کنید."; return; }
      if (!replyConfirmed) { msgEl.innerText = "ابتدا پیام را پیدا و تایید کنید."; return; }
      if (!texts.length) { msgEl.innerText = "متن ریپلای را وارد کنید."; return; }
      const out = await api(`/api/add_job?mode=reply&acc_key=${encodeURIComponent(lastState.active_acc_key || "")}&targets=${encodeURIComponent(replyMeta.chat_id)}&source_chat=${encodeURIComponent(replyMeta.chat_id)}&msg_id=${encodeURIComponent(replyMeta.msg_id)}&link=${encodeURIComponent(linkVal)}&delay_sec=${encodeURIComponent(delaySec)}&max_count=${encodeURIComponent(maxCount)}&texts=${encodeURIComponent(JSON.stringify(texts))}`);
      msgEl.innerText = out.msg || "ثبت شد.";
      await pollState();
    }

    async function ctrlJob(id, act) {
      await api(`/api/job_ctrl?id=${encodeURIComponent(id)}&act=${encodeURIComponent(act)}`);
      await pollState();
    }

    async function clearServerLogs() {
      await api("/api/clear_logs");
      await pollState();
    }

    function renderUI() {
      const accs = Array.isArray(lastState.accounts) ? lastState.accounts : [];
      const jobs = Array.isArray(lastState.jobs) ? lastState.jobs : [];
      const logs = Array.isArray(lastState.server_logs) ? lastState.server_logs : [];

      document.getElementById("pingVal").innerText = lastState.ping || "-";
      document.getElementById("authMsg").innerText = lastState.auth_msg || "";
      document.getElementById("runCnt").innerText = jobs.filter(j => j.running).length;
      document.getElementById("okCnt").innerText = jobs.reduce((s, j) => s + (Number(j.ok) || 0), 0);
      document.getElementById("replyCnt").innerText = jobs.filter(j => j.running && j.mode === "reply").length;

      document.getElementById("accList").innerHTML = !accs.length
        ? '<div class="small">اکانتی ثبت نشده است.</div>'
        : accs.map((a, idx) => {
            const isAct = a.active || a.key === lastState.active_acc_key;
            return `<div class="item ${isAct ? "active-acc" : ""}">
              <div class="row" style="justify-content:space-between; margin-top:0;">
                <div><b>${esc(a.name || a.phone || a.key)}</b> <span class="small" dir="ltr">${esc(a.phone || "")}</span></div>
                <div class="row" style="margin-top:0;">
                  ${!isAct ? `<button type="button" class="mini btn-yellow" onclick="switchAcc('${esc(a.key)}')">انتخاب</button>` : `<span class="ok-txt" style="margin-top:0;">فعال</span>`}
                  <button type="button" class="mini btn-red" onclick="delAcc(${idx})">حذف</button>
                </div>
              </div>
            </div>`;
          }).join("");

      document.getElementById("jobsList").innerHTML = !jobs.length
        ? '<div class="small">تسکی ثبت نشده است.</div>'
        : jobs.map(j => {
            const modeLabel = j.mode === "forward" ? "فوروارد" : (j.mode === "reply" ? "ریپلای" : "ارسال پیام");
            const secVal = Number(j.delay_sec || 1);
            const maxC = Number(j.max_count || 0);
            const okC = Number(j.ok || 0);
            const remC = maxC > 0 ? Math.max(0, maxC - okC) : null;
            const countTxt = maxC > 0 ? ` | باقی‌مانده: <b>${remC}</b> از ${maxC}` : " | نامحدود";
            return `<div class="item">
              <div class="row" style="justify-content:space-between; margin-top:0;">
                <div><b>#${esc(j.id)} [${modeLabel}]</b> — ${esc(j.acc_label || j.acc_key)}</div>
                <div class="row" style="margin-top:0;">
                  <button type="button" class="mini ${j.running ? "btn-warn" : "btn-yellow"}" onclick="ctrlJob('${esc(j.id)}','toggle')">${j.running ? "توقف" : "ادامه"}</button>
                  <button type="button" class="mini btn-red" onclick="ctrlJob('${esc(j.id)}','delete')">حذف</button>
                </div>
              </div>
              <div>مقصد: ${esc((j.targets || []).join(", "))} | هر <b>${secVal}</b> ثانیه${countTxt}</div>
              <div>ارسال‌شده: ${okC} | خطا: ${j.fail || 0}</div>
              <div class="small">${esc(j.last_error ? "تلاش مجدد: " + j.last_error : (j.heal_state || "فعال"))}</div>
            </div>`;
          }).join("");

      const termEl = document.getElementById("serverTerminal");
      if (logs.length) {
        termEl.textContent = logs.join("\n");
        termEl.scrollTop = termEl.scrollHeight;
      }
    }

    async function pollState() {
      if (isPolling) return;
      isPolling = true;
      try {
        const t0 = performance.now();
        const data = await api("/api/state", 8000);
        const rtt = Math.max(1, Math.round(performance.now() - t0));
        lastState = { ...lastState, ...data, ping: `${rtt} ms` };
        document.getElementById("connDot").className = "dot on";
        document.getElementById("connStatus").innerHTML = '<span id="connDot" class="dot on"></span>متصل به سرور';
        renderUI();
      } catch (e) {
        document.getElementById("connDot").className = "dot";
        document.getElementById("connStatus").innerHTML = '<span id="connDot" class="dot"></span>در حال تلاش مجدد...';
      } finally {
        isPolling = false;
      }
    }

    syncApiLabels();
    pollState();
    setInterval(pollState, 1200);
  </script>
</body>
</html>
EOF

git add . && git commit -m "Rebuild Soroush client and panel with reliable auth, send, forward, reply, and exact interval countdown" && git push -u origin main
