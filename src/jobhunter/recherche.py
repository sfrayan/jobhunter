"""Offres trouvées : les annonces du métier, cherchées dans les API officielles d'offres d'emploi.

- France Travail (API « Offres d'emploi v2 ») : ses offres et celles de ses sites partenaires, texte complet.
  Depuis 2026, France Travail la réserve aux organismes : un particulier n'y a plus accès.
- Adzuna : agrégateur de nombreux sites d'emploi, résumé de l'annonce et lien vers la page d'origine.
- Jooble : autre agrégateur, même principe ; clé propre à la France (fr.jooble.org), 100 appels par jour.

Chacune demande une clé gratuite, créée par la personne sur son site et collée dans la page « Offres trouvées ».
Aucun site d'emploi n'est lu ni parcouru par un logiciel ici : seules ces API, faites pour ça, sont interrogées.
"""
import html
import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx

from . import bonneboite, config, db, metiers
from .text import STOP, facts_text, norm, tech_terms

SOURCES = {"adzuna": "Adzuna", "jooble": "Jooble", "francetravail": "France Travail (La Bonne Boîte)"}
ONE_KEY = {"jooble"}  # une seule clé, pas d'identifiant
IDF = ["75", "77", "78", "91", "92", "93", "94", "95"]
EVERY_HOURS = 6
DEFAULT = {"mots": [], "lieu": "idf", "depuis": 7}
FT_TOKEN = "https://entreprise.francetravail.fr/connexion/oauth2/access_token?realm=%2Fpartenaire"
FT_SEARCH = "https://api.francetravail.io/partenaire/offresdemploi/v2/offres/search"
FT_PAGE = "https://candidat.francetravail.fr/offres/recherche/detail/{}"
AZ_SEARCH = "https://api.adzuna.com/v1/api/jobs/fr/search/{}"
# Une clé Jooble vaut pour un seul pays. jooble.org = annonces américaines (« Paris » y est Paris, Texas) : jamais utilisé.
JB_SEARCH = "https://fr.jooble.org/api/{}"
JB_CONTRATS = {"cdi": "CDI", "cdd": "CDD", "interim": "Intérim", "stage": "Stage", "alternance": "Alternance",
               "apprentissage": "Alternance", "freelance": "Freelance", "independant": "Freelance"}
CONTRATS = {"CDI": "CDI", "CDD": "CDD", "MIS": "Intérim", "SAI": "Saisonnier", "LIB": "Libéral", "FRA": "Franchise",
            "permanent": "CDI", "contract": "CDD"}
TIMEOUT = httpx.Timeout(20, connect=8)
_lock = threading.Lock()


def keys_path():
    return config.DATA / "recherche.cle"


def keys() -> dict:
    try:
        return json.loads(keys_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_key(source: str, ident: str, secret: str) -> None:
    if source not in SOURCES:
        raise ValueError("Source inconnue.")
    ident, secret = ident.strip(), secret.strip()
    if source in ONE_KEY:
        ident = "-"
    if not re.fullmatch(r"[\w.\-]{1,200}", ident) or not re.fullmatch(r"[\w.\-]{4,200}", secret):
        raise ValueError("Identifiant ou clé invalide : copiez-les tels quels depuis le site.")
    k = keys()
    k[source] = {"id": ident, "cle": secret}
    keys_path().write_text(json.dumps(k), encoding="utf-8")


def drop_key(source: str) -> None:
    k = keys()
    k.pop(source, None)
    keys_path().write_text(json.dumps(k), encoding="utf-8")


def settings(con) -> dict:
    s = {**DEFAULT, **db.get_setting(con, "recherche", {})}
    if not s["mots"]:
        titre = db.identity(con)["titre"]
        s["mots"] = [titre] if titre else []  # le titre du CV ; les autres métiers se règlent dans la page
    return s


def state(con) -> dict:
    return db.get_setting(con, "recherche_etat", {})


# --- Sources ------------------------------------------------------------------------------------------------

def _ft_token(key: dict, scope: str = "api_offresdemploiv2 o2dsoffre") -> str:
    r = httpx.post(FT_TOKEN, data={"grant_type": "client_credentials", "client_id": key["id"], "client_secret": key["cle"],
                                   "scope": scope}, timeout=TIMEOUT)
    if r.status_code in (400, 401):
        try:
            error = r.json().get("error", "")
        except ValueError:
            error = ""
        if error == "invalid_scope":  # clés bonnes, mais l'application n'a pas cette API
            raise NoScope(scope)
        if error == "invalid_client":  # identifiant et clé qui ne vont pas ensemble
            raise ValueError("France Travail refuse le couple identifiant + clé. Sur francetravail.io, ouvrez votre application et "
                             "recopiez son identifiant client et sa clé secrète, les deux depuis cette même application (une clé "
                             "régénérée remplace l'ancienne). Retirez la clé ici, puis collez les deux à nouveau.")
        raise ValueError("France Travail refuse l'identifiant ou la clé : vérifiez-les sur francetravail.io.")
    r.raise_for_status()
    return r.json()["access_token"]


class NoScope(ValueError):
    """L'application francetravail.io n'a pas l'API demandée."""


def francetravail(key: dict, mots: list[str], lieu: str, depuis: int) -> list[dict]:
    """Les offres, si l'application y a accès : depuis 2026, France Travail réserve cette API aux organismes.
    Sans elle, la clé sert à La Bonne Boîte (voir companies) : ce n'est pas une erreur."""
    try:
        token, found = _ft_token(key), []
    except ValueError:  # sans l'API (NoScope) ou clé refusée : La Bonne Boîte le signale déjà, une seule fois
        return []
    places = [IDF[:5], IDF[5:]] if lieu == "idf" else [[d] for d in re.findall(r"\d{2,3}", lieu)[:10]] or [[]]
    for mot in mots:
        for depts in places:
            params = {"motsCles": mot, "range": "0-149", "sort": "1", "publieeDepuis": str(depuis)}
            if depts:
                params["departement"] = ",".join(depts)
            r = httpx.get(FT_SEARCH, params=params, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                          timeout=TIMEOUT)
            if r.status_code == 204:
                continue
            r.raise_for_status()
            for o in r.json().get("resultats", []):
                origin = o.get("origineOffre") or {}
                url = origin.get("urlOrigine") or FT_PAGE.format(o["id"])
                site = ((origin.get("partenaires") or [{}])[0].get("nom") or "France Travail")
                found.append({"id": f"ft:{o['id']}", "source": "francetravail", "site": site, "titre": o.get("intitule", ""),
                              "entreprise": (o.get("entreprise") or {}).get("nom", ""),
                              "lieu": (o.get("lieuTravail") or {}).get("libelle", ""),
                              "contrat": CONTRATS.get(o.get("typeContrat", ""), o.get("typeContratLibelle", "")),
                              "salaire": (o.get("salaire") or {}).get("libelle", ""),
                              "publie": o.get("dateCreation", ""), "url": url, "texte": o.get("description", ""), "complet": 1})
            time.sleep(.15)  # l'API limite le nombre d'appels par seconde
    return found


def adzuna(key: dict, mots: list[str], lieu: str, depuis: int) -> list[dict]:
    where = "Île-de-France" if lieu == "idf" else lieu
    found = []
    for mot in mots:
        r = httpx.get(AZ_SEARCH.format(1), params={"app_id": key["id"], "app_key": key["cle"], "what": mot, "where": where,
                                                  "results_per_page": 50, "max_days_old": depuis, "sort_by": "date",
                                                  "content-type": "application/json"}, timeout=TIMEOUT)
        if r.status_code in (401, 403):
            raise ValueError("Adzuna refuse l'identifiant ou la clé : vérifiez-les sur developer.adzuna.com.")
        r.raise_for_status()
        for o in r.json().get("results", []):
            low, high = o.get("salary_min"), o.get("salary_max")
            found.append({"id": f"az:{o['id']}", "source": "adzuna", "site": "Adzuna", "titre": _plain(o.get("title", "")),
                          "entreprise": (o.get("company") or {}).get("display_name", ""),
                          "lieu": (o.get("location") or {}).get("display_name", ""),
                          "contrat": CONTRATS.get(o.get("contract_type", ""), ""),
                          "salaire": f"{int(low)} à {int(high)} € par an" if low and high and low != high else f"{int(low)} € par an" if low else "",
                          "publie": o.get("created", ""), "url": o.get("redirect_url", ""), "texte": _plain(o.get("description", "")),
                          "complet": 0})
    return found


def jooble(key: dict, mots: list[str], lieu: str, depuis: int, job: metiers.Metier | None = None) -> list[dict]:
    """Un appel par métier : 4 métiers toutes les 6 heures, loin de la limite de 100 appels par jour. `job` : le métier de la
    personne, pour écarter les annonces hors sujet."""
    # Jooble ne connaît pas « Île-de-France » (il renvoie alors toute la France) : Paris et 40 km autour.
    place = {"location": "Paris", "radius": "40"} if lieu == "idf" else {"location": lieu}
    since = datetime.now(timezone.utc) - timedelta(days=depuis)
    found = []
    for mot in mots:
        r = httpx.post(JB_SEARCH.format(key["cle"]), json={"keywords": mot, "page": 1, "ResultOnPage": 50, **place},
                       timeout=TIMEOUT)
        if r.status_code == 403:
            raise ValueError("Jooble France refuse la clé. Une clé Jooble ne vaut que pour le pays où elle a été demandée : "
                             "demandez-la sur fr.jooble.org/api/about. Une clé toute neuve peut aussi mettre quelques heures à s'activer.")
        if r.status_code == 429:
            raise ValueError("Jooble : limite de 100 recherches par jour atteinte, nouvel essai plus tard.")
        r.raise_for_status()
        for o in r.json().get("jobs", []):
            if not on_topic(o.get("title", ""), o.get("snippet", ""), mot, job):
                continue
            try:
                if datetime.fromisoformat(o.get("updated", "")[:19]).replace(tzinfo=timezone.utc) < since:
                    continue
            except ValueError:
                pass
            found.append({"id": f"jb:{o['id']}", "source": "jooble", "site": o.get("source") or "Jooble",
                          "titre": _plain(o.get("title", "")), "entreprise": o.get("company", "") or "",
                          "lieu": o.get("location", "") or "", "contrat": JB_CONTRATS.get(norm(o.get("type", "") or ""), ""),
                          "salaire": o.get("salary", "") or "", "publie": o.get("updated", "") or "", "url": o.get("link", "") or "",
                          "texte": _plain(o.get("snippet", "") or ""), "complet": 0})
    return found


def companies(key: dict, lieu: str, romes: tuple[str, ...]) -> int:
    """La Bonne Boîte : entreprises qui devraient recruter dans les métiers de la personne (codes ROME de son profil), pour
    les candidatures spontanées. Renvoie le nombre de nouvelles."""
    if not romes:
        raise ValueError("aucun métier à chercher. Dans votre profil, indiquez le titre de votre CV (votre métier) ou le code "
                         "ROME de votre métier.")
    try:
        token = _ft_token(key, bonneboite.SCOPE)
    except NoScope:
        raise ValueError("votre application francetravail.io n'a pas l'API « La Bonne Boîte ». Ajoutez-la à votre application "
                         "sur francetravail.io (elle est publique, l'accès est immédiat), puis relancez la recherche.") from None
    depts = IDF if lieu == "idf" else re.findall(r"\b\d{2,3}\b", lieu)[:10]
    try:
        items = bonneboite.fetch(token, list(romes), depts, "" if depts else lieu, TIMEOUT)
    except httpx.HTTPStatusError as e:
        if e.response.status_code in (401, 403):
            raise ValueError("France Travail refuse l'accès à La Bonne Boîte. Vérifiez que l'API est bien ajoutée à votre "
                             "application sur francetravail.io.") from None
        raise
    with db.connect() as con:
        return bonneboite.store(con, items)


def _words(text: str) -> set[str]:
    return {w.rstrip("sx") for w in re.findall(r"[a-z0-9]+", norm(text)) if w not in STOP and len(w) > 1}


def on_topic(title: str, snippet: str, mot: str, job: metiers.Metier | None = None) -> bool:
    """Jooble rapproche les mots très largement (« Technicien de maintenance informatique » ramène de la maintenance
    industrielle) : on garde le titre qui contient tous les mots du métier cherché, ou une annonce qui parle du métier de la
    personne. Pour l'informatique (et sans métier donné), elle cite des outils informatiques ; sinon, au moins deux missions
    du métier."""
    if _words(mot) <= _words(_plain(title)):
        return True
    text = _plain(title + " " + snippet)
    if job is None or job.informatique:
        return bool(tech_terms(text))
    return len(metiers.cites(job.missions, norm(text))) >= 2


def _plain(s: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s)).split())


FETCHERS = {"adzuna": adzuna, "jooble": jooble, "francetravail": francetravail}


# --- Tri et enregistrement ----------------------------------------------------------------------------------

def relevance(item: dict, profile_terms: set[str]) -> int | None:
    """Part des outils et compétences techniques de l'annonce que votre profil contient déjà."""
    terms = tech_terms(item["titre"] + " " + item["texte"])
    return round(100 * len(terms & profile_terms) / len(terms)) if terms else None


def excluded(item: dict, ident: dict) -> bool:
    text = norm(item["titre"] + " " + item["entreprise"])
    words = [norm(w) for w in re.split(r"[,;\n]", ident.get("exclusions", "")) if w.strip()]
    wanted = norm(ident.get("contrats", ""))
    contract = norm(item["contrat"])
    return any(w and w in text for w in words) or bool(contract and wanted and contract not in wanted
                                                        and not (contract == "interim" and "interim" in wanted))


def run() -> dict:
    """Interroge chaque source qui a sa clé. Une source en panne n'empêche pas les autres."""
    if not _lock.acquire(blocking=False):
        return {"deja": True}
    try:
        with db.connect() as con:
            s, ident, facts = settings(con), db.identity(con), db.facts(con)
            db.put_setting(con, "recherche_etat", {**state(con), "en_cours": True})
        profile, job = tech_terms(facts_text(facts)), metiers.resolve(ident, facts)
        k, items, errors = keys(), [], []
        for source, fetch in FETCHERS.items():
            if source in k:
                try:
                    more = {"job": job} if source == "jooble" else {}
                    items += fetch(k[source], s["mots"], s["lieu"], s["depuis"], **more)
                except (httpx.HTTPError, ValueError, KeyError) as e:
                    errors.append(f"{SOURCES[source]} : {e if isinstance(e, ValueError) else 'ne répond pas, nouvel essai plus tard.'}")
        firms = 0
        if "francetravail" in k:
            try:
                firms = companies(k["francetravail"], s["lieu"], job.romes)
            except (httpx.HTTPError, ValueError, KeyError) as e:
                errors.append(f"La Bonne Boîte : {e if isinstance(e, ValueError) else 'ne répond pas, nouvel essai plus tard.'}")
        new = 0
        with db.connect() as con:
            seen = {norm(r["titre"] + r["entreprise"]) for r in con.execute("SELECT titre, entreprise FROM trouvees")}
            known = {r["url"]: r["id"] for r in con.execute("SELECT id, url FROM offers WHERE url<>''")}
            for it in items:
                twin = norm(it["titre"] + it["entreprise"])
                if not it["url"] or excluded(it, ident) or con.execute("SELECT 1 FROM trouvees WHERE id=?", (it["id"],)).fetchone():
                    continue
                if twin in seen and it["entreprise"]:
                    continue  # même annonce publiée sur plusieurs sites
                seen.add(twin)
                con.execute("INSERT INTO trouvees (id,source,site,titre,entreprise,lieu,contrat,salaire,publie,url,texte,complet,"
                            "pertinence,offer_id,created) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (it["id"], it["source"], it["site"], it["titre"][:200], it["entreprise"][:200], it["lieu"][:120],
                             it["contrat"][:40], it["salaire"][:120], it["publie"][:40], it["url"][:1000], it["texte"][:30000],
                             it["complet"], relevance(it, profile), known.get(it["url"]), db.now()))
                new += 1
            old = (datetime.now(timezone.utc) - timedelta(days=45)).isoformat(timespec="seconds")
            con.execute("DELETE FROM trouvees WHERE created<? AND offer_id IS NULL", (old,))
            out = {"en_cours": False, "fin": db.now(), "nouvelles": new, "entreprises": firms, "erreurs": errors}
            db.put_setting(con, "recherche_etat", out)
        return out
    finally:
        _lock.release()


def run_in_background() -> None:
    threading.Thread(target=_quiet_run, daemon=True, name="recherche").start()


def _quiet_run() -> None:
    try:
        run()
    except Exception as e:  # noqa: BLE001 : l'état affiché dit ce qui s'est passé
        with db.connect() as con:
            db.put_setting(con, "recherche_etat", {"en_cours": False, "fin": db.now(), "nouvelles": 0, "erreurs": [f"Recherche interrompue : {e}"]})


def due(con) -> bool:
    if not keys():
        return False
    last = state(con).get("fin")
    return not last or datetime.fromisoformat(last) < datetime.now(timezone.utc) - timedelta(hours=EVERY_HOURS)
