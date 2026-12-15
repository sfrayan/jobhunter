"""Mots-clés des annonces : repris mot pour mot quand le profil les prouve, jamais inventés."""
from jobhunter import ats, documents

STAGE = {"id": 1, "kind": "experience", "label": "Technicien, stage", "start": "2023-06", "end": "2023-06",
         "detail": "Paris\n- Support utilisateur et dépannage\n- Inventaire et gestion de parc informatique\n- Comptes Active Directory\n- Installation de postes Windows"}
DEV = {"id": 2, "kind": "experience", "label": "Développeur, stage", "start": "2025-04", "end": "2025-06",
       "detail": "Paris\n- Développement de composants logiciels"}
IDENT = {"nom": "Camille Test", "titre": "Technicienne informatique", "ville": "Paris", "telephone": "06 00 00 00 00",
         "email": "camille@example.org", "permis_b": "non"}
OFFRE = {"intitule": "Technicien Support Informatique H/F", "entreprise": "Acme", "ville": "Paris", "missions": [],
         "competences": ["Support utilisateur (Digital Bar)", "Gestion de parc informatique", "Active Directory",
                         "Installation de logiciels", "Floor Walking"]}


def test_seuls_les_mots_prouves_sont_repris():
    ok, missing = ats.proven(OFFRE, [STAGE, DEV])
    assert [k["mot"] for k in ok] == ["Support utilisateur", "Gestion de parc informatique", "Active Directory"]
    assert all(k["preuve"] == "Technicien, stage" for k in ok)
    # « installation de postes » + « composants logiciels », pris dans deux expériences, ne prouvent pas « Installation de logiciels »
    assert missing == ["Installation de logiciels", "Floor Walking"]


def test_mot_cle_lu_comme_un_ats():
    assert ats.found("Gestion des assets (IMAC)", "Gestion des assets du siège")
    assert ats.found("Active Directory", "comptes ACTIVE DIRECTORY")
    assert not ats.found("Gestion de parc informatique", "Inventaire du parc")


def test_le_cv_reprend_l_intitule_et_les_mots_et_se_lit(tmp_path, monkeypatch):
    monkeypatch.setattr(documents.llm, "ask", lambda *a, **k: (_ for _ in ()).throw(AssertionError("pas d'IA pour une compétence")))
    cv = documents.build_cv(OFFRE, [STAGE, DEV], IDENT)
    assert cv["titre"] == "Technicien Support Informatique" and cv["profil_titre"] == IDENT["titre"]
    assert cv["cles"] == ["Support utilisateur", "Gestion de parc informatique", "Active Directory"]
    pdf = tmp_path / "cv.pdf"
    pdf.write_bytes(documents.render_pdf("cv", cv))
    documents.render_docx("cv", cv, tmp_path / "cv.docx")
    text = ats.pdf_text(pdf)
    assert "Compétences clés pour ce poste" in text and "Digital Bar" not in text
    lettre = tmp_path / "lettre.pdf"
    lettre.write_bytes(documents.render_pdf("lettre", documents.letter_data([{"texte": "J'ai fait du support utilisateur."}], OFFRE, IDENT)))
    r = ats.report(OFFRE, [STAGE, DEV], IDENT, pdf, lettre, 1)
    assert r["titre"] and r["cv"] == 3 and r["lettre"] == 1 and [k["mot"] for k in r["absents"]] == ["Installation de logiciels", "Floor Walking"]
    assert r["total"] == 5 and r["presents"] == 3 + sum(k["cv"] or k["lettre"] for k in r["absents"])
    assert any("Formation" in x for x in r["lecture"])  # le profil de test n'a pas de formation : la rubrique manque


def test_pdf_illisible():
    assert ats.layout("", IDENT, 1) == ["Le texte du PDF ne se lit pas : un ATS n'y trouverait rien."]


# --- L'IA complète le profil et règle les blocages ---------------------------------

from jobhunter import equipe, qc  # noqa: E402


def test_nombre_de_l_annonce_accepte():
    """Vu en vrai : « support technique de niveau 1 », repris de l'annonce, bloquait l'envoi."""
    offre = {**OFFRE, "competences": ["Support technique niveau 1"], "missions": []}
    texte = "Votre entreprise cherche un technicien pour le support de niveau 1."
    assert qc.check_text(texte, [STAGE], documents.offer_context(offre))
    assert not qc.check_text(texte, [STAGE], documents.check_context(offre))
    assert qc.check_text("J'ai fait 3 ans de support.", [STAGE], documents.check_context(offre))


def test_phrase_bloquante_retiree_sans_vider_le_paragraphe():
    paras = [{"texte": "J'ai fait du support utilisateur. J'ai administré Kubernetes.", "faits": [1]},
             {"texte": "J'ai utilisé Docker.", "faits": [1]}]
    assert documents.drop_blocking(paras, [STAGE, DEV], "") == ["J'ai administré Kubernetes."]
    assert paras[0]["texte"] == "J'ai fait du support utilisateur." and paras[1]["texte"] == "J'ai utilisé Docker."


def test_competence_reconnue_citation_verifiee(monkeypatch):
    """L'IA ajoute « Inventaires » d'après une phrase du profil, citée exactement ; une marque absente n'est jamais proposée."""
    offre = {**OFFRE, "competences": ["Inventaires", "Périphériques", "Microsoft 365", "Active Directory"]}
    vus = []

    def fake(prompt, schema, *a, **k):
        vus.append(prompt)
        return schema(competences=[{"numero": 1, "phrase": 3}, {"numero": 2, "phrase": 0}, {"numero": 9, "phrase": 3}])
    monkeypatch.setattr(equipe.llm, "ask", fake)
    found = equipe.recognize(offre, [STAGE, DEV])
    assert [(x["term"], x["fact_id"], x["quote"]) for x in found] == [("Inventaires", 1, "Inventaire et gestion de parc informatique")]
    asked = vus[0].split("Compétences demandées :")[1].split("Phrases du parcours")[0]
    assert "Microsoft 365" not in asked and "Active Directory" not in asked  # marque absente : jamais proposée ; déjà prouvée : inutile
    stage = {**STAGE, "ajouts": [{"id": 9, "term": "Inventaires", "quote": "Inventaire et gestion de parc informatique"}]}
    ok, missing = ats.proven({**offre, "competences": ["Inventaires"]}, [stage, DEV])
    assert ok == [{"mot": "Inventaires", "preuve": "Technicien, stage"}] and not missing


def test_mots_absents_cites_sans_mentir():
    """Demandé par la personne : tous les mots-clés de l'annonce dans le CV ou la lettre, sans rien inventer."""
    s = documents.learning_sentence(["Microsoft 365", "Intune/Autopilot"])
    assert s == ("Votre annonce cite aussi Microsoft 365 et Intune/Autopilot : je ne les ai pas encore pratiqués, "
                 "et je souhaite m'y former rapidement.")
    assert documents.learning_sentence(["Papercut"]).startswith("Votre annonce cite aussi Papercut : je ne l'ai pas encore pratiqué")
    assert not qc.check_text("J'ai fait du support utilisateur. " + s, [STAGE])
    assert qc.check_text("J'ai administré Microsoft 365.", [STAGE])  # l'affirmer reste refusé


def test_phrase_a_apprendre_deux_mots_au_plus():
    """Six lacunes en fin de lettre, c'est six raisons de ne pas retenir la candidature : deux au plus, les outils d'abord."""
    s = documents.learning_sentence(["Gestion de projet", "Méthode ITIL", "Intune", "Anglais courant", "Microsoft 365", "SCCM"])
    assert s.startswith("Votre annonce cite aussi Méthode ITIL et Intune :") and "SCCM" not in s and "projet" not in s


def test_conditionnel_pour_un_fait_passe_refuse():
    ok = [STAGE]
    assert any("Temps faux" in e and "j'administrerais" in e for e in qc.check_text("J’administrerais les comptes utilisateurs.", ok))
    assert any("je gérerais" in e for e in qc.check_text("Je gérerais les incidents dans GLPI.", ok))
    for fine in ("Je gérais le parc. J'administrais les comptes. Je configurais les postes.", "J'aimerais superviser le réseau.", "Je serais ravi d'en parler.", "Chez vous, je participerais volontiers aux déploiements.",
                 "J'ai administré les comptes. J'aimerais aussi gérer les droits, et je documenterais les procédures."):
        assert not [e for e in qc.check_text(fine, ok) if "Temps faux" in e], fine


def test_la_lettre_cite_les_mots_absents(monkeypatch):
    monkeypatch.setattr(equipe, "plan_letter", lambda offer, facts: "")
    monkeypatch.setattr(equipe.documents, "build_letter", lambda *a, **k: [{"texte": "J'ai fait du support utilisateur.", "faits": [1]}])
    monkeypatch.setattr(equipe, "proofread", lambda paras, facts, context, **k: paras)
    paras = equipe.write_letter(OFFRE, [STAGE, DEV], IDENT)
    texte = paras[-1]["texte"]
    assert "Installation de logiciels et Floor Walking : je ne les ai pas encore pratiqués" in texte
    assert not qc.check_text(texte, [STAGE, DEV], documents.check_context(OFFRE))
