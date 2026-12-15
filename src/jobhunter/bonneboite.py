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
# Métiers cherchés (codes ROME, libellés tels que France Travail les résout) : support, exploitation, administration.
METIERS = {"I1401": "technicien de maintenance informatique", "M1810": "technicien d'exploitation informatique",
           "M1801": "administrateur systèmes", "M1802": "expert systèmes et réseaux"}
# Poste demandé dans la candidature spontanée : un junior ne se présente pas comme « expert » ou « administrateur ».
CANDIDATURE = {"I1401": "technicien de maintenance informatique", "M1810": "technicien d'exploitation informatique",
               "M1801": "technicien systèmes", "M1802": "technicien systèmes et réseaux"}
# Missions habituelles de chaque métier, pour la candidature spontanée : elles décrivent le métier visé, jamais un besoin
# de l'entreprise (qui n'a publié aucune annonce).
MISSIONS = {
    "I1401": ["Assister et dépanner les utilisateurs", "Installer et configurer des postes de travail",
              "Diagnostiquer les pannes des postes et des périphériques", "Suivre les incidents jusqu'à leur résolution",
              "Tenir à jour l'inventaire du parc informatique"],
    "M1810": ["Surveiller le fonctionnement des serveurs et des réseaux", "Traiter les incidents d'exploitation",
              "Appliquer les procédures d'exploitation", "Assister les utilisateurs", "Rédiger la documentation technique"],
    "M1801": ["Administrer les serveurs et les comptes utilisateurs", "Gérer les droits d'accès",
              "Superviser le système d'information", "Appliquer les règles de sécurité", "Documenter les procédures"],
    "M1802": ["Configurer les équipements réseau", "Analyser les incidents réseau et systèmes",
              "Mettre en place des règles de sécurité", "Superviser le réseau", "Documenter l'architecture technique"],
}
STATUTS = {"nouvelle": "Nouvelle", "a_contacter": "À contacter", "contactee": "Contactée", "ecartee": "Écartée"}
PAGE = 100


def fetch(token: str, depts: list[str], lieu: str, timeout) -> list[dict]:
    """Entreprises à potentiel d'embauche pour chaque métier, dans les départements donnés (ou le lieu libre)."""
    found = []
    for rome in METIERS:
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
