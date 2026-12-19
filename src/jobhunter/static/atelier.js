// Suit l'équipe en direct. Tout passe par textContent : aucun texte reçu n'est interprété comme du HTML.
const $ = (id) => document.getElementById(id);
const el = (tag, text, cls) => { const e = document.createElement(tag); if (text) e.textContent = text; if (cls) e.className = cls; return e; };
const nb = (n) => Number(n).toLocaleString("fr-FR");
const STATUTS = { attente: "En attente", en_cours: "En cours", finie: "Terminée", erreur: "Échec", arretee: "Arrêtée" };
const AUTEURS = { vous: "vous", claude: "Claude", autopilote: "l'autopilote" };
let dernier = 0;

function fiche(id, actif, lignes) {
  const box = $(id);
  box.classList.toggle("actif", actif);
  box.querySelector("dl").replaceChildren(...lignes.filter((l) => l[1]).flatMap(([t, d]) => [el("dt", t), el("dd", d)]));
}

function machines(s) {
  const d = s.direct, postes = s.machines;
  const jour = (m) => s.jour[m] && `${nb(s.jour[m].appels)} appel${s.jour[m].appels > 1 ? "s" : ""}, ${nb(s.jour[m].jetons)} jetons, ${nb(s.jour[m].vitesse || 0)} par seconde`;
  const memoire = (m) => m.charge ? `${m.charge.nom}, ${nb(m.charge.go)} Go, ${m.charge.carte} % sur la carte graphique${m.charge.carte < 100 ? ", le reste en mémoire vive" : ""}` : "";
  const ici = (m) => d && d.machine === m;
  const site = s.site && (s.site.etat === "sur_site" ? `Edge remplit le formulaire${s.site.entreprise ? " de " + s.site.entreprise : ""}` : "Edge attend que vous terminiez une candidature");
  const ia = (p) => (p.moteur ? `${p.modele}, servi par ${p.moteur}` : "") || memoire(p) || (p.joignable && p.modele ? `${p.modele} se chargera à la prochaine tâche` : "");
  postes.forEach((p, i) => {
    const id = `poste-${i}`;
    if (!$(id)) return;
    if (p.role === "ia") fiche(id, ici(p.nom), [
      ["En ce moment", ici(p.nom) ? `${d.agent} : ${d.quoi}` : p.joignable ? "Au repos, prêt" : "Ne répond pas : allumé, et Ollama lancé ?"],
      ["En mémoire", ia(p)],
      ["Aujourd'hui", jour(p.nom) || "Aucun appel"]]);
    else if (p.role === "local") fiche(id, ici(p.nom) || s.site?.etat === "sur_site", [
      ["En ce moment", site || (ici(p.nom) ? `${d.agent} : ${d.quoi}` : "Job Hunter tourne, rien à faire")],
      ["IA de secours", p.secours ? memoire(p) || (p.joignable ? "Prête, inutilisée" : "Éteinte, démarre seule si l'IA principale ne répond pas") : ""],
      ["Aujourd'hui", jour(p.nom) || "Aucun appel à l'IA"]]);
    else fiche(id, ici(p.nom) || s.site?.etat === "sur_site", [
      ["En ce moment", site || (ici(p.nom) ? `${d.agent} : ${d.quoi}` : p.joignable ? "Au repos, prêt" : "Ollama en veille : il démarrera à la prochaine tâche")],
      ["En mémoire", ia(p)],
      ["Aujourd'hui", jour(p.nom) || "Aucun appel à l'IA"]]);
  });
  const principal = postes[0]?.nom, n = s.jour[principal]?.appels || 0;
  const total = Object.values(s.jour).reduce((t, j) => t + (j.appels || 0), 0);
  $("preuve").textContent = !total ? "L'IA n'a pas encore travaillé aujourd'hui."
    : postes.length === 1 || n === total ? `Aujourd'hui, ${principal} a fait tout le travail de l'IA : ${nb(total)} appel${total > 1 ? "s" : ""}.`
    : `Aujourd'hui, ${principal} a traité ${nb(n)} appels sur ${nb(total)}. Le secours a pris le relais pour les autres.`;
}

function direct(d, autres = []) {
  const box = $("ecrit"), bas = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
  box.classList.toggle("repos", !d);
  box.classList.toggle("ecrit", !!(d && d.texte));
  $("qui").textContent = d ? `${d.agent}, ${d.servi || d.machine}${autres.length ? ` (et ${autres.length} autre${autres.length > 1 ? "s" : ""} en même temps)` : ""}` : "Personne ne travaille";
  $("mesure").textContent = d ? `${d.secondes} s, ${nb(d.jetons)} jetons${d.vitesse ? `, ${nb(d.vitesse)} par seconde` : ""}` : "";
  box.textContent = !d ? "Le texte s'écrira ici, mot à mot, dès qu'une tâche commence."
    : d.texte || (d.jetons ? `${d.quoi}…` : `${d.quoi}. Le modèle lit la consigne…`);
  if (bas) box.scrollTop = box.scrollHeight;
}

function fil(messages) {
  for (const m of messages) {
    dernier = Math.max(dernier, m.id);
    const li = el("li", "", m.genre), tete = el("p", "", "de"), corps = el("p", m.text, "lignes");
    const lien = el("a", m.title.length > 60 ? m.title.slice(0, 58) + "…" : m.title);
    lien.href = `/atelier/taches/${m.task_id}`;
    tete.append(el("strong", m.sender), ` à ${m.recipient}, `, lien, el("time", new Date(m.at).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })));
    li.append(tete, corps);
    $("fil").prepend(li);
    if (corps.scrollHeight > corps.clientHeight + 4) {
      const plus = el("button", "Lire la suite", "lien");
      plus.onclick = () => { corps.classList.add("tout"); plus.remove(); };
      li.append(plus);
    }
  }
  while ($("fil").children.length > 60) $("fil").lastChild.remove();
  if (!$("fil").children.length) $("fil").append(el("li", "Aucun échange pour l'instant. Confiez une tâche ou ajoutez une offre.", "vide"));
  else if ($("fil").children.length > 1) $("fil").querySelector(".vide")?.remove();
}

let vues = "";
function taches(liste) {
  const cle = JSON.stringify(liste.map((t) => [t.id, t.status]));
  if (cle === vues) return;
  vues = cle;
  $("taches").replaceChildren(...liste.map((t) => {
    const li = el("li"), lien = el("a", t.title);
    lien.href = `/atelier/taches/${t.id}`;
    li.append(lien, el("span", `${STATUTS[t.status]}, par ${AUTEURS[t.author] || t.author}`, "soft"));
    if (t.kind !== "site" && (t.status === "en_cours" || t.status === "attente")) {
      const b = el("button", "Arrêter", "lien");
      b.onclick = () => { $("arret").action = `/atelier/taches/${t.id}/arreter`; $("arret").submit(); };
      li.append(b);
    }
    return li;
  }));
  if (!liste.length) $("taches").append(el("li", "Aucune tâche.", "soft"));
}

async function suivre() {
  let pause = 1500;
  if (!document.hidden) try {
    const r = await fetch(`/atelier/etat?apres=${dernier}`);
    if (r.redirected) return location.reload();
    const s = await r.json();
    machines(s); direct(s.direct, s.autres); fil(s.messages); taches(s.taches);
    if (s.direct) pause = 350;
  } catch { $("preuve").textContent = "Job Hunter ne répond plus : relancez demarrer.cmd."; pause = 4000; }
  setTimeout(suivre, pause);
}
suivre();
