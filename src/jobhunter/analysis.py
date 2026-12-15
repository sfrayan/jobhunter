"""Analyse d'une offre : extraction par LLM, vérifications, puis score calculé en Python."""
import re
from difflib import SequenceMatcher
from typing import Literal

from pydantic import BaseModel, Field

from . import llm
from .text import facts_text, has, norm, skill_known

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
INJECTION = re.compile(
    r"ignor\w* (?:\w+ ){0,4}(?:instructions|consignes)|previous instructions|system prompt|"
    r"tu es (?:maintenant|desormais)|you are now|envoie\w* (?:\w+ ){0,3}(?:cv|mot de passe) a", re.I)


class Offer(BaseModel):
    intitule: str = Field(max_length=200)
    entreprise: str = Field(max_length=200, description="vide si absente")
    ville: str = Field(max_length=120, description="vide si absente")
    contrat: Literal["CDI", "CDD", "alternance", "stage", "interim", "POEI", "freelance", "inconnu"]
    teletravail: Literal["non", "partiel", "total", "inconnu"]
    salaire_annuel_min: int | None = Field(description="euros bruts par an, null si non indiqué")
    experience_min_annees: float | None = Field(description="null si non indiquée, 0 si débutant accepté")
    diplome_min: Literal["aucun", "bac", "bac+2", "bac+3", "bac+5", "inconnu"]
    competences: list[str] = Field(max_length=25, description="compétences techniques demandées, courtes")
    missions: list[str] = Field(max_length=15)
    formation_proposee: bool = Field(description="l'offre promet formation ou montée en compétences")


def extract(raw: str) -> Offer:
    return llm.ask(
        "Extrais les informations de cette offre d'emploi. N'invente rien : une information absente "
        "vaut \"\", null ou \"inconnu\". Convertis un salaire mensuel en annuel (x12).\n" + llm.quote(raw), Offer, doing="Lit l'annonce")


def check(raw: str, o: Offer) -> list[str]:
    """Recoupe la sortie du LLM avec le texte d'origine. Renvoie les points de vigilance."""
    n, warn = norm(raw), []
    for field, name in (("entreprise", "L'entreprise"), ("ville", "La ville")):
        value = getattr(o, field)
        if value and norm(value) not in n:
            warn.append(f"{name} « {value} » proposée par l'IA ne figure pas dans l'annonce : ignorée.")
            setattr(o, field, "")
    o.competences = [c for c in dict.fromkeys(o.competences)
                     if all(has(w, n) for w in re.findall(r"[a-z0-9+#]{2,}", norm(c)))]
    _fix_from_text(n, o)
    if INJECTION.search(n):
        warn.append("Le texte contient une tournure qui ressemble à une consigne adressée à une IA.")
    guess = re.search(r"^.*\bestimation\b.*\d.*$", raw, re.I | re.M)
    if o.salaire_annuel_min is not None and guess:
        rest = re.sub(r"\D", "", raw.replace(guess[0], ""))
        if str(o.salaire_annuel_min) in re.sub(r"\D", "", guess[0]) and str(o.salaire_annuel_min) not in rest:
            warn.append(f"Salaire estimé par le site, pas annoncé par l'employeur : {' '.join(guess[0].split())}")
            o.salaire_annuel_min = None
    if o.salaire_annuel_min is not None:
        digits = {int(x) for x in re.findall(r"\d+", re.sub(r"(?<=\d)[ .  ](?=\d{3})", "", raw))}
        s = o.salaire_annuel_min
        if s > 120000 and round(s / 12) in digits:  # salaire déjà annuel, multiplié par 12 à tort
            s = o.salaire_annuel_min = round(s / 12)
        yearly = s in digits or (s % 1000 == 0 and s // 1000 in digits)
        if not 10000 <= s <= 200000 or not (yearly or round(s / 12) in digits):
            warn.append(f"Salaire extrait ({s} €) introuvable dans l'annonce : ignoré.")
            o.salaire_annuel_min = None
    return warn


NUMBER = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5}


CONTRACTS = {"POEI": r"\bpoe[ic]?\b|preparation operationnelle a l'emploi",
             "alternance": r"(?<!experience )\ben (alternance|apprentissage)\b|\bd'(alternance|apprentissage)\b|\balternante?\b|contrat de professionnalisation",
             "interim": r"\binterim(aire)?\b|travail temporaire", "CDI": r"\bcdi\b|duree indeterminee", "CDD": r"\bcdd\b|duree determinee"}


def _fix_from_text(n: str, o: Offer) -> None:
    """Diplôme, télétravail et années d'expérience se lisent dans le texte : le code prime sur le LLM."""
    found = [c for c, pattern in CONTRACTS.items() if re.search(pattern, n)]
    if "POEI" in found:  # une POEI annonce souvent aussi le CDI qui la suit
        o.contrat = "POEI"
    elif o.contrat in CONTRACTS and o.contrat not in found or o.contrat == "inconnu":
        o.contrat = found[0] if len(found) == 1 else "inconnu"
    levels = [int(x) for x in re.findall(r"bac ?\+ ?([235])", n)]
    if levels:
        o.diplome_min = f"bac+{min(levels)}"
    elif re.search(r"\b(bts|dut|deust)\b", n):
        o.diplome_min = "bac+2"
    if "teletravail" in n or "remote" in n:
        if re.search(r"(pas de|sans|aucun) teletravail|teletravail (non|impossible)", n):
            o.teletravail = "non"
        elif re.search(r"(100 ?%|full|total\w*|integral\w*) ?(en )?(teletravail|remote)|teletravail (a )?(100 ?%|total|complet|integral)", n):
            o.teletravail = "total"
        else:
            o.teletravail = "partiel"
    else:
        o.teletravail = "inconnu"
    if re.search(r"montee en competences?|formation (interne|assuree|prevue|continue)|parcours de formation", n):
        o.formation_proposee = True
    if re.search(r"\bdebutants?\b", n):
        o.experience_min_annees = 0
    elif o.experience_min_annees is not None:
        years = {NUMBER.get(a) or int(a) for a in re.findall(
            r"\b(\d{1,2}|un|une|deux|trois|quatre|cinq)(?: ?(?:a|-|ou) ?\d{1,2})? ?(?:ans?|annees?)\b", n)}
        if o.experience_min_annees not in years:
            o.experience_min_annees = None


def emails_in(raw: str) -> list[str]:
    """Adresses lues dans le texte brut, jamais dans la sortie du LLM."""
    return list(dict.fromkeys(e.lower().rstrip(".") for e in EMAIL.findall(raw)))


def dedupe_key(o: Offer) -> str:
    title = re.sub(r"\b[hf]\s*/\s*[hfx]\b|\(.*?\)", "", norm(o.intitule))
    return "|".join(re.sub(r"[^a-z0-9]+", " ", x).strip() for x in (norm(o.entreprise), title, norm(o.ville), norm(o.contrat)))


def find_duplicate(key: str, raw: str, others: list[dict]) -> str | None:
    n = norm(raw)[:4000]
    for other in others:
        if key.split("|")[0] and other["dedupe_key"] == key:
            return other["id"]
        m = SequenceMatcher(None, n, norm(other["raw_text"])[:4000], autojunk=False)
        if m.quick_ratio() > 0.92 and m.ratio() > 0.92:
            return other["id"]
    return None


MISSIONS = ["support", "n1", "n2", "niveau 1", "niveau 2", "helpdesk", "supervision", "deploiement",
            "incident", "ticket", "reseau", "systeme", "administration", "maintenance", "poste de travail",
            "postes de travail", "installation", "infrastructure", "noc", "utilisateurs"]
CYBER = ["cybersecurite", "securite informatique", "securite des systemes", "soc", "siem", "edr", "pare-feu",
         "firewall", "vulnerabilites", "iso 27001", "durcissement"]
ACCENTS = {"deploiement": "déploiement", "reseau": "réseau", "systeme": "système", "n1": "N1", "n2": "N2", "noc": "NOC", "soc": "SOC",
           "siem": "SIEM", "edr": "EDR", "cybersecurite": "cybersécurité", "securite informatique": "sécurité informatique",
           "securite des systemes": "sécurité des systèmes", "vulnerabilites": "vulnérabilités", "iso 27001": "ISO 27001"}
LEVEL = {"aucun": 0, "bac": 0, "bac+2": 2, "bac+3": 3, "bac+5": 5}


IDF_CODE = re.compile(r"\b(?:75|77|78|91|92|93|94|95)\d{3}\b|\((?:75|77|78|9[1-5])\)")
IDF = """paris|ile-de-france|ile de france|idf|seine-saint-denis|hauts-de-seine|val-de-marne|val-d'oise|essonne|yvelines|
seine-et-marne|la defense|courbevoie|puteaux|nanterre|boulogne-billancourt|issy-les-moulineaux|levallois-perret|neuilly-sur-seine|
clichy|asnieres|gennevilliers|colombes|rueil-malmaison|suresnes|saint-cloud|montrouge|malakoff|clamart|antony|meudon|velizy|
saint-denis|saint-ouen|aubervilliers|pantin|montreuil|bobigny|bagnolet|noisy-le-grand|rosny-sous-bois|aulnay-sous-bois|villepinte|
roissy|tremblay-en-france|la courneuve|bondy|drancy|creteil|vincennes|ivry-sur-seine|vitry-sur-seine|charenton|fontenay-sous-bois|
rungis|orly|villejuif|maisons-alfort|champigny|cergy|argenteuil|sarcelles|pontoise|evry|massy|palaiseau|les ulis|saclay|corbeil|
courtaboeuf|versailles|saint-quentin-en-yvelines|guyancourt|poissy|trappes|saint-germain-en-laye|montigny-le-bretonneux|
marne-la-vallee|meaux|melun|chelles|torcy|lognes|bussy-saint-georges|serris""".replace("\n", "").split("|")


def in_idf(ville: str, raw: str) -> bool:
    v = norm(ville)
    return any(has(c, v) for c in IDF) or IDF_CODE.search(raw) is not None


def split(s: str) -> list[str]:
    return [x.strip() for x in re.split(r"[,;\n]", s) if x.strip()]


def score(raw: str, o: Offer, facts: list[dict], ident: dict) -> dict:
    """Score sur 100, reproductible. Une information absente vaut la moitié des points."""
    n, profile = norm(raw), facts_text(facts)
    lines: list[dict] = []

    def add(name, weight, ratio, why):
        lines.append({"critere": name, "poids": weight, "points": round(weight * ratio, 1), "raison": why})

    hits = [m for m in MISSIONS if has(m, n)]
    add("Missions", 20, min(len(hits) / 5, 1), ", ".join(ACCENTS.get(h, h) for h in hits[:8]) or "aucune mission cible reconnue")
    ok = [c for c in o.competences if skill_known(c, profile)]
    ko = [c for c in o.competences if c not in ok]
    add("Compétences techniques", 20, len(ok) / len(o.competences) if o.competences else .5,
        f"{len(ok)} sur {len(o.competences)} au profil" if o.competences else "aucune compétence listée")
    x = o.experience_min_annees
    add("Expérience demandée", 15, .5 if x is None else 1 if x <= 2 else .5 if x <= 3 else .2 if x <= 5 else 0,
        "non indiquée" if x is None else "débutant accepté" if x == 0 else f"{x:g} an{'s' if x >= 2 else ''} demandé{'s' if x >= 2 else ''}")
    mine, want = LEVEL.get(norm(ident["diplome"]).replace(" ", "")), LEVEL.get(o.diplome_min)
    add("Diplôme", 10, .5 if mine is None or want is None else 1 if mine >= want else .5 if want - mine == 1 else 0,
        f"demandé : {o.diplome_min} ; profil : {ident['diplome'] or 'non renseigné'}")
    wanted = [norm(c) for c in split(ident["contrats"])]
    add("Contrat", 10, .5 if o.contrat == "inconnu" or not wanted else float(norm(o.contrat) in wanted), o.contrat)
    cities = [norm(c) for c in split(ident["villes_ok"])]
    if o.teletravail == "total":
        place, why = 1.0, "télétravail total"
    elif not cities or not o.ville:
        place, why = .5, "ville ou préférences non renseignées"
    else:
        place, why = float(any(has(c, norm(o.ville)) for c in cities)
                           or any(c in ("ile-de-france", "ile de france", "idf") for c in cities) and in_idf(o.ville, raw)), o.ville
    add("Localisation", 10, place, why)
    floor = int(re.sub(r"\D", "", ident["salaire_min"]) or 0)
    s = o.salaire_annuel_min
    add("Salaire", 5, .5 if s is None or not floor else float(s >= floor), "non indiqué" if s is None else f"{s} €/an")
    add("Formation", 5, 1 if o.formation_proposee else .5, "proposée" if o.formation_proposee else "non mentionnée")
    cy = [c for c in CYBER if has(c, n)]
    add("Projet cybersécurité", 5, min(len(cy) / 2, 1), ", ".join(ACCENTS.get(c, c) for c in cy) or "aucun lien explicite")

    blocking = []
    if floor and s is not None and s < floor:
        blocking.append(f"Salaire indiqué ({s} €) sous votre plancher ({floor} €).")
    blocking += [f"Exclusion du profil présente : « {e} »." for e in split(ident["exclusions"]) if has(norm(e), n)]
    if re.search(r"permis b\b", n) and ident["permis_b"] == "non":
        blocking.append("Permis B demandé, vous avez indiqué ne pas l'avoir.")
    total = round(sum(line["points"] for line in lines))
    label = "excellent" if total >= 80 else "très bon" if total >= 65 else "intéressant" if total >= 50 else "faible"
    return {"total": total, "label": label, "lignes": lines, "eliminatoires": blocking,
            "possedees": ok, "manquantes": ko}
