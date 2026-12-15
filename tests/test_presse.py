"""Presse-papiers : un lien seul suffit, l'IA lit la page et prépare le dossier ; sauf sur les sites qui l'interdisent."""
import pytest
from test_parcours import RAW, dossier, env, post  # noqa: F401

import json
import re
from urllib.parse import unquote

from jobhunter import db, lecture, pipeline, presse

LIEN = "https://www.hellowork.com/fr-fr/emplois/123.html?a=1&b=2"
LINKEDIN = "https://www.linkedin.com/jobs/view/123"


def test_lien_seul_donne_un_dossier(env, monkeypatch):
    """Demandé par la personne : coller le lien, rien d'autre ; l'IA lit l'annonce et prépare CV et lettre."""
    lus = []
    monkeypatch.setattr(lecture, "_FETCH", lambda url: lus.append(url) or RAW)
    monkeypatch.setattr(presse, "read", lambda: (LIEN, ""))
    r = post(env, "/offres/presse", lien="")
    assert "puis prépare le CV et la lettre" in r.text and lus == [LIEN]
    with db.connect() as con:
        assert [tuple(r) for r in con.execute("SELECT url, source, raw_text FROM offers")] == [(LIEN, "Hellowork", RAW)]
        assert [r["state"] for r in con.execute("SELECT state FROM applications")] == ["a_valider"]
    assert "déjà enregistré" in post(env, "/offres/presse", lien="").text and lus == [LIEN]


def test_lien_seul_par_le_formulaire(env, monkeypatch):
    monkeypatch.setattr(lecture, "_FETCH", lambda url: RAW)
    post(env, "/offres", texte="", url=LIEN)
    with db.connect() as con:
        assert con.execute("SELECT COUNT(*) FROM applications").fetchone()[0] == 1


def test_page_illisible(env, monkeypatch):
    def refuse(url):
        raise ValueError("la page ne ressemble pas à une annonce.")
    monkeypatch.setattr(lecture, "_FETCH", refuse)
    monkeypatch.setattr(presse, "read", lambda: (LIEN, ""))
    post(env, "/offres/presse", lien="")
    with db.connect() as con:
        o = con.execute("SELECT status, error FROM offers").fetchone()
        assert o["status"] == "erreur" and "collez-le à la main" in o["error"]
        assert con.execute("SELECT COUNT(*) FROM applications").fetchone()[0] == 0


def test_site_interdit_lien_garde_puis_texte(env, monkeypatch):
    """LinkedIn, Indeed, WTTJ, Apec : Job Hunter n'y va jamais ; la personne copie le texte."""
    monkeypatch.setattr(lecture, "_FETCH", lambda url: pytest.fail("aucune lecture automatique sur LinkedIn"))
    copie = [(LINKEDIN, "")]
    monkeypatch.setattr(presse, "read", lambda: copie[0])
    r = post(env, "/offres/presse", lien="")
    assert "LinkedIn bloque les logiciels" in r.text and "Envoyer à Job Hunter" in r.text
    copie[0] = ("n'importe quoi", "")
    assert "ne ressemble pas" in post(env, "/offres/presse", lien=LINKEDIN).text
    copie[0] = (RAW, "")
    post(env, "/offres/presse", lien=LINKEDIN)
    with db.connect() as con:
        assert [tuple(r) for r in con.execute("SELECT url, source FROM offers")] == [(LINKEDIN, "LinkedIn")]
    with pytest.raises(ValueError, match="Indeed"):
        lecture.fetch("https://fr.indeed.com/viewjob?jk=1")


def test_fiche_jobposting():
    ld = ['{"@context":"https://schema.org","@type":"JobPosting","title":"Technicien H/F","hiringOrganization":{"name":"Acme"},'
          '"jobLocation":[{"address":{"addressLocality":"Paris"}}],"employmentType":"FULL_TIME",'
          '"description":"<p>Missions :</p><ul><li>Support</li><li>GLPI</li></ul>"}']
    t = lecture.from_ld(ld)
    assert "Intitulé : Technicien H/F" in t and "Entreprise : Acme" in t and "Lieu : Paris" in t and "- Support" in t and "Salaire" not in t


@pytest.mark.parametrize("texte", ["javascript:alert(1)", "voir https://a.fr/x", "https://a.fr/\" onclick=", "file:///c:/x"])
def test_pas_un_lien(texte):
    assert presse.only_link(texte) == ""


def test_competence_deduite_proposee_puis_confirmee(env, monkeypatch):
    """Une déduction de l'IA peut exagérer : elle n'entre dans le profil qu'après « C'est vrai »."""
    from jobhunter import analysis, equipe
    from test_parcours import OFFER
    monkeypatch.setattr(lecture, "_FETCH", lambda url: RAW)
    monkeypatch.setattr(analysis, "extract", lambda raw: analysis.Offer(**{**OFFER, "competences": ["Tickets GLPI", "Déploiement de postes de travail"]}))
    monkeypatch.setattr(equipe, "recognize", lambda offer, facts: [
        {"term": "Déploiement de postes de travail", "fact_id": 1, "quote": "Support utilisateurs", "label": "Technicien support, Testeo"}])
    post(env, "/offres", texte="", url=LIEN)
    with db.connect() as con:
        assert next(f for f in db.facts(con) if f["id"] == 1)["ajouts"] == []  # pas encore dans le profil
        oid = con.execute("SELECT id FROM offers").fetchone()[0]
        assert '"Déploiement de postes de travail"' in con.execute("SELECT score_detail FROM offers").fetchone()[0].split('"manquantes"')[1]
        [prop] = db.proposals(con)
    assert "Compétences proposées par l'IA" in env.get("/profil").text and "Confirmez celles qui sont vraies" in env.get("/").text
    offre = env.get(f"/offres/{oid}").text
    assert offre.count('value="Déploiement de postes de travail"') == 0  # pas aussi en case « je sais le faire »
    post(env, f"/profil/ajouts/{prop['id']}/choix", choix="oui", retour=f"/offres/{oid}")
    with db.connect() as con:
        f = next(f for f in db.facts(con) if f["id"] == 1)
        assert [a["term"] for a in f["ajouts"]] == ["Déploiement de postes de travail"] and not db.proposals(con)
        score = con.execute("SELECT score_detail FROM offers").fetchone()[0]
    assert '"Déploiement de postes de travail"' in score.split('"manquantes"')[0]  # la note en tient compte
    assert "confirmé par vous" in env.get("/profil").text
    post(env, f"/profil/ajouts/{f['ajouts'][0]['id']}/retirer")
    with db.connect() as con:
        assert next(f for f in db.facts(con) if f["id"] == 1)["ajouts"] == []


def test_competence_deduite_refusee_n_est_plus_proposee(env, monkeypatch):
    from jobhunter import analysis, equipe
    from test_parcours import OFFER
    monkeypatch.setattr(lecture, "_FETCH", lambda url: RAW)
    monkeypatch.setattr(analysis, "extract", lambda raw: analysis.Offer(**{**OFFER, "competences": ["Support applicatif N2"]}))
    monkeypatch.setattr(equipe, "recognize", lambda offer, facts: [
        {"term": "Support applicatif N2", "fact_id": 1, "quote": "Support utilisateurs", "label": "Technicien support, Testeo"}])
    post(env, "/offres", texte="", url=LIEN)
    with db.connect() as con:
        [prop] = db.proposals(con)
    post(env, f"/profil/ajouts/{prop['id']}/choix", choix="non")
    with db.connect() as con:
        assert not db.proposals(con) and next(f for f in db.facts(con) if f["id"] == 1)["ajouts"] == []
        offer = json.loads(con.execute("SELECT extracted FROM offers").fetchone()[0])
        oid = con.execute("SELECT id FROM offers").fetchone()[0]
    pipeline.recognize(offer, [], oid)  # la même déduction revient : elle n'est pas reproposée
    with db.connect() as con:
        assert not db.proposals(con)


def test_anciennes_deductions_remises_a_confirmer(env):
    """Migration : les déductions ajoutées seules avant ce changement redeviennent des propositions, une seule fois."""
    with db.connect() as con:
        con.execute("INSERT INTO deductions (term,fact_id,quote,created,active) VALUES ('Gestion du backlog',1,'tickets GLPI','x',1)")
        db.put_setting(con, "deductions_a_confirmer", "")
    db.init()
    with db.connect() as con:
        assert [p["term"] for p in db.proposals(con)] == ["Gestion du backlog"]
        assert db.get_setting(con, "refaire_dossiers")
        con.execute("UPDATE deductions SET active=1")
    db.init()  # une seule fois : une compétence confirmée ensuite le reste
    with db.connect() as con:
        assert not db.proposals(con)


# --- Bouton « Envoyer à Job Hunter » -------------------------------------------------


@pytest.fixture(autouse=True)
def presse_papiers_intact(monkeypatch):
    """Les tests ne touchent jamais au vrai presse-papiers de ce PC."""
    vide = []
    monkeypatch.setattr(presse, "_empty", lambda: vide.append(1))
    return vide


def recu(env, corps):
    return env.post("/recevoir", json=corps, headers={"Origin": "http://127.0.0.1:8000"})


def test_bouton_envoie_la_page_ouverte(env, monkeypatch, presse_papiers_intact):
    """Demandé par la personne : sur Indeed, un clic depuis la page ouverte suffit ; l'IA prépare le dossier."""
    import re as _re
    page = env.get("/bouton").text
    k = _re.search(r'jeton:(?:&#34;|")([A-Za-z0-9_-]{20,})', page)[1]
    url = "https://fr.indeed.com/viewjob?jk=abc"
    r = recu(env, {"jh": 1, "jeton": k, "url": url, "texte": RAW, "ld": []})
    assert r.status_code == 200 and r.json()["aller"].startswith("/offres/")
    with db.connect() as con:
        assert [tuple(x) for x in con.execute("SELECT url, source, raw_text FROM offers")] == [(url, "Indeed", RAW)]
        assert [x["state"] for x in con.execute("SELECT state FROM applications")] == ["a_valider"]
    from urllib.parse import unquote
    assert "déjà enregistré" in unquote(recu(env, {"jh": 1, "jeton": k, "url": url, "texte": RAW}).json()["aller"])
    # Par le presse-papiers, quand le site coupe le lien entre onglets
    import json as _json
    monkeypatch.setattr(presse, "read", lambda: ("JOBHUNTER:" + _json.dumps({"jeton": k, "url": url + "2", "texte": RAW}), ""))
    assert recu(env, {"mode": "presse"}).json()["aller"].startswith("/offres/")
    assert presse_papiers_intact  # la page copiée et sa clé sont effacées après réception


def test_bouton_refuse_sans_jeton(env, monkeypatch):
    env.get("/bouton")
    assert recu(env, {"jh": 1, "jeton": "faux", "url": "https://a.fr/x", "texte": RAW}).status_code == 403
    monkeypatch.setattr(presse, "read", lambda: ("mon texte perso", ""))
    assert recu(env, {"mode": "presse"}).status_code == 400
    assert env.post("/recevoir", json={}, headers={"Origin": "https://pirate.example"}).status_code == 403
    assert recu(env, {"jh": 1, "url": "https://a.fr/x", "texte": RAW}).status_code == 403  # sans jeton
    assert env.get("/recevoir").status_code == 200
    with db.connect() as con:
        assert con.execute("SELECT COUNT(*) FROM offers").fetchone()[0] == 0


def test_nouveau_bouton_invalide_l_ancien(env):
    import re as _re
    k = _re.search(r'jeton:(?:&#34;|")([A-Za-z0-9_-]{20,})', env.get("/bouton").text)[1]
    post(env, "/bouton")
    assert recu(env, {"jh": 1, "jeton": k, "url": "https://a.fr/x", "texte": RAW}).status_code == 403


def test_cocher_une_competence_l_ajoute_au_profil(env, monkeypatch):
    """Demandé par la personne : ce qui manque à son profil s'y ajoute d'un clic, puis le dossier est refait."""
    oid = pipeline.add_offer(RAW, "test", "https://exemple.fr/offre-cocher")
    with db.connect() as con:
        detail = json.loads(con.execute("SELECT score_detail FROM offers WHERE id=?", (oid,)).fetchone()[0])
        avant = con.execute("SELECT score FROM offers WHERE id=?", (oid,)).fetchone()[0]
    manque = detail["manquantes"]
    assert manque, "l'annonce de test doit demander une compétence absente du profil"
    page = env.get(f"/offres/{oid}").text
    assert 'name="terme"' in page and "Ajouter à mon profil" in page
    csrf = re.search(r'name="csrf" value="([^"]+)"', page)[1]
    r = env.post(f"/offres/{oid}/competences", data={"csrf": csrf, "terme": [manque[0], "Inventé hors annonce"]})
    assert "Ajouté à votre profil" in unquote(str(r.url))
    with db.connect() as con:
        fait = con.execute("SELECT detail FROM facts WHERE label=?", (pipeline.CONFIRMED,)).fetchone()[0]
        apres = json.loads(con.execute("SELECT score_detail FROM offers WHERE id=?", (oid,)).fetchone()[0])
    assert fait == manque[0]  # seul un mot de l'annonce est accepté
    assert manque[0] not in apres["manquantes"] and manque[0] in apres["possedees"]
    assert env.post(f"/offres/{oid}/competences", data={"csrf": csrf}).url.path == f"/offres/{oid}"


def test_profil_change_dossiers_mis_a_jour_seuls(env, monkeypatch):
    """Demandé par la personne : après un ajout au profil, l'IA refait d'elle-même CV et lettre, sans bouton."""
    a = dossier(env)
    with db.connect() as con:
        oid = con.execute("SELECT offer_id FROM applications WHERE id=?", (a,)).fetchone()[0]
        assert con.execute("SELECT state FROM applications WHERE id=?", (a,)).fetchone()[0] == "a_valider"
        assert pipeline.stale(con, a) is None  # un dossier tout juste fait est à jour
        manque = json.loads(con.execute("SELECT score_detail FROM offers WHERE id=?", (oid,)).fetchone()[0])["manquantes"]
    refaits = []
    monkeypatch.setattr(pipeline, "restart", lambda app_id, cv_only=False, reason="": refaits.append((app_id, cv_only, reason)))
    assert pipeline.add_skills(oid, manque[:1]) == a
    assert refaits and refaits[0][0] == a and refaits[0][2] == "profil mis à jour"


def test_fait_du_cv_modifie_cv_refait_seul(env, monkeypatch):
    """Une compétence cochée sur une offre change « Autres compétences », présent dans tous les CV : le blocage avant envoi
    le voyait, la mise à jour automatique non, et tous les dossiers restaient bloqués."""
    a = dossier(env)
    with db.connect() as con:
        assert not pipeline.blockers(con, a) and pipeline.stale(con, a) is None
        cited = {i["fait"] for s in json.loads(db.latest_doc(con, a, "cv")["content"])["sections"] for i in s["items"]}
        fid = next(f["id"] for f in db.facts(con) if f["id"] in cited)
        con.execute("UPDATE facts SET detail = detail || ', Intune' WHERE id=?", (fid,))
        assert any("refaites le CV" in b for b in pipeline.blockers(con, a))
        assert pipeline.stale(con, a) == "cv"
    refaits = []
    monkeypatch.setattr(pipeline, "restart", lambda app_id, cv_only=False, reason="": refaits.append((app_id, cv_only, reason)))
    assert pipeline.refresh_stale() == [a] and refaits == [(a, True, "profil mis à jour")]
