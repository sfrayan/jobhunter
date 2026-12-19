"""Dashboard local (127.0.0.1). Seule une session humaine authentifiée peut valider."""
import hashlib
import io
import ipaddress
import json
import re
import secrets
import socket
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

import pypdfium2
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.datastructures import FormData
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import analysis, approval, ats, atelier, bonneboite, lecture, config, cvimport, db, discussion, documents, llm, metiers, pipeline, postuler, presse, recherche, sauvegarde, sender
from .text import norm

HERE = Path(__file__).parent
# Plus de mot de passe pour ouvrir le dashboard (demandé par la personne) : par défaut il n'écoute que ce PC (127.0.0.1).
# Restent : le PIN à chaque validation d'envoi, le jeton anti-falsification des formulaires, le contrôle de l'hôte.
# Ouvert au réseau local (JOBHUNTER_HOTE) : un autre appareil tape le PIN une fois, puis il est reconnu (cookie).
LOCAL = {"csrf": secrets.token_urlsafe(24), "fin": float("inf")}
PDF_LOCK = threading.Lock()  # PDFium n'est pas prévu pour plusieurs fils
STATE_LABELS = {"preparation": "En préparation", "erreur": "Erreur", "a_valider": "À valider",
                "en_attente": "Mise en attente", "validee": "Validée", "a_revalider": "À revalider",
                "refusee": "Abandonnée", "envoi_simule": "Envoi simulé", "postulee_manuellement": "Postulée par vous",
                "sur_site": "Envoi en cours", "a_terminer": "À terminer dans Edge", "postulee_site": "Postulée",
                "entretien": "Entretien", "refus_recu": "Refus reçu", "acceptee": "Acceptée"}
discussion.STATES.update(STATE_LABELS)
TONES = {"a_valider": "folder", "a_revalider": "folder", "a_terminer": "folder", "erreur": "ko", "postulee_site": "ok",
         "postulee_manuellement": "ok", "envoi_simule": "ok", "entretien": "folder", "acceptee": "ok"}
KINDS = {"experience": "Expérience", "competence": "Compétence", "certification": "Certification",
         "formation": "Formation", "langue": "Langue", "projet": "Projet"}


@asynccontextmanager
async def lifespan(_):
    db.init()
    pipeline.recover()
    watch = pipeline.Watch()
    watch.start()
    yield
    watch.quit.set()
    watch.join(timeout=5)


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
def noms_de_ce_pc() -> list[str]:
    """Les adresses que le navigateur peut taper pour joindre ce PC (contrôle de l'hôte)."""
    noms = ["127.0.0.1", "localhost"]
    if config.RESEAU:
        nom = socket.gethostname()
        noms += [nom, nom.lower(), nom.lower() + ".local", *config.NOMS]
        try:
            noms += socket.gethostbyname_ex(nom)[2]
        except OSError:
            pass
    return noms


app.add_middleware(TrustedHostMiddleware, allowed_hosts=noms_de_ce_pc())
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
TASK_LABELS = {"attente": "En attente", "en_cours": "En cours", "finie": "Terminée", "erreur": "Échec", "arretee": "Arrêtée"}
EVENTS = {"offre_ajoutee": "Annonce ajoutée", "offre_analysee": "Annonce analysée, score {score}", "analyse_echouee": "Analyse échouée : {erreur}",
          "score_recalcule": "Score recalculé : {score}", "dossier_cree": "Dossier créé", "document": "{type} version {version} : {motif}",
          "etat": "Dossier : {de} puis {vers}", "lien": "Lien de l'annonce modifié", "destinataire": "Destinataire : {vers}",
          "fait": "Profil, ajouté ou modifié : {label}", "fait_retire": "Profil, élément retiré", "profil": "Coordonnées enregistrées",
          "cv_lu": "CV importé lu par l'IA", "installation": "Mot de passe et PIN créés", "secret_refuse": "Mot de passe ou PIN refusé",
          "clic_envoi": "Clic d'envoi sur {site}", "relance": "Relance faite", "sauvegarde": "Sauvegarde du jour créée",
          "autopilote": "Autopilote modifié", "rapport_cv": "Rapport d'un vérificateur de CV appliqué", "entreprise_statut": "{nom} : statut {statut}", "reglages_recherche": "Réglages de recherche modifiés",
          "competence_proposee": "L'IA propose : {competence}", "competence_confirmee": "Compétence confirmée : {competence}",
          "competence_refusee": "Compétence écartée : {competence}"}


def when(iso: str) -> str:
    """Heure de ce PC : « 16:14 » aujourd'hui, « 12 décembre à 16:14 » sinon."""
    d = datetime.fromisoformat(iso).astimezone()
    return f"{d:%H:%M}" if d.date() == datetime.now().date() else f"{documents.day(d.isoformat())} à {d:%H:%M}"


def told(e: dict) -> str:
    """Une ligne du journal, en français."""
    d = json.loads(e["detail"])
    d = {**d, **{k: STATE_LABELS.get(d[k], d[k]) for k in ("de", "vers") if d.get(k)}}
    try:
        text = EVENTS[e["action"]].format(**d)
    except KeyError:
        text = e["action"].replace("_", " ")
    return text[:1].upper() + text[1:]


tpl = Jinja2Templates(directory=HERE / "templates")
tpl.env.filters.update(heure=when, raconte=told, jour=documents.day)
tpl.env.globals.update(suites=TASK_LABELS, agents=atelier.AGENTS, states=STATE_LABELS, tones=TONES, kinds=KINDS, titre_net=documents.clean_title)


@app.middleware("http")
async def headers(request: Request, call_next):
    r = await call_next(request)
    r.headers["Content-Security-Policy"] = ("default-src 'self'; frame-ancestors 'self'; form-action 'self'; "
                                            "base-uri 'none'; object-src 'none'")
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "same-origin"
    r.headers["Cache-Control"] = "no-store"
    return r


APPAREIL = "jh_appareil"  # cookie d'un appareil du réseau qui a tapé le PIN
LIBRES = ("/static/", "/appareil")  # seules pages ouvertes à un appareil pas encore reconnu


def empreinte(jeton: str) -> str:
    return hashlib.sha256(jeton.encode()).hexdigest()


def appareil_connu(jeton: str | None) -> bool:
    if not jeton:
        return False
    with db.connect() as con:
        return empreinte(jeton) in db.get_setting(con, "appareils", [])


@app.middleware("http")
async def porte(request: Request, call_next):
    """Ouvert au réseau : ce PC passe toujours ; un autre appareil doit être du réseau local et reconnu."""
    if config.RESEAU:
        try:
            ip = ipaddress.ip_address(request.client.host if request.client else "")
        except ValueError:
            return Response("Refusé.", 403)
        if not ip.is_loopback:
            if not ip.is_private:
                return Response("Job Hunter ne s'ouvre que depuis le réseau de la maison.", 403)
            if not request.url.path.startswith(LIBRES) and not appareil_connu(request.cookies.get(APPAREIL)):
                return RedirectResponse("/appareil", 303)
    return await call_next(request)


class Redirect(Exception):
    def __init__(self, to: str):
        self.to = to


@app.exception_handler(Redirect)
async def _redirect(_, e: Redirect):
    return RedirectResponse(e.to, 303)


def go(to: str, msg: str = "", error: bool = False) -> RedirectResponse:
    return RedirectResponse(to + (f"{'&' if '?' in to else '?'}{'erreur' if error else 'info'}={quote(msg)}" if msg else ""), 303)


def configured() -> bool:
    """Le PIN de validation d'envoi existe."""
    with db.connect() as con:
        return bool(db.get_setting(con, "pin"))


def session(request: Request) -> dict:
    if not configured():
        raise Redirect("/installation")
    return LOCAL


async def form(request: Request, s: dict = Depends(session)) -> FormData:
    data = await request.form()
    if not secrets.compare_digest(str(data.get("csrf", "")).encode(), s["csrf"].encode()):
        raise HTTPException(403, "Formulaire expiré : rechargez la page.")
    return data


TO_DECIDE = (*pipeline.EDITABLE, "a_terminer")  # ce qui attend la personne
WEEKDAYS = ("Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche")


def nav_counts() -> dict:
    """Compteurs du menu, recalculés à chaque page : le menu montre où en est le chemin (trouver, valider, suivre)."""
    with db.connect() as con:
        def one(q, *a):
            return con.execute(q, a).fetchone()[0]
        mark = lambda t: ",".join("?" * len(t))  # noqa: E731
        return {
            "valider": one(f"SELECT count(*) FROM applications WHERE state IN ({mark(TO_DECIDE)})", *TO_DECIDE),
            "envoyees": one(f"SELECT count(*) FROM applications WHERE state IN ({mark(db.SENT)})", *db.SENT),
            "trouvees": one("SELECT count(*) FROM trouvees WHERE masquee=0 AND offer_id IS NULL"),
            "entreprises": one("SELECT count(*) FROM entreprises WHERE statut IN ('nouvelle','a_contacter')"),
            "propositions": len(db.proposals(con)),
            # Pour la palette Ctrl+K : aller droit à un dossier.
            "dossiers": [dict(r) for r in con.execute(
                "SELECT a.id, a.state, json_extract(o.extracted,'$.intitule') titre, json_extract(o.extracted,'$.entreprise') entreprise "
                "FROM applications a JOIN offers o ON o.id=a.offer_id ORDER BY a.created DESC LIMIT 60")]}


def page(request: Request, name: str, s: dict | None = None, **ctx):
    return tpl.TemplateResponse(request, name, {
        "csrf": s["csrf"] if s else "", "connecte": bool(s), "menu": nav_counts() if s else {},
        "info": request.query_params.get("info", "")[:300],
        "erreur": request.query_params.get("erreur", "")[:500], **ctx})


def same_origin(request: Request) -> None:
    """Pages sans session (installation, connexion) : refuse un formulaire venu d'un autre site."""
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(403)


@app.get("/appareil")
def device_page(request: Request):
    if appareil_connu(request.cookies.get(APPAREIL)) or not config.RESEAU:
        return go("/")
    return page(request, "appareil.html", pret=configured())


@app.post("/appareil")
async def device(request: Request):
    """Un appareil du réseau tape le PIN une fois ; il reçoit un jeton gardé un an."""
    same_origin(request)
    if not config.RESEAU or not configured():
        return go("/appareil")
    f = await request.form()
    try:
        approval.check_secret("pin", str(f.get("pin", "")))
    except approval.Refused as e:
        return go("/appareil", str(e), True)
    jeton = secrets.token_urlsafe(32)
    with db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        connus = db.get_setting(con, "appareils", [])
        db.put_setting(con, "appareils", [*connus[-19:], empreinte(jeton)])  # 20 appareils au plus
    r = go("/", "Cet appareil est reconnu : plus besoin du PIN pour ouvrir Job Hunter ici.")
    r.set_cookie(APPAREIL, jeton, max_age=365 * 86400, httponly=True, samesite="strict")
    return r


@app.get("/installation")
def setup_page(request: Request):
    return go("/") if configured() else page(request, "installation.html")


@app.post("/installation")
async def setup(request: Request):
    same_origin(request)
    f = await request.form()
    pin = str(f.get("pin", ""))
    if not re.fullmatch(r"[0-9]{6,12}", pin):
        return go("/installation", "Le PIN doit faire 6 à 12 chiffres.", True)
    with db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        if db.get_setting(con, "pin"):
            return go("/")
        db.put_setting(con, "pin", approval.hash_secret(pin))
        db.log(con, "humain", "installation", "securite")
    return go("/")


@app.get("/connexion")
def login_page():
    """Ancienne page de connexion : il n'y a plus de mot de passe."""
    return go("/")


@app.get("/")
def home(request: Request, lien: str = "", s: dict = Depends(session)):
    lien = presse.only_link(lien.strip())
    with db.connect() as con:
        rows = [dict(r) for r in con.execute(
            "SELECT o.*, a.id app_id, a.state, a.recipient FROM offers o LEFT JOIN applications a ON a.offer_id=o.id "
            "ORDER BY o.created DESC, o.id DESC")]
        n_facts, n_props = len(db.facts(con)), len(db.proposals(con))
        follow = [r for r in rows if r["app_id"] and r["state"] in db.SENT and (pipeline.tracking(con, r["app_id"]) or {}).get("due")]
    for r in rows:
        r["x"] = json.loads(r["extracted"]) if r["extracted"] else None

    def count(*st):
        return sum(r["state"] in st for r in rows)
    today = datetime.now()
    return page(request, "accueil.html", s, lien=lien, site=site_of(lien), offres=rows, n_facts=n_facts, n_props=n_props,
                todo=sorted((r for r in rows if r["state"] in TO_DECIDE), key=lambda r: -(r["score"] or 0)),
                envoyees=[r for r in rows if r["state"] in db.SENT],
                autres=[r for r in rows if r["state"] not in (*TO_DECIDE, *db.SENT)],
                aujourdhui=f"{WEEKDAYS[today.weekday()]} {documents.day(today.isoformat())}",
                postulees=count(*db.SENT), entretiens=count("entretien", "acceptee"), relances=follow,
                busy=any(r["status"] == "analyse" or r["state"] in ("preparation", "sur_site") for r in rows))


@app.get("/ia")
def ai_status(_: dict = Depends(session)):
    if live := atelier.live():
        n = len(atelier.LIVES)
        return {"ok": True, "actif": True, "texte": f"{live.machine} : " + (f"{n} réponses en même temps" if n > 1 else f"{live.agent} au travail")}
    try:
        url, model = llm.pick_backend()
        lock = ". Atomic Chat attend sa clé : %USERPROFILE%\\.jobhunter\\data\\atomic.cle" if atelier.atomic_locked(config.ATOMIC[0]) else ""
        return {"ok": True, "texte": f"IA : {config.machine(url)} ({model}){lock}"}
    except llm.LLMError as e:
        if "aucun modèle installé" in str(e) or "absent (ollama pull" in str(e):
            return {"ok": False, "texte": f"Modèle manquant : {str(e).removeprefix('Aucun modèle disponible. ')}"}
        if llm.local_ollama():
            if config.UN_SEUL_PC:
                return {"ok": True, "texte": "IA en veille : Ollama démarrera à la prochaine demande"}
            return {"ok": True, "texte": f"{config.NOM_IA} ne répond pas : {config.NOM_SECOURS} prendra le relais, plus lentement"}
        return {"ok": False, "texte": f"Aucune IA disponible : installez et démarrez Ollama sur {config.NOM_IA}"}


@app.post("/offres")
def new_offer(f: FormData = Depends(form)):
    raw, url, source = str(f.get("texte", "")).strip(), str(f.get("url", "")).strip(), str(f.get("source", ""))[:40]
    if not raw and presse.only_link(url):
        return from_link(url)
    if len(raw) < 150:
        return go("/", "Collez le texte complet de l'offre (au moins 150 caractères).", True)
    if len(raw) > 30000:
        return go("/", "Texte trop long (30 000 caractères au maximum).", True)
    if url and urlsplit(url).scheme not in ("http", "https"):
        return go("/", "Le lien doit commencer par http:// ou https://.", True)
    return go(f"/offres/{pipeline.add_offer(raw, source or site_of(url), url)}")


def site_of(url: str) -> str:
    via = postuler.channel(url)
    return via["site"] or "Autre"


@app.post("/offres/presse")
def offer_from_clipboard(f: FormData = Depends(form)):
    """Le presse-papiers de ce PC n'est lu qu'à ce clic, et refusé s'il ne ressemble pas à une annonce.

    Un lien seul suffit : l'IA lit la page et prépare le dossier. Sauf sur les sites qui l'interdisent : le lien est alors
    gardé et la personne copie le texte elle-même.
    """
    text, url = presse.read()
    kept = presse.only_link(str(f.get("lien", "")).strip())
    if link := presse.only_link(text):
        return from_link(link)
    home_url, url = f"/?lien={quote(kept, safe='')}" if kept else "/", url or kept
    if not presse.looks_like_offer(text):
        return go(home_url, "Ce qui est copié ne ressemble pas à une annonce. Sur la page de l'offre : Ctrl+A, Ctrl+C, puis revenez ici.", True)
    if len(text) > 30000:
        return go(home_url, "Texte trop long (30 000 caractères au maximum) : copiez seulement l'annonce.", True)
    oid = pipeline.add_offer(text, site_of(url), url)
    return go(f"/offres/{oid}", "" if url else "Le navigateur n'a pas donné le lien de l'annonce : ajoutez-le en bas de cette page.")


@app.post("/offres/{oid}/competences")
def confirm_skills(oid: str, f: FormData = Depends(form)):
    back = str(f.get("retour", ""))
    try:
        redone = pipeline.add_skills(oid, [str(t) for t in f.getlist("terme")])
    except ValueError as e:
        return go(back if back.startswith("/dossiers/") else f"/offres/{oid}", str(e), True)
    told = "Ajouté à votre profil" + (" : l'IA refait le CV et la lettre." if redone else ".")
    return go(f"/dossiers/{redone}" if redone else f"/offres/{oid}", told)


# --- Offres trouvées : les annonces du métier, cherchées dans les API officielles -----------------------------
@app.get("/recherche")
def search_page(request: Request, tout: str = "", s: dict = Depends(session)):
    with db.connect() as con:
        rows = [dict(r) for r in con.execute(
            "SELECT t.*, a.id app_id FROM trouvees t LEFT JOIN applications a ON a.offer_id=t.offer_id "
            f"{'' if tout else 'WHERE t.masquee=0'} ORDER BY substr(t.publie,1,10) DESC, t.pertinence DESC")]
        st, conf, hidden = recherche.state(con), recherche.settings(con), con.execute("SELECT count(*) FROM trouvees WHERE masquee=1").fetchone()[0]
    now = time.time()
    for r in rows:
        try:
            days = int((now - datetime.fromisoformat(r["publie"].replace("Z", "+00:00")).timestamp()) // 86400)
            r["age"] = "aujourd'hui" if days <= 0 else "hier" if days == 1 else f"il y a {days} jours"
        except ValueError:
            r["age"] = ""
    return page(request, "recherche.html", s, rows=rows, etat=st, conf=conf, cles=recherche.keys(), sources=recherche.SOURCES, une_cle=recherche.ONE_KEY,
                masquees=hidden, tout=bool(tout), busy=bool(st.get("en_cours")))


@app.get("/entreprises")
def companies_page(request: Request, statut: str = "", s: dict = Depends(session)):
    statut = statut if statut in bonneboite.STATUTS else ""
    with db.connect() as con:
        count = {r["statut"]: r["n"] for r in con.execute("SELECT statut, count(*) n FROM entreprises GROUP BY statut")}
        shown = (statut,) if statut else ("nouvelle", "a_contacter")
        rows = [dict(r) for r in con.execute(
            "SELECT e.*, a.id app_id FROM entreprises e LEFT JOIN applications a ON a.offer_id=e.offer_id "
            f"WHERE e.statut IN ({','.join('?' * len(shown))}) "
            "ORDER BY e.statut='a_contacter' DESC, e.fort DESC, e.potentiel DESC, e.nom LIMIT 300", shown)]
        job = metiers.resolve(db.identity(con), db.facts(con))
    count[""] = count.get("nouvelle", 0) + count.get("a_contacter", 0)
    names = {r: metiers.label(r, job) for r in {*job.romes, *(e["rome"] for e in rows)}}
    filtres = [("", "À traiter"), *((k, v) for k, v in bonneboite.STATUTS.items() if k != "nouvelle")]
    return page(request, "entreprises.html", s, rows=rows, statut=statut, compte=count, filtres=filtres, statuts=bonneboite.STATUTS,
                metiers={k: documents.of_title(v) for k, v in names.items() if v}, cherches=[(r, names[r]) for r in job.romes],
                fiche=bonneboite.FICHE, cle="francetravail" in recherche.keys())


@app.post("/entreprises/{siret}/candidature")
def company_apply(siret: str, _: FormData = Depends(form)):
    """Candidature spontanée : un dossier comme pour une annonce (CV, lettre, relecture), à valider avant tout envoi."""
    try:
        app_id = pipeline.spontaneous(siret)
    except ValueError as e:
        return go("/entreprises", str(e), True)
    return go(f"/dossiers/{app_id}", "L'IA prépare le CV et la lettre de candidature spontanée.")


@app.post("/entreprises/{siret}/statut")
def company_status(siret: str, f: FormData = Depends(form)):
    new, back = str(f.get("statut", "")), str(f.get("retour", ""))
    if new not in bonneboite.STATUTS:
        raise HTTPException(400)
    with db.connect() as con:
        row = con.execute("SELECT nom FROM entreprises WHERE siret=?", (siret,)).fetchone()
        if not row:
            raise HTTPException(404)
        con.execute("UPDATE entreprises SET statut=? WHERE siret=?", (new, siret))
        db.log(con, "humain", "entreprise_statut", siret, statut=new, nom=row["nom"])
    return go("/entreprises" + (f"?statut={back}" if back in bonneboite.STATUTS else ""),
              f"{row['nom']} : {bonneboite.STATUTS[new].lower()}.")


@app.post("/recherche/lancer")
def search_now(_: FormData = Depends(form)):
    if not recherche.keys():
        return go("/recherche", "Ajoutez d'abord la clé d'au moins une source, plus bas sur cette page.", True)
    recherche.run_in_background()
    return go("/recherche", "Recherche lancée : la liste se met à jour toute seule.")


@app.post("/recherche/reglages")
def search_settings(f: FormData = Depends(form)):
    mots = [" ".join(m.split())[:80] for m in str(f.get("mots", "")).splitlines() if m.strip()][:8]
    lieu = " ".join(str(f.get("lieu", "idf")).split())[:80] or "idf"
    depuis = int(d) if (d := str(f.get("depuis", "7"))) in ("1", "3", "7", "14", "31") else 7
    if not mots:
        return go("/recherche", "Indiquez au moins un métier à chercher.", True)
    with db.connect() as con:
        db.put_setting(con, "recherche", {"mots": mots, "lieu": lieu, "depuis": depuis})
    if recherche.keys():
        recherche.run_in_background()
    return go("/recherche", "Réglages enregistrés." + (" Nouvelle recherche lancée." if recherche.keys() else ""))


@app.post("/recherche/cles")
def search_key(f: FormData = Depends(form)):
    try:
        recherche.save_key(str(f.get("source", "")), str(f.get("ident", "")), str(f.get("cle", "")))
    except ValueError as e:
        return go("/recherche", str(e), True)
    recherche.run_in_background()
    return go("/recherche", "Clé enregistrée sur ce PC. Première recherche lancée.")


@app.post("/recherche/cles/{source}/retirer")
def search_key_drop(source: str, _: FormData = Depends(form)):
    recherche.drop_key(source)
    return go("/recherche", "Clé retirée de ce PC.")


@app.post("/trouvees/{tid}/masquer")
def found_hide(tid: str, _: FormData = Depends(form)):
    with db.connect() as con:
        con.execute("UPDATE trouvees SET masquee=1-masquee WHERE id=?", (tid,))
    return go("/recherche")


@app.post("/trouvees/{tid}/preparer")
def found_prepare(tid: str, _: FormData = Depends(form)):
    """France Travail donne le texte complet : l'IA s'en sert. Sinon elle lit la page de l'annonce, comme un lien collé."""
    with db.connect() as con:
        t = con.execute("SELECT * FROM trouvees WHERE id=?", (tid,)).fetchone()
    if not t:
        raise HTTPException(404)
    if t["offer_id"]:
        return go(f"/offres/{t['offer_id']}")
    if t["complet"]:
        raw = "\n".join(x for x in (f"Intitulé : {t['titre']}", f"Entreprise : {t['entreprise']}" if t["entreprise"] else "",
                                     f"Lieu : {t['lieu']}", f"Contrat : {t['contrat']}" if t["contrat"] else "",
                                     f"Salaire : {t['salaire']}" if t["salaire"] else "", "", t["texte"]) if x is not None)
        oid = pipeline.add_offer(raw, t["site"] or "France Travail", t["url"], dossier=True)
        told = "L'IA prépare le CV et la lettre."
    else:
        resp = from_link(t["url"])
        with db.connect() as con:
            row = con.execute("SELECT id FROM offers WHERE url=? ORDER BY id DESC", (t["url"],)).fetchone()
            if row:
                con.execute("UPDATE trouvees SET offer_id=? WHERE id=?", (row["id"], tid))
        return resp
    with db.connect() as con:
        con.execute("UPDATE trouvees SET offer_id=? WHERE id=?", (oid, tid))
    return go(f"/offres/{oid}", told)


def from_link(link: str):
    with db.connect() as con:
        known = con.execute("SELECT id FROM offers WHERE url=? ORDER BY id DESC", (link,)).fetchone()
    if known:
        return go(f"/offres/{known['id']}", "Vous avez déjà enregistré cette annonce.")
    if lecture.forbidden(link):
        return go(f"/?lien={quote(link, safe='')}")
    oid = pipeline.add_link(link, site_of(link))
    return go(f"/offres/{oid}", "L'IA lit l'annonce, puis prépare le CV et la lettre.")


# --- Bouton « Envoyer à Job Hunter » : la page d'annonce ouverte par la personne, envoyée d'un clic -------------
# Le navigateur de la personne a ouvert la page normalement : rien n'est lu par un logiciel sur le site.
# Le bouton ouvre /recevoir et lui passe la page par message ; si le site coupe ce lien entre onglets, la page passe
# par le presse-papiers (copié au clic). Dans les deux cas, un jeton secret propre à ce PC est exigé.
BOOKMARK = """(()=>{const J="http://127.0.0.1:8000",d={jh:1,jeton:"__JETON__",url:location.href,
texte:document.body.innerText.slice(0,30000),ld:[...document.querySelectorAll('script[type="application/ld+json"]')]
.slice(0,5).map(s=>s.textContent.slice(0,30000))};try{const a=document.createElement("textarea");
a.value="JOBHUNTER:"+JSON.stringify(d);a.style.position="fixed";a.style.opacity="0";document.body.appendChild(a);
a.select();document.execCommand("copy");a.remove()}catch(e){}window.open(J+"/recevoir","_blank");
addEventListener("message",e=>{if(e.origin===J&&e.data==="jh-pret")e.source.postMessage(d,J)})})()"""


def browser_token(con, new: bool = False) -> str:
    token = "" if new else db.get_setting(con, "jeton_navigateur")
    if not token:
        token = secrets.token_urlsafe(24)
        db.put_setting(con, "jeton_navigateur", token)
    return token


@app.get("/bouton")
def button_page(request: Request, s: dict = Depends(session)):
    with db.connect() as con:
        code = "javascript:" + BOOKMARK.replace("\n", "").replace("__JETON__", browser_token(con)).replace(":8000", f":{config.PORT}")
    return page(request, "bouton.html", s, code=code)


@app.post("/bouton")
def new_button(_: FormData = Depends(form)):
    with db.connect() as con:
        browser_token(con, new=True)
        db.log(con, "humain", "bouton_renouvele", "navigateur")
    return go("/bouton", "Nouveau bouton créé : l'ancien ne marche plus. Remplacez-le dans vos favoris.")


@app.get("/recevoir")
def receive_page(request: Request):
    """Sans session exigée ici : l'onglet vient d'un autre site, le cookie n'est envoyé qu'à la requête suivante."""
    return page(request, "recevoir.html")


@app.post("/recevoir")
async def receive(request: Request):
    same_origin(request)
    if not configured():
        return JSONResponse({"erreur": "Ouvrez d'abord Job Hunter pour choisir votre PIN.", "connexion": True}, 401)
    try:
        data = await request.json()
        if isinstance(data, dict) and data.get("mode") == "presse":
            clip = presse.read()[0]
            data = json.loads(clip[len("JOBHUNTER:"):]) if clip.startswith("JOBHUNTER:") else None
        if not isinstance(data, dict):
            raise ValueError
    except ValueError:
        return JSONResponse({"erreur": "Rien reçu de la page de l'annonce. Recliquez sur le bouton depuis l'annonce."}, 400)
    with db.connect() as con:
        token = db.get_setting(con, "jeton_navigateur")
    if not token or not secrets.compare_digest(str(data.get("jeton", "")).encode(), token.encode()):
        return JSONResponse({"erreur": "Ce bouton n'est plus valable : réinstallez-le depuis la page Bouton de Job Hunter."}, 403)
    url = str(data.get("url", ""))[:2000]
    if urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname:
        return JSONResponse({"erreur": "Adresse de page invalide."}, 400)
    ld = lecture.from_ld([str(x)[:30000] for x in data.get("ld", [])[:5]] if isinstance(data.get("ld"), list) else [])
    raw = ((ld + "\n\n") if ld else "") + str(data.get("texte", ""))[:30000]
    if not presse.looks_like_offer(raw):
        return JSONResponse({"erreur": "Cette page ne ressemble pas à une annonce : ouvrez l'annonce elle-même, puis recliquez."}, 400)
    presse.forget_page()
    with db.connect() as con:
        known = con.execute("SELECT id FROM offers WHERE url=? ORDER BY id DESC", (url,)).fetchone()
    if known:
        return {"aller": f"/offres/{known['id']}?info={quote('Vous avez déjà enregistré cette annonce.')}"}
    oid = pipeline.add_offer(raw[:30000], site_of(url), url, dossier=True)
    return {"aller": f"/offres/{oid}?info={quote('L’IA lit l’annonce, puis prépare le CV et la lettre.')}"}


def get_offer(con, oid: str) -> dict:
    r = con.execute("SELECT * FROM offers WHERE id=?", (oid,)).fetchone()
    if not r:
        raise HTTPException(404)
    o = dict(r)
    o["x"] = json.loads(o["extracted"]) if o["extracted"] else None
    o["d"] = json.loads(o["score_detail"]) if o["score_detail"] else None
    return o


@app.get("/offres/{oid}")
def offer_page(request: Request, oid: str, s: dict = Depends(session)):
    with db.connect() as con:
        o = get_offer(con, oid)
        a = con.execute("SELECT * FROM applications WHERE offer_id=?", (oid,)).fetchone()
        props = db.proposals(con, oid)
    return page(request, "offre.html", s, o=o, a=a, busy=o["status"] == "analyse", propositions=props)


@app.post("/offres/{oid}/lien")
def set_link(oid: str, f: FormData = Depends(form)):
    url = str(f.get("url", "")).strip()
    if urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname:
        return go(f"/offres/{oid}", "Le lien doit commencer par http:// ou https://.", True)
    with db.connect() as con:
        get_offer(con, oid)
        a = con.execute("SELECT id,state FROM applications WHERE offer_id=?", (oid,)).fetchone()
        if a and a["state"] not in (*pipeline.EDITABLE, "preparation", "erreur", "en_attente"):
            return go(f"/offres/{oid}", "Cette candidature est déjà lancée.", True)
        con.execute("UPDATE offers SET url=? WHERE id=?", (url, oid))
        db.log(con, "humain", "lien", oid, url=url)
    return go(f"/dossiers/{a['id']}" if a else f"/offres/{oid}", "Lien enregistré.")


@app.post("/offres/{oid}/analyser")
def reanalyze(oid: str, _: FormData = Depends(form)):
    with db.connect() as con:
        if get_offer(con, oid)["status"] == "analyse":
            return go(f"/offres/{oid}")
        if con.execute("SELECT 1 FROM applications WHERE offer_id=?", (oid,)).fetchone():
            return go(f"/offres/{oid}", "Un dossier existe déjà pour cette offre.", True)
        con.execute("UPDATE offers SET status='analyse', error=NULL WHERE id=?", (oid,))
    pipeline.entrust("analyse", "Relire une annonce", oid)
    return go(f"/offres/{oid}")


@app.post("/offres/{oid}/preparer")
def prepare(oid: str, _: FormData = Depends(form)):
    try:
        return go(f"/dossiers/{pipeline.start_application(oid)}")
    except ValueError as e:
        return go(f"/offres/{oid}", str(e), True)


def get_app(con, app_id: str) -> dict:
    r = con.execute("SELECT * FROM applications WHERE id=?", (app_id,)).fetchone()
    if not r:
        raise HTTPException(404)
    return dict(r)


@app.get("/dossiers/{app_id}")
def app_page(request: Request, app_id: str, s: dict = Depends(session)):
    with db.connect() as con:
        a = get_app(con, app_id)
        o = get_offer(con, a["offer_id"])
        docs = {k: dict(d) for k in ("cv", "lettre", "email") if (d := db.latest_doc(con, app_id, k))}
        for d in docs.values():
            d["c"] = json.loads(d["content"])
        ready = len(docs) == 3
        for k in ("cv", "lettre"):
            if k in docs:
                docs[k]["pages"] = page_count(config.DOCS / app_id / f"{k}_v{docs[k]['version']}.pdf")
        ctx = dict(a=a, o=o, docs=docs, ready=ready, facts={f["id"]: f for f in db.facts(con)},
                   versions=[{**dict(r), "c": json.loads(r["content"])} for r in con.execute(
                       "SELECT version,reason,created,content FROM documents WHERE application_id=? AND kind='lettre' ORDER BY version DESC", (app_id,))][1:],
                   history=[dict(r) for r in con.execute("SELECT * FROM events WHERE subject=? ORDER BY id DESC", (app_id,))],
                   blocages=pipeline.blockers(con, app_id) if ready else [],
                   empreinte=approval.fingerprint(con, app_id) if ready else "",
                   adresses=analysis.emails_in(o["raw_text"]), modifiable=a["state"] in pipeline.EDITABLE,
                   via={"mode": "email"} if a["recipient"] else postuler.channel(o["url"]),
                   envoi=(*postuler.split_name(db.identity(con)["nom"]), db.identity(con)["email"]),
                   message_site=approval.site_message(con, app_id) if ready else "",
                   cgu_ok=bool(db.get_setting(con, "cgu_acceptees", {}).get(postuler.host(o["url"]))),
                   suivi=pipeline.tracking(con, app_id), **interview_sheet(con, app_id), **checker_result(con, app_id))
        if ready:
            folder = config.DOCS / app_id
            ctx["ats"] = ats.report(o["x"], db.facts(con), db.identity(con), folder / f"cv_v{docs['cv']['version']}.pdf",
                                    folder / f"lettre_v{docs['lettre']['version']}.pdf", docs["cv"]["pages"])
        if ctx["suivi"]:
            ctx["relance"] = documents.build_followup(o["x"], db.identity(con), ctx["suivi"]["envoi"])
        ctx["busy"] = a["state"] in ("preparation", "sur_site", "a_terminer") or ctx["fiche_en_cours"] or ctx["rapport_en_cours"]
    return page(request, "dossier.html", s, **ctx)


def interview_sheet(con, app_id: str) -> dict:
    rows = con.execute("SELECT status,result FROM tasks WHERE kind='entretien' AND subject=? ORDER BY id DESC", (app_id,)).fetchall()
    done = next((json.loads(r["result"]) for r in rows if r["status"] == "finie"), None)
    return {"fiche": done, "fiche_en_cours": bool(rows) and rows[0]["status"] in ("attente", "en_cours"),
            "fiche_echec": bool(rows) and rows[0]["status"] == "erreur"}


def checker_result(con, app_id: str) -> dict:
    row = con.execute("SELECT status,result,error FROM tasks WHERE kind='rapport' AND subject=? ORDER BY id DESC LIMIT 1", (app_id,)).fetchone()
    return {"rapport": json.loads(row["result"]) if row and row["status"] == "finie" and row["result"] else None,
            "rapport_en_cours": bool(row) and row["status"] in ("attente", "en_cours"),
            "rapport_echec": row["error"] if row and row["status"] == "erreur" else ""}


@app.post("/dossiers/{app_id}/rapport")
def checker_report(app_id: str, f: FormData = Depends(form)):
    text = str(f.get("rapport", "")).replace("\r", "").strip()
    if not 20 <= len(text) <= 20000:
        return go(f"/dossiers/{app_id}", "Collez le rapport du vérificateur de CV (20 000 caractères au maximum).", True)
    with db.connect() as con:
        editable(con, app_id)
        title = pipeline.title_of(con, app_id)
    pipeline.entrust("rapport", f"Appliquer les conseils du vérificateur de CV pour {title}", app_id, rapport=text)
    return go(f"/dossiers/{app_id}", "Rapport confié à l'IA : elle trie les conseils et applique ce que votre profil permet.")


def page_count(path: Path) -> int:
    if not path.is_file():
        return 0
    with PDF_LOCK, pypdfium2.PdfDocument(path) as pdf:
        return len(pdf)


@app.get("/dossiers/{app_id}/{kind}_v{version}_p{n}.png")
def preview(app_id: str, kind: str, version: int, n: int, _: dict = Depends(session)):
    """Image du PDF enregistré lui-même : l'aperçu est exactement ce qui partira."""
    if kind not in ("cv", "lettre") or not re.fullmatch(r"[0-9A-Z]{26}", app_id):
        raise HTTPException(404)
    path = config.DOCS / app_id / f"{kind}_v{version}.pdf"
    if not 1 <= n <= page_count(path):
        raise HTTPException(404)
    with PDF_LOCK, pypdfium2.PdfDocument(path) as pdf:
        buf = io.BytesIO()
        pdf[n - 1].render(scale=2).to_pil().save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png")


@app.get("/dossiers/{app_id}/{kind}_v{version}.{ext}")
def document(app_id: str, kind: str, version: int, ext: str, _: dict = Depends(session)):
    if kind not in ("cv", "lettre") or ext not in ("pdf", "docx") or not re.fullmatch(r"[0-9A-Z]{26}", app_id):
        raise HTTPException(404)
    path = config.DOCS / app_id / f"{kind}_v{version}.{ext}"
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, content_disposition_type="inline" if ext == "pdf" else "attachment", filename=path.name)


def editable(con, app_id: str) -> dict:
    a = get_app(con, app_id)
    if a["state"] not in pipeline.EDITABLE:
        raise Redirect(f"/dossiers/{app_id}?erreur=" + quote("Ce dossier n'est plus modifiable."))
    return a


@app.post("/dossiers/{app_id}/lettre")
def edit_letter(app_id: str, f: FormData = Depends(form)):
    texts = [t.strip() for t in re.split(r"\n\s*\n", str(f.get("texte", "")).replace("\r", "")) if t.strip()]
    with db.connect() as con:
        editable(con, app_id)
        old = {p["texte"]: p for p in json.loads(db.latest_doc(con, app_id, "lettre")["content"])}
        paras = [old.get(t, {"texte": t, "faits": [], "manuel": True}) for t in texts]
        pipeline.save_doc(con, app_id, "lettre", paras, "modifiée à la main", "humain")
    return go(f"/dossiers/{app_id}", "Nouvelle version de la lettre enregistrée.")


@app.post("/dossiers/{app_id}/lettre/reprendre")
def restore_letter(app_id: str, f: FormData = Depends(form)):
    """Remet une ancienne lettre au-dessus de la pile, sous un nouveau numéro : rien n'est effacé."""
    n = str(f.get("version", ""))
    with db.connect() as con:
        editable(con, app_id)
        old = con.execute("SELECT content FROM documents WHERE application_id=? AND kind='lettre' AND version=?",
                          (app_id, int(n) if n.isdecimal() else 0)).fetchone()
        if not old:
            raise HTTPException(404)
        pipeline.save_doc(con, app_id, "lettre", json.loads(old["content"]), f"reprise de la version {n}", "humain")
    return go(f"/dossiers/{app_id}", f"La lettre version {n} est de nouveau utilisée.")


@app.post("/dossiers/{app_id}/email")
def edit_email(app_id: str, f: FormData = Depends(form)):
    to = str(f.get("destinataire", "")).strip()
    subject = " ".join(str(f.get("objet", "")).split())
    if to and not approval.ADDRESS.fullmatch(to):
        return go(f"/dossiers/{app_id}", "Adresse du destinataire invalide.", True)
    if not subject:
        return go(f"/dossiers/{app_id}", "L'objet est vide.", True)
    with db.connect() as con:
        a = editable(con, app_id)
        if to != a["recipient"]:
            con.execute("UPDATE applications SET recipient=? WHERE id=?", (to, app_id))
            db.log(con, "humain", "destinataire", app_id, de=a["recipient"], vers=to)
        content = {"objet": subject, "corps": str(f.get("corps", "")).replace("\r", "").strip()}
        if content != json.loads(db.latest_doc(con, app_id, "email")["content"]):
            pipeline.save_doc(con, app_id, "email", content, "modifié à la main", "humain")
    return go(f"/dossiers/{app_id}", "E-mail enregistré.")


@app.post("/dossiers/{app_id}/action")
def action(app_id: str, f: FormData = Depends(form)):
    what = str(f.get("action", ""))
    target = {"refuser": "refusee", "attente": "en_attente", "reprendre": "a_valider", "postule": "postulee_manuellement", "pasparti": "a_revalider",
              "entretien": "entretien", "refus": "refus_recu", "acceptee": "acceptee"}
    try:
        if what in ("regenerer", "cv"):
            with db.connect() as con:
                get_app(con, app_id)
            pipeline.restart(app_id, cv_only=what == "cv")
        elif what == "relance":
            with db.connect() as con:
                if not pipeline.tracking(con, app_id):
                    raise ValueError("Cette candidature n'est pas partie.")
                db.log(con, "humain", "relance", app_id)
        elif what in target:
            with db.connect() as con:
                get_app(con, app_id)
                db.set_state(con, app_id, target[what], "humain")
        if what in ("entretien", "fiche"):
            with db.connect() as con:
                known, title = interview_sheet(con, app_id), pipeline.title_of(con, app_id)
            if not known["fiche_en_cours"] and (what == "fiche" or not known["fiche"]):
                pipeline.entrust("entretien", f"Préparer l'entretien {title}", app_id)
    except ValueError as e:
        return go(f"/dossiers/{app_id}", str(e), True)
    return go(f"/dossiers/{app_id}")


@app.post("/dossiers/{app_id}/valider")
def validate(app_id: str, f: FormData = Depends(form)):
    try:
        cgu = f.get("cgu") == "1"
        nonce = approval.approve(app_id, str(f.get("pin", "")), str(f.get("empreinte", "")), cgu)
        if cgu:
            with db.connect() as con:
                site = postuler.host(get_offer(con, get_app(con, app_id)["offer_id"])["url"])
                db.put_setting(con, "cgu_acceptees", {**db.get_setting(con, "cgu_acceptees", {}), site: db.now()})
        name = sender.send(nonce)
    except approval.Refused as e:
        return go(f"/dossiers/{app_id}", str(e), True)
    if not name:
        return go(f"/dossiers/{app_id}")
    return go(f"/dossiers/{app_id}", f"Simulation réussie : {name} écrit, aucun e-mail n'est parti.")


@app.get("/profil")
def profile_page(request: Request, s: dict = Depends(session)):
    with db.connect() as con:
        ident, facts = db.identity(con), db.facts(con)
        return page(request, "profil.html", s, ident=ident, faits=facts, propositions=db.proposals(con),
                    metier=metiers.summary(metiers.resolve(ident, facts)), catalogue=sorted({f.demande for f in metiers.CATALOGUE}))


@app.post("/profil")
def save_profile(f: FormData = Depends(form)):
    with db.connect() as con:
        old = db.identity(con)
        new = {k: " ".join(str(f.get(k, "")).split())[:500] for k in db.IDENTITY_DEFAULT}
        db.put_setting(con, "identite", new)
        db.log(con, "humain", "profil", "identite", champs=[k for k, v in new.items() if v])
        criteria = [k for k in new if k not in ("nom", "email", "telephone", "ville") and new[k] != old[k]]
        if criteria:  # métier, diplôme, villes… : les notes des offres déjà lues suivent, sans relire les annonces
            for r in con.execute("SELECT id FROM offers WHERE extracted IS NOT NULL").fetchall():
                pipeline.rescore(con, r["id"])
    return go("/profil", "Profil enregistré." + (" Les notes des offres sont recalculées." if criteria else ""))


def updated(redone: list[str]) -> str:
    n = len(redone)
    return f" L'IA met à jour {n} dossier{'s' if n > 1 else ''} pas encore envoyé{'s' if n > 1 else ''}." if n else ""


@app.post("/profil/faits")
def save_fact(f: FormData = Depends(form)):
    v = {k: str(f.get(k, "")).strip()[:1500] for k in ("kind", "label", "detail", "start", "end", "proof")}
    if v["kind"] not in KINDS or not v["label"]:
        return go("/profil", "Indiquez un type et un intitulé.", True)
    old = str(f.get("id", ""))
    with db.connect() as con:
        # Modifier un fait le remplace par un nouveau : les anciennes versions restent traçables.
        if old.isdigit():
            con.execute("UPDATE facts SET active=0 WHERE id=?", (int(old),))
        new = con.execute("INSERT INTO facts (kind,label,detail,start,end,proof) VALUES "
                          "(:kind,:label,:detail,:start,:end,:proof)", v).lastrowid
        if old.isdigit():  # les compétences reconnues suivent le fait tant que leur citation y figure encore
            for d in con.execute("SELECT id,quote,active FROM deductions WHERE fact_id=? AND active IN (1,?)",
                                 (int(old), db.PROPOSED)).fetchall():
                con.execute("UPDATE deductions SET fact_id=?, active=? WHERE id=?",
                            (new, d["active"] if norm(d["quote"]) in norm(" ".join(v.values())) else 0, d["id"]))
        db.log(con, "humain", "fait", str(new), remplace=old, **v)
    redone = pipeline.refresh_stale()
    return go("/profil", "Fait enregistré." + updated(redone))


@app.post("/profil/ajouts/{did}/choix")
def choose_deduction(did: int, f: FormData = Depends(form)):
    """Compétence proposée par l'IA : « C'est vrai » l'ajoute au profil (et les dossiers sont refaits), « Non » l'écarte."""
    yes = str(f.get("choix", "")) == "oui"
    back = str(f.get("retour", ""))
    back = back if back.startswith("/") and not back.startswith("//") else "/profil"
    with db.connect() as con:
        row = con.execute("SELECT term, offer_id FROM deductions WHERE id=? AND active=?", (did, db.PROPOSED)).fetchone()
        if not row:
            return go(back, "Cette proposition a déjà été traitée.", True)
        con.execute("UPDATE deductions SET active=? WHERE id=?", (1 if yes else 0, did))
        db.log(con, "humain", "competence_confirmee" if yes else "competence_refusee", str(did), competence=row["term"])
        if yes:
            pipeline.rescore(con, row["offer_id"])
    if not yes:
        return go(back, f"« {row['term']} » écarté : l'IA ne le proposera plus.")
    return go(back, f"« {row['term']} » ajouté à votre profil." + updated(pipeline.refresh_stale()))


@app.post("/profil/ajouts/{did}/retirer")
def drop_deduction(did: int, _: FormData = Depends(form)):
    with db.connect() as con:
        con.execute("UPDATE deductions SET active=0 WHERE id=?", (did,))
        db.log(con, "humain", "competence_retiree", str(did))
    return go("/profil", "Compétence retirée." + updated(pipeline.refresh_stale()))


@app.post("/profil/faits/{fid}/retirer")
def drop_fact(fid: int, _: FormData = Depends(form)):
    with db.connect() as con:
        con.execute("UPDATE facts SET active=0 WHERE id=?", (fid,))
        db.log(con, "humain", "fait_retire", str(fid))
    return go("/profil", "Fait retiré." + updated(pipeline.refresh_stale()))


@app.get("/profil/import")
def import_page(request: Request, s: dict = Depends(session)):
    with db.connect() as con:
        imp = db.get_setting(con, "import_cv", {"etat": ""})
    return page(request, "import.html", s, imp=imp, busy=imp["etat"] == "lecture")


@app.post("/profil/import")
def import_cv(f: FormData = Depends(form)):
    try:
        upload = f.get("cv")
        if getattr(upload, "filename", ""):
            data = upload.file.read(5_000_001)
            if len(data) > 5_000_000:
                raise ValueError("Fichier trop lourd (5 Mo au maximum).")
            text = cvimport.read_text(upload.filename, data)
        else:
            text = str(f.get("texte", "")).strip()
            if len(text) < 150:
                raise ValueError("Choisissez un fichier ou collez le texte complet de votre CV.")
        if len(text) > cvimport.MAX_CHARS:
            raise ValueError(f"CV trop long ({len(text)} caractères, {cvimport.MAX_CHARS} au maximum).")
    except ValueError as e:
        return go("/profil/import", str(e), True)
    with db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        if db.get_setting(con, "import_cv", {}).get("etat") == "lecture":
            return go("/profil/import")
        db.put_setting(con, "import_cv", {"etat": "lecture"})
    pipeline.entrust_cv(text)
    return go("/profil/import")


@app.post("/profil/import/accepter")
def import_accept(f: FormData = Depends(form)):
    total = min(int(f.get("total", 0)) if str(f.get("total", "")).isdigit() else 0, 200)
    rows = [{k: str(f.get(f"{k}{i}", "")).strip()[:1500] for k in ("kind", "label", "detail", "start", "end")}
            for i in range(total) if f.get(f"ok{i}")]
    rows = [r for r in rows if r["kind"] in KINDS and r["label"]]
    ident = {k: " ".join(str(f.get(k, "")).split())[:500] for k in ("nom", "titre", "email", "telephone", "ville", "permis_b")}
    with db.connect() as con:
        n = cvimport.accept(con, ident, rows)
    return go("/profil", f"{n} fait(s) ajouté(s). Complétez maintenant diplôme, villes et contrats." + updated(pipeline.refresh_stale()))


@app.post("/profil/import/annuler")
def import_cancel(_: FormData = Depends(form)):
    with db.connect() as con:
        con.execute("DELETE FROM settings WHERE key='import_cv'")
    return go("/profil")


@app.get("/atelier")
def workshop(request: Request, s: dict = Depends(session)):
    with db.connect() as con:
        auto = {**pipeline.AUTO_DEFAULT, **db.get_setting(con, "autopilote", {})}
    return page(request, "atelier.html", s, auto=auto, sauvegardes=sauvegarde.existing(), postes=atelier.postes())


@app.get("/atelier/etat")
def workshop_state(apres: int = 0, _: dict = Depends(session)):
    return atelier.state(apres)


@app.post("/atelier/taches")
def new_task(f: FormData = Depends(form)):
    request = " ".join(str(f.get("demande", "")).split())
    if not 5 <= len(request) <= 1500:
        return go("/atelier", "Écrivez votre demande en une ou deux phrases (1 500 caractères au maximum).", True)
    return go(f"/atelier/taches/{pipeline.entrust('libre', request, demande=request)}")


@app.get("/atelier/taches/{tid}")
def task_page(request: Request, tid: str, s: dict = Depends(session)):
    with db.connect() as con:
        t = con.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        if not t:
            raise HTTPException(404)
        calls = [dict(r) for r in con.execute("SELECT * FROM calls WHERE task_id=? ORDER BY id", (tid,))]
        msgs = [dict(r) for r in con.execute("SELECT * FROM messages WHERE task_id=? ORDER BY id", (tid,))]
        result = json.loads(t["result"]) if t["result"] else {}
        link = result.get("dossier") or (t["subject"] if t["kind"] in ("dossier", "entretien", "site") else "")
    for c in calls:
        c["lisible"] = atelier.readable(c["output"]) or c["output"]
    return page(request, "tache.html", s, t=dict(t), appels=calls, messages=msgs, resultat=result if t["kind"] in ("libre", "texte", "discussion") else {},
                dossier=link, offre=t["subject"] if t["kind"] == "analyse" else "", busy=t["status"] in ("attente", "en_cours"))


IDEAS = ("Où en sont mes candidatures ?", "Quelles compétences me manquent le plus souvent ?",
         "Quels sont mes trois points forts pour ma meilleure offre ?", "Posez-moi une question d'entretien et corrigez ma réponse")


@app.get("/discuter")
@app.get("/discuter/{chat}")
def chat_page(request: Request, chat: str = "", nouvelle: int = 0, s: dict = Depends(session)):
    with db.connect() as con:
        chats = [dict(r) for r in con.execute("SELECT * FROM chats ORDER BY id DESC LIMIT 15")]
        if chat and not con.execute("SELECT 1 FROM chats WHERE id=?", (chat,)).fetchone():
            raise HTTPException(404)
    if not chat and chats and not nouvelle:
        return go(f"/discuter/{chats[0]['id']}")
    return page(request, "discuter.html", s, chat=chat, discussions=chats, idees=IDEAS,
                agents=config.AGENTS_NOM if config.AGENTS_SSH else "")


@app.get("/discuter/{chat}/etat")
def chat_state(chat: str, apres: int = 0, _: dict = Depends(session)):
    return discussion.state(chat, apres)


@app.post("/discuter")
def talk(f: FormData = Depends(form)):
    text, chat = str(f.get("message", "")).strip().replace("\r", "")[:4000], str(f.get("discussion", ""))
    if not text:
        return go(f"/discuter/{chat}" if chat else "/discuter", "Écrivez un message.", True)
    if chat and discussion.state(chat, 1 << 60)["occupe"]:
        return go(f"/discuter/{chat}", "Attendez la fin de la réponse, ou arrêtez-la.", True)
    chat = discussion.open_chat(text, chat)
    to_agents = bool(config.AGENTS_SSH) and f.get("a") == "agents"
    pipeline.entrust("agents" if to_agents else "discussion", "Discussion : " + " ".join(text.split())[:100], chat)
    return go(f"/discuter/{chat}")


@app.post("/discuter/{chat}/supprimer")
def forget(chat: str, _: FormData = Depends(form)):
    if discussion.state(chat, 1 << 60)["occupe"]:
        return go(f"/discuter/{chat}", "Arrêtez la réponse en cours avant de supprimer.", True)
    with db.connect() as con:
        con.execute("DELETE FROM chats WHERE id=?", (chat,))
    return go("/discuter", "Discussion supprimée.")


@app.post("/atelier/taches/{tid}/arreter")
def stop_task(tid: str, retour: str = "", _: FormData = Depends(form)):
    with db.connect() as con:
        t = con.execute("SELECT kind,status FROM tasks WHERE id=?", (tid,)).fetchone()
    if t and t["kind"] != "site" and t["status"] in ("attente", "en_cours"):
        atelier.stop(tid)
    return go(f"/discuter/{retour}" if re.fullmatch(r"[0-9A-Z]{26}", retour) else "/atelier")


@app.post("/atelier/autopilote")
def autopilot(f: FormData = Depends(form)):
    floor = str(f.get("seuil", ""))
    value = {"actif": f.get("actif") == "1", "seuil": min(int(floor), 100) if floor.isascii() and floor.isdigit() else 50}
    with db.connect() as con:
        db.put_setting(con, "autopilote", value)
        db.log(con, "humain", "autopilote", "reglage", **value)
    return go("/atelier", f"Les dossiers notés {value['seuil']} ou plus seront préparés tout seuls." if value["actif"] else "Autopilote arrêté.")


@app.get("/historique")
def history_page(request: Request, s: dict = Depends(session)):
    with db.connect() as con:
        ev = [dict(r) for r in con.execute("SELECT * FROM events ORDER BY id DESC LIMIT 500")]
    return page(request, "historique.html", s, events=ev)
