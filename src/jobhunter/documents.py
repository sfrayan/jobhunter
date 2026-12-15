"""Choix des faits et rédaction par le LLM, rendu PDF et DOCX par le code."""
import json
import re
from pathlib import Path

import typst
from docx import Document
from pydantic import BaseModel, Field

from . import ats, llm, qc
from .atelier import say
from .text import STOP, facts_text, has, norm, skill_known, tech_terms

TPL = Path(__file__).parent / "templates"
SECTIONS = [("experience", "Expériences professionnelles", False), ("competence", "Compétences", True),
            ("projet", "Projets", False), ("certification", "Certifications", True),
            ("formation", "Formation", False), ("langue", "Langues", True)]


class Selection(BaseModel):
    competences: list[int]


class Paragraphe(BaseModel):
    texte: str
    faits: list[int] = Field(description="identifiants des faits qui justifient ce paragraphe")


class Lettre(BaseModel):
    paragraphes: list[Paragraphe]


MONTHS = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()


def period(start: str, end: str) -> str:
    """2026-03, 2026-06 -> « mars – juin 2026 »."""
    def show(d, year=True):
        y, _, m = d.partition("-")
        if not (m.isdigit() and 1 <= int(m) <= 12):
            return d
        return MONTHS[int(m) - 1] + (f" {y}" if year else "")
    if not start or not end or start == end:
        return show(start or end)
    same_year = len(start) == len(end) == 7 and start[:4] == end[:4]
    return f"{show(start, not same_year)} – {show(end)}"


def coordinates(ident: dict) -> list[str]:
    return [p for p in (ident["ville"], ident["telephone"], ident["email"], "Permis B" if ident["permis_b"] == "oui" else "") if p]


def contact(ident: dict) -> str:
    return " | ".join(coordinates(ident))


def offer_context(offer: dict) -> str:
    return " ".join((offer["intitule"], offer["entreprise"], offer["ville"], offer.get("secteur", "")))  # secteur : candidature spontanée


def check_context(offer: dict) -> str:
    """Ce que le contrôle laisse citer de l'offre : intitulé, entreprise, ville, et ses nombres (« support de niveau 1 »).

    Pas ses compétences : la lettre ne doit pas les prêter au candidat.
    """
    asked = " ".join(offer.get("competences", []) + offer.get("missions", []))
    return offer_context(offer) + " " + " ".join(dict.fromkeys(re.findall(r"\d+", asked)))


def learning_sentence(missing: list[str], most: int = 2) -> str:
    """Mots de l'annonce absents du profil, cités honnêtement : l'ATS les trouve, la lettre ne ment pas.

    Deux au plus : une liste de six lacunes en fin de lettre retient l'attention sur ce qui manque. Les noms d'outils passent
    d'abord (« Intune » : c'est ce que cherche un logiciel de tri), puis l'ordre de l'annonce."""
    missing = sorted(missing, key=lambda k: not tech_terms(k))[:most]
    if not missing:
        return ""
    names = missing[0] if len(missing) == 1 else ", ".join(missing[:-1]) + " et " + missing[-1]
    them = "je ne l'ai pas encore pratiqué" if len(missing) == 1 else "je ne les ai pas encore pratiqués"
    return f"Votre annonce cite aussi {names} : {them}, et je souhaite m'y former rapidement."


def drop_blocking(paras: list[dict], facts: list[dict], context: str) -> list[str]:
    """Dernier recours de l'IA : retire les phrases qui bloqueraient l'envoi, sans vider un paragraphe. Renvoie les phrases retirées."""
    by_id, gone = {f["id"]: f for f in facts}, []
    for p in paras:
        cited = facts if p.get("manuel") else [by_id[x] for x in p["faits"] if x in by_id]
        parts = re.split(r"(?<=[.!?])\s+", p["texte"].strip())
        bad = [s for s in parts if qc.check_text(s, cited, context)]
        if bad and len(bad) < len(parts):
            p["texte"] = " ".join(s for s in parts if s not in bad)
            gone += bad
    return gone


def _facts_block(facts: list[dict]) -> str:
    def when(f):
        if f["end"]:
            return f"(TERMINÉ, {f['start']} à {f['end']})"
        if f["start"] and f["kind"] in ("experience", "formation"):
            return f"(en cours depuis {f['start']})"
        return f"({f['start']})" if f["start"] else ""
    def added(f):
        return f" Compétences reconnues : {', '.join(a['term'] for a in f['ajouts'])}." if f.get("ajouts") else ""
    return "\n".join(f"[{f['id']}] {f['kind']} : {f['label']}. {' ; '.join(f['detail'].splitlines())} {when(f)}{added(f)}" for f in facts)


def cv_keys(offer: dict, facts: list[dict], extra: list[str] = ()) -> list[str]:
    """Compétences clés du CV : celles de l'annonce que le profil prouve, puis les mots qu'un vérificateur de CV a
    conseillés, s'ils sont au profil et pas déjà cités."""
    keys = [k["mot"] for k in ats.proven(offer, facts)[0]]
    profile = facts_text(facts)
    for w in extra:
        if skill_known(w, profile) and not ats.found(w, " | ".join(keys)):
            keys.append(w)
    return keys


def build_cv(offer: dict, facts: list[dict], ident: dict, extra: list[str] = ()) -> dict:
    """Le LLM ne fait qu'ordonner des identifiants ; tout le texte vient du profil, sauf deux reprises de l'annonce pour les ATS :
    l'intitulé du poste visé en titre, et ses compétences que le profil prouve, dans ses mots exacts."""
    skills = [f for f in facts if f["kind"] == "competence"]
    order: list[int] = []
    if len(skills) > 1:
        schema = Selection.model_json_schema()
        schema["properties"]["competences"] = {"type": "array", "items": {"type": "integer", "enum": [f["id"] for f in skills]}}
        order = llm.ask("Classe les identifiants des compétences du candidat, de la plus utile à la moins utile "
                        "pour cette offre.\nCompétences :\n" + _facts_block(skills) + "\nOffre :\n"
                        + llm.quote(json.dumps(offer, ensure_ascii=False)), Selection, schema,
                        agent="Stratège", doing="Classe vos compétences pour cette offre").competences
    rank = {i: n for n, i in enumerate(dict.fromkeys(order))}
    def asked(f):  # nombre de compétences demandées que cette rubrique couvre
        return sum(skill_known(c, f"{f['label']} {f['detail']}") for c in offer["competences"])
    skills.sort(key=lambda f: (-asked(f), rank.get(f["id"], 999), f["id"]))
    sections = []
    for kind, title, compact in SECTIONS:
        items = skills if kind == "competence" else [f for f in facts if f["kind"] == kind]
        if items:
            sections.append({"titre": title, "compact": compact, "items": [
                {"fait": f["id"], "label": f["label"], "detail": f["detail"],
                 "dates": period(f["start"], f["end"])} for f in items]})
    keys = cv_keys(offer, facts, extra)
    return {"nom": ident["nom"], "titre": clean_title(offer["intitule"]) or ident["titre"], "profil_titre": ident["titre"],
            "contact": contact(ident), "coordonnees": coordinates(ident), "cles": keys, "sections": sections}


def clean_title(title: str) -> str:
    """« Technicien Support Informatique H/F » -> « Technicien Support Informatique »."""
    title = re.sub(r"\((?:n?e|ne|euse|rice|trice)\)", "", title, flags=re.I)  # « Technicien(NE) » -> « Technicien »
    return " ".join(re.sub(r"[(\[]?\b[HF]\s*/\s*[HF](\s*/\s*X)?\b[)\]]?", " ", title, flags=re.I).split()).strip(" -–") or title


def of_title(title: str) -> str:
    """« de Technicien », « d'Administrateur »."""
    t = clean_title(title)
    return f"d'{t}" if norm(t)[:1] in tuple("aeiouy") else f"de {t}"


# Phrases creuses : elles prêtent au candidat un acquis qu'aucun fait n'énonce.
FLUFF = re.compile(r"\b(m'ont|m'a|m'ont egalement|m'a egalement) (permis|appris|donne|apporte|prepare|sensibilise)\w*|\benjeux\b|"
                   r"\bacquis une (solide|bonne|forte)|\bpour faciliter\b|\bcontextes? similaires?\b|\bsolides? (experience|competences?|bases?)\b")


# « Vous cherchez A, B et C. J'ai pratiqué ces missions » affirme A, B et C sans le dire.
BLANKET = re.compile(r"\bj'ai (?:\w+ ){1,3}(?:cela|ces (?:mêmes )?(?:missions|tâches|activités|fonctions|actions|aspects|besoins|sujets|rôles|demandes))\b|\bc'est (?:exactement )?le travail que j'ai (?:fait|effectué|réalisé)\b", re.I)


# Même raccourci, dit autrement : « Mon stage chez X correspond à ces besoins », « Ces actions couvrent vos missions ».
MATCHES = re.compile(r"\bMon stage ([^.]*?) (?:correspond|répond) à [^.]*\.")
COVERS = re.compile(r"\s*\bCes (?:tâches|actions|missions|activités) (?:correspondent|répondent|couvrent)\b[^.]*\.")


def plain(text: str) -> str:
    """Retire les phrases qui affirment d'un coup que tout le parcours répond à toute l'offre."""
    text = BLANKET.sub(lambda m: ("J" if m[0][0].isupper() or m[0][0] == "C" else "j") + "'ai tenu un poste proche", text)
    return COVERS.sub("", MATCHES.sub(r"J'ai tenu un poste proche pendant mon stage \1.", text)).strip()


ASPIRE = re.compile(r"\b(aimerais|souhaite|souhaiterais|voudrais)\b")


def repeats(texts: list[str]) -> list[str]:
    """Phrases qui redisent une phrase précédente : au moins la moitié des mots utiles, et quatre, en commun."""
    seen, out = [], []
    for s in (s for t in texts for s in re.split(r"(?<=[.!?])\s+", t)):
        words = {w[:5] for w in re.findall(r"[a-z0-9]{4,}", norm(s)) if w not in STOP}
        if any(len(words & old) >= max(4, min(len(words), len(old)) / 2) for old in seen):
            out.append(s)
        seen.append(words)
    return out


SPONTANEOUS_PLAN = (
    "Candidature spontanée : {entreprise} n'a publié aucune annonce. Tu ne sais d'elle que son nom, son secteur ({secteur}) "
    "et sa ville.\n"
    "Plan :\n"
    "1. Le candidat se présente en une phrase et dit qu'il cherche un poste de {metier} ; puis pourquoi il écrit à cette "
    "entreprise, en ne citant que son secteur et sa ville ; puis son expérience la plus proche et où elle a eu lieu.\n"
    "2. Cette expérience en détail : 4 ou 5 tâches tirées des faits, les plus proches des missions habituelles du métier, "
    "racontées en phrases complètes et variées.\n"
    "3. La formation et une certification utiles, en une ou deux phrases, puis une mission du métier que le candidat aimerait "
    "faire chez eux (« j'aimerais… »), et pourquoi elle prolonge ce qu'il a déjà fait.\n"
    "N'écris jamais « votre annonce », « votre offre », « le poste proposé », « vous recherchez » ni aucun besoin de "
    "l'entreprise : elle n'en a exprimé aucun. N'invente rien sur elle (taille, projets, valeurs, clients). "
    "Une expérience sans rapport avec le métier n'apparaît pas.\n")
# Phrases qui prêtent un besoin ou une annonce à une entreprise qui n'en a publié aucune.
NEED = re.compile(r"\b(votre (annonce|offre)|l'(annonce|offre)|(poste|offre) (que vous proposez|propose)|vous (recherchez|cherchez|"
                  r"recrutez)|vos besoins|(vous|votre entreprise) (avez|a) besoin)\b")


def invented_need(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", text) if NEED.search(norm(s))]


def weak_sentences(text: str, offer: dict, facts: list[dict]) -> list[str]:
    """Phrases creuses, et phrases où le candidat s'attribue une demande de l'offre absente de son profil."""
    profile = facts_text(facts)
    p = norm(profile)
    only_offer = {w for w in re.findall(r"[a-z0-9]{4,}", norm(" ".join(offer["competences"] + offer["missions"]))) if w not in STOP
                  and not re.search(rf"\b{re.escape(w.rstrip('s'))}", p)}
    out = []
    for s in re.split(r"(?<=[.!?])\s+", text):
        n = norm(s)
        about_job = re.search(r"\b(poste|votre|vos|vous|offre|souhaite|equipe)\b", n)
        first_person = re.search(r"\bj'|\b(je|mon|ma|mes)\b", n)
        if FLUFF.search(n) or first_person and not about_job and not ASPIRE.search(n) and any(has(w, n) for w in only_offer):
            out.append(s)
    return out


EXAMPLE_SPONTANEOUS = """Exemple de ton et de construction, pour une autre personne et un autre métier (n'en reprends aucun fait) :
« Je cherche un poste de vendeur en boulangerie et je vous écris car votre boulangerie, à Rennes, vend au comptoir, ce que j'ai déjà pratiqué. J'ai tenu un poste proche pendant mon stage à la boulangerie Morel, à Nantes.

J'y ai servi les clients, encaissé et tenu le cahier des commandes. J'ai aussi préparé les vitrines et suivi les stocks de farine et d'emballages. Chaque soir, je notais les invendus pour ajuster la production du lendemain.

J'ai suivi cette voie avec un CAP vente, obtenu à Nantes. J'aimerais aussi préparer les commandes des clients professionnels, dans la suite de ce que je faisais déjà. »
"""


# Un petit modèle imite mieux qu'il n'obéit. Métier volontairement éloigné : rien n'est recopiable.
EXAMPLE = """Exemple de ton et de construction, pour une autre personne et un autre métier (n'en reprends aucun fait) :
« Votre boulangerie cherche quelqu'un pour tenir la vente et préparer les commandes du matin. J'ai tenu un poste proche pendant mon stage à la boulangerie Morel, à Nantes.

J'y ai servi les clients, encaissé et tenu le cahier des commandes. J'ai aussi préparé les vitrines et suivi les stocks de farine et d'emballages. Chaque soir, je notais les invendus pour ajuster la production du lendemain.

J'ai suivi cette voie avec un CAP vente, obtenu à Nantes. Votre annonce parle d'animer des ateliers pour les enfants : j'aimerais participer à cette partie du poste, en plus de la vente. »
"""


def build_letter(offer: dict, facts: list[dict], ident: dict, brief: str = "", wish: str = "") -> list[dict]:
    """Premier jet : le Rédacteur écrit, le Contrôleur refuse jusqu'à 3 fois."""
    offer = {**offer, "intitule": clean_title(offer["intitule"])}
    schema = Lettre.model_json_schema()
    schema["$defs"]["Paragraphe"]["properties"]["faits"] = {
        "type": "array", "items": {"type": "integer", "enum": [f["id"] for f in facts]}}
    prompt = (
        "Rédige le corps d'une lettre de motivation en français, à la première personne : 3 paragraphes, "
        "160 à 240 mots au total, phrases courtes, ton simple et direct, sans superlatif.\n"
        + (EXAMPLE_SPONTANEOUS if offer.get("spontanee") else EXAMPLE)
        + (SPONTANEOUS_PLAN.format(metier=offer["metier"], secteur=offer.get("secteur") or "son secteur", entreprise=offer["entreprise"])
           if offer.get("spontanee") else
        "Plan :\n"
        "1. Ce que l'entreprise cherche, avec ses mots à elle, puis l'expérience du candidat la plus proche et où elle a eu lieu.\n"
        "2. Cette expérience en détail : 4 ou 5 tâches tirées des faits, les plus proches des missions de l'offre, "
        "racontées en phrases complètes et variées.\n"
        "3. La formation et une certification utiles, en une ou deux phrases, puis une mission précise de l'offre "
        "que le candidat aimerait faire, et pourquoi elle prolonge ce qu'il a déjà fait.\n"
        "N'attribue à l'entreprise que des besoins écrits dans l'offre. Une expérience sans rapport avec le poste n'apparaît pas.\n") +
        "Règles strictes :\n"
        "- n'affirme sur le candidat que ce qui est écrit dans ses faits, et liste leurs identifiants dans « faits » ;\n"
        "- si l'offre demande une compétence absente des faits, n'en parle pas ;\n"
        "- garde le sens exact des faits : ne relie pas un outil à une tâche si le fait ne le fait pas ;\n"
        "- pas de phrase creuse du type « cette expérience m'a permis de comprendre les enjeux » ;\n"
        "- cite dans « faits » uniquement ceux dont tu parles dans le paragraphe ;\n"
        "- ne calcule aucune durée et n'invente aucun chiffre, aucune technologie, aucun diplôme ;\n"
        "- n'écris jamais « je maîtrise », « expert », « parfaitement » ou « excellent » : dis « j'ai utilisé », « j'ai pratiqué » ;\n"
        "- un fait marqué TERMINÉ se raconte au passé, jamais comme une situation actuelle ;\n"
        "- pas de formule d'appel, ni de politesse finale, ni de signature : elles sont ajoutées ensuite ;\n"
        "- pas d'identifiant entre crochets dans le texte.\n"
        f"Faits du candidat :\n{_facts_block(facts)}\nOffre :\n"
        + llm.quote(json.dumps(offer, ensure_ascii=False)))
    degree = max((f for f in facts if f["kind"] == "formation"), key=lambda f: f["end"] or "9999", default=None)
    if degree:
        prompt += f"\nLe paragraphe 3 cite obligatoirement ce diplôme, le plus récent : {degree['label']} (fait {degree['id']})."
        if degree["end"]:
            prompt += (" Cette formation est finie : écris « j'ai suivi », « j'ai terminé » ou « ma formation m'a appris », "
                       "jamais « je suis en », « je poursuis » ni « je prépare ».")
    # Les logiciels de tri (ATS) cherchent les mots exacts de l'annonce : on donne ceux que le profil prouve.
    keys = [k["mot"] for k in ats.proven(offer, facts)[0]][:6]
    want = min(3, len(keys))
    if keys:
        prompt += ("\nMots de l'annonce à reprendre tels quels, dans une phrase naturelle (le profil les prouve) : "
                   + " ; ".join(f"« {k} »" for k in keys) + f". Places-en au moins {want}.")
    if brief:
        prompt += "\nConsigne du Stratège, à suivre :\n" + brief
    if wish:
        prompt += "\nDemande de la personne, à respecter sans rien inventer :\n" + wish
    best, feedback = None, ""
    for _ in range(3):
        paras = [p.model_dump() for p in llm.ask(
            prompt + feedback, Lettre, schema, 0.4, agent="Rédacteur",
            doing="Corrige sa lettre" if feedback else "Écrit la lettre").paragraphes if p.texte.strip()]
        for p in paras:
            p["texte"] = plain(p["texte"])
        errors = qc.check_letter(paras, facts, check_context(offer))
        errors += [f"Phrase à supprimer ou à remplacer par un fait précis : « {s} »" for p in paras
                   for s in weak_sentences(p["texte"], offer, facts)]
        if (size := sum(len(p["texte"].split()) for p in paras)) < 120:
            errors.append(f"La lettre ne fait que {size} mots : raconte d'autres tâches tirées des faits, une phrase chacune.")
        errors += [f"Phrase qui répète une phrase précédente, à remplacer par un autre fait : « {s} »" for s in repeats([p["texte"] for p in paras])]
        if paras and not ASPIRE.search(norm(paras[-1]["texte"])):
            errors.append("La fin ne dit pas quelle mission de l'offre vous aimeriez faire (« j'aimerais… »).")
        if keys and (gap := [k for k in keys if not ats.found(k, " ".join(p["texte"] for p in paras))]) and len(keys) - len(gap) < want:
            errors.append("Il manque les mots exacts de l'annonce : reprends-en au moins " + str(want) + " parmi "
                          + ", ".join(f"« {k} »" for k in gap) + ".")
        if degree and not any(degree["id"] in p["faits"] for p in paras):
            errors.append(f"Le diplôme « {degree['label']} » n'est pas cité.")
        errors += ["Un paragraphe ne cite aucun fait." for p in paras if not p["faits"]]
        if offer.get("spontanee") and paras and not ats.found(offer["metier"], paras[0]["texte"]):
            errors.append(f"Le premier paragraphe doit dire le poste cherché : « un poste de {offer['metier']} ».")
        if offer.get("spontanee"):
            errors += [f"Candidature spontanée, l'entreprise n'a publié aucune annonce ni exprimé aucun besoin : supprime « {s} »"
                       for s in invented_need(" ".join(p["texte"] for p in paras))]
        say("Contrôleur", "\n\n".join(p["texte"] for p in paras), "Rédacteur")
        if errors:
            say("Rédacteur", "Refusé par les règles :\n" + "\n".join(errors), "Contrôleur")
        else:
            say("Relecteur", "Les règles fixes sont respectées. À comparer au profil, phrase par phrase.", "Contrôleur")
        if best is None or len(errors) < len(best[1]):
            best = (paras, errors)
        if not errors:
            break
        feedback = "\nTa version précédente a été refusée, corrige ces points :\n- " + "\n- ".join(errors)
    words = sum(len(p["texte"].split()) for p in best[0])
    for p in best[0]:  # ce qui résiste aux relectures est retiré, sans vider un paragraphe ni trop raccourcir la lettre
        for s in weak_sentences(p["texte"], offer, facts):
            if p is best[0][-1] and ASPIRE.search(norm(s)):
                continue  # le souhait final est exigé : il reste, même faible
            rest = " ".join(p["texte"].replace(s, "").split())
            if rest and words - len(s.split()) >= 100:
                p["texte"], words = rest, words - len(s.split())
    return best[0]


def build_email(offer: dict, ident: dict) -> dict:
    """Aucun LLM ici : l'e-mail d'accompagnement est un modèle fixe."""
    title = clean_title(offer["intitule"])
    company = f" au sein de {offer['entreprise']}" if offer["entreprise"] else ""
    if offer.get("spontanee"):
        return {"objet": f"Candidature spontanée : {offer['metier']} - {ident['nom']}",
                "corps": f"Madame, Monsieur,\n\nJe vous adresse ma candidature spontanée pour un poste de {offer['metier']}{company}. "
                         "Vous trouverez ci-joint mon CV et ma lettre de motivation.\n\n"
                         "Je reste à votre disposition pour un entretien.\n\nCordialement,\n"
                         + "\n".join(x for x in (ident["nom"], ident["telephone"], ident["email"]) if x)}
    return {"objet": f"Candidature : {title} - {ident['nom']}",
            "corps": f"Madame, Monsieur,\n\nJe vous adresse ma candidature pour le poste « {title} »{company}. "
                     "Vous trouverez ci-joint mon CV et ma lettre de motivation.\n\n"
                     "Je reste à votre disposition pour un entretien.\n\nCordialement,\n"
                     + "\n".join(x for x in (ident["nom"], ident["telephone"], ident["email"]) if x)}


def day(iso: str) -> str:
    """2026-12-14T… -> « 14 décembre »."""
    return f"{int(iso[8:10])}{'er' if iso[8:10] == '01' else ''} {MONTHS[int(iso[5:7]) - 1]}"


def build_followup(offer: dict, ident: dict, sent: str) -> dict:
    """Relance : un modèle fixe, rien à inventer."""
    title = clean_title(offer["intitule"])
    company = " au sein de " + offer["entreprise"] if offer["entreprise"] else ""
    return {"objet": f"Suivi de ma candidature : {title} - {ident['nom']}",
            "corps": f"Madame, Monsieur,\n\nJe vous ai adressé le {day(sent)} ma candidature au poste {of_title(offer['intitule'])}{company}. "
                     "Ce poste m'intéresse toujours : pouvez-vous me dire où en est le recrutement ?\n\n"
                     "Je reste disponible pour un entretien, sur place ou à distance.\n\nCordialement,\n"
                     + "\n".join(x for x in (ident["nom"], ident["telephone"], ident["email"]) if x)}


def letter_data(paras: list[dict], offer: dict, ident: dict) -> dict:
    return {"nom": ident["nom"], "contact": contact(ident), "entreprise": offer["entreprise"],
            "objet": f"candidature spontanée, poste {of_title(offer['metier'])}" if offer.get("spontanee")
            else f"candidature au poste {of_title(offer['intitule'])}", "paragraphes": [p["texte"] for p in paras]}


def render_pdf(kind: str, data: dict) -> bytes:
    return typst.compile(TPL / f"{kind}.typ", sys_inputs={"data": json.dumps(data, ensure_ascii=False)})


def render_docx(kind: str, data: dict, path: Path) -> None:
    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    if kind == "cv":
        doc.add_heading(data["nom"], 0)
        doc.add_paragraph(data["titre"])
        doc.add_paragraph(data["contact"])
        if data.get("cles"):
            doc.add_heading("Compétences clés pour ce poste", 1)
            doc.add_paragraph(" | ".join(data["cles"]))
        for s in data["sections"]:
            doc.add_heading(s["titre"], 1)
            for i in s["items"]:
                p = doc.add_paragraph(style="List Bullet" if s["compact"] else None)
                p.add_run(i["label"]).bold = True
                p.add_run(f" ({i['dates']})" if i["dates"] else "")
                if s["compact"]:
                    p.add_run(f" : {i['detail']}" if i["detail"] else "")
                    continue
                for line in filter(None, map(str.strip, i["detail"].splitlines())):
                    doc.add_paragraph(line.removeprefix("- "), style="List Bullet" if line.startswith("- ") else None)
    else:
        for t in (data["nom"], data["contact"], f"Objet : {data['objet']}", "Madame, Monsieur,", *data["paragraphes"],
                  "Je reste à votre disposition pour un entretien.",
                  "Je vous prie d'agréer, Madame, Monsieur, l'expression de mes salutations distinguées.", data["nom"]):
            doc.add_paragraph(t)
    doc.save(path)
