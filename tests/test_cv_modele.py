"""Le CV à deux colonnes doit rester lisible par les logiciels de tri : le texte extrait garde l'ordre du CV."""
import io

import pypdf

from jobhunter import documents

DATA = {
    "nom": "Camille Test", "titre": "Technicien support", "contact": "Paris | 06 00 00 00 00",
    "coordonnees": ["Paris", "06 00 00 00 00", "Permis B"], "cles": ["GLPI", "Active Directory"],
    "sections": [
        {"titre": "Expériences professionnelles", "compact": False, "items": [
            {"label": "Technicien helpdesk", "detail": "Alpha, Paris\n- Gestion des tickets GLPI", "dates": "mars – juin 2026"},
            {"label": "Préparateur informatique", "detail": "Beta, Lyon\n- Masterisation de postes", "dates": "juin 2023"}]},
        {"titre": "Compétences", "compact": True, "items": [
            {"label": "Systèmes", "detail": "Windows, Active Directory", "dates": ""}]},
        {"titre": "Formation", "compact": False, "items": [
            {"label": "BUT Réseaux", "detail": "Université Paris", "dates": "2023 – 2026"}]},
    ],
}


def test_cv_texte_dans_l_ordre_et_sans_photo():
    pdf = pypdf.PdfReader(io.BytesIO(documents.render_pdf("cv", DATA)))
    text = " ".join(p.extract_text() for p in pdf.pages)
    order = ["CAMILLE TEST", "Technicien support", "Permis B", "COMPÉTENCES", "Windows, Active Directory",
             "Compétences clés pour ce poste : GLPI, Active Directory",
             "EXPÉRIENCES PROFESSIONNELLES", "TECHNICIEN HELPDESK", "mars – juin 2026", "Alpha, Paris",
             "PRÉPARATEUR INFORMATIQUE", "juin 2023", "Beta, Lyon", "FORMATION", "BUT RÉSEAUX", "2023 – 2026"]
    at = [text.find(w) for w in order]
    assert -1 not in at, [w for w, i in zip(order, at) if i == -1]
    assert at == sorted(at), "chaque date doit suivre son emploi, dans l'ordre du CV"
    assert not any(p.images for p in pdf.pages)  # pas de photo


def test_cv_ancien_sans_coordonnees_separees():
    old = {k: v for k, v in DATA.items() if k != "coordonnees"}
    text = pypdf.PdfReader(io.BytesIO(documents.render_pdf("cv", old))).pages[0].extract_text()
    assert "06 00 00 00 00" in text and " | " not in text
