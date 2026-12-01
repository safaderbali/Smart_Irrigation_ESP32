"use strict";
// Tableau de bord : tout le texte est inséré avec textContent (aucune donnée n'est interprétée comme du HTML).
const $ = (id) => document.getElementById(id);
const NAMES = {
  soil_hum_pre1h: ["Humidité du sol", "%"], soil_temp_pre1h: ["Température du sol", "°C"],
  air_temp_pre1h: ["Température de l'air", "°C"], air_rh_pre1h: ["Humidité de l'air", "%"],
};
// Statuts d'accusé du flux de commande (mêmes textes que flask_app/command_flow.py).
const NOT_RUN = {
  "REFUSÉE PAR L'ESP32": "L'ESP32 a refusé la commande : la pompe n'a PAS démarré.",
  "COMMANDE INCONNUE DE L'ESP32": "L'ESP32 ne connaît pas cette commande : la pompe n'a PAS démarré.",
  "ACCUSÉ INATTENDU": "Le code d'accusé reçu est inattendu : rien ne prouve que la pompe a démarré.",
};
let status = null;
let lastEval = null;

function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); }
function fill(dl, pairs) {
  clear(dl);
  for (const [k, v] of pairs) {
    const dt = document.createElement("dt"); dt.textContent = k;
    const dd = document.createElement("dd"); dd.textContent = v;
    dl.append(dt, dd);
  }
}
function showError(msg) {
  const b = $("banner-error");
  b.hidden = !msg; b.textContent = msg || "";
}
async function api(path, options) {
  const r = await fetch(path, options);
  let body = null;
  try { body = await r.json(); } catch (e) { /* corps non JSON */ }
  return { ok: r.ok, status: r.status, body };
}
const fmt = (v, d = 1) => (typeof v === "number" ? v.toFixed(d) : "—");

function renderEval(ev) {
  lastEval = ev;
  const d = ev.decision, w = ev.window || {};
  const demo = ev.source === "demo";
  $("banner-demo").hidden = !demo;
  const act = $("decision-action");
  const labels = { send: "Arrosage proposé", no_irrigation: "Pas d'arrosage", refuse: "Refus" };
  act.textContent = labels[d.action] || d.action;
  act.className = "big " + (d.action === "send" ? "tag-send" : d.action === "refuse" ? "tag-refuse" : "tag-none");
  $("decision-detail").textContent = d.action === "send"
    ? `Quantité prédite ${fmt(d.quantity_uc)} u.c. (jamais des litres) → pompe ${d.seconds} s. Mode ${d.mode}.`
    : `Mode ${d.mode}.`;
  const ul = $("decision-reasons"); clear(ul);
  for (const r of d.reasons || []) { const li = document.createElement("li"); li.textContent = r; ul.append(li); }
  const means = w.means || d.inputs || {};
  fill($("mesures"), Object.keys(NAMES).map((k) =>
    [NAMES[k][0], typeof means[k] === "number" ? `${means[k].toFixed(2)} ${NAMES[k][1]}` : "—"]));
  $("mesures-note").textContent = demo
    ? "Valeurs FIXES de démonstration (profil A), pas des mesures."
    : (w.n_entries ? `${w.n_entries} entrées, dernière n° ${w.newest_entry_id}, âge ${fmt(w.newest_age_s, 0)} s, étalement ${fmt(w.span_s, 0)} s.` : "");
  updateSendButton();
}

function updateSendButton() {
  const btn = $("btn-send");
  const real = status && status.real_send_allowed;
  btn.textContent = real ? "Arroser (manuel) : ENVOI RÉEL" : "Simuler l'envoi (à blanc)";
  $("send-hint").textContent = real ? "Une confirmation sera demandée." : "Envoi réel non autorisé : rien ne sera envoyé.";
  btn.disabled = !!(status && (status.sending || status.model_error));
}

function renderStatus(s) {
  status = s;
  $("source-label").hidden = !s.demo_enabled; $("source").hidden = !s.demo_enabled;
  const send = s.send, rec = s.last_command;
  const st = $("send-state"), det = $("send-detail");
  if (s.sending) { st.textContent = "Envoi en cours…"; det.textContent = "La commande est écrite sur le canal B puis l'accusé est attendu (jusqu'à environ 2 minutes)."; }
  else if (rec) {
    st.textContent = `Commande n° ${rec.command_id} : ${rec.status}`;
    st.className = "big" + (NOT_RUN[rec.status] ? " tag-refuse" : "");
    det.textContent = (NOT_RUN[rec.status] ? NOT_RUN[rec.status] + " " : "") + `Pompe demandée : ${rec.seconds} s. ` + (rec.attempts.length ? `Tentatives : ${rec.attempts.map((a) => a[0]).join(", ")}. ` : "") +
      (rec.ack_code != null ? `Code d'accusé reçu : ${rec.ack_code}. ` : "") + (rec.notes.length ? rec.notes.join(" ; ") : "");
  } else if (send && send.error) { st.textContent = `Commande refusée (${send.state})`; det.textContent = send.error; }
  else { st.textContent = "Aucune commande envoyée depuis le démarrage"; det.textContent = ""; }
  let cooldown = "aucune commande enregistrée";
  if (s.state_file && s.state_file.error) cooldown = "fichier d'état illisible : " + s.state_file.error;
  else if (s.state_file) {
    const left = s.cooldown_s - (Date.parse(s.now) - Date.parse(s.state_file.recorded_at)) / 1000;
    cooldown = `dernière commande n° ${s.state_file.command_id}, ${s.state_file.seconds} s ; ` +
      (left > 0 ? `nouvelle commande possible dans ${Math.ceil(left)} s` : "délai écoulé");
  }
  fill($("etat"), [
    ["Modèle", s.model_error ? "INDISPONIBLE : " + s.model_error : "chargé"],
    ["Envoi réel", s.real_send_allowed ? "AUTORISÉ" : "non autorisé (à blanc)"],
    ["Boucle automatique", s.auto_enabled ? "activée" : "désactivée"],
    ["Mode démonstration", s.demo_enabled ? "disponible" : "désactivé"],
    ["Écriture (processus)", s.runner || "—"],
    ["Délai entre commandes", cooldown],
    ["Dernier cycle auto", s.last_auto ? `${s.last_auto.result}${s.last_auto.reason ? " (" + s.last_auto.reason + ")" : ""}` : "—"],
  ]);
  updateSendButton();
}

async function refreshStatus() {
  try { const r = await api("/api/status"); if (r.ok) { renderStatus(r.body); showError(""); } else showError("Statut indisponible (HTTP " + r.status + ")"); }
  catch (e) { showError("Serveur Flask injoignable."); }
}

async function evaluate() {
  const q = new URLSearchParams({ mode: $("mode").value, source: $("source").hidden ? "live" : $("source").value });
  try {
    const r = await api("/api/decision?" + q);
    if (r.ok) { renderEval(r.body); showError(""); }
    else showError((r.body && r.body.error) || "Évaluation impossible (HTTP " + r.status + ")");
  } catch (e) { showError("Serveur Flask injoignable."); }
}

async function send() {
  const demo = !$("source").hidden && $("source").value === "demo";
  const real = status && status.real_send_allowed;
  if (real) {
    const secs = lastEval && lastEval.decision && lastEval.decision.seconds;
    const msg = `ENVOI RÉEL d'une commande d'arrosage${secs ? " de " + secs + " s" : ""}${demo ? " (source DÉMO FIXE, pas des mesures)" : ""}.\nConfirmer ?`;
    if (!window.confirm(msg)) return;
  }
  $("btn-send").disabled = true;
  try {
    const r = await api("/api/send", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirm: !!real, source: demo ? "demo" : "live" }) });
    const b = r.body || {};
    const lines = [`HTTP ${r.status} : ${b.result || b.error || "réponse inattendue"}`];
    if (b.reason) lines.push(b.reason);
    if (b.command) lines.push(`Commande : ${b.command}`);
    if (b.decision && b.decision.reasons && b.decision.reasons.length) lines.push(...b.decision.reasons);
    $("send-log").textContent = lines.join("\n");
    if (b.decision) renderEval({ decision: b.decision, window: {}, source: b.source });
  } catch (e) { $("send-log").textContent = "Serveur Flask injoignable."; }
  await refreshStatus();
}

$("btn-eval").addEventListener("click", evaluate);
$("btn-send").addEventListener("click", send);
$("mode").addEventListener("change", evaluate);
$("source").addEventListener("change", evaluate);
refreshStatus(); evaluate();
setInterval(refreshStatus, 3000);
setInterval(evaluate, 15000);
