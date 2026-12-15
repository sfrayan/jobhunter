"""Mots-clés des annonces et lecture par un ATS (logiciel de tri des candidatures). Aucune IA ici.

Un ATS compare surtout des mots : « Gestion de parc informatique » dans l'annonce ne retrouve pas toujours
« Inventaire et suivi du parc » dans le CV. On reprend donc les mots exacts de l'annonce, mais seulement
quand un fait du profil prouve la compétence. Ce que le profil ne prouve pas n'est jamais ajouté : il est
seulement montré à la personne, qui peut compléter son profil si c'est vrai.
"""
import re
from pathlib import Path

from pypdf import PdfReader

from .text import STOP, facts_text, has, norm, skill_known


def proven(offer: dict, facts: list[dict]) -> tuple[list[dict], list[str]]:
    """Compétences de l'annonce, dans ses mots : celles qu'un élément du profil prouve à lui seul (avec cet élément), et les autres.

    Une parenthèse propre à l'entreprise (« Support utilisateur (Digital Bar) ») n'est gardée que si le même élément la prouve :
    sinon le CV dirait que la personne a travaillé dans ce service.
    """
    ok, missing = [], []
    for k in dict.fromkeys(" ".join(c.split()) for c in offer["competences"] if c.strip()):
        core = " ".join(re.sub(r"\([^)]*\)", " ", k).split()) or k
        proof = next((f for f in facts if skill_known(core, facts_text([f]))), None)
        if not proof:
            missing.append(k)
            continue
        inner = " ".join(re.findall(r"\(([^)]*)\)", k))
        source = norm(facts_text([proof]))  # mots exacts : un synonyme ne prouve pas le nom d'un service de l'entreprise
        kept = k if not inner or all(has(w, source) for w in words(inner)) else core
        ok.append({"mot": kept, "preuve": proof["label"]})
    return ok, missing


def words(keyword: str) -> list[str]:
    """Mots porteurs d'un mot-clé, hors parenthèses : « Gestion des assets (IMAC) » -> gestion, assets."""
    base = re.sub(r"\([^)]*\)", " ", norm(keyword))
    return [w for w in re.findall(r"[a-z0-9+#]+", base) if w not in STOP and len(w) > 1]


def found(keyword: str, text: str) -> bool:
    """Le mot-clé tel qu'un ATS le cherche : l'expression entière, ou tous ses mots porteurs."""
    n = norm(text)
    if has(norm(keyword), n):
        return True
    w = words(keyword)
    return bool(w) and all(has(x, n) for x in w)


def pdf_text(path: Path) -> str:
    """Le texte qu'un ATS extrait du PDF : c'est lui qu'on contrôle, pas nos données."""
    try:
        return "\n".join(p.extract_text() or "" for p in PdfReader(path).pages)
    except Exception:
        return ""


HEADINGS = ("Expériences professionnelles", "Compétences", "Formation")


def layout(text: str, ident: dict, pages: int) -> list[str]:
    """Problèmes de lecture du CV par un ATS. Liste vide : le fichier se lit bien."""
    n = norm(text)
    if len(n) < 200:
        return ["Le texte du PDF ne se lit pas : un ATS n'y trouverait rien."]
    issues = [f"{label} introuvable dans le texte du PDF." for label, value in
              (("Votre nom", ident["nom"]), ("Votre e-mail", ident["email"]), ("Votre téléphone", ident["telephone"]))
              if value and norm(value).replace(" ", "") not in n.replace(" ", "")]
    issues += [f"Rubrique « {h} » absente : les ATS cherchent ce titre." for h in HEADINGS if norm(h) not in n]
    if pages > 2:
        issues.append(f"Le CV fait {pages} pages : deux au plus.")
    return issues


def report(offer: dict, facts: list[dict], ident: dict, cv_pdf: Path, letter_pdf: Path, pages: int) -> dict:
    """Ce que le dossier affiche : lecture du CV, mots-clés prouvés présents ou non, mots absents du profil."""
    ok, missing = proven(offer, facts)
    cv, letter = pdf_text(cv_pdf), pdf_text(letter_pdf)
    title = re.sub(r"\s*\b[hf]\s*/\s*[hf]\b.*$", "", norm(offer["intitule"])).strip()
    keys = [{**k, "cv": found(k["mot"], cv), "lettre": found(k["mot"], letter)} for k in ok]
    absent = [{"mot": k, "cv": found(k, cv), "lettre": found(k, letter)} for k in missing]
    every = keys + absent
    return {"cles": keys, "absents": absent, "lecture": layout(cv, ident, pages),
            "titre": bool(title) and title in norm(cv), "intitule": offer["intitule"],
            "cv": sum(k["cv"] for k in keys), "lettre": sum(k["lettre"] for k in keys),
            "total": len(every), "presents": sum(k["cv"] or k["lettre"] for k in every)}
