const canvas = document.getElementById("sea");
const ctx = canvas.getContext("2d");
const labels = document.getElementById("labels");
const ledger = document.getElementById("ledger");
const pills = document.getElementById("pills");
const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;

const FLEET = [
  { id: "tide", callsign: "TIDE", lane: "Coinbase crypto", venue: "coinbase", market: "crypto", color: "#7ee7d8", phase: 0 },
  { id: "drift", callsign: "DRIFT", lane: "Coinbase perps", venue: "coinbase", market: "perp", color: "#f0c27a", phase: 1.047 },
  { id: "keel", callsign: "KEEL", lane: "Coinbase futures", venue: "coinbase", market: "futures", color: "#e7a07a", phase: 2.094 },
  { id: "eddy", callsign: "EDDY", lane: "Robinhood crypto", venue: "robinhood", market: "crypto", color: "#8ec8ff", phase: 3.142 },
  { id: "riptide", callsign: "RIPTIDE", lane: "Robinhood futures", venue: "robinhood", market: "futures", color: "#ff8d78", phase: 4.189 },
  { id: "well", callsign: "WELL", lane: "Robinhood margin", venue: "robinhood", market: "margin", color: "#c6e59a", phase: 5.236 },
];

function fleet() {
  return (state.bots && state.bots.length) ? state.bots : FLEET;
}

let state = { bots: [], actions: [], connectors: {}, host_name: "keystone", action_count: 0 };
const bursts = [];
const seen = new Set();
let width = 1;
let height = 1;

function resize() {
  const rect = canvas.parentElement.getBoundingClientRect();
  width = Math.max(480, Math.floor(rect.width || canvas.parentElement.clientWidth || 900));
  height = Math.max(560, Math.floor(rect.height || canvas.parentElement.clientHeight || 640));
  const dpr = Math.min(devicePixelRatio || 1, 2);
  canvas.width = Math.floor(width * dpr);
  canvas.height = Math.floor(height * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}
addEventListener("resize", resize);
resize();

function lemniscate(t, scale) {
  const s = Math.sin(t);
  const c = Math.cos(t);
  const d = 1 + s * s;
  return [width / 2 + (scale * c) / d, height / 2 + (scale * s * c) / d * 0.92];
}

function draw(now) {
  const t = now / 1000;
  ctx.clearRect(0, 0, width, height);
  const g = ctx.createRadialGradient(width * 0.5, height * 0.55, 40, width * 0.5, height * 0.5, Math.max(width, height) * 0.7);
  g.addColorStop(0, "#0e2c34");
  g.addColorStop(1, "#071016");
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, width, height);

  const scale = Math.min(width, height) * 0.34;
  ctx.lineWidth = 1;
  ctx.strokeStyle = "rgba(126, 231, 216, 0.08)";
  ctx.beginPath();
  for (let i = 0; i <= 240; i++) {
    const [x, y] = lemniscate((i / 240) * Math.PI * 2, scale * 1.08);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }
  ctx.stroke();

  ctx.strokeStyle = "rgba(126, 231, 216, 0.55)";
  ctx.lineWidth = 2;
  ctx.beginPath();
  for (let i = 0; i <= 280; i++) {
    const phase = (i / 280) * Math.PI * 2;
    const wobble = reduced ? 0 : Math.sin(phase * 3 + t) * 4;
    const [x, y] = lemniscate(phase, scale + wobble);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }
  ctx.stroke();

  if (!reduced) {
    for (let i = 0; i < 56; i++) {
      const phase = t * 0.35 + i * 0.38;
      const [x, y] = lemniscate(phase, scale);
      ctx.fillStyle = `rgba(180, 236, 226, ${0.28 + (i % 4) * 0.08})`;
      ctx.beginPath();
      ctx.arc(x, y, i % 7 === 0 ? 2.4 : 1.5, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  fleet().forEach((bot, index) => {
    const speed = reduced ? 0 : 0.18 + Math.min(bot.actions || 0, 8) * 0.015;
    const phase = bot.phase + t * speed;
    const [x, y] = lemniscate(phase, scale);
    const [px, py] = lemniscate(phase - 0.22, scale);
    ctx.strokeStyle = bot.color;
    ctx.globalAlpha = 0.7;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(px, py);
    ctx.lineTo(x, y);
    ctx.stroke();
    ctx.globalAlpha = 0.22;
    ctx.beginPath();
    ctx.arc(x, y, 16, 0, Math.PI * 2);
    ctx.fill();
    ctx.globalAlpha = 1;
    ctx.fillStyle = bot.color;
    ctx.beginPath();
    ctx.arc(x, y, 6.5, 0, Math.PI * 2);
    ctx.fill();
    const cx = width / 2;
    const cy = height / 2;
    const dx = x - cx;
    const dy = y - cy;
    const dist = Math.hypot(dx, dy) || 1;
    const push = dist < 90 ? 58 : 36;
    let node = labels.children[index];
    if (!node) {
      node = document.createElement("div");
      node.className = "label";
      labels.appendChild(node);
    }
    const quote = bot.quote && !bot.quote.stale ? bot.quote : null;
    const price = quote && quote.price != null
      ? Number(quote.price).toLocaleString(undefined, { maximumFractionDigits: quote.price < 5 ? 4 : 2 })
      : "";
    node.innerHTML = `<span class="call" style="color:${bot.color}">${bot.callsign}</span>${price ? `<span class="px">${price}</span>` : ""}`;
    node.style.left = `${x + (dx / dist) * push}px`;
    node.style.top = `${y + (dy / dist) * push}px`;
  });

  bursts.forEach((burst) => {
    burst.life -= 0.015;
    ctx.strokeStyle = burst.color;
    ctx.globalAlpha = Math.max(burst.life, 0);
    ctx.beginPath();
    ctx.arc(burst.x, burst.y, (1 - burst.life) * 36, 0, Math.PI * 2);
    ctx.stroke();
    ctx.globalAlpha = 1;
  });
  for (let i = bursts.length - 1; i >= 0; i--) {
    if (bursts[i].life <= 0) bursts.splice(i, 1);
  }
  if (!reduced) requestAnimationFrame(draw);
}

function paintChrome() {
  document.getElementById("host").textContent = (state.host_name || "keystone").toUpperCase();
  document.getElementById("count").textContent = String(state.action_count || 0);
  const names = [
    ["coinbase_tape", "Coinbase tape"],
    ["coinbase_account", "Coinbase account"],
    ["robinhood", "Robinhood"],
  ];
  pills.innerHTML = names.map(([key, label]) => {
    const row = (state.connectors || {})[key] || {};
    return `<span class="pill ${row.ok ? "ok" : ""}" title="${escapeHtml(row.detail || "")}">${label}${row.ok ? " · live" : ""}</span>`;
  }).join("");
  const rows = state.actions || [];
  ledger.innerHTML = rows.slice(0, 40).map((row) => {
    const qty = row.qty == null ? "" : Number(row.qty).toLocaleString(undefined, { maximumFractionDigits: 6 });
    const price = row.price == null ? "" : Number(row.price).toLocaleString(undefined, { maximumFractionDigits: 2 });
    return `<li>
      <span class="when">${escapeHtml((row.ts || "").replace("T", " ").replace("Z", ""))}</span>
      <span><b class="sym">${escapeHtml(row.symbol)}</b> <span class="meta">${escapeHtml(row.venue)} · ${escapeHtml(row.market)}</span></span>
      <span class="side">${escapeHtml(row.side)} ${escapeHtml(qty)} ${price ? "@ " + escapeHtml(price) : ""}</span>
    </li>`;
  }).join("");
  const stale = (state.quotes || []).filter((q) => q.stale).length;
  document.getElementById("foot").textContent = stale
    ? `${stale} INTX quote(s) flagged stale. Live perps use Coinbase Derivatives BIP/ETP. Drop CSVs here or onto the inbox folder.`
    : "Public tape is not your fills. Account rows come from CSV, a Coinbase view key, or a local Robinhood session.";
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
}

function noteNew(actions) {
  (actions || []).forEach((row) => {
    if (seen.has(row.id)) return;
    if (seen.size) {
      const bot = (state.bots || []).find((item) => item.venue === row.venue && (item.market === row.market || (row.market === "perp" && item.market === "futures" && row.venue === "robinhood")));
      bursts.push({ x: width * 0.5, y: height * 0.5, life: 1, color: bot ? bot.color : "#7ee7d8" });
    }
    seen.add(row.id);
  });
}

async function poll() {
  try {
    const response = await fetch("/api/state", { cache: "no-store" });
    if (!response.ok) return;
    state = await response.json();
    noteNew(state.actions);
    paintChrome();
  } catch (_err) {
    /* next poll */
  }
}

document.getElementById("record").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData(event.target);
  const payload = Object.fromEntries(form.entries());
  const response = await fetch("/api/actions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    document.getElementById("foot").textContent = body.error || "record failed";
    return;
  }
  event.target.reset();
  poll();
});

const drop = document.getElementById("drop");
["dragover", "dragenter"].forEach((name) => drop.addEventListener(name, (event) => {
  event.preventDefault();
  drop.classList.add("hot");
}));
["dragleave", "drop"].forEach((name) => drop.addEventListener(name, () => drop.classList.remove("hot")));
drop.addEventListener("drop", async (event) => {
  event.preventDefault();
  const file = event.dataTransfer.files[0];
  if (!file) return;
  const text = await file.text();
  const response = await fetch("/api/import", { method: "POST", body: text });
  const body = await response.json();
  document.getElementById("foot").textContent = response.ok
    ? `${body.format}: ${body.inserted} recorded, ${body.skipped} already there`
    : (body.error || "import failed");
  poll();
});

poll();
setInterval(poll, 4000);
resize();
draw(performance.now());
