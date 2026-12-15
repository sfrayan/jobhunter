"""Candidature spontanée à une entreprise de La Bonne Boîte : la fiche tient lieu d'annonce, rien n'est inventé sur l'entreprise."""
import json

from test_parcours import env, post  # noqa: F401

from jobhunter import db, documents, llm, recherche

SIRET = "12345678900011"


def add_company(siret=SIRET):
    with db.connect() as con:
        con.execute("INSERT INTO entreprises (siret,nom,secteur,ville,cp,effectif,potentiel,fort,rome,vu,created) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?)", (siret, "INFOGERANCE EXEMPLE", "Conseil en systèmes et logiciels informatiques",
                                                       "Nanterre", "92000", "20 à 49 salariés", 81.5, 1, "I1401", db.now(), db.now()))


def test_candidature_spontanee_dossier_complet(env, monkeypatch):
    prompts = []
    real = llm.ask

    def spy(prompt, schema, *a, **k):
        prompts.append(prompt)
        return real(prompt, schema, *a, **k)
    monkeypatch.setattr("jobhunter.llm.ask", spy)
    add_company()
    r = post(env, f"/entreprises/{SIRET}/candidature")
    assert "/dossiers/" in str(r.url)
    with db.connect() as con:
        app = con.execute("SELECT a.id, a.state, o.extracted, o.source, o.url FROM applications a JOIN offers o ON o.id=a.offer_id").fetchone()
        assert app["state"] == "a_valider" and app["source"] == "La Bonne Boîte"
        assert app["url"] == f"https://annuaire-entreprises.data.gouv.fr/etablissement/{SIRET}"
        x = json.loads(app["extracted"])
        assert x["spontanee"] and x["competences"] == [] and x["entreprise"] == "INFOGERANCE EXEMPLE"
        email = json.loads(db.latest_doc(con, app["id"], "email")["content"])
        assert email["objet"].startswith("Candidature spontanée : technicien de maintenance informatique")
        assert con.execute("SELECT statut FROM entreprises").fetchone()[0] == "a_contacter"
    letter = next(p for p in prompts if "lettre de motivation" in p)
    assert "Candidature spontanée : INFOGERANCE EXEMPLE n'a publié aucune annonce" in letter
    assert "Votre boulangerie cherche" not in letter  # l'exemple « annonce » n'est pas montré
    assert documents.letter_data([], x, db_ident())["objet"] == \
        "candidature spontanée, poste de technicien de maintenance informatique"
    monkeypatch.setattr(recherche, "keys", lambda: {"francetravail": {"id": "PAR_x", "cle": "y"}})
    page = env.get("/entreprises").text
    assert f'href="/dossiers/{app["id"]}"' in page and "Dossier préparé" in page
    assert post(env, f"/entreprises/{SIRET}/candidature").url == r.url  # pas de second dossier


def test_lettre_spontanee_refuse_un_besoin_invente(env, monkeypatch):
    """« Votre annonce », « vous recherchez » : l'entreprise n'a rien publié, le Rédacteur doit réécrire."""
    seen = []
    bad = "Votre annonce m'intéresse. Vous recherchez un technicien support. J'ai fait du support utilisateurs chez Testeo."

    def fake(prompt, schema, *a, **k):
        seen.append(prompt)
        return schema(paragraphes=[{"texte": bad, "faits": [1]}])
    monkeypatch.setattr("jobhunter.llm.ask", fake)
    offer = {"intitule": "Candidature spontanée : technicien de maintenance informatique", "entreprise": "X", "ville": "Nanterre",
             "competences": [], "missions": ["Assister et dépanner les utilisateurs"], "spontanee": True,
             "secteur": "Conseil", "metier": "technicien de maintenance informatique"}
    with db.connect() as con:
        facts = db.facts(con)
    documents.build_letter(offer, facts, db_ident(), "")
    assert len(seen) >= 2 and "supprime « Votre annonce m'intéresse. »" in seen[1] and "Vous recherchez un technicien support." in seen[1]


def db_ident():
    with db.connect() as con:
        return db.identity(con)


def test_titre_sans_feminin_entre_parentheses():
    assert documents.clean_title("Technicien(NE) Support / Helpdesk") == "Technicien Support / Helpdesk"
    assert documents.clean_title("Administrateur(rice) systèmes H/F") == "Administrateur systèmes"
