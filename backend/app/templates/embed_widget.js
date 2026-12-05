(function () {
  var script = document.currentScript;
  if (!script) return;
  var key = script.getAttribute("data-key") || "";
  if (!key) return;
  var origin = script.getAttribute("data-api") || new URL(script.src).origin;
  var api = origin.replace(/\/$/, "") + "/api/v1";
  var storageKey = "ka_embed_session_" + key.slice(-6);
  var sessionId = localStorage.getItem(storageKey);
  if (!sessionId) {
    sessionId = (crypto.randomUUID && crypto.randomUUID()) ||
      "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, function (c) {
        var r = (Math.random() * 16) | 0;
        return (c === "x" ? r : (r & 0x3) | 0x8).toString(16);
      });
    localStorage.setItem(storageKey, sessionId);
  }

  var host = document.createElement("div");
  host.style.cssText = "position:fixed;z-index:2147483000;right:20px;bottom:20px;";
  document.body.appendChild(host);
  var root = host.attachShadow({ mode: "open" });
  root.innerHTML =
    '<style>' +
    ':host{all:initial}' +
    '*{box-sizing:border-box;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}' +
    '.fab{width:52px;height:52px;border-radius:50%;border:0;cursor:pointer;background:#0f766e;color:#fff;font-size:22px;box-shadow:0 6px 24px rgba(15,23,42,.24)}' +
    '.panel{width:min(380px,calc(100vw - 32px));height:min(560px,calc(100vh - 96px));background:#fff;border-radius:16px;box-shadow:0 16px 48px rgba(15,23,42,.24);display:none;flex-direction:column;overflow:hidden;border:1px solid #e2e8f0}' +
    '.panel.open{display:flex}' +
    '.head{display:flex;align-items:center;gap:8px;padding:12px 14px;background:#0f766e;color:#fff}' +
    '.dot{width:8px;height:8px;border-radius:50%;background:#86efac}' +
    '.title{font-size:14px;font-weight:600;flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}' +
    '.close{border:0;background:transparent;color:#fff;font-size:18px;cursor:pointer;line-height:1}' +
    '.body{flex:1;overflow-y:auto;padding:14px;background:#f8fafc;display:flex;flex-direction:column;gap:10px}' +
    '.msg{max-width:86%;padding:9px 12px;border-radius:12px;font-size:13px;line-height:1.6;white-space:pre-wrap;word-break:break-word}' +
    '.user{align-self:flex-end;background:#0f766e;color:#fff;border-bottom-right-radius:4px}' +
    '.bot{align-self:flex-start;background:#fff;color:#0f172a;border:1px solid #e2e8f0;border-bottom-left-radius:4px}' +
    '.cites{font-size:11px;color:#64748b;margin-top:4px}' +
    '.err{font-size:12px;color:#b91c1c;text-align:center}' +
    '.form{display:flex;gap:8px;padding:10px;border-top:1px solid #e2e8f0;background:#fff}' +
    '.form input{flex:1;border:1px solid #cbd5e1;border-radius:10px;padding:9px 11px;font-size:13px;outline:none}' +
    '.form input:focus{border-color:#0f766e}' +
    '.form button{border:0;border-radius:10px;background:#0f766e;color:#fff;padding:0 14px;font-size:13px;cursor:pointer}' +
    '.form button:disabled{opacity:.5;cursor:default}' +
    '</style>' +
    '<button class="fab" aria-label="打开问答">💬</button>' +
    '<section class="panel" role="dialog" aria-label="站点问答">' +
    '  <div class="head"><span class="dot"></span><span class="title">在线问答</span><button class="close" aria-label="关闭">×</button></div>' +
    '  <div class="body"><div class="msg bot">你好，我可以基于本站文档回答问题。</div></div>' +
    '  <form class="form"><input placeholder="输入你的问题…" maxlength="2000" /><button type="submit">发送</button></form>' +
    '</section>';

  var fab = root.querySelector(".fab");
  var panel = root.querySelector(".panel");
  var closeBtn = root.querySelector(".close");
  var body = root.querySelector(".body");
  var form = root.querySelector(".form");
  var input = root.querySelector("input");
  var submit = root.querySelector("button[type=submit]");
  var busy = false;

  function append(role, text) {
    var el = document.createElement("div");
    el.className = "msg " + role;
    el.textContent = text;
    body.appendChild(el);
    body.scrollTop = body.scrollHeight;
    return el;
  }

  function toggle(open) {
    panel.classList.toggle("open", open);
    fab.style.display = open ? "none" : "block";
    if (open) input.focus();
  }

  fab.addEventListener("click", function () { toggle(true); });
  closeBtn.addEventListener("click", function () { toggle(false); });

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    var question = input.value.trim();
    if (!question || busy) return;
    input.value = "";
    append("user", question);
    busy = true;
    submit.disabled = true;
    var placeholder = append("bot", "正在检索资料…");
    fetch(api + "/embed/" + encodeURIComponent(key) + "/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: question, session_id: sessionId })
    })
      .then(function (response) {
        return response.json().then(function (data) {
          if (!response.ok) throw new Error(data.detail || "请求失败");
          return data;
        });
      })
      .then(function (data) {
        placeholder.textContent = data.answer || "（无回答）";
        if (data.citations && data.citations.length) {
          var cites = document.createElement("div");
          cites.className = "cites";
          cites.textContent = "来源：" + data.citations.slice(0, 4).map(function (c) {
            return "《" + (c.title || "文档") + "》";
          }).join("、");
          placeholder.appendChild(cites);
        }
      })
      .catch(function (error) {
        placeholder.textContent = "抱歉，" + (error.message || "服务暂时不可用");
        placeholder.style.color = "#b91c1c";
      })
      .finally(function () {
        busy = false;
        submit.disabled = false;
        body.scrollTop = body.scrollHeight;
      });
  });
})();
