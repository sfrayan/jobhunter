"""Candidature sur un site : remplit le formulaire dans une fenêtre Edge visible, après validation par PIN.

Règles : une seule candidature à la fois ; on ne remplit que sur le site validé ; jamais de mot de passe ni de
captcha ; au moindre doute la fenêtre reste ouverte et c'est la personne qui termine ; jamais de second essai
automatique une fois le bouton d'envoi actionné.
"""
import json
import re
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from . import atelier, config, db
from .text import norm

# Connexion obligatoire ou automatisation refusée par le site : on ouvre l'annonce, la personne postule.
MANUAL = {"linkedin.com": "LinkedIn", "indeed.com": "Indeed", "welcometothejungle.com": "Welcome to the Jungle",
          "apec.fr": "Apec", "francetravail.fr": "France Travail", "pole-emploi.fr": "France Travail"}
HELLOWORK = "hellowork.com"
CGU = {HELLOWORK: "https://www.hellowork-group.com/fr/legal/cgu-hellowork/"}
WAIT_HUMAN_SECONDS = 1800
HEADLESS = False  # modifié seulement par les tests
_busy = threading.Lock()

SENT = re.compile(r"candidature (a (bien )?ete|est( bien)?) (envoyee|transmise|enregistree|prise en compte)|candidature envoyee|"
                  r"merci (pour|de) votre candidature|votre candidature est partie|vous avez (deja )?postule")
CAPTCHA = "iframe[src*='captcha'], iframe[src*='turnstile'], iframe[src*='captcha-delivery'], .g-recaptcha, .h-captcha"
NEXT = re.compile(r"^\s*(continuer|envoyer|valider|finaliser|transmettre|confirmer)( (ma|la) candidature)?\s*$", re.I)


class Handover(Exception):
    """L'automate s'arrête et laisse la fenêtre à la personne."""


def host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def within(h: str, domain: str) -> bool:
    return h == domain or h.endswith("." + domain)


def channel(url: str) -> dict:
    """Comment postuler : mode « auto » (Hellowork), « assiste » (autre site) ou « manuel »."""
    h = host(url)
    if not h or urlsplit(url).scheme not in ("http", "https"):
        return {"mode": "aucun", "site": ""}  # pas de lien enregistré
    for domain, name in MANUAL.items():
        if within(h, domain) or (domain == "indeed.com" and ".indeed." in f".{h}"):
            return {"mode": "manuel", "site": name}
    if within(h, HELLOWORK):
        return {"mode": "auto", "site": "Hellowork", "cgu": CGU[HELLOWORK]}
    return {"mode": "assiste", "site": h.removeprefix("www.")}


def split_name(full: str) -> tuple[str, str]:
    """« JEAN DUPONT MARTIN » -> (Jean, Dupont Martin). Le premier mot est le prénom."""
    words = [w.capitalize() if w.isupper() else w for w in full.split()]
    return (words[0], " ".join(words[1:])) if words else ("", "")


def launch(app_id: str, content: dict[str, bytes]) -> None:
    """Appelé par le service d'envoi avec les fichiers déjà revérifiés."""
    if not _busy.acquire(blocking=False):
        raise RuntimeError("une candidature est déjà ouverte dans la fenêtre Edge : terminez-la d'abord")
    threading.Thread(target=_followed, args=(app_id, content), daemon=True, name="postuler").start()


def _followed(app_id: str, content: dict[str, bytes]) -> None:
    """Chaque geste de l'automate apparaît dans l'atelier."""
    try:
        tid = atelier.create("site", f"Postuler sur {channel(json.loads(content['message.json'])['url'])['site']}", app_id, status="en_cours")
        with atelier.inside(tid):
            _run(app_id, content)
        with db.connect() as con:
            row = con.execute("SELECT state,error FROM applications WHERE id=?", (app_id,)).fetchone()
        ok = row["state"] in db.SENT
        atelier.finish(tid, "finie" if ok else "erreur", None if ok else row["error"])
    finally:
        _busy.release()


def _tell(text: str) -> None:
    atelier.say("vous", text, "Navigateur")


def _state(app_id: str, new: str, error: str | None = None, **detail) -> None:
    with db.connect() as con:
        if con.execute("SELECT state FROM applications WHERE id=?", (app_id,)).fetchone()["state"] != new:
            db.set_state(con, app_id, new, "envoi", error, **detail)
            told = f"Je vous rends la main. {error}" if new == "a_terminer" else error or "Le site confirme : la candidature est partie."
        else:
            told = ""
    _tell(told)


def _open_state(app_id: str) -> bool:
    with db.connect() as con:
        return con.execute("SELECT state FROM applications WHERE id=?", (app_id,)).fetchone()["state"] in ("sur_site", "a_terminer")


def _run(app_id: str, content: dict[str, bytes]) -> None:
    clicked = False
    try:
        from playwright.sync_api import Error, sync_playwright
        msg = json.loads(content["message.json"])
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, sync_playwright() as p:
            prenom, nom = split_name(msg["nom"])
            cv = Path(tmp) / f"CV_{nom.replace(' ', '_') or 'candidat'}.pdf"
            cv.write_bytes(content["CV.pdf"])
            letter = Path(tmp) / "Lettre_de_motivation.pdf"
            letter.write_bytes(content["Lettre_de_motivation.pdf"])
            data = {**msg, "prenom": prenom, "nom_famille": nom, "cv": str(cv), "lettre": str(letter)}
            # Profil de navigateur propre à Job Hunter : il garde vos connexions, pas celles de votre navigateur habituel.
            ctx = p.chromium.launch_persistent_context(str(config.BROWSER), channel="msedge", headless=HEADLESS,
                                                       no_viewport=not HEADLESS, locale="fr-FR")
            try:
                _tell(f"J'ouvre l'annonce sur {host(msg['url'])}.")
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                page.goto(msg["url"], wait_until="domcontentloaded", timeout=45000)
                if host(page.url) != host(msg["url"]):
                    raise Handover(f"l'annonce renvoie vers un autre site ({host(page.url)}) que celui validé")

                def on_click():
                    nonlocal clicked
                    clicked = True
                    _log(app_id, "clic_envoi", site=host(page.url))
                    _tell("Tout est rempli, je clique pour envoyer.")
                if _sent(page):
                    raise Handover("le site indique déjà une candidature à cette offre")
                (hellowork if msg["mode"] == "auto" else generic)(page, data, on_click)
                _state(app_id, "postulee_site", site=host(page.url))
                page.wait_for_timeout(0 if HEADLESS else 6000)  # le temps de voir la confirmation
            except (Handover, Error) as e:
                reason = str(e) if isinstance(e, Handover) else "la page n'a pas réagi comme prévu"
                if isinstance(e, Error) and not ctx.pages:
                    raise
                _state(app_id, "a_terminer", reason[0].upper() + reason[1:] + ".", clic_envoi=clicked)
                _wait_human(app_id, ctx)
            finally:
                try:
                    ctx.close()
                except Error:
                    pass
    except Exception as e:  # le fil ne doit jamais mourir en silence
        _crashed(app_id, e, clicked)


def _crashed(app_id: str, e: Exception, clicked: bool) -> None:
    if not _open_state(app_id):
        return
    if clicked:
        _state(app_id, "a_terminer", "Fenêtre fermée après le clic d'envoi : vérifiez sur le site ou dans vos e-mails si la candidature est partie.")
    else:
        detail = "Edge ne s'est pas ouvert." if "xecutable" in str(e) or "launch" in str(e) else "La fenêtre s'est fermée avant l'envoi."
        _state(app_id, "a_revalider", f"{detail} Rien n'est parti.", technique=str(e)[:300])


def _log(app_id: str, what: str, **detail) -> None:
    with db.connect() as con:
        db.log(con, "envoi", what, app_id, **detail)


def _wait_human(app_id: str, ctx) -> None:
    """La personne termine dans la fenêtre ; une confirmation affichée par le site clôt le dossier."""
    end = time.time() + WAIT_HUMAN_SECONDS
    already = {id(pg) for pg in ctx.pages if _sent(pg)}
    while time.time() < end and ctx.pages and _open_state(app_id):
        for pg in ctx.pages:
            if id(pg) not in already and _sent(pg):
                _state(app_id, "postulee_site", site=host(pg.url), termine_par="humain")
                pg.wait_for_timeout(4000)
                return
        ctx.pages[0].wait_for_timeout(1500)


def _sent(page, scope: str = "body") -> bool:
    try:
        return SENT.search(norm(page.locator(scope).first.inner_text(timeout=3000))) is not None
    except Exception:
        return False


def _check_human_gate(page) -> None:
    if page.locator(CAPTCHA).locator("visible=true").count():
        raise Handover("le site demande une vérification anti-robot")
    if page.locator("input[type=password]:visible").count():
        raise Handover("le site demande de vous connecter")


def _missing(scope) -> list[str]:
    """Champs obligatoires encore vides."""
    return scope.evaluate("""el => {
      const ids = [...el.querySelectorAll('form')].map(f => f.id).filter(Boolean);
      const all = new Set(el.querySelectorAll('input, select, textarea'));
      ids.forEach(i => document.querySelectorAll(`[form="${CSS.escape(i)}"]`).forEach(e => all.add(e)));
      const radios = {};
      const out = [];
      for (const e of all) {
        if (e.type === 'hidden' || e.type === 'file' || e.disabled || !e.required) continue;
        const name = (e.labels && e.labels[0] && e.labels[0].innerText.trim()) || e.getAttribute('aria-label') || e.placeholder || e.name || 'champ sans nom';
        if (e.type === 'radio') { radios[e.name] = radios[e.name] || {name, ok: false}; radios[e.name].ok ||= e.checked; }
        else if (e.type === 'checkbox' ? !e.checked : !e.value.trim()) out.push(name.replace(/\\s+/g, ' ').slice(0, 80));
      }
      return out.concat(Object.values(radios).filter(r => !r.ok).map(r => r.name.slice(0, 80)));
    }""")


def hellowork(page, d: dict, on_click) -> None:
    refuse = page.locator("#hw-cc-notice-continue-without-accepting-btn")
    try:
        refuse.click(timeout=6000)
    except Exception:
        pass  # bannière déjà traitée
    frame = page.locator("#offer-detail-step-frame")
    if not frame.count():
        raise Handover("cette annonce ne propose pas le formulaire Hellowork (candidature sur le site du recruteur ?)")
    frame.scroll_into_view_if_needed(timeout=10000)
    first = frame.locator("[name=Firstname]")
    try:
        first.wait_for(state="visible", timeout=15000)
    except Exception:
        raise Handover("le formulaire de candidature n'est pas apparu") from None
    _check_human_gate(page)
    for name, value in (("Firstname", d["prenom"]), ("LastName", d["nom_famille"]), ("Email", d["de"])):
        field = frame.locator(f"[name={name}]")
        if field.is_editable():  # prérempli et verrouillé si vous êtes connecté
            field.fill(value)
    _tell("Prénom, nom et e-mail remplis. J'ajoute le CV.")
    upload = page.locator("form[action*='uploadcv' i] input[type=file]").first
    upload.set_input_files(d["cv"])
    try:
        page.wait_for_function("() => { const e = document.querySelector('[name=JweHashResume]'); return e && e.value.length > 5 }", timeout=30000)
    except Exception:
        raise Handover("le site n'a pas confirmé la réception du CV") from None
    _tell("Le site a bien reçu le CV. J'écris le message au recruteur.")
    toggle = frame.locator("[name=cover-letter-collapse-funnel]")
    if toggle.count() and not toggle.is_checked():
        toggle.evaluate("e => e.click()")
    area = frame.locator("[name=MotivationLetter]")
    if area.count():
        area.fill(d["message_site"][:2900])
    cgu = frame.locator("[name=HasAcceptedCGU]")
    if cgu.count() and not cgu.is_checked():
        if not d.get("cgu_acceptees"):
            raise Handover("les conditions du site restent à accepter")
        cgu.evaluate("e => e.click()")
    for _ in range(4):
        _check_human_gate(page)
        missing = _missing(frame)
        if missing:
            raise Handover("le recruteur pose des questions auxquelles vous seul pouvez répondre : " + ", ".join(missing[:4]))
        button = frame.locator("button[type=submit]:visible").filter(has_text=NEXT)
        if button.count() != 1:
            raise Handover("l'étape suivante n'est pas reconnue, vérifiez la fenêtre")
        before = frame.inner_text()
        on_click()
        button.click(timeout=10000)
        for _ in range(40):
            page.wait_for_timeout(500)
            if _sent(page):
                return
            if frame.count() and frame.inner_text() != before and not frame.get_attribute("busy"):
                page.wait_for_timeout(1200)
                break
        else:
            raise Handover("le site n'a pas confirmé l'envoi")
        if _sent(page):
            return
    raise Handover("le formulaire compte plus d'étapes que prévu")


# Site inconnu : ce que les libellés désignent sans ambiguïté, rien d'autre.
GENERIC = [("prenom", r"\b(prenom|first ?name|given.?name)\b"), ("nom_famille", r"\b(nom( de famille)?|last ?name|family.?name|surname)\b"),
           ("de", r"\b(e-?mail|courriel|mail)\b"), ("telephone", r"\b(telephone|tel|phone|mobile|portable)\b"),
           ("message_site", r"\b(message|motivations?|lettre|cover.?letter)\b")]


def generic(page, d: dict, on_click) -> None:
    """Préremplit, puis rend toujours la main : sur un site inconnu, c'est la personne qui clique sur Envoyer."""
    page.wait_for_timeout(2500)
    _check_human_gate(page)
    done = set()
    for el in page.locator("input:visible:not([type=checkbox]):not([type=radio]):not([type=submit]), textarea:visible").all()[:60]:
        label = norm(el.evaluate("e => [(e.labels && e.labels[0] && e.labels[0].innerText) || '', e.getAttribute('aria-label') || '', "
                                 "e.placeholder || '', e.autocomplete || '', e.name || '', e.id || ''].join(' ')").replace("_", " "))
        for key, pattern in GENERIC:
            if key not in done and d.get(key) and re.search(pattern, label) and not el.input_value():
                if (key == "message_site") == (el.evaluate("e => e.tagName") == "TEXTAREA"):
                    el.fill(d[key])
                    done.add(key)
                break
    for el in page.locator("input[type=file]").all()[:6]:
        label = norm(el.evaluate("e => [(e.labels && e.labels[0] && e.labels[0].innerText) || '', e.name || '', e.id || '', "
                                 "e.closest('div')?.innerText.slice(0, 120) || ''].join(' ')").replace("_", " "))
        key = "lettre" if re.search(r"\b(lettre|motivation|cover)\b", label) and "cv" not in label else "cv" if re.search(r"\b(cv|resume|curriculum)\b", label) else ""
        if key and key not in done:
            el.set_input_files(d[key])
            done.add(key)
    raise Handover("formulaire prérempli, relisez puis envoyez vous-même dans la fenêtre Edge" if done
                   else "aucun formulaire reconnu sur cette page, ouvrez le formulaire du site dans la fenêtre Edge")
