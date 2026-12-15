// Comportements communs à toutes les pages. Tout marche aussi sans ce script : il ajoute le mouvement, les sons et les raccourcis.
const sansAccent = (s) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
const saisieEnCours = () => [...document.querySelectorAll("textarea, input[type=text], input[type=password], input[type=number]")]
  .some((e) => e.value !== e.defaultValue && !e.closest("#palette"));
const calme = matchMedia("(prefers-reduced-motion: reduce)");
const finePointe = matchMedia("(pointer: fine)");

/* ---------- Sons : fabriqués sur place par le navigateur, aucun fichier ---------- */
const Son = (() => {
  const bouton = document.getElementById("son");
  let ctx = null, actif = localStorage.getItem("jh-son") !== "0";
  const montrer = () => {
    if (!bouton) return;
    bouton.setAttribute("aria-pressed", String(actif));
    bouton.title = actif ? "Couper les sons" : "Remettre les sons";
  };
  // Le navigateur ne joue un son qu'après un geste de la personne sur ce site.
  const permis = () => navigator.userActivation?.hasBeenActive || document.referrer.startsWith(location.origin);
  const audio = () => {
    if (!actif || !permis()) return null;
    if (!ctx) { try { ctx = new AudioContext(); } catch { return null; } }
    if (ctx.state === "suspended") ctx.resume().catch(() => {});
    return ctx;
  };
  const note = (f1, f2, duree, forme = "sine", vol = 0.06, dans = 0) => {
    const a = audio(); if (!a) return;
    const t = a.currentTime + dans, o = a.createOscillator(), g = a.createGain();
    o.type = forme;
    o.frequency.setValueAtTime(f1, t);
    o.frequency.exponentialRampToValueAtTime(f2, t + duree);
    g.gain.setValueAtTime(0.0001, t);
    g.gain.exponentialRampToValueAtTime(vol, t + 0.012);
    g.gain.exponentialRampToValueAtTime(0.0001, t + duree);
    o.connect(g).connect(a.destination);
    o.start(t); o.stop(t + duree + 0.03);
  };
  const souffle = (duree, vol) => {
    const a = audio(); if (!a) return;
    const t = a.currentTime, n = Math.floor(a.sampleRate * duree), buf = a.createBuffer(1, n, a.sampleRate), d = buf.getChannelData(0);
    for (let i = 0; i < n; i++) d[i] = Math.random() * 2 - 1;
    const src = a.createBufferSource(), f = a.createBiquadFilter(), g = a.createGain();
    src.buffer = buf; f.type = "bandpass"; f.Q.value = 1.1;
    f.frequency.setValueAtTime(320, t); f.frequency.exponentialRampToValueAtTime(2800, t + duree);
    g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(vol, t + duree * 0.4); g.gain.exponentialRampToValueAtTime(0.0001, t + duree);
    src.connect(f).connect(g).connect(a.destination); src.start(t);
  };
  const jouer = {
    clic: () => note(1500, 760, 0.05, "triangle", 0.03),
    survol: () => note(2300, 1900, 0.03, "sine", 0.01),
    succes: () => { note(659, 659, 0.16, "sine", 0.06); note(988, 988, 0.34, "sine", 0.06, 0.09); },
    erreur: () => { note(200, 150, 0.18, "triangle", 0.07); note(200, 140, 0.24, "triangle", 0.07, 0.17); },
    ping: () => { note(1320, 1240, 1.2, "sine", 0.045); note(1320, 1240, 0.9, "sine", 0.014, 0.3); },
    ouvre: () => souffle(0.32, 0.045),
    ferme: () => souffle(0.2, 0.03),
  };
  montrer();
  bouton?.addEventListener("click", () => {
    actif = !actif;
    localStorage.setItem("jh-son", actif ? "1" : "0");
    montrer();
    jouer.succes();
  });
  return jouer;
})();
window.JH = { son: Son, calme };

document.addEventListener("pointerdown", (e) => {
  const c = e.target.closest("button, .bouton, a, summary, .coches label");
  if (c && !c.closest("#son")) Son.clic();
  // Une onde part du point de contact sur les boutons
  const b = e.target.closest("button:not(.lien):not(.fermer), .bouton");
  if (!b || calme.matches) return;
  const r = b.getBoundingClientRect(), o = document.createElement("span");
  o.className = "onde";
  o.style.left = `${e.clientX - r.left}px`;
  o.style.top = `${e.clientY - r.top}px`;
  b.append(o);
  setTimeout(() => o.remove(), 650);
}, { passive: true });

/* ---------- Entrées : chaque bloc glisse et s'allume quand il arrive à l'écran ---------- */
const ANIMES = ".entete, .tete-recherche, .retour, .ciel-texte > *, .radar, .tuile, .suivi-tete, .piste, .carte, .panneau, .trouvees > li, "
  + ".fait, .feuille, .poste, .direct, .salon, .avis:not(.toast), .parcours, .filtres, p.vide, .attente, .chemise, main > h1, main > h1 + p";
const observe = "IntersectionObserver" in window && new IntersectionObserver((entrees) => entrees.forEach((e) => {
  if (!e.isIntersecting) return;
  e.target.classList.add("vu");
  observe.unobserve(e.target);
}), { rootMargin: "0px 0px -4% 0px", threshold: 0 });

function compter(el) {
  const fin = parseInt(el.dataset.compte, 10);
  if (!fin || el.dataset.compte_fait || calme.matches || !observe) return;
  el.dataset.compte_fait = "1";
  el.textContent = "0";
  const io = new IntersectionObserver(([e]) => {
    if (!e.isIntersecting) return;
    io.disconnect();
    const t0 = performance.now(), duree = 1300;
    const pas = (t) => {
      const k = Math.min(1, (t - t0) / duree);
      el.textContent = k >= 1 ? String(fin) : String(Math.round(fin * (1 - Math.pow(2, -10 * k))));
      if (k < 1) requestAnimationFrame(pas);
    };
    requestAnimationFrame(pas);
  });
  io.observe(el);
}

function animer(racine, deja) {
  const rangs = new Map();
  racine.querySelectorAll(ANIMES).forEach((el) => {
    if (el.hasAttribute("data-r") || el.closest(".tiroir, .palette, .toasts, .barre")) return;
    const parent = el.parentElement, i = rangs.get(parent) || 0;
    rangs.set(parent, i + 1);
    el.setAttribute("data-r", "");
    el.style.setProperty("--i", String(Math.min(i, 10)));
    if (deja || calme.matches || !observe) el.classList.add("vu");
    else observe.observe(el);
  });
  if (!deja) racine.querySelectorAll("[data-compte]").forEach(compter);
}
animer(document.querySelector("main") || document.body);

/* ---------- Projecteur et inclinaison des cartes, halo qui suit la souris ---------- */
let halo = null;
if (finePointe.matches && !calme.matches && document.body.classList.contains("app")) {
  halo = document.createElement("div");
  halo.id = "halo";
  document.body.append(halo);
}
const PROJECTEURS = ".carte, .trouvees > li, .tuile, .poste";
document.addEventListener("pointermove", (e) => {
  if (halo) halo.style.transform = `translate3d(${e.clientX}px, ${e.clientY}px, 0)`;
  const c = e.target.closest?.(PROJECTEURS);
  if (!c) return;
  const r = c.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
  c.style.setProperty("--mx", `${x}px`);
  c.style.setProperty("--my", `${y}px`);
  if (c.classList.contains("carte") && !calme.matches) {
    c.style.setProperty("--ry", `${((x / r.width - 0.5) * 7).toFixed(2)}deg`);
    c.style.setProperty("--rx", `${((0.5 - y / r.height) * 7).toFixed(2)}deg`);
  }
}, { passive: true });
document.addEventListener("pointerout", (e) => {
  const c = e.target.closest?.(".carte");
  if (c && !c.contains(e.relatedTarget)) { c.style.setProperty("--rx", "0deg"); c.style.setProperty("--ry", "0deg"); }
}, { passive: true });

/* ---------- La barre du haut : un curseur glisse sous l'onglet visé ---------- */
const onglets = document.getElementById("onglets"), curseur = onglets?.querySelector(".curseur");
if (curseur) {
  const liens = [...onglets.querySelectorAll("ul:not(.onglets-plus) a")];
  const courant = () => liens.find((a) => a.hasAttribute("aria-current"));
  const placer = (a, instant) => {
    if (!a || getComputedStyle(curseur).display === "none") { curseur.classList.remove("pret"); return; }
    const r = a.getBoundingClientRect(), b = onglets.getBoundingClientRect();
    if (instant) curseur.style.transition = "none";
    curseur.style.width = `${r.width}px`;
    curseur.style.height = `${r.height}px`;
    curseur.style.transform = `translate(${r.left - b.left}px, ${r.top - b.top}px)`;
    curseur.classList.add("pret");
    if (instant) { void curseur.offsetWidth; curseur.style.transition = ""; }
  };
  placer(courant(), true);
  liens.forEach((a) => a.addEventListener("pointerenter", () => { placer(a); Son.survol(); }));
  onglets.addEventListener("pointerleave", () => placer(courant()));
  addEventListener("resize", () => placer(courant(), true));
  document.fonts?.ready.then(() => placer(courant(), true));
}

/* ---------- Menu plein écran sur petit écran ---------- */
const barre = document.getElementById("barre"), ouvrirMenu = document.querySelector(".ouvrir-menu");
const basculerMenu = (ouvert) => {
  barre.classList.toggle("ouverte", ouvert);
  ouvrirMenu.setAttribute("aria-expanded", String(ouvert));
  document.documentElement.classList.toggle("fige", ouvert);
  ouvert ? Son.ouvre() : Son.ferme();
};
ouvrirMenu?.addEventListener("click", () => basculerMenu(!barre.classList.contains("ouverte")));

/* ---------- Le tiroir « Nouvelle offre » ---------- */
const tiroir = document.getElementById("nouvelle");
const ouvrirTiroir = () => {
  tiroir.classList.add("ouvert");
  document.documentElement.classList.add("fige");
  Son.ouvre();
  setTimeout(() => tiroir.querySelector("button, textarea, input:not([type=hidden])")?.focus({ preventScroll: true }), 350);
};
const fermerTiroir = () => {
  tiroir.classList.remove("ouvert");
  document.documentElement.classList.remove("fige");
  if (location.hash === "#nouvelle") history.replaceState(history.state, "", location.pathname + location.search);
  Son.ferme();
};
if (tiroir) {
  if (location.hash === "#nouvelle") {
    tiroir.classList.add("ouvert");
    history.replaceState(history.state, "", location.pathname + location.search);
  }
  if (tiroir.classList.contains("ouvert")) document.documentElement.classList.add("fige");
}
document.addEventListener("click", (e) => {
  if (e.target.closest("[data-ouvre=nouvelle]") && tiroir) { e.preventDefault(); ouvrirTiroir(); }
  else if (e.target.closest("[data-ferme=nouvelle]") && tiroir) { e.preventDefault(); fermerTiroir(); }
  else if (barre?.classList.contains("ouverte") && e.target.closest(".onglets a")) basculerMenu(false);
});
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (tiroir?.classList.contains("ouvert")) fermerTiroir();
  if (barre?.classList.contains("ouverte")) basculerMenu(false);
});

/* ---------- Pendant que l'IA travaille : la page se met à jour seule, sans éclair ni saut ---------- */
if (document.body.dataset.busy === "1") {
  const propre = document.querySelector("script[src*='atelier'], script[src*='discuter'], script[src*='recevoir']");
  const relire = async () => {
    if (document.hidden || saisieEnCours() || document.getElementById("palette")?.open || tiroir?.classList.contains("ouvert")) return;
    if (propre) return location.reload();
    try {
      const r = await fetch(location.href, { headers: { "X-Relecture": "1" } });
      if (!r.ok || r.redirected) return location.reload();
      const doc = new DOMParser().parseFromString(await r.text(), "text/html");
      const neuf = doc.querySelector("main"), vieux = document.querySelector("main");
      if (neuf && neuf.innerHTML !== vieux.innerHTML) {
        const ouverts = [...vieux.querySelectorAll("details")].map((d) => d.open);
        const remplacer = () => {
          vieux.innerHTML = neuf.innerHTML;
          vieux.querySelectorAll("details").forEach((d, i) => { if (i in ouverts) d.open = ouverts[i]; });
          brancher(vieux);
          animer(vieux, true);
          window.JH.radar?.();
        };
        document.startViewTransition && !calme.matches ? document.startViewTransition(remplacer) : remplacer();
        document.title = doc.title;
      }
      const menu = doc.querySelector("#onglets > ul"), ici = document.querySelector("#onglets > ul");
      if (menu && ici && menu.innerHTML !== ici.innerHTML) ici.innerHTML = menu.innerHTML;
      if (doc.body.dataset.busy !== "1") { document.body.dataset.busy = "0"; clearInterval(minuteur); }
    } catch { /* serveur en redémarrage : on réessaie au tour suivant */ }
  };
  const minuteur = setInterval(relire, 4000);
}

/* ---------- Un envoi ne part qu'une fois ; le bouton montre qu'il travaille ---------- */
document.addEventListener("submit", (e) => {
  const form = e.target, colle = document.getElementById("main-offre");
  // Une annonce déjà collée à la main passe avant le presse-papiers : un clic sur le mauvais bouton ne doit pas la perdre.
  if (form.id === "presse" && colle && colle.elements.texte.value.trim().length >= 150) {
    e.preventDefault();
    return colle.requestSubmit();
  }
  if (form.dataset.sent) return e.preventDefault();
  form.dataset.sent = "1";
  const bouton = e.submitter || form.querySelector("button");
  if (bouton) bouton.setAttribute("aria-busy", "true");
});
window.addEventListener("pageshow", () => document.querySelectorAll("form").forEach((f) => {
  delete f.dataset.sent;
  f.querySelectorAll("button").forEach((b) => b.removeAttribute("aria-busy"));
}));

/* ---------- Messages après une action : un son, puis ils s'effacent seuls (sauf les erreurs) ---------- */
function brancher(racine) {
  racine.querySelectorAll(".toast").forEach((t) => {
    const fermer = () => { t.classList.add("part"); setTimeout(() => t.remove(), 300); };
    t.querySelector(".fermer")?.addEventListener("click", fermer);
    if (t.classList.contains("ok")) setTimeout(fermer, 6000);
  });
}
brancher(document);
if (document.querySelector(".toast.ko")) Son.erreur();
else if (document.querySelector(".toast.ok")) Son.succes();
{
  const u = new URL(location.href);
  if (u.searchParams.has("info") || u.searchParams.has("erreur")) {
    u.searchParams.delete("info");
    u.searchParams.delete("erreur");
    history.replaceState(history.state, "", u.pathname + u.search + u.hash);
  }
}

/* ---------- État de l'IA : le point de la barre et la ligne du pied de page ---------- */
const ia = document.getElementById("ia"), point = document.getElementById("ia-point");
const etatIA = () => {
  if (document.hidden) return;
  fetch("/ia").then((r) => r.json()).then((d) => {
    const cls = `${d.ok ? "ok" : "ko"}${d.actif ? " actif" : ""}`;
    if (ia) { ia.textContent = d.texte; ia.className = cls; }
    if (point) { point.className = `point-ia ${cls}`; point.title = d.texte; }
  }).catch(() => {
    if (ia) { ia.textContent = "État de l'IA inconnu"; ia.className = "ko"; }
    if (point) point.className = "point-ia ko";
  });
};
if (ia || point) { etatIA(); setInterval(etatIA, 5000); }

/* ---------- Palette « Aller à » : Ctrl+K, puis quelques lettres ---------- */
const palette = document.getElementById("palette");
if (palette) {
  const champ = palette.querySelector("input"), rien = palette.querySelector(".rien");
  const options = [...palette.querySelectorAll("a[role=option]")];
  const lignes = [...palette.querySelectorAll("#palette-liste > li")];
  let choix = 0;
  const visibles = () => options.filter((a) => !a.parentElement.hidden);
  const choisir = (i) => {
    const v = visibles();
    options.forEach((a) => a.setAttribute("aria-selected", "false"));
    if (!v.length) return;
    choix = (i + v.length) % v.length;
    v[choix].setAttribute("aria-selected", "true");
    v[choix].scrollIntoView({ block: "nearest" });
  };
  const filtrer = () => {
    const mots = sansAccent(champ.value).split(/\s+/).filter(Boolean);
    options.forEach((a) => { const t = sansAccent(a.textContent); a.parentElement.hidden = !mots.every((m) => t.includes(m)); });
    lignes.forEach((li, i) => {
      if (!li.classList.contains("groupe")) return;
      const suite = [];
      for (let j = i + 1; j < lignes.length && !lignes[j].classList.contains("groupe") && !lignes[j].classList.contains("rien"); j++) suite.push(lignes[j]);
      li.hidden = suite.every((x) => x.hidden);
    });
    rien.hidden = visibles().length > 0;
    choisir(0);
  };
  const ouvrir = () => { champ.value = ""; filtrer(); palette.showModal(); champ.focus(); Son.ouvre(); };
  document.getElementById("ouvrir-palette")?.addEventListener("click", ouvrir);
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      palette.open ? palette.close() : ouvrir();
    }
  });
  champ.addEventListener("input", filtrer);
  champ.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); choisir(choix + (e.key === "ArrowDown" ? 1 : -1)); }
    if (e.key === "Enter") { e.preventDefault(); visibles()[choix]?.click(); }
  });
  options.forEach((a) => a.addEventListener("mousemove", () => choisir(visibles().indexOf(a))));
  palette.addEventListener("click", (e) => {
    if (e.target === palette) palette.close();
    // « Nouvelle offre » depuis la palette : sur l'accueil, on ouvre le tiroir sans recharger.
    if (e.target.closest("a[href='/#nouvelle']") && tiroir) { e.preventDefault(); palette.close(); ouvrirTiroir(); }
  });
}
