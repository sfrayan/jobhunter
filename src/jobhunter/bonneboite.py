"""La Bonne Boîte (France Travail) : les entreprises qui devraient recruter dans les 6 mois, même sans annonce publiée.

Sert aux candidatures spontanées. L'API est publique : il suffit de l'ajouter à son application francetravail.io, avec le
même identifiant et la même clé que pour France Travail. Elle donne le nom, le secteur, la ville, l'effectif et un
potentiel d'embauche, mais aucun contact : la fiche publique de l'entreprise (annuaire-entreprises.data.gouv.fr) aide à
le trouver. Rien n'est envoyé aux entreprises : la personne les contacte elle-même.
"""
import time

import httpx

from . import db

SEARCH = "https://api.francetravail.io/partenaire/labonneboite/v2/recherche"
SCOPE = "api_labonneboitev2 search office"  # la doc ne cite que le premier ; sans « search », la recherche répond 403 Invalid scope
FICHE = "https://annuaire-entreprises.data.gouv.fr/etablissement/{}"
# Les métiers cherchés (codes ROME), le poste demandé et les missions habituelles de chaque métier viennent du profil
# de la personne : voir metiers.py.
STATUTS = {"nouvelle": "Nouvelle", "a_contacter": "À contacter", "contactee": "Contactée", "ecartee": "Écartée"}
PAGE = 100


def fetch(token: str, romes: list[str], depts: list[str], lieu: str, timeout) -> list[dict]:
    """Entreprises à potentiel d'embauche pour chaque métier (code ROME), dans les départements donnés (ou le lieu libre)."""
    found = []
    for rome in romes:
        params: dict = {"rome": rome, "page": 1, "page_size": PAGE}
        if depts:
            params["department_number"] = depts  # httpx répète le paramètre : department_number=75&department_number=92…
        elif lieu:
            params["location"] = lieu
        r = httpx.get(SEARCH, params=params, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                      timeout=timeout)
        if r.status_code == 422 and PAGE > 20:  # taille de page refusée : on se contente d'une page plus courte
            params["page_size"] = 20
            r = httpx.get(SEARCH, params=params, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                          timeout=timeout)
        if r.status_code == 204:
            continue
        r.raise_for_status()
        for it in r.json().get("items") or []:
            if it.get("siret"):
                found.append({**it, "rome": it.get("rome") or rome})
        time.sleep(.6)  # l'API accepte 2 appels par seconde
    return found


def headcount(it: dict) -> str:
    lo, hi = str(it.get("headcount_min") or "").strip(), str(it.get("headcount_max") or "").strip()
    return f"{lo} à {hi} salariés" if lo and hi and lo != hi else f"{lo or hi} salariés" if lo or hi else ""


def store(con, items: list[dict]) -> int:
    """Ajoute les nouvelles entreprises ; met à jour le potentiel des autres sans toucher à leur statut. Renvoie le nombre de nouvelles."""
    new = 0
    for it in items:
        siret = "".join(c for c in str(it["siret"]) if c.isdigit())[:14]
        if not siret:
            continue
        row = (str(it.get("company_name") or "")[:200], str(it.get("office_name") or "")[:200], str(it.get("naf_label") or "")[:200],
               str(it.get("city") or "")[:120], str(it.get("postcode") or "")[:10], str(it.get("department") or "")[:80],
               headcount(it)[:40], float(it.get("hiring_potential") or 0), int(bool(it.get("is_high_potential"))),
               str(it.get("rome") or "")[:10], db.now())
        if con.execute("SELECT 1 FROM entreprises WHERE siret=?", (siret,)).fetchone():
            con.execute("UPDATE entreprises SET nom=?, enseigne=?, secteur=?, ville=?, cp=?, departement=?, effectif=?, potentiel=?, "
                        "fort=?, rome=?, vu=? WHERE siret=?", (*row, siret))
        else:
            con.execute("INSERT INTO entreprises (nom,enseigne,secteur,ville,cp,departement,effectif,potentiel,fort,rome,vu,siret,created) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (*row, siret, db.now()))
            new += 1
    return new
