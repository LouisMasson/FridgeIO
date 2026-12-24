// Fridge page. Every change goes through the server, then the page is drawn again from its answer.
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

const VIEWS = {
  "a-valider": ["À valider", '<path d="M4 12l5 5L20 6"/>'],
  "mon-frigo": ["Mon frigo", '<rect x="6" y="2.5" width="12" height="19" rx="2.5"/><path d="M6 10h12M9 6v1.5M9 13v3"/>'],
  historique: ["Historique", '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>'],
  reglages: ["Réglages", ""],
};
const SOURCES = { camera: "Caméra, validé", manual: "À la main" };
const source = (m) => m.source === "auto" ? (m.delta > 0 ? "Ajouté automatiquement" : "Retiré automatiquement") : SOURCES[m.source];

let data = null;         // last answer of /api/inventory
let trials = null;       // last answer of /api/state, for the settings screen
let offline = false;     // the page itself cannot reach its server
let view = "a-valider", mode = "frigo", group = "Tout", search = "";
let opened = null;       // product shown in the sheet
let editing = null;      // {type: "passage" | "product" | "new", ...}
let undo = null, timer, busy = false, drawn = "";
const drafts = new Map(); // corrections not yet sent, by passage

const plural = (n, one, many) => `${n} ${n > 1 ? many : one}`;
const norm = (s) => s.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().trim().replace(/\s+/g, " ");
const same = (a, b) => norm(a.name) === norm(b.name) && norm(a.brand) === norm(b.brand);
const product = (id) => data.products.find((p) => p.id === id);
const time = (at) => new Date(at * 1000).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
function day(at) {
  const date = new Date(at * 1000).toDateString(), yesterday = new Date();
  yesterday.setDate(yesterday.getDate() - 1);
  if (date === new Date().toDateString()) return "Aujourd’hui";
  if (date === yesterday.toDateString()) return "Hier";
  return new Date(at * 1000).toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" });
}

// --- server ---

async function call(method, url, body) {
  const options = { method };
  if (body) Object.assign(options, { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  let response;
  try { response = await fetch(url, options); } catch { throw new Error("Service injoignable."); }
  const answer = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof answer.detail === "string" ? answer.detail : "Saisie refusée.");
  return answer;
}

async function refresh() {
  try {
    data = await call("GET", "/api/inventory");
    if (view === "reglages") trials = await call("GET", "/api/state");
    offline = false;
  } catch { offline = true; }
  draw();
}

/** Run one change at a time, then show the real state, whatever the outcome. */
async function change(action, message, makeUndo) {
  if (busy) return false;
  busy = true;
  draw();
  let answer = null, error = null;
  try { answer = await action(); } catch (e) { error = e; }
  await refresh();
  busy = false;
  draw();
  if (error) toast(error.message);
  else if (message) toast(message, makeUndo && (() => makeUndo(answer)));
  return !error;
}

const undoMove = (id) => change(() => call("POST", `/api/history/${id}/undo`), "Mouvement annulé");

function hideToast() { $("toast").hidden = true; clearTimeout(timer); }
function toast(message, action) {
  $("msg").textContent = message;
  undo = action || null;
  $("undo").hidden = !action;
  $("toast").hidden = false;
  clearTimeout(timer);
  timer = setTimeout(hideToast, 6000);
}

// --- queue ---

/** First passage, with the corrections made on this page. */
function current() {
  const p = data.queue[0];
  if (!p) return null;
  const key = `${p.session_id}/${p.item}`;
  if (!drafts.has(key)) {
    const full = p.variant && !norm(p.product).includes(norm(p.variant)) ? `${p.product} ${p.variant}` : p.product;
    const plain = p.stock !== null; // already known without its variant
    drafts.set(key, {
      key, name: (plain ? p.product : full).slice(0, 80), brand: p.brand, group: p.group, quantity: p.quantity,
      direction: p.direction === "unknown" ? null : p.direction,
    });
  }
  const draft = drafts.get(key), known = data.products.find((x) => same(x, draft));
  return { ...p, draft, known, group: known ? known.group : draft.group };
}

function effect(p) {
  const stock = p.known?.amount || 0, { direction, quantity } = p.draft;
  if (!data.reachable) return ["Grocy ne répond pas, rien ne peut être validé", true];
  if (!direction) return ["Choisis si le produit entre ou sort", true];
  if (direction === "in") return [`En stock : ${stock}, puis ${stock + quantity}`, false];
  if (!stock) return ["Absent du stock : corrige ou ignore", true];
  if (stock < quantity) return [`Seulement ${stock} en stock`, true];
  return [`En stock : ${stock}, puis ${stock - quantity}`, false];
}

// --- screens ---

const row = (name, group, sub, right, off) => `<li class="${off ? "off" : ""}">${drawing(name, group)}<div class="t"><b>${esc(name)}</b>` +
  `<small>${esc(sub)}</small></div>${right}</li>`;
const nothing = (title, text, more = "") => `<div class="empty"><svg viewBox="0 0 100 100" aria-hidden="true">` +
  `<rect x="26" y="6" width="48" height="86" rx="8" fill="#8fd4b8"/><rect x="31" y="11" width="38" height="28" rx="4" fill="#fff"/>` +
  `<rect x="31" y="43" width="38" height="43" rx="4" fill="#fff"/></svg><h2>${title}</h2><p class="sub">${text}</p>${more}</div>`;

function queueScreen() {
  const p = current();
  $("lead").textContent = p ? `${plural(data.queue.length, "passage vu", "passages vus")} par la caméra` : "Tout est à jour";
  if (!p) {
    return nothing("Rien à valider", "Les prochains passages devant le frigo arriveront ici.",
      '<p><button class="go" data-a="go" data-v="mon-frigo">Voir mon frigo</button></p>');
  }
  const { draft } = p, [text, blocked] = effect(p);
  const way = (value, label) => `<button data-a="way" data-v="${value}" aria-pressed="${draft.direction === value}">${label}</button>`;
  return `<div class="shot"><figure>${p.image ? `<a href="${esc(p.image)}" target="_blank"><img src="${esc(p.image)}" alt="Image du passage"></a>` : ""}` +
    `<figcaption>${day(p.at)}, ${time(p.at)}, sûr à ${Math.round(p.confidence * 100)} %</figcaption></figure></div>` +
    `<h2>${esc(draft.name)}</h2><p class="sub">${draft.brand ? esc(draft.brand) : "Marque non lue, touche Corriger pour l’ajouter"}, ${esc(p.group.toLowerCase())}` +
    `${draft.brand === p.brand && p.brand_read !== p.brand ? `<br>Marque corrigée, lu : ${p.brand_read ? esc(p.brand_read) : "rien"}` : ""}</p>` +
    `<div class="seg" role="group" aria-label="Sens">${way("in", "Entre au frigo")}${way("out", "Sort du frigo")}</div>` +
    `<div class="row"><p class="eff ${blocked ? "warn" : "sub"}">${text}</p><div class="qty">` +
    `<button class="round" data-a="count" data-v="-1" aria-label="Moins">−</button><output>${draft.quantity}</output>` +
    `<button class="round" data-a="count" data-v="1" aria-label="Plus">+</button></div></div>` +
    `<div class="acts"><button class="go" data-a="accept"${blocked || busy ? " disabled" : ""}>Valider</button>` +
    `<button data-a="fix">Corriger</button><button data-a="ignore"${busy ? " disabled" : ""}>Ignorer</button></div>`;
}

const inside = () => data.products.filter((p) => p.amount > 0).sort((a, b) => a.name.localeCompare(b.name, "fr"));
const units = (list) => plural(list.reduce((total, p) => total + p.amount, 0), "unité", "unités");

function rows() {
  const wanted = norm(search);
  return inside().filter((p) => (group === "Tout" || p.group === group) && norm(`${p.name} ${p.brand}`).includes(wanted))
    .map((p) => row(p.name, p.group, p.brand || "Sans marque", `<div class="qty">` +
      `<button class="round" data-a="step" data-d="-1" data-v="${p.id}" aria-label="Retirer un ${esc(p.name)}">−</button><output>${p.amount}</output>` +
      `<button class="round" data-a="step" data-d="1" data-v="${p.id}" aria-label="Ajouter un ${esc(p.name)}">+</button></div>`)).join("") ||
    '<li><div class="t sub">Aucun produit ici. Utilise Ajouter pour en créer un.</div></li>';
}

/** Products that left: they stay in the stock until the delay is over. */
function awayList() {
  if (!data.away.length) return "";
  return `<section class="away"><h3>Sortis du frigo</h3><ul>${data.away.map((p) => {
    const key = `${p.session_id}/${p.item}`, late = p.until <= data.updated_at;
    const sub = `${p.brand ? `${p.brand}, ` : ""}${p.quantity > 1 ? `${p.quantity} unités, ` : ""}` +
      (late ? "retrait en cours" : `retiré à ${time(p.until)} s’il ne revient pas`);
    return row(p.name, p.group, sub, `<div class="two"><button data-a="back" data-v="${key}"${busy ? " disabled" : ""}>Remis</button>` +
      `<button data-a="gone" data-v="${key}"${busy ? " disabled" : ""}>Retirer</button></div>`);
  }).join("")}</ul></section>`;
}

function fridgeScreen() {
  const all = inside(), last = data.history.find((m) => !m.undone);
  $("lead").textContent = data.reachable ? `${plural(all.length, "produit", "produits")}, ${units(all)}` +
    (last ? `, dernier mouvement à ${time(last.at)}` : "") : "Grocy ne répond pas";
  if (!data.reachable) return nothing("Stock indisponible", "Le contenu reviendra dès que Grocy répondra.");
  const tab = (value, label) => `<button data-a="mode" data-v="${value}" aria-pressed="${mode === value}">${label}</button>`;
  const top = `<div class="top"><div class="seg" role="group" aria-label="Affichage">${tab("frigo", "Frigo")}${tab("liste", "Liste")}</div>` +
    `<button class="go" data-a="add">Ajouter</button></div>${awayList()}`;
  if (mode === "liste") {
    const chips = ["Tout", ...data.groups].map((g) => `<button data-a="group" data-v="${esc(g)}" aria-pressed="${g === group}">${esc(g)}</button>`);
    return `${top}<input id="find" type="search" placeholder="Chercher un produit ou une marque" aria-label="Chercher" value="${esc(search)}">` +
      `<div class="chips gap">${chips.join("")}</div><ul id="list">${rows()}</ul>`;
  }
  if (!all.length) return top + nothing("Ton frigo est vide", "Touche Ajouter pour commencer l’inventaire.");
  const shelves = data.groups.map((g) => [g, all.filter((p) => p.group === g)]).filter(([, list]) => list.length);
  return `${top}<div class="fridge"><div class="in">${shelves.map(([g, list]) => `<section class="shelf"><h3>${esc(g)}<span>${units(list)}</span></h3>` +
    `<div class="items">${list.map((p) => `<button data-a="see" data-v="${p.id}"><span class="ic">${drawing(p.name, p.group)}<b>${p.amount}</b></span>${esc(p.name)}` +
      `<small class="${p.brand ? "" : "miss"}">${esc(p.brand || "Marque à ajouter")}</small></button>`).join("")}</div></section>`).join("")}</div></div>`;
}

function historyScreen() {
  $("lead").textContent = "Chaque mouvement peut être annulé";
  const all = [...data.history, ...data.filed].sort((a, b) => b.at - a.at);
  if (!all.length) return nothing("Aucun mouvement", "Les entrées et sorties validées ici apparaîtront sur cet écran.");
  let shown = null, html = "";
  for (const m of all) {
    if (day(m.at) !== shown) {
      html += `${shown ? "</ul>" : ""}<h3>${day(m.at)}</h3><ul>`;
      shown = day(m.at);
    }
    if (m.session_id) {
      const sub = m.direction === "out"
        ? `Vu sortir à ${time(m.at)}, sans marque : stock inchangé`
        : `Vu entrer à ${time(m.at)}, déjà en stock : stock inchangé`;
      html += row(`${m.product} ${m.variant}`.trim(), m.group, sub,
        `<button data-a="resume" data-v="${m.session_id}/${m.item}"${busy ? " disabled" : ""}>Reprendre</button>`);
      continue;
    }
    const sub = `${m.brand ? `${m.brand}, ` : ""}${m.delta > 0 ? "+" : "−"}${Math.abs(m.delta)}, ${time(m.at)}, ${source(m)}`;
    html += row(m.name, data.products.find((p) => same(p, m))?.group, sub, m.undone ? '<span class="sub">Annulé</span>'
      : `<button data-a="undo" data-v="${m.id}"${busy ? " disabled" : ""}>Annuler</button>`, m.undone);
  }
  return `${html}</ul>`;
}

function brandList() {
  const { model, error, proposals } = data.brands;
  const state = error || (model ? "Vérifiées avec OpenCode Go." : "OpenCode Go n’est pas relié : seules les fautes simples sont corrigées.");
  const list = proposals.map((p) => row(p.name, data.products.find((x) => x.id === p.id)?.group, `${p.before || "Sans marque"} → ${p.after}`,
    `<div class="two"><button data-a="brand" data-v="${p.id}" data-d="1"${busy ? " disabled" : ""}>Corriger</button>` +
    `<button data-a="brand" data-v="${p.id}"${busy ? " disabled" : ""}>Garder</button></div>`)).join("");
  return `<h3>Marques</h3><p class="${error ? "warn" : "sub"}">${esc(state)}${proposals.length ? "" : " Aucune correction à proposer."}</p>` +
    (list ? `<ul>${list}</ul>` : "") + (proposals.length > 1 ? `<p><button class="go" data-a="brands"${busy ? " disabled" : ""}>Tout corriger</button></p>` : "");
}

function settingsScreen() {
  $("lead").textContent = "Caméra et précision";
  const names = { product: "Produits", brand: "Marques", direction: "Sens" };
  const scores = Object.entries(trials?.scores || {}).filter(([, v]) => v[1]).map(([key, [good, total, goal]]) => {
    const value = Math.round((100 * good) / total);
    return `<div class="score"><div class="row"><span class="eff">${names[key]}</span><span>${value} %, objectif ${goal} %</span></div>` +
      `<progress max="100" value="${value}" aria-label="${names[key]}"></progress></div>`;
  }).join("") || '<p class="sub">Aucune ouverture notée pour l’instant.</p>';
  const state = data.paused ? "En pause, rien n’est filmé" : trials && !trials.connected ? "Non connectée" : "Elle filme le frigo";
  return `<h3>Caméra</h3><div class="row"><p class="eff">${state}</p><button class="sw ${data.paused ? "go" : ""}" data-a="pause"${busy ? " disabled" : ""}>` +
    `${data.paused ? "Reprendre" : "Mettre en pause"}</button></div><h3>Précision des essais</h3>${scores}` +
    `<h3>Produits qui entrent</h3><p class="sub">Un nouveau produit dont la marque est connue est ajouté tout seul. Les autres passent dans À valider.</p>` +
    `<div class="chips wrap">${[[1, "Ajout automatique"], [0, "Toujours demander"]].map(([v, text]) => `<button data-a="auto" data-v="${v}" aria-pressed="${Boolean(v) === data.auto_add}"${busy ? " disabled" : ""}>${text}</button>`).join("")}</div>` +
    `<h3>Produits sortis</h3><p class="sub">Un produit sorti et pas revenu est retiré du stock après ce délai. En cas de doute, il passe dans À valider.</p>` +
    `<div class="chips wrap">${data.away_choices.map((m) => `<button data-a="delay" data-v="${m}" aria-pressed="${m === data.away_minutes}"${busy ? " disabled" : ""}>${!m ? "Jamais" : m < 60 ? `${m} min` : `${m / 60} h`}</button>`).join("")}</div>` +
    brandList() +
    '<h3>Zone et essais</h3><p class="sub">Tracer la zone surveillée, revoir toutes les images et noter les réponses.</p><p><a class="btn" href="/essais">Ouvrir les essais</a></p>';
}

const SCREENS = { "a-valider": queueScreen, "mon-frigo": fridgeScreen, historique: historyScreen, reglages: settingsScreen };

function draw() {
  $("title").textContent = VIEWS[view][0];
  let html;
  if (!data) {
    $("lead").textContent = offline ? "Service injoignable" : "Chargement…";
    html = "";
  } else if (!data.configured && view !== "reglages") {
    $("lead").textContent = "Grocy n’est pas relié";
    html = nothing("Grocy n’est pas encore relié", "Ajoute son adresse et sa clé dans la configuration du serveur.",
      '<p><a class="btn" href="/essais">Ouvrir les essais</a></p>');
  } else html = SCREENS[view]();
  if (offline && data) html = `<p class="alert" role="alert"><b>Service injoignable</b>Ces informations ne sont peut-être plus à jour.</p>${html}`;
  const main = $("main");
  if (html !== drawn) { // an unchanged page is left alone: no lost focus, no image reloaded
    const typing = document.activeElement?.id === "find" && $("find").selectionStart, y = main.scrollTop;
    main.innerHTML = drawn = html;
    main.scrollTop = y;
    if (typing !== false && $("find")) { $("find").focus(); $("find").setSelectionRange(typing, typing); }
  }
  const waiting = data?.queue.length;
  $("nav").innerHTML = Object.entries(VIEWS).slice(0, 3).map(([key, [name, path]]) =>
    `<button data-a="go" data-v="${key}"${key === view ? ' aria-current="page"' : ""}><svg viewBox="0 0 24 24" aria-hidden="true">${path}</svg>` +
    `<span>${name}${key === "a-valider" && waiting ? `<b>${waiting}</b>` : ""}</span></button>`).join("");
  if (opened !== null) drawSheet();
}

function go(next) {
  view = VIEWS[next] ? next : "a-valider";
  if (location.hash.slice(1) !== view) location.hash = view;
  draw();
  $("main").scrollTop = 0;
  if (view === "reglages") refresh();
}

// --- dialogs ---

function drawSheet() {
  const p = product(opened);
  if (!p) { $("sheet").close(); return; }
  $("si").innerHTML = icon(p.name, p.group);
  $("sn").textContent = p.name;
  $("sb").textContent = `${p.brand || "Marque à ajouter"}, ${p.group.toLowerCase()}`;
  $("sc").textContent = p.amount;
}

function openForm(target, values) {
  editing = target;
  $("dt").textContent = { passage: "Corriger", product: "Modifier la fiche", new: "Ajouter un produit" }[target.type];
  $("f-ok").textContent = target.type === "new" ? "Ajouter au frigo" : "Enregistrer";
  $("f-n").closest("label").hidden = target.type === "product";
  $("f-g").innerHTML = data.groups.map((g) => `<option>${esc(g)}</option>`).join("");
  $("f-g").value = values.group;
  $("f-name").value = values.name;
  $("f-brand").value = values.brand;
  $("f-n").value = values.quantity || 1;
  $("known").innerHTML = [...new Set(data.products.map((p) => p.name))].map((name) => `<option value="${esc(name)}">`).join("");
  $("dlg").showModal();
}

/** A product already in Grocy keeps its group: show it as soon as it is recognised. */
function showKnownGroup() {
  if (editing?.type === "product") return;
  const known = data.products.find((p) => same(p, { name: $("f-name").value, brand: $("f-brand").value }));
  if (known) $("f-g").value = known.group;
  $("f-g").disabled = Boolean(known);
}

$("form").onsubmit = async (e) => {
  e.preventDefault();
  const name = $("f-name").value.trim(), brand = $("f-brand").value.trim(), quantity = Number($("f-n").value);
  const body = { name, brand, group: $("f-g").value };
  if (!name) return;
  if (editing.type === "passage") {
    Object.assign(drafts.get(editing.key) || {}, body, { quantity });
    $("dlg").close();
    draw();
    return;
  }
  const saved = editing.type === "product"
    ? await change(() => call("PUT", `/api/products/${editing.id}`, body), "Fiche enregistrée")
    : await change(() => call("POST", "/api/products", { ...body, amount: quantity }), `${name} : ajouté`, (r) => undoMove(r.booking_id));
  if (!saved) return;
  if (editing.type === "new") { search = ""; group = "Tout"; draw(); } // never hide what was just added
  $("dlg").close();
};

// --- actions ---

const step = (id, delta) => change(() => call("POST", `/api/products/${id}/move`, { delta }),
  `${product(id).name} : ${delta > 0 ? "ajouté" : "retiré"}`, (r) => undoMove(r.booking_id));

const ACTIONS = {
  go: (b) => go(b.dataset.v),
  way: (b) => { current().draft.direction = b.dataset.v; draw(); },
  count: (b) => { const d = current().draft; d.quantity = Math.min(50, Math.max(1, d.quantity + Number(b.dataset.v))); draw(); },
  fix: () => { const p = current(); openForm({ type: "passage", key: p.draft.key }, { ...p.draft, group: p.group }); showKnownGroup(); },
  accept: () => {
    const p = current(), { key, ...body } = p.draft;
    change(() => call("POST", `/api/queue/${key}/accept`, { ...body, group: p.group }),
      `${body.name} : ${body.direction === "in" ? "ajouté" : "retiré"}`, (r) => undoMove(r.booking_id));
  },
  ignore: () => {
    const { key } = current().draft;
    change(() => call("POST", `/api/queue/${key}/ignore`), "Passage ignoré",
      () => change(() => call("POST", `/api/queue/${key}/restore`), "Passage remis dans la file"));
  },
  mode: (b) => { mode = b.dataset.v; draw(); },
  group: (b) => { group = b.dataset.v; draw(); },
  add: () => { openForm({ type: "new" }, { name: "", brand: "", group: data.groups[0] }); showKnownGroup(); },
  step: (b) => step(Number(b.dataset.v), Number(b.dataset.d)),
  see: (b) => { opened = Number(b.dataset.v); drawSheet(); $("sheet").showModal(); },
  sheetstep: (b) => step(opened, Number(b.dataset.v)),
  sheetedit: () => { const p = product(opened); $("sheet").close(); $("f-g").disabled = false; openForm({ type: "product", id: p.id }, p); },
  back: (b) => change(() => call("POST", `/api/queue/${b.dataset.v}/ignore`), "Le produit reste en stock",
    () => change(() => call("POST", `/api/queue/${b.dataset.v}/restore`), "Le produit est de nouveau sorti")),
  resume: (b) => change(() => call("POST", `/api/queue/${b.dataset.v}/restore`), "Passage remis dans À valider"),
  gone: (b) => {
    const { name, brand, group: shelf, quantity } = data.away.find((p) => `${p.session_id}/${p.item}` === b.dataset.v);
    change(() => call("POST", `/api/queue/${b.dataset.v}/accept`, { name, brand, group: shelf, quantity, direction: "out" }),
      `${name} : retiré`, (r) => undoMove(r.booking_id));
  },
  auto: (b) => change(() => call("PUT", "/api/settings", { auto_add: b.dataset.v === "1" }), "Réglage enregistré"),
  delay: (b) => change(() => call("PUT", "/api/settings", { away_minutes: Number(b.dataset.v) }), "Délai enregistré"),
  brand: (b) => change(() => call("POST", `/api/products/${b.dataset.v}/brand`, { apply: Boolean(b.dataset.d) }), b.dataset.d ? "Marque corrigée" : "Marque gardée"),
  brands: () => change(async () => {
    for (const p of data.brands.proposals) await call("POST", `/api/products/${p.id}/brand`, { apply: true });
  }, "Marques corrigées"),
  undo: (b) => undoMove(Number(b.dataset.v)),
  pause: () => change(() => call("PUT", "/api/capture", { paused: !data.paused }), data.paused ? "La caméra reprend" : "Caméra en pause"),
};

document.addEventListener("click", (e) => {
  const button = e.target.closest("[data-a]");
  if (button) ACTIONS[button.dataset.a](button);
});
document.addEventListener("input", (e) => {
  if (e.target.id === "find") { search = e.target.value; drawn = ""; $("list").innerHTML = rows(); }
  if (e.target.id === "f-name" || e.target.id === "f-brand") showKnownGroup();
});
$("gear").onclick = () => go("reglages");
$("undo").onclick = () => { const action = undo; hideToast(); action?.(); };
$("sx").onclick = () => $("sheet").close();
$("sheet").onclose = () => { opened = null; };
$("f-no").onclick = () => $("dlg").close();
addEventListener("hashchange", () => go(location.hash.slice(1)));

go(location.hash.slice(1));
refresh();
setInterval(() => { if (!busy && !document.hidden) refresh(); }, 5000);
document.addEventListener("visibilitychange", () => { if (!document.hidden && !busy) refresh(); });
