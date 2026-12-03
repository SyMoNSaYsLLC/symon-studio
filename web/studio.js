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
let chatTitle = "", loadingChat = false, conversationVersion = 0;
let followReply = true;
const views = {
  chat: ["chat-pane", "chat-tab"], connectors: ["links-pane", "links-tab"],
  plugins: ["plugins-pane", "plugins-tab"], agents: ["agents-pane", "agents-tab"],
  images: ["images-pane", "images-tab"], models: ["models-pane", "models-tab"]
};
let imageModeEnabled = false;
let activeToolPolicy = null, chatToolCount = 0;
const localConnectors = new Map([
  ["stdio://symon/sources", "Symon runtime sources"],
  ["https://drivemcp.googleapis.com/mcp/v1self", "Google Drive"],
  ["https://api.githubcopilot.com/mcp/x/repos/readonly", "GitHub repositories"],
  ["http://127.0.0.1:8766/mcp", "Symon Conda / CUDA"],
  ["https://127.0.0.1:8787/mcp/kalshi", "Symon Kalshi"],
  ["http://127.0.0.1:8767/mcp", "Symon RavenCalc"],
  ["http://127.0.0.1:8768/mcp", "Symon Blockchain"],
  ["https://symoneural.com/mcp/kalshi", "Symon Kalshi"]
]);
const sidebar = el("studio-sidebar"), sidebarToggle = el("sidebar-toggle");
const narrowScreen = window.matchMedia("(max-width: 760px)");
function syncSidebar() {
  const modal = narrowScreen.matches && document.body.classList.contains("sidebar-open");
  const visible = narrowScreen.matches ? modal : !document.body.classList.contains("sidebar-collapsed");
  sidebar.inert = !visible;
  el("studio-stage").inert = modal;
  el("sidebar-backdrop").hidden = !modal;
  sidebarToggle.setAttribute("aria-expanded", String(visible));
  sidebarToggle.title = visible ? "Close sidebar" : "Open sidebar";
  sidebarToggle.setAttribute("aria-label", sidebarToggle.title);
  if (modal) {
    sidebar.setAttribute("role", "dialog");
    sidebar.setAttribute("aria-modal", "true");
  } else {
    sidebar.removeAttribute("role");
    sidebar.removeAttribute("aria-modal");
  }
}
function closeDrawer() {
  if (!document.body.classList.contains("sidebar-open")) return;
  document.body.classList.remove("sidebar-open");
  syncSidebar();
  sidebarToggle.focus();
}
sidebarToggle.onclick = () => {
  if (narrowScreen.matches) {
    document.body.classList.add("sidebar-open");
    syncSidebar();
    (el("sidebar-close") || el("new")).focus();
  } else {
    document.body.classList.toggle("sidebar-collapsed");
    syncSidebar();
  }
};
el("sidebar-close")?.addEventListener("click", closeDrawer);
el("sidebar-backdrop").onclick = closeDrawer;
sidebar.addEventListener("click", e => {
  if (e.target.closest("a[href^='#']") && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey) closeDrawer();
});
document.addEventListener("keydown", e => {
  if (!document.body.classList.contains("sidebar-open")) return;
  if (e.key === "Escape") {
    e.preventDefault();
    closeDrawer();
  } else if (e.key === "Tab") {
    const stops = [...sidebar.querySelectorAll("a[href], button:enabled, input:enabled")].filter(
      node => node.tabIndex >= 0 && node.getClientRects().length
    );
    const first = stops[0], last = stops.at(-1);
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }
});
narrowScreen.addEventListener("change", () => {
  const focusInSidebar = sidebar.contains(document.activeElement);
  document.body.classList.remove("sidebar-open");
  syncSidebar();
  if (focusInSidebar && sidebar.inert) sidebarToggle.focus();
});
syncSidebar();

function currentView() {
  const key = location.hash.slice(1);
  return Object.hasOwn(views, key) && (key !== "images" || imageModeEnabled) ? key : "chat";
}
function showPageTitle(page = currentView()) {
  el("page-title").textContent = page === "chat" ? chatTitle || "New conversation" : el(views[page][1]).textContent.trim();
}
function view() {
  const page = currentView();
  showPageTitle(page);
  for (const [name, [pane, tab]] of Object.entries(views)) {
    const selected = name === page;
    el(pane).hidden = !selected;
    el(tab).classList.toggle("on", selected);
    if (selected) el(tab).setAttribute("aria-current", "page");
    else el(tab).removeAttribute("aria-current");
  }
  if (page === "chat" && followReply) scrollTranscript();
  if (page === "models") refreshProfiles().catch(e => { el("profile-status").textContent = e.message; });
  if (["connectors", "plugins", "agents"].includes(page)) refreshConnectors().catch(showConnectorError);
}
for (const b of document.querySelectorAll("[data-mcp-preset]")) {
  b.onclick = () => { el("stdio-server").value = ""; chooseEndpoint(b.dataset.mcpPreset); };
}
function chooseEndpoint(url) {
  el("url").value = url;
  el("token").value = "";
  el("url").focus();
}
el("stdio-server").onchange = event => chooseEndpoint(event.target.value);
api("/api/stdio-servers").then(ids => {
  for (const id of ids) {
    const entry = textNode("option", localConnectors.get(id) || id.slice("stdio://symon/".length));
    entry.value = id;
    el("stdio-server").append(entry);
  }
  el("stdio-field").hidden = ids.length === 0;
}).catch(showConnectorError);
for (const b of document.querySelectorAll("[data-use-prompt]")) {
  b.onclick = () => { if (!busy) { el("prompt").value = b.dataset.usePrompt; el("prompt").focus(); } };
}
window.addEventListener("hashchange", () => { closeDrawer(); view(); });
function goToChat() {
  closeDrawer();
  if (location.hash !== "#chat") location.hash = "chat";
  view();
}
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
let savedChats = [];
function scrollTranscript() {
  const transcript = el("transcript");
  transcript.scrollTop = transcript.scrollHeight;
}
el("transcript").addEventListener("scroll", e => {
  if (!el("chat-pane").hidden) {
    const list = e.currentTarget;
    followReply = list.scrollHeight - list.scrollTop - list.clientHeight < 48;
  }
});
function updateSendState() {
  el("send").disabled = busy || loadingChat || imageModeEnabled;
}
function renderHistory() {
  const search = el("history-filter").value.trim().toLowerCase();
  const chats = savedChats.filter(row => String(row.title).toLowerCase().includes(search));
  el("history").replaceChildren();
  if (!chats.length) el("history").append(textNode("li",search ? "No matching conversations" : "No saved conversations","cu-histnone"));
  for (const row of chats) {
    const button = textNode("button", "", "cu-histbtn" + (row.id === chat ? " on" : ""));
    button.append(textNode("span", row.title, "history-title"));
    button.title = row.title;
    if (row.id === chat) button.setAttribute("aria-current", "true");
    button.disabled = busy;
    button.onclick = async () => {
      if (busy) return;
      const version = ++conversationVersion;
      goToChat();
      loadingChat = true;
      updateSendState();
      el("chat-status").textContent = "Opening conversation…";
      try {
        const turns = await api("/api/chats/" + row.id);
        if (version !== conversationVersion) return;
        chat = row.id;
        chatTitle = row.title;
        showPageTitle();
        el("prompt").value = "";
        el("vision-file").value = "";
        el("transcript").replaceChildren();
        for (const t of turns) { turn("You", t.prompt); t.tools.forEach(toolEvent); turn("Symon", t.answer); }
        el("chat-status").textContent = "Saved conversation";
        followReply = true;
        scrollTranscript();
        renderHistory();
      } catch (e) {
        if (version === conversationVersion) el("chat-status").textContent = e.message;
      } finally {
        if (version === conversationVersion) { loadingChat = false; updateSendState(); }
      }
    };
    const li = document.createElement("li");
    li.append(button);
    el("history").append(li);
  }
}
async function history() {
  savedChats = await api("/api/chats");
  renderHistory();
}
el("history-filter").oninput = renderHistory;
function composerHint() {
  return imageModeEnabled ? "Saved conversations are available. Relaunch in chat mode to send a message."
    : "Enter to send · Shift+Enter for a new line";
}
el("new").onclick = () => {
  conversationVersion++;
  chat = null;
  chatTitle = "";
  loadingChat = false;
  goToChat();
  el("prompt").value = "";
  el("vision-file").value = "";
  el("transcript").replaceChildren();
  el("welcome").hidden = false;
  el("chat-status").textContent = busy ? "Finishing the previous reply…" : composerHint();
  updateSendState();
  el("prompt").focus();
  renderHistory();
};
el("prompt").onkeydown = e => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); el("compose").requestSubmit(); }
};
el("compose").onsubmit = async e => {
  e.preventDefault();
  const prompt = el("prompt").value.trim();
  if (!prompt || busy || loadingChat || imageModeEnabled) return;
  const attachment = el("vision-file").files[0];
  if (attachment && attachment.size > 4 * 1024 * 1024) {
    el("chat-status").textContent = "Choose a PNG or JPEG up to 4 MiB.";
    return;
  }
  busy = true;
  followReply = true;
  const version = conversationVersion;
  updateSendState();
  renderHistory();
  if (!chat) { chatTitle = prompt.slice(0, 72); showPageTitle(); }
  el("chat-status").textContent = "Generating on GPU…";
  el("prompt").value = "";
  el("vision-file").disabled = true;
  turn("You", attachment ? prompt + "\n[Image attached for this turn.]" : prompt);
  scrollTranscript();
  let answer, calling, finished = false;
  try {
    const data = {chat,prompt};
    if (attachment) data.image = await inlineImage(attachment);
    const res = await fetch("/api/chat", {method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify(data)});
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
        if (ev.kind === "error") throw Error(ev.text);
        if (ev.kind === "done") finished = true;
        if (version !== conversationVersion) continue;
        if (ev.kind === "text") {
          if (!answer) answer = turn("Symon", "");
          answer.append(document.createTextNode(ev.text));
        } else if (ev.kind === "tool") {
          if (ev.status === "Calling") { calling = toolEvent(ev); answer = null; }
          else if (calling) { calling.textContent = ev.status + " · " + ev.name; calling.classList.toggle("failed",ev.status === "Failed"); }
        } else if (ev.kind === "done") { chat = ev.chat; }
      }
      if (followReply && version === conversationVersion && !el("chat-pane").hidden) scrollTranscript();
    }
    if (!finished) throw Error("The reply was interrupted.");
    if (version === conversationVersion) {
      el("vision-file").value = "";
      el("chat-status").textContent = "Saved on this PC";
    }
  } catch (err) {
    if (version === conversationVersion) {
      el("chat-status").textContent = err.message + " · Turn was not saved.";
      if (!el("prompt").value) el("prompt").value = prompt;
    }
  } finally {
    busy = false;
    el("vision-file").disabled = false;
    updateSendState();
    if (version !== conversationVersion) {
      el("chat-status").textContent = finished ? composerHint() : "The previous reply was interrupted.";
    }
    try { await history(); }
    catch (error) { renderHistory(); el("chat-status").textContent = error.message; }
  }
};
let modelProfiles = [];
let activeProfile = null;
const policyText = {
  "enabled": "Chat can call your enabled connector tools.",
  "read-only": "Chat can call enabled tools declared read-only. Rediscover older connectors to refresh their tool annotations.",
  "off": "Connector tools are disabled for this profile."
};
function showSelectedProfile() {
  const selected = modelProfiles.find(p => p.id === el("model-profile").value);
  if (!selected) return;
  const active = selected.id === activeProfile;
  const command = el("profile-command");
  command.hidden = active || Boolean(selected.unavailable_reason);
  command.textContent = command.hidden ? "" : ".\\.venv\\Scripts\\python.exe -B studio.py launch --profile " + selected.id;
  const state = active ? "Active in Studio." : "Restart required. Stop your Studio launcher, then run this command from the checkout.";
  el("profile-status").textContent = selected.unavailable_reason
    ? (active ? "Active in Studio. " : "") + selected.unavailable_reason : state;
  el("profile-policy").textContent = selected.unavailable_reason ? "" : policyText[selected.tool_policy] || "";
}
async function refreshProfiles() {
  const picker = el("model-profile");
  const previous = picker.value;
  const data = await api("/api/profiles");
  activeProfile = data.active;
  modelProfiles = data.profiles;
  picker.replaceChildren(...modelProfiles.map(p => {
    const option = textNode("option", p.label + (p.id === activeProfile ? " (active)" : ""));
    option.value = p.id;
    return option;
  }));
  picker.value = modelProfiles.some(p => p.id === previous) ? previous : activeProfile || modelProfiles[0]?.id;
  picker.disabled = !modelProfiles.length;
  showSelectedProfile();
}
el("model-profile").addEventListener("change", showSelectedProfile);
function showConnectorError(e) { el("add-status").textContent = e.message; }
function showToolCount() {
  const disabled = activeToolPolicy === "off";
  el("tool-count").textContent = disabled ? "Tools off for this profile" : chatToolCount
    ? chatToolCount + (chatToolCount === 1 ? " tool available" : " tools available") : "Manage tools";
  el("agent-tools").textContent = disabled ? "Connector tools are disabled for this profile."
    : chatToolCount + (chatToolCount === 1 ? " tool available to chat." : " tools available to chat.");
}
function renderPlugins(rows) {
  const plugins = el("plugin-inventory");
  plugins.replaceChildren();
  if (!rows.length) plugins.append(textNode("p", "No connector tools configured yet.", "catalog-status"));
  for (const row of rows) {
    const card = textNode("article", "", "surface");
    const name = localConnectors.get(row.url) || row.url;
    const enabled = row.status === "Connected" ? row.enabled.length : 0;
    card.append(textNode("h2", name), textNode("p", row.status, "catalog-status"),
      textNode("p", enabled + " enabled / " + row.catalog.length + " discovered", "catalog-status"));
    if (enabled) {
      const tools = document.createElement("ul");
      tools.className = "plugin-tools";
      for (const tool of row.enabled) tools.append(textNode("li", tool));
      card.append(tools);
    }
    const manage = textNode("a", "Manage permissions", "portal-link");
    manage.href = "#connectors";
    card.append(manage);
    plugins.append(card);
  }
}
async function refreshConnectors() {
  const rows = await api("/api/connectors");
  chatToolCount = rows.reduce((n, r) => n + r.chat_tools.length, 0);
  showToolCount();
  const signature = JSON.stringify(rows);
  if (signature === catalogSignature) return;
  catalogSignature = signature;
  renderPlugins(rows);
  const host = el("connectors");
  host.replaceChildren();
  if (!rows.length) host.append(textNode("p","No connectors added.","catalog-status"));
  for (const row of rows) {
    const card = textNode("article","","surface");
    const connectorName = localConnectors.get(row.url);
    card.append(textNode("h3", connectorName || row.url));
    if (connectorName) card.append(textNode("p", row.url, "catalog-url"));
    card.append(textNode("p", row.status, "catalog-status"));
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
    if (row.url === "http://127.0.0.1:8766/mcp" &&
        row.catalog.some(tool => tool.name === "get_cuda_qualification_report")) {
      const run = textNode("button", "Test CUDA report", "cta ghost");
      const note = textNode("p", "", "catalog-status");
      note.setAttribute("role", "status");
      const details = document.createElement("details");
      const output = textNode("pre", "", "qualification-output");
      details.hidden = true;
      details.append(textNode("summary", "Qualification report"), output);
      const enabled = row.status === "Connected" && row.enabled.includes("get_cuda_qualification_report");
      run.disabled = !enabled;
      if (!enabled) note.textContent = "Enable get_cuda_qualification_report to run the test.";
      run.onclick = async () => {
        run.disabled = true;
        note.textContent = "Calling the local CUDA MCP server.";
        details.hidden = true;
        try {
          const result = await api("/api/connectors/" + row.id + "/test-cuda", {});
          if (result.ok !== true) throw Error("The CUDA tool did not return a successful result.");
          output.textContent = JSON.stringify(result.data, null, 2);
          note.textContent = "CUDA MCP returned a qualification report.";
          details.hidden = false;
          details.open = true;
        } catch (e) {
          note.textContent = e.message;
        } finally {
          run.disabled = false;
        }
      };
      card.append(run, note, details);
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
    el("vision-input").hidden = !h.accepts_image;
    activeToolPolicy = h.tool_policy;
    showToolCount();
    el("active-model").textContent = h.profile || h.model || "Models";
    if (h.mode === "images") {
      el("gpu").textContent = "Image mode";
      el("agent-runtime").textContent = "Studio is reserving the GPU for image generation.";
      return;
    }
    const allocation = h.gpu.layers ? h.gpu.layers.join("/") + " layers" : h.gpu.allocated_mib + " MiB allocated";
    el("gpu").textContent = h.gpu.device.replace("NVIDIA GeForce ", "") + " · " + allocation;
    el("gpu").classList.add("ready");
    const capacity = Number.isSafeInteger(h.gpu.context) ? " · " + h.gpu.context.toLocaleString() + " token context" : "";
    el("agent-runtime").textContent = h.gpu.device + " · " + allocation + capacity;
  } catch {
    el("active-model").textContent = "Models";
    el("gpu").textContent = "GPU offline"; el("gpu").classList.remove("ready");
    el("agent-runtime").textContent = "Local model runtime unavailable.";
  }
}
function inlineImage(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(",", 2)[1]);
    reader.onerror = () => reject(Error("The selected file could not be read."));
    reader.readAsDataURL(file);
  });
}
el("image-mode").onchange = () => {
  const editing = el("image-mode").value === "image-to-image";
  el("image-input-options").hidden = !editing;
  el("image-input").required = editing;
};
el("image-form").onsubmit = async event => {
  event.preventDefault();
  const submit = el("image-submit"), status = el("image-status");
  if (submit.disabled) return;
  const data = {mode:el("image-mode").value, prompt:el("image-prompt").value.trim(), size:Number(el("image-size").value)};
  submit.disabled = true;
  el("image-form").setAttribute("aria-busy", "true");
  status.textContent = "Generating on this PC…";
  try {
    if (data.mode === "image-to-image") {
      const file = el("image-input").files[0];
      if (!file || file.size > 4 * 1024 * 1024) throw Error("Select a PNG or JPEG under 4 MiB.");
      data.image = await inlineImage(file);
      data.strength = Number(el("image-strength").value);
    }
    const result = await api("/api/images", data);
    el("image-preview").src = result.url;
    el("image-save").href = result.url;
    el("image-receipt").textContent = `${result.width} × ${result.height} · Seed ${result.seed} · ${result.device}`;
    el("image-result").hidden = false;
    status.textContent = "Saved on this PC.";
  } catch (error) {
    status.textContent = error.message;
  } finally {
    el("image-form").removeAttribute("aria-busy");
    submit.disabled = false;
  }
};
async function images() {
  const status = await api("/api/images/status");
  if (!status.enabled) return;
  imageModeEnabled = true;
  el("images-tab").hidden = false;
  el("prompt").disabled = el("send").disabled = true;
  el("chat-status").textContent = composerHint();
  el("image-submit").disabled = !status.ready;
  el("image-status").textContent = status.detail || "Stable Diffusion XL · CUDA";
  if (!location.hash) location.hash = "images";
  view();
}
view(); gpu(); history().catch(e => el("chat-status").textContent = e.message);
images().catch(error => { el("image-status").textContent = error.message; });
refreshConnectors().catch(showConnectorError);
setInterval(() => {
  if (["connectors","plugins","agents"].includes(location.hash.slice(1))) refreshConnectors().catch(showConnectorError);
}, 1200);
setInterval(gpu, 15000);
