"""Rapport d'un vérificateur de CV collé par la personne : l'IA applique ce que le profil permet, rien d'autre."""
import json

from test_parcours import dossier, env, post  # noqa: F401

from jobhunter import db, llm, pipeline

RAPPORT = """Score ATS : 62/100. Bravo pour votre CV !
Mots-clés manquants : GLPI, Kubernetes, Windows 11.
Votre lettre de motivation devrait citer le nom de l'entreprise dès la première phrase.
Ajoutez des résultats chiffrés à vos expériences.
Ajoutez une photo professionnelle et utilisez des couleurs.
Essayez Fitly Premium !"""


def test_rapport_applique_sans_inventer(env, monkeypatch):
    a = dossier(env)
    ask = llm.ask

    def fake(prompt, schema, *x, **k):
        if schema is pipeline.Tri:
            assert "<DONNEES>" in prompt and "Kubernetes" in prompt
            return schema(conseils=[
                {"conseil": "Ajouter les mots-clés manquants", "categorie": "mot_cle", "mots": ["GLPI", "Kubernetes", "Windows 11"]},
                {"conseil": "Citer le nom de l'entreprise dès la première phrase", "categorie": "lettre", "mots": []},
                {"conseil": "Ajouter des résultats chiffrés aux expériences", "categorie": "profil", "mots": []},
                {"conseil": "Ajouter une photo et des couleurs", "categorie": "mise_en_page", "mots": []}])
        return ask(prompt, schema, *x, **k)
    monkeypatch.setattr("jobhunter.llm.ask", fake)
    with db.connect() as con:
        before = {k: db.latest_doc(con, a, k)["version"] for k in ("cv", "lettre")}
        facts_before = con.execute("SELECT count(*) FROM facts").fetchone()[0]
    r = post(env, f"/dossiers/{a}/rapport", rapport=RAPPORT)
    assert r.status_code == 200
    with db.connect() as con:
        cv = db.latest_doc(con, a, "cv")
        letter = db.latest_doc(con, a, "lettre")
        assert cv["version"] == before["cv"] + 1 and letter["version"] == before["lettre"] + 1
        assert "GLPI" in json.loads(cv["content"])["cles"]  # prouvé par l'expérience Testeo
        assert "Kubernetes" not in json.loads(cv["content"])["cles"]  # absent du profil : jamais ajouté
        assert con.execute("SELECT count(*) FROM facts").fetchone()[0] == facts_before  # le profil ne bouge pas
        assert pipeline.stale(con, a) is None  # le mot gardé ne relance pas le dossier en boucle
        assert not [b for b in pipeline.blockers(con, a) if "refaites le CV" in b]  # ni ne bloque l'envoi
        assert con.execute("SELECT state FROM applications WHERE id=?", (a,)).fetchone()[0] == "a_valider"
    page = env.get(f"/dossiers/{a}").text
    assert "Ajouté aux compétences clés du CV" in page and "Absent de votre profil" in page and "Kubernetes" in page
    assert "Citer le nom de l&#39;entreprise" in page and "résultats chiffrés" in page and "pas de photo" in page
    # un nouveau CV (profil modifié, etc.) garde le mot conseillé
    with db.connect() as con:
        db.set_state(con, a, "preparation", "systeme")
    pipeline.prepare(a, "test", cv_only=True)
    with db.connect() as con:
        assert "GLPI" in json.loads(db.latest_doc(con, a, "cv")["content"])["cles"]


def test_rapport_vide_refuse(env):
    a = dossier(env)
    r = post(env, f"/dossiers/{a}/rapport", rapport="court")
    assert "Collez le rapport" in str(r.url) or "Collez le rapport" in r.text
