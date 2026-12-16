const $ = (id) => document.getElementById(id);
const canvas = $("zone"), ctx = canvas.getContext("2d");
let image = null, zone = null, start = null, shown = "";

async function put(url, body) {
  const r = await fetch(url, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(r.status);
}

function draw() {
  if (!image) return;
  ctx.drawImage(image, 0, 0);
  if (!zone) return;
  ctx.strokeStyle = "#ff3b30";
  ctx.lineWidth = Math.max(3, canvas.width / 300);
  ctx.strokeRect(zone.x * canvas.width, zone.y * canvas.height, zone.w * canvas.width, zone.h * canvas.height);
}

function loadImage() {
  const next = new Image();
  next.onload = () => {
    image = next;
    canvas.width = next.naturalWidth;
    canvas.height = next.naturalHeight;
    draw();
  };
  next.onerror = () => { $("saved").textContent = "Pas encore d’image de la caméra."; };
  next.src = "/latest.jpg?" + Date.now();
}

function point(e) {
  const box = canvas.getBoundingClientRect();
  const clamp = (v) => Math.min(1, Math.max(0, v));
  return { x: clamp((e.clientX - box.left) / box.width), y: clamp((e.clientY - box.top) / box.height) };
}

canvas.onpointerdown = (e) => { if (image) { start = point(e); canvas.setPointerCapture(e.pointerId); } };
canvas.onpointermove = (e) => {
  if (!start) return;
  const p = point(e);
  zone = { x: Math.min(start.x, p.x), y: Math.min(start.y, p.y), w: Math.abs(p.x - start.x), h: Math.abs(p.y - start.y) };
  $("save").disabled = zone.w < 0.02 || zone.h < 0.02;
  draw();
};
canvas.onpointerup = canvas.onpointercancel = () => { start = null; };

$("refresh").onclick = () => { $("saved").textContent = ""; loadImage(); };
$("save").onclick = async () => {
  try {
    await put("/api/roi", zone);
    $("save").disabled = true;
    $("saved").textContent = "Zone enregistrée.";
  } catch { $("saved").textContent = "Échec de l’enregistrement."; }
};

function card(s) {
  const el = document.createElement("article");
  const title = document.createElement("h3");
  title.textContent = new Date(s.started_at * 1000).toLocaleString("fr-FR") +
    ` · ${Math.round(s.ended_at - s.started_at)} s`;
  const frames = document.createElement("div");
  frames.className = "frames";
  for (const f of s.frames) {
    const a = document.createElement("a"), img = document.createElement("img");
    a.href = img.src = `/sessions/${s.id}/${f.file}`;
    a.target = "_blank";
    img.loading = "lazy";
    img.alt = "Image de l’ouverture";
    a.append(img);
    frames.append(a);
  }
  const ask = document.createElement("p");
  ask.append("Marque lisible ? ");
  for (const [text, value] of [["Oui", true], ["Non", false]]) {
    const b = document.createElement("button");
    b.textContent = text;
    b.setAttribute("aria-pressed", s.readable === value);
    b.onclick = async () => {
      try { await put(`/api/sessions/${s.id}/label`, { readable: value }); await refresh(); }
      catch { $("status").textContent = "Échec de l’enregistrement de la réponse."; }
    };
    ask.append(b, " ");
  }
  el.append(title, frames, ask);
  return el;
}

async function refresh() {
  try {
    const r = await fetch("/api/state");
    if (!r.ok) throw new Error(r.status);
    const s = await r.json();
    $("status").textContent = s.connected
      ? `Caméra connectée · mouvement ${(s.motion * 100).toFixed(1)} %` : "Caméra non connectée";
    if (!zone) { zone = s.roi; draw(); }
    $("summary").textContent = s.total
      ? `${s.total} ouverture(s) · ${s.readable} lisible(s) sur ${s.labelled} notée(s). Objectif : 15 sur 20.`
      : "Aucune ouverture enregistrée.";
    const key = JSON.stringify(s.sessions);
    if (key !== shown) { shown = key; $("sessions").replaceChildren(...s.sessions.map(card)); }
  } catch { $("status").textContent = "Service injoignable"; }
}

loadImage();
refresh();
setInterval(refresh, 5000);
