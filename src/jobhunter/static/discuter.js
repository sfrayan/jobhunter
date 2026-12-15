// Discussion avec l'IA locale. Tout passe par textContent : aucun texte reçu n'est interprété comme du HTML.
const $ = (id) => document.getElementById(id);
const el = (tag, text, cls) => { const e = document.createElement(tag); if (text) e.textContent = text; if (cls) e.className = cls; return e; };
const chat = document.querySelector(".salon").dataset.chat, propos = $("propos"), champ = $("message");
let dernier = 0, tache = "";

function ligne(m) {
  const li = el("li", "", m.role);
  if (m.role === "outil" && m.detail.demande) {
    li.className = "tache";
    const b = el("button", "Confier à l'équipe", "main");
    b.type = "button";
    b.onclick = () => { $("confier").elements.demande.value = m.detail.demande; $("confier").requestSubmit(); };
    li.append(el("p", m.detail.demande), b);
  } else if (m.role === "outil" && m.detail.lien?.startsWith("/")) {
    const a = el("a", m.text);
    a.href = m.detail.lien;
    li.append(a);
  } else li.append(el("p", m.role === "erreur" && !m.text.startsWith("Arrêté") ? `L'IA n'a pas pu répondre : ${m.text}` : m.text, "lignes"));
  if (m.detail.doutes) li.append(el("p", `À vérifier, absent de vos données : ${m.detail.doutes.join(", ")}.`, "doutes"));
  return li;
}

function brouillon(s) {
  let li = $("brouillon");
  if (!s.occupe) return li?.remove();
  if (!li) { li = el("li", "", "ia"); li.id = "brouillon"; li.append(el("p", "", "lignes")); }
  const texte = s.direct?.texte, p = li.firstChild;
  p.textContent = texte || s.attente || (s.direct?.secondes > 12 ? "Le modèle se charge, environ une minute la première fois…" : "L'IA réfléchit…");
  p.classList.toggle("soft", !texte);
  propos.append(li);
}

async function suivre() {
  let pause = 2500;
  if (!document.hidden) try {
    const r = await fetch(`/discuter/${chat}/etat?apres=${dernier}`);
    if (r.redirected) return location.reload();
    const s = await r.json(), bas = innerHeight + scrollY > document.body.scrollHeight - 160 || !dernier;
    $("brouillon")?.remove();
    for (const m of s.messages) { dernier = m.id; propos.append(ligne(m)); }
    brouillon(s);
    tache = s.tache;
    $("stop").hidden = !s.occupe;
    $("envoyer").disabled = s.occupe;
    if (bas && (s.messages.length || s.occupe)) scrollTo(0, document.body.scrollHeight);
    if (s.occupe) pause = 350;
  } catch { pause = 4000; }
  setTimeout(suivre, pause);
}

champ.addEventListener("keydown", (e) => {
  if (e.key !== "Enter" || e.shiftKey || e.isComposing) return;
  e.preventDefault();
  if (champ.value.trim() && !$("envoyer").disabled) $("parler").requestSubmit();
});
document.querySelectorAll(".idee").forEach((b) => { b.onclick = () => { champ.value = b.textContent; $("parler").requestSubmit(); }; });
$("stop").onclick = () => { if (tache) { $("arret").action = `/atelier/taches/${tache}/arreter?retour=${chat}`; $("arret").submit(); } };
if (chat) suivre();
