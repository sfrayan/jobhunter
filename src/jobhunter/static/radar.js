// Le radar de la page « Aujourd'hui » : chaque dossier à valider est une cible, placée par sa note
// (au centre les meilleures, au bord les plus faibles). Le faisceau tourne et allume les cibles qu'il touche.
// Dessiné en direct dans un <canvas> : aucune image ni vidéo téléchargée. Sans script, les cibles restent une liste de liens.
(() => {
  const TOUR = 4.2;            // secondes par tour
  const SILLAGE = 1.25;        // largeur du faisceau, en radians
  const LUEUR = 2.6;           // secondes de lueur après le passage du faisceau
  const calme = matchMedia("(prefers-reduced-motion: reduce)");
  let courant = null;

  // Toujours la même place pour le même dossier : un petit hachage de son identifiant donne l'angle.
  const hachage = (s) => { let h = 2166136261; for (const c of s) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return (h >>> 0) / 4294967296; };
  const rayon = (score) => 0.06 + (100 - Math.max(0, Math.min(100, score))) / 100 * 0.9;
  const pleinTour = Math.PI * 2;
  const norme = (a) => ((a % pleinTour) + pleinTour) % pleinTour;

  function lancer() {
    courant?.arreter();
    const boite = document.getElementById("radar");
    courant = boite ? creer(boite) : null;
  }

  function creer(boite) {
    const toile = boite.querySelector("canvas"), ctx = toile.getContext("2d");
    const fond = document.createElement("canvas"), fctx = fond.getContext("2d");
    const liens = [...boite.querySelectorAll(".cibles a")];
    let taille = 0, dpr = 1, angle = -Math.PI / 2, avant = 0, image = 0, visible = true, premierPing = false;

    // Placer les cibles : angle tiré de l'identifiant, rayon tiré de la note ; on écarte celles qui se chevauchent.
    const cibles = [];
    liens.forEach((a, i) => {
      const r = rayon(parseFloat(a.dataset.score) || 0);
      let t = hachage(a.dataset.id || String(i)) * pleinTour;
      for (let essai = 0; essai < 14; essai++) {
        const x = Math.cos(t) * r, y = Math.sin(t) * r;
        if (cibles.every((c) => Math.hypot(c.x - x, c.y - y) > 0.12)) break;
        t += 0.5;
      }
      const c = { a, r, t: norme(t), x: Math.cos(t) * r, y: Math.sin(t) * r, touche: -99, meilleure: a.classList.contains("meilleure") };
      a.style.left = `${50 + c.x * 46}%`;
      a.style.top = `${50 + c.y * 46}%`;
      a.style.animationDelay = `${0.35 + i * 0.09}s`;
      a.classList.add("place");
      a.addEventListener("pointerenter", () => window.JH?.son.ping());
      cibles.push(c);
    });

    // Des échos fixes, très pâles, donnent de la matière à l'écran.
    const echos = Array.from({ length: 46 }, (_, i) => {
      const t = hachage(`echo${i}`) * pleinTour, r = 0.15 + hachage(`r${i}`) * 0.8;
      return { x: Math.cos(t) * r, y: Math.sin(t) * r, t: norme(t), touche: -99 };
    });

    function decor() {
      fond.width = fond.height = taille * dpr;
      const c = fctx, m = taille / 2, R = m * 0.92;
      c.setTransform(dpr, 0, 0, dpr, 0, 0);
      c.clearRect(0, 0, taille, taille);
      const disque = c.createRadialGradient(m, m, 0, m, m, R);
      disque.addColorStop(0, "rgba(30, 44, 110, .55)");
      disque.addColorStop(0.7, "rgba(14, 20, 60, .45)");
      disque.addColorStop(1, "rgba(8, 12, 36, .2)");
      c.fillStyle = disque;
      c.beginPath(); c.arc(m, m, R, 0, pleinTour); c.fill();
      // Anneaux de note : 80, 60, 40, 20 sur 100
      c.lineWidth = 1;
      c.font = `600 ${Math.max(10, taille / 52)}px "Segoe UI Variable Text", "Segoe UI", sans-serif`;
      c.textBaseline = "middle";
      [80, 60, 40, 20].forEach((n) => {
        const rr = rayon(n) * R;
        c.strokeStyle = "rgba(150, 165, 255, .14)";
        c.setLineDash(n === 60 ? [] : [2, 5]);
        c.beginPath(); c.arc(m, m, rr, 0, pleinTour); c.stroke();
        c.setLineDash([]);
        c.fillStyle = "rgba(164, 172, 212, .55)";
        c.fillText(String(n), m + Math.cos(-1.05) * rr + 5, m + Math.sin(-1.05) * rr - 2);
      });
      // Bord : dégradé d'aurore
      const bord = c.createLinearGradient(0, 0, taille, taille);
      bord.addColorStop(0, "rgba(139, 108, 255, .8)");
      bord.addColorStop(0.5, "rgba(79, 139, 255, .45)");
      bord.addColorStop(1, "rgba(46, 224, 240, .8)");
      c.strokeStyle = bord; c.lineWidth = 1.5;
      c.beginPath(); c.arc(m, m, R, 0, pleinTour); c.stroke();
      // Croix et graduations
      c.strokeStyle = "rgba(150, 165, 255, .1)"; c.lineWidth = 1;
      c.beginPath(); c.moveTo(m - R, m); c.lineTo(m + R, m); c.moveTo(m, m - R); c.lineTo(m, m + R); c.stroke();
      for (let d = 0; d < 360; d += 5) {
        const t = (d * Math.PI) / 180, long = d % 30 === 0 ? 10 : 4;
        c.strokeStyle = d % 30 === 0 ? "rgba(150, 165, 255, .45)" : "rgba(150, 165, 255, .2)";
        c.beginPath();
        c.moveTo(m + Math.cos(t) * (R + 3), m + Math.sin(t) * (R + 3));
        c.lineTo(m + Math.cos(t) * (R + 3 + long), m + Math.sin(t) * (R + 3 + long));
        c.stroke();
      }
    }

    function dessiner(maintenant) {
      const m = taille / 2, R = m * 0.92;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, taille, taille);
      ctx.drawImage(fond, 0, 0, taille, taille);
      // Le faisceau et son sillage
      if (ctx.createConicGradient) {
        const g = ctx.createConicGradient(angle - SILLAGE, m, m), k = SILLAGE / pleinTour;
        g.addColorStop(0, "rgba(46, 224, 240, 0)");
        g.addColorStop(k * 0.7, "rgba(46, 224, 240, .07)");
        g.addColorStop(k, "rgba(46, 224, 240, .32)");
        g.addColorStop(Math.min(1, k + 0.0001), "rgba(46, 224, 240, 0)");
        ctx.fillStyle = g;
        ctx.beginPath(); ctx.moveTo(m, m); ctx.arc(m, m, R, angle - SILLAGE, angle); ctx.closePath(); ctx.fill();
      }
      ctx.save();
      ctx.shadowColor = "rgba(46, 224, 240, .9)"; ctx.shadowBlur = 14;
      ctx.strokeStyle = "rgba(160, 245, 255, .95)"; ctx.lineWidth = 2;
      ctx.beginPath(); ctx.moveTo(m, m); ctx.lineTo(m + Math.cos(angle) * R, m + Math.sin(angle) * R); ctx.stroke();
      ctx.restore();
      // Échos pâles qui s'allument au passage
      echos.forEach((e) => {
        const vie = Math.max(0, 1 - (maintenant - e.touche) / (LUEUR * 0.8));
        ctx.fillStyle = `rgba(140, 230, 255, ${0.08 + vie * 0.5})`;
        ctx.beginPath(); ctx.arc(m + e.x * R, m + e.y * R, 1.3 + vie, 0, pleinTour); ctx.fill();
      });
      // Lueur ambrée sous chaque cible touchée
      cibles.forEach((c) => {
        const vie = Math.max(0, 1 - (maintenant - c.touche) / LUEUR);
        if (!vie) return;
        const x = m + c.x * R, y = m + c.y * R, rr = 16 + (1 - vie) * 26;
        const g = ctx.createRadialGradient(x, y, 0, x, y, rr);
        g.addColorStop(0, `rgba(255, 170, 70, ${0.55 * vie})`);
        g.addColorStop(1, "rgba(255, 120, 60, 0)");
        ctx.fillStyle = g;
        ctx.beginPath(); ctx.arc(x, y, rr, 0, pleinTour); ctx.fill();
      });
      // Le centre : votre position
      const pouls = (Math.sin(maintenant * 2.4) + 1) / 2;
      ctx.fillStyle = "rgba(46, 224, 240, .9)";
      ctx.beginPath(); ctx.arc(m, m, 3.5, 0, pleinTour); ctx.fill();
      ctx.strokeStyle = `rgba(46, 224, 240, ${0.5 - pouls * 0.4})`; ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.arc(m, m, 7 + pouls * 9, 0, pleinTour); ctx.stroke();
    }

    function toucher(liste, de, a, maintenant, siCible) {
      liste.forEach((c) => {
        const d = norme(c.t - de);
        if (d > 0 && d <= norme(a - de)) {
          c.touche = maintenant;
          if (!siCible) return;
          c.a.classList.remove("ping");
          void c.a.offsetWidth;
          c.a.classList.add("ping");
          if (c.meilleure && !premierPing) { premierPing = true; window.JH?.son.ping(); }
        }
      });
    }

    function tourner(t) {
      image = 0;
      const maintenant = t / 1000, dt = Math.min(0.05, avant ? maintenant - avant : 0);
      avant = maintenant;
      const ancien = angle;
      angle = norme(angle + (dt / TOUR) * pleinTour);
      if (dt) { toucher(cibles, ancien, angle, maintenant, true); toucher(echos, ancien, angle, maintenant, false); }
      dessiner(maintenant);
      demander();
    }
    const demander = () => {
      if (!image && visible && !document.hidden && !calme.matches) image = requestAnimationFrame(tourner);
    };
    const pause = () => { if (image) cancelAnimationFrame(image); image = 0; avant = 0; };

    const mesurer = () => {
      const t = Math.round(boite.clientWidth);
      if (!t || t === taille) return;
      taille = t; dpr = Math.min(2, devicePixelRatio || 1);
      toile.width = toile.height = taille * dpr;
      decor();
      dessiner(performance.now() / 1000);
    };
    const taillage = new ResizeObserver(mesurer);
    taillage.observe(boite);
    const vue = new IntersectionObserver(([e]) => { visible = e.isIntersecting; visible ? demander() : pause(); });
    vue.observe(boite);
    const surCache = () => (document.hidden ? pause() : demander());
    document.addEventListener("visibilitychange", surCache);
    const surCalme = () => (calme.matches ? (pause(), dessiner(performance.now() / 1000)) : demander());
    calme.addEventListener("change", surCalme);
    mesurer();
    if (calme.matches) angle = -Math.PI / 4;
    demander();

    return {
      arreter() {
        pause();
        taillage.disconnect();
        vue.disconnect();
        document.removeEventListener("visibilitychange", surCache);
        calme.removeEventListener("change", surCalme);
      },
    };
  }

  lancer();
  if (window.JH) window.JH.radar = lancer;
})();
