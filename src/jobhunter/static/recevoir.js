// Reçoit la page d'annonce envoyée par le bouton « Envoyer à Job Hunter », puis la confie à l'IA.
// Premier passage : l'onglet vient d'un autre site, le navigateur n'y joint pas le cookie de connexion (SameSite strict).
// On garde l'annonce dans l'onglet et on recharge la page depuis Job Hunter lui-même : le cookie est alors joint.
const etat = document.getElementById("etat");
const CLE = "jh-annonce";
const envoyer = (corps) => {
  fetch("/recevoir", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corps), credentials: "same-origin" })
    .then(async (r) => {
      const d = await r.json().catch(() => ({}));
      if (d.aller) return location.replace(d.aller);
      etat.textContent = d.erreur || "Échec de la réception.";
      if (d.connexion) document.getElementById("suite").hidden = false;
    })
    .catch(() => { etat.textContent = "Job Hunter ne répond pas : est-il lancé ?"; });
};
if (new URLSearchParams(location.search).get("suite")) {
  const garde = sessionStorage.getItem(CLE);
  sessionStorage.removeItem(CLE);
  // Rien de gardé : le site a coupé le lien entre onglets, l'annonce est dans le presse-papiers (copiée au clic).
  envoyer(garde ? JSON.parse(garde) : { mode: "presse" });
} else {
  let fait = false;
  const suite = () => { fait = true; location.replace("/recevoir?suite=1"); };
  window.addEventListener("message", (e) => {
    if (fait || !window.opener || e.source !== window.opener || !e.data || e.data.jh !== 1) return;
    sessionStorage.setItem(CLE, JSON.stringify(e.data));
    suite();
  });
  if (window.opener) window.opener.postMessage("jh-pret", "*");
  setTimeout(() => { if (!fait) suite(); }, window.opener ? 3000 : 300);
}
