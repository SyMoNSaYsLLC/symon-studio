"use strict";
const el = id => document.getElementById(id);
const textNode = (tag, text, cls) => {
  const node = document.createElement(tag);
  node.textContent = text;
  if (cls) node.className = cls;
  return node;
};
async function api(path, data) {
  const res = await fetch(path, data === undefined ? {} : {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(data)
  });
  if (!res.ok) throw Error((await res.json()).detail || "Request failed.");
  return res.json();
}
let chat = null, busy = false, catalogSignature = "";
function view() {
  const links = location.hash === "#connectors";
  el("chat-pane").hidden = links;
  el("links-pane").hidden = !links;
  el("links-tab").classList.toggle("on", links);
  el("chat-tab").classList.toggle("on", !links);
  if (links) refreshConnectors().catch(showConnectorError);
}
window.addEventListener("hashchange", view);
function turn(who, content) {
  el("welcome").hidden = true;
  // Adapted from paint() in SyMoNeuRaL-Server/frontend/site/pages/chat.html.
  const wrap = document.createElement("article");
  wrap.className = "cu-turn " + (who === "You" ? "you" : "bot");
  const label = textNode("div", who, "cu-who");
  const msg = textNode("div", content, "cu-msg");
  wrap.appendChild(label);
  wrap.appendChild(msg);
  el("transcript").appendChild(wrap);
  return msg;
}
function toolEvent(event) {
  const node = textNode("p", event.status + " · " + event.name, "tool-event");
  node.classList.toggle("failed", event.status === "Failed");
  el("transcript").append(node);
  return node;
}
async function history() {
  const chats = await api("/api/chats");
  el("history").replaceChildren();
  if (!chats.length) el("history").append(textNode("li","No saved conversations","cu-histnone"));
  for (const row of chats) {
    const button = textNode("button", row.title, "cu-histbtn" + (row.id === chat ? " on" : ""));
    button.disabled = busy;
    button.onclick = async () => {
      if (busy) return;
      try {
        const turns = await api("/api/chats/" + row.id);
        if (busy) return;
        chat = row.id;
        el("transcript").replaceChildren();
        for (const t of turns) { turn("You", t.prompt); t.tools.forEach(toolEvent); turn("Symon", t.answer); }
        el("chat-status").textContent = "Saved conversation";
        await history();
      } catch (e) { el("chat-status").textContent = e.message; }
    };
    const li = document.createElement("li");
    li.append(button);
    el("history").append(li);
  }
}
el("new").onclick = () => {
  if (busy) return;
  chat = null;
  el("transcript").replaceChildren();
  el("welcome").hidden = false;
  el("chat-status").textContent = "Enter to send · Shift+Enter for a new line";
  el("prompt").focus();
  history().catch(e => el("chat-status").textContent = e.message);
};
el("prompt").onkeydown = e => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); el("compose").requestSubmit(); }
};
el("compose").onsubmit = async e => {
  e.preventDefault();
  const prompt = el("prompt").value.trim();
  if (!prompt || busy) return;
  busy = true;
  el("send").disabled = el("new").disabled = true;
  el("chat-status").textContent = "Generating on GPU…";
  el("prompt").value = "";
  turn("You", prompt);
  let answer, calling, finished = false;
  try {
    const res = await fetch("/api/chat", {method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({chat,prompt})});
    if (!res.ok) throw Error((await res.json()).detail);
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
    let pending = "";
    for (;;) {
      const {done,value} = await reader.read();
      if (done) break;
      pending += value;
      const lines = pending.split("\n");
      pending = lines.pop();
      for (const line of lines) {
        const ev = JSON.parse(line);
        if (ev.kind === "text") {
          if (!answer) answer = turn("Symon", "");
          answer.append(document.createTextNode(ev.text));
        } else if (ev.kind === "tool") {
          if (ev.status === "Calling") { calling = toolEvent(ev); answer = null; }
          else if (calling) { calling.textContent = ev.status + " · " + ev.name; calling.classList.toggle("failed",ev.status === "Failed"); }
        } else if (ev.kind === "done") { chat = ev.chat; finished = true; }
        else if (ev.kind === "error") throw Error(ev.text);
        el("transcript").scrollTop = el("transcript").scrollHeight;
      }
    }
    if (!finished) throw Error("The reply was interrupted.");
    el("chat-status").textContent = "Saved on this PC";
  } catch (err) {
    el("chat-status").textContent = err.message + " · Turn was not saved.";
    if (!el("prompt").value) el("prompt").value = prompt;
  } finally {
    busy = false;
    el("new").disabled = el("send").disabled = false;
    await history();
    el("prompt").focus();
  }
};
function showConnectorError(e) { el("add-status").textContent = e.message; }
async function refreshConnectors() {
  const rows = await api("/api/connectors");
  const count = rows.reduce((n,r) => n + (r.status === "Connected" ? r.enabled.length : 0), 0);
  el("tool-count").textContent = count ? count + (count === 1 ? " tool enabled" : " tools enabled") : "Enable tools";
  const signature = JSON.stringify(rows);
  if (signature === catalogSignature) return;
  catalogSignature = signature;
  const host = el("connectors");
  host.replaceChildren();
  if (!rows.length) host.append(textNode("p","No connectors added.","catalog-status"));
  for (const row of rows) {
    const card = textNode("article","","surface");
    card.append(textNode("h3",row.url), textNode("p", row.status,"catalog-status"));
    const refresh = textNode("button","Discover tools","cta ghost");
    refresh.disabled = ["Discovering","Sign-in required"].includes(row.status);
    refresh.onclick = async () => {
      try { await api("/api/connectors/" + row.id + "/discover",{}); await refreshConnectors(); }
      catch(e) { showConnectorError(e); }
    };
    card.append(refresh);
    if (row.sign_in) {
      const link = textNode("a","Sign in ↗","signin");
      link.href = row.sign_in; link.target = "_blank"; link.rel = "noopener noreferrer";
      card.append(link);
    }
    for (const tool of row.catalog) {
      const label = textNode("label","","tool-option"), check = document.createElement("input");
      check.type = "checkbox"; check.checked = row.enabled.includes(tool.name);
      check.disabled = row.status !== "Connected";
      check.onchange = async () => {
        card.querySelectorAll("input").forEach(i => i.disabled = true);
        const names = check.checked ? [...row.enabled,tool.name] : row.enabled.filter(n => n !== tool.name);
        try { await api("/api/connectors/" + row.id + "/enabled",{names}); }
        catch (e) { showConnectorError(e); }
        catalogSignature = ""; await refreshConnectors();
      };
      label.append(check,document.createTextNode(tool.name),textNode("small",tool.description));
      card.append(label);
    }
    host.append(card);
  }
}
el("add").onsubmit = async e => {
  e.preventDefault();
  const token = el("token").value;
  el("token").value = "";
  try {
    await api("/api/connectors",{url:el("url").value.trim(),token});
    el("add-status").textContent = "Discovery started.";
    await refreshConnectors();
  } catch(err) { showConnectorError(err); }
};
async function gpu() {
  try {
    const h = await api("/health");
    el("gpu").textContent = h.gpu.device.replace("NVIDIA GeForce ", "") + " · " + h.gpu.layers.join("/") + " layers";
    el("gpu").classList.add("ready");
  } catch { el("gpu").textContent = "GPU offline"; el("gpu").classList.remove("ready"); }
}
view(); gpu(); history().catch(e => el("chat-status").textContent = e.message);
refreshConnectors().catch(showConnectorError);
setInterval(() => { if (!el("links-pane").hidden) refreshConnectors().catch(showConnectorError); }, 1200);
setInterval(gpu, 15000);
