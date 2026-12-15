"""Contrôle qualité déterministe : rien n'est affirmé qui ne vienne d'un fait du profil."""
import re

from .text import facts_text, has, norm, tech_terms

WORDS = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "dix": 10}
DURATION = re.compile(r"\b(\d+|" + "|".join(WORDS) + r")\s+(ans?|annees?|mois)\b")
# Mots qui gonflent un niveau : admis seulement si le profil les emploie lui-même.
INFLATED = re.compile(r"\b(maitris\w+|expert\w*|parfait\w*|excellent\w*|confirmee?s?|approfondi\w*)\b")
CURRENT = re.compile(r"\bactuellement\b|\ben (derniere|premiere|deuxieme|troisieme) annee\b|\bje (prepare|suis en|poursuis)\b|\b(est|sont) en cours\b")
GRAMMAR = re.compile(r"\bje \w{2,}ez\b|\bce poste attire\b|\bj'ai \w+er\b")
# Conditionnel à la 1re personne : « j'administrerais » pour un fait passé. Admis pour un souhait (« j'aimerais », « je
# serais ravi ») et dans une phrase qui parle du poste à venir (« chez vous, je participerais volontiers »).
# Lu avec les accents : « je gérais » (imparfait, juste) n'est pas « je gérerais ». Verbes en -er (« -erais » sans accent) et
# quelques irréguliers ; « je tirais », « je rentrais » sont des imparfaits et ne sont pas visés.
CONDITIONAL = re.compile(r"\b(?:j'|je )(\w+erais|ferais|prendrais|mettrais|saurais|devrais|irais)\b")
WISHES = {"aimerais", "souhaiterais", "serais", "apprécierais", "désirerais", "adorerais"}
FUTURE = re.compile(r"\b(aimerais|souhaiterais|voudrais|volontiers|chez vous|votre|vos|si)\b")
# « … : je ne l'ai pas encore pratiqué » : la phrase cite un mot de l'annonce sans l'attribuer au candidat.
LEARN = re.compile(r"\bpas encore pratique")
PLACEHOLDER = re.compile(r"\[[^\]]*\]|\{[^}]*\}|\bXX+\b|lorem ipsum", re.I)


def _durations(text: str) -> set[tuple[int, str]]:
    return {(WORDS.get(a) or int(a), "mois" if b == "mois" else "an") for a, b in DURATION.findall(norm(text))}


def check_text(text: str, facts: list[dict], context: str = "") -> list[str]:
    """Erreurs bloquantes. `context` = intitulé, entreprise, ville : valeurs citables, pas des compétences."""
    errors, source = [], facts_text(facts)
    claimed = " ".join(s for s in re.split(r"(?<=[.!?])\s+", text) if not LEARN.search(norm(s)))
    for t in sorted(tech_terms(claimed) - tech_terms(source) - tech_terms(context)):
        errors.append(f"« {t} » est cité mais ne figure pas dans votre profil.")
    for n, unit in sorted(_durations(text) - _durations(source)):
        errors.append(f"La durée « {n} {unit}{'s' if n > 1 and unit == 'an' else ''} » ne correspond à aucun fait du profil.")
    allowed = set(re.findall(r"\d+", source + " " + context)) | {str(n) for n, _ in _durations(text)}
    for num in dict.fromkeys(re.findall(r"\d+", claimed)):
        if num not in allowed:
            errors.append(f"Le nombre « {num} » n'apparaît ni dans votre profil ni dans l'intitulé de l'offre.")
    n_text = norm(text)
    for word in ("certifie", "certifiee", "diplome de", "diplomee de", "titulaire"):
        if has(word, n_text) and not any(f["kind"] in ("certification", "formation") for f in facts):
            errors.append("Un diplôme ou une certification est affirmé alors que le profil n'en contient pas.")
            break
    for word in dict.fromkeys(INFLATED.findall(n_text)):
        if not has(word, norm(source + " " + context)):
            errors.append(f"« {word} » exagère : votre profil n'emploie pas ce mot.")
    ongoing = any(f["kind"] in ("experience", "formation") and f["start"] and not f["end"] for f in facts)
    if not ongoing and (m := CURRENT.search(n_text)):
        errors.append(f"« {m[0]} » présente une situation comme actuelle alors que vos expériences et formations sont terminées : "
                      "à dire au passé, par exemple « j'ai suivi ».")
    if m := GRAMMAR.search(n_text):
        errors.append(f"Faute de français : « {m[0]} ».")
    for s in re.split(r"(?<=[.!?])\s+", text.lower().replace("’", "'")):
        if not FUTURE.search(norm(s)) and (m := next((m for m in CONDITIONAL.finditer(s) if m[1] not in WISHES), None)):
            errors.append(f"Temps faux : « {m[0]} » raconte un fait au conditionnel. Écrivez-le au passé composé (« j'ai… »).")
            break
    if PLACEHOLDER.search(text):
        errors.append("Il reste un champ à compléter entre crochets ou un texte de remplissage.")
    return errors


def check_letter(paragraphs: list[dict], facts: list[dict], context: str = "") -> list[str]:
    by_id = {f["id"]: f for f in facts}
    errors = []
    for i, p in enumerate(paragraphs, 1):
        bad = [x for x in p["faits"] if x not in by_id]
        if bad:
            errors.append(f"Paragraphe {i} : fait inconnu {bad}.")
        # Un outil d'un autre fait du profil (GLPI du stage, cité dans le paragraphe de la formation) est vrai :
        # on rattache ce fait au paragraphe au lieu de dire qu'il manque au profil.
        for t in tech_terms(p["texte"]) - tech_terms(facts_text([by_id[x] for x in p["faits"] if x in by_id])):
            if owner := next((f for f in facts if t in tech_terms(facts_text([f]))), None):
                p["faits"] = [*p["faits"], owner["id"]]
        cited = [by_id[x] for x in p["faits"] if x in by_id]
        # Un paragraphe rédigé à la main peut s'appuyer sur tout le profil.
        errors += [f"Paragraphe {i} : {e}" for e in check_text(p["texte"], facts if p.get("manuel") else cited, context)]
    words = len(" ".join(p["texte"] for p in paragraphs).split())
    if not 80 <= words <= 450:
        errors.append(f"La lettre fait {words} mots (attendu : 80 à 450).")
    return errors
