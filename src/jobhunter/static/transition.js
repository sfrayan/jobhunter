// Le titre d'un dossier glisse de la liste « Aujourd'hui » jusqu'à sa page, et revient au retour.
// Chargé dans <head> sans « defer » : « pagereveal » part avant le premier affichage.
// Marque aussi la page « js » tout de suite, pour que les entrées animées ne clignotent pas au chargement.
document.documentElement.classList.add("js");
const idDossier = (url) => (url ? new URL(url, location.href).pathname.match(/^\/dossiers\/([^/]+)$/)?.[1] : undefined);
const nommer = (id, transition) => {
  const el = id && document.querySelector(`[data-vt="${CSS.escape(id)}"]`);
  if (!el) return;
  el.style.viewTransitionName = "dossier";
  const effacer = () => { el.style.viewTransitionName = ""; };
  transition?.finished.then(effacer, effacer);
};
addEventListener("pageswap", (e) => {
  if (e.viewTransition) nommer(idDossier(e.activation?.entry?.url) || idDossier(location.href), e.viewTransition);
});
addEventListener("pagereveal", (e) => {
  // Onglet caché ou page déjà affichée : le navigateur annule la transition, la page s'affiche normalement.
  e.viewTransition?.ready.catch(() => {});
  if (e.viewTransition) nommer(idDossier(location.href) || idDossier(navigation?.activation?.from?.url), e.viewTransition);
});
