"""Job Hunter sert à tous les métiers : la note et La Bonne Boîte suivent le métier du profil, pas l'informatique."""
import json
from urllib.parse import unquote

import httpx
from test_parcours import OFFER, RAW, env, post  # noqa: F401

from jobhunter import analysis, db, metiers, recherche
from jobhunter.text import has, norm

SOIGNANTE = {**db.IDENTITY_DEFAULT, "nom": "Camille Test", "titre": "Aide-soignante", "villes_ok": "Lyon", "diplome": "Bac"}
PARCOURS = [
    {"kind": "experience", "label": "Aide-soignante, EHPAD Les Tilleuls", "start": "2023", "end": "2025", "ajouts": [],
     "detail": "- Soins d'hygiène et de confort des résidents\n- Aide à la toilette et aux repas\n- Transmissions à l'équipe"},
    {"kind": "competence", "label": "Relevé des constantes", "detail": "", "start": "", "end": "", "ajouts": []},
    {"kind": "formation", "label": "Diplôme d'État d'aide-soignant", "detail": "", "start": "2022", "end": "", "ajouts": []}]
ANNONCE = """Aide-soignant(e) H/F - EHPAD Les Lilas - Lyon - CDI
Missions : soins d'hygiène et de confort des résidents, aide à la toilette, aide aux repas, transmissions écrites et orales,
relevé des constantes. Diplôme d'État d'aide-soignant exigé. Débutant accepté. Salaire : 2 000 € brut par mois."""
SOIN = analysis.Offer(intitule="Aide-soignant(e)", entreprise="EHPAD Les Lilas", ville="Lyon", contrat="CDI", teletravail="inconnu",
                      salaire_annuel_min=24000, experience_min_annees=0, diplome_min="bac", competences=["Relevé des constantes"],
                      missions=["Soins d'hygiène", "Aide à la toilette"], formation_proposee=False)


def line(result, name):
    return next(x for x in result["lignes"] if x["critere"] == name)


def test_aide_soignante_note_sensee():
    """Une annonce d'aide-soignant notée pour une aide-soignante : les missions du métier comptent, pas celles de l'informatique."""
    good = analysis.score(ANNONCE, SOIN, PARCOURS, SOIGNANTE)
    missions = line(good, "Missions")
    assert missions["points"] == 20 and "toilette" in missions["raison"] and "transmissions" in missions["raison"]
    assert line(good, "Projet professionnel")["points"] == 2.5  # aucun projet indiqué : la moitié, comme toute information absente
    assert good["total"] >= 80 and good["label"] == "excellent" and good["possedees"] == ["Relevé des constantes"]
    # La même personne face à une annonce d'informatique : aucune mission de son métier
    other = analysis.score(RAW, analysis.Offer(**OFFER), PARCOURS, SOIGNANTE)
    assert line(other, "Missions")["points"] == 0 and other["total"] < 50 and other["label"] == "faible"
    # Son projet, s'il est écrit, compte (singulier ou pluriel, comme elle l'écrit)
    projet = analysis.score(ANNONCE + "\nUnité de soins palliatifs.", SOIN, PARCOURS, {**SOIGNANTE, "projet": "soin palliatif"})
    assert line(projet, "Projet professionnel")["points"] == 5


def test_informatique_comme_avant():
    """Un profil d'informatique garde les mots d'origine de la note : missions et projet cybersécurité, mêmes points."""
    old_missions = ["support", "n1", "n2", "niveau 1", "niveau 2", "helpdesk", "supervision", "deploiement", "incident", "ticket",
                    "reseau", "systeme", "administration", "maintenance", "poste de travail", "postes de travail", "installation",
                    "infrastructure", "noc", "utilisateurs"]
    old_cyber = ["cybersecurite", "securite informatique", "securite des systemes", "soc", "siem", "edr", "pare-feu", "firewall",
                 "vulnerabilites", "iso 27001", "durcissement"]
    ident = {**db.IDENTITY_DEFAULT, "titre": "Technicien systèmes et réseaux"}
    for raw in (RAW, RAW + "\nSupervision réseau, durcissement des serveurs, SIEM.", "Plombier chauffagiste, dépannage."):
        n, result = norm(raw), analysis.score(raw, analysis.Offer(**OFFER), [], ident)
        assert line(result, "Missions")["points"] == round(20 * min(sum(has(m, n) for m in old_missions) / 5, 1), 1)
        assert line(result, "Projet cybersécurité")["points"] == round(5 * min(sum(has(c, n) for c in old_cyber) / 2, 1), 1)
    job = metiers.resolve(ident, [])
    assert job.informatique and job.romes == ("I1401", "M1810", "M1801", "M1802")
    # Titre non reconnu mais parcours plein d'outils informatiques : mêmes réglages
    tools = [{"kind": "competence", "label": "Windows 11, Active Directory, Cisco, GLPI", "detail": "", "start": "", "end": "", "ajouts": []}]
    assert metiers.resolve({**db.IDENTITY_DEFAULT, "titre": "Junior polyvalent"}, tools).romes == job.romes


def test_titres_reconnus():
    assert [f.rome for f in metiers.recognize("Aide-soignant(e) diplômée")] == ["J1501"]
    assert [f.rome for f in metiers.recognize("Vendeuse en boulangerie")] == ["D1106"]  # pas aussi « vendeuse » en habillement
    assert [f.rome for f in metiers.recognize("Technicien de maintenance informatique")] == ["I1401"]  # pas la maintenance industrielle
    assert [f.rome for f in metiers.recognize("Secrétaire médicale")] == ["M1609"]
    assert metiers.recognize("Astronaute") == ()
    assert metiers.codes("m1203, J 1501, X99, M1203") == ["M1203", "J1501"]


def test_diplome_cap():
    o = analysis.Offer(**{**OFFER, "diplome_min": "inconnu"})
    analysis.check("Agent de crèche, CAP Accompagnant éducatif petite enfance exigé.", o)
    assert o.diplome_min == "cap"
    cap = {**SOIGNANTE, "diplome": "CAP/BEP"}
    assert line(analysis.score("", o, [], cap), "Diplôme") == {
        "critere": "Diplôme", "poids": 10, "points": 10, "raison": "demandé : CAP ou BEP ; profil : CAP/BEP"}
    assert line(analysis.score("", o, [], {**cap, "diplome": "Aucun"}), "Diplôme")["points"] == 5


def test_jooble_garde_les_annonces_du_metier():
    job = metiers.resolve(SOIGNANTE, PARCOURS)
    assert recherche.on_topic("Agent de soins H/F", "Toilette des résidents en EHPAD, transmissions.", "Aide-soignant", job)
    assert not recherche.on_topic("Technicien Windows", "Active Directory, GLPI", "Aide-soignant", job)


def lbb(monkeypatch, calls, items):
    def token(url, data=None, **k):
        return httpx.Response(200, json={"access_token": "t"}, request=httpx.Request("POST", url))

    def search(url, params=None, **k):
        if "labonneboite" in str(url):
            calls.append(dict(params))
        return httpx.Response(200, json={"items": items}, request=httpx.Request("GET", url))
    monkeypatch.setattr(recherche.httpx, "post", token)
    monkeypatch.setattr(recherche.httpx, "get", search)
    monkeypatch.setattr(recherche.time, "sleep", lambda s: None)
    monkeypatch.setattr(recherche, "keys", lambda: {"francetravail": {"id": "PAR_x", "cle": "y"}})


def profile(env, **changes):
    with db.connect() as con:
        return post(env, "/profil", **{**db.identity(con), **changes})


def test_comptable_bonne_boite_et_candidature_spontanee(env, monkeypatch):
    """Un comptable : ses offres sont renotées, La Bonne Boîte cherche des cabinets comptables, la candidature demande un poste de comptable."""
    r = post(env, "/offres", texte=RAW, source="Autre")  # annonce d'informatique notée avec l'ancien profil d'informatique
    with db.connect() as con:
        avant = con.execute("SELECT score FROM offers").fetchone()[0]
        con.execute("UPDATE facts SET label='Comptable, Cabinet Testeo', detail='- Saisie des écritures\n- Rapprochements bancaires' "
                    "WHERE kind='experience'")
    r = profile(env, titre="Comptable")
    assert "notes des offres sont recalculées" in unquote(str(r.url))
    with db.connect() as con:
        apres = json.loads(con.execute("SELECT score_detail FROM offers").fetchone()[0])
    assert apres["total"] < avant and line(apres, "Missions")["points"] == 0 and line(apres, "Projet professionnel")["points"] == 2.5
    page = env.get("/profil").text
    assert "comptable (M1203)" in page and "rapprochements bancaires" in page and 'list="metiers"' in page

    calls = []
    lbb(monkeypatch, calls, [{"siret": "55566677700011", "company_name": "CABINET EXEMPLE", "naf_label": "Activités comptables",
                              "city": "Lyon", "postcode": "69003", "headcount_min": "6", "headcount_max": "9",
                              "hiring_potential": 70.0, "is_high_potential": True}])
    out = recherche.run()
    assert not out["erreurs"] and out["entreprises"] == 1
    assert [p["rome"] for p in calls] == ["M1203"]  # plus les métiers de l'informatique
    page = env.get("/entreprises").text
    assert "Métier cherché : comptable (M1203)" in page and "pour un poste de comptable" in page

    r = post(env, "/entreprises/55566677700011/candidature")
    with db.connect() as con:
        app = con.execute("SELECT a.id, o.raw_text, o.extracted FROM applications a JOIN offers o ON o.id=a.offer_id "
                          "WHERE o.source='La Bonne Boîte'").fetchone()
        email = json.loads(db.latest_doc(con, app["id"], "email")["content"])
    assert email["objet"].startswith("Candidature spontanée : comptable")
    assert json.loads(app["extracted"])["metier"] == "comptable" and "Saisir et contrôler les écritures comptables" in app["raw_text"]
    assert "informatique" not in app["raw_text"].lower()


def test_code_rome_hors_catalogue(env, monkeypatch):
    """Un métier absent du catalogue : son code ROME suffit à La Bonne Boîte ; la note reste neutre sur les missions, rien n'est inventé."""
    profile(env, titre="Cueilleur saisonnier H/F", rome="a1405")
    page = env.get("/profil").text
    assert "Cueilleur saisonnier (A1405)" in page and "indiquez aussi les missions" in page
    with db.connect() as con:
        result = analysis.score(RAW, analysis.Offer(**OFFER), db.facts(con), db.identity(con))
    assert line(result, "Missions")["points"] == 10 and "indiquez votre métier" in line(result, "Missions")["raison"]
    calls = []
    lbb(monkeypatch, calls, [{"siret": "11122233300011", "company_name": "VERGERS EXEMPLE", "naf_label": "Culture de fruits",
                              "city": "Moissac", "postcode": "82200", "hiring_potential": 40.0}])
    recherche.run()
    assert [p["rome"] for p in calls] == ["A1405"]
    assert "pour un poste de Cueilleur saisonnier" in env.get("/entreprises").text
    post(env, "/entreprises/11122233300011/candidature")
    with db.connect() as con:
        raw = con.execute("SELECT raw_text FROM offers WHERE source='La Bonne Boîte'").fetchone()[0]
    assert raw.startswith("Candidature spontanée : cueilleur saisonnier\n") and "Missions habituelles" not in raw
    # Ses missions, une fois écrites, comptent dans la note
    profile(env, missions="récolte, tri des fruits, conditionnement")
    with db.connect() as con:
        result = analysis.score("Récolte des pommes et conditionnement en caisses.", analysis.Offer(**OFFER), [], db.identity(con))
    assert line(result, "Missions")["raison"] == "récolte, conditionnement"


def test_metier_inconnu_la_bonne_boite_le_dit(env, monkeypatch):
    with db.connect() as con:
        con.execute("DELETE FROM facts")
    profile(env, titre="")
    calls = []
    lbb(monkeypatch, calls, [])
    out = recherche.run()
    assert calls == [] and out["erreurs"] == [
        "La Bonne Boîte : aucun métier à chercher. Dans votre profil, indiquez le titre de votre CV (votre métier) ou le code ROME "
        "de votre métier."]
    assert "Aucun métier à chercher" in env.get("/entreprises").text
