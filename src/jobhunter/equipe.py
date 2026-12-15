"""L'équipe d'agents locaux : chacun a un rôle étroit, et le code vérifie ce que le modèle affirme.

Aucun agent n'a d'outil, d'accès au réseau ni de moyen d'envoyer quoi que ce soit : ils rendent du texte, le code décide.
"""
import json
import re
from typing import Literal

from pydantic import BaseModel, Field

from . import documents, llm, qc
from .atelier import say
from .text import CONCEPTS, STOP, concepts, facts_text, has, norm, skill_known, tech_terms

ME = re.compile(r"\bj'|\b(je|mon|ma|mes)\b")
# Envie, hypothèse ou aveu (« je commencerais par », « je n'ai pas encore ») : rien n'y est affirmé sur le parcours.
WISH = re.compile(r"\b(souhaite|disposition|\w+rais)\b|\bje n'ai (pas|jamais|aucune?)\b|\bje ne \w+ (pas|jamais)\b")
# « J'aimerais faire ceci, car cela prolonge mon expérience de cela » : l'envie cache une affirmation.
PROLONGS = re.compile(r"\bprolong\w+ (mon|ma|mes|ce que)\b")
# Mots qui ne portent aucune affirmation à eux seuls.
NEUTRAL = {w[:5] for w in """aussi egalement puis ainsi ensuite enfin alors lors pendant durant proche poste stage experience realise effectue assure
participe travaille pratique utilise tenu fait obtenu suivi suivre titulaire diplome formation entreprise equipe tache taches mission missions candidat
existant autre autres plusieurs different notamment surtout toujours cela cette celui celle dont comme leurs notre votre entre avant apres depuis
termine acheve complete premier premiere dernier derniere annee annees avoir etre quand parce niveau domaine cadre metier travail cours charge occupe connaissances connais principes acquis exerce fonction possede deja tant prolonge partie""".split()}
# Verbe et nom d'une même action, que leurs cinq premières lettres ne rapprochent pas.
FAMILIES = [{"redig", "redac"}, {"gere", "geren", "gerer", "gesti"}, {"concu", "conce"}]


# --- Lecteur : compétences de l'annonce déjà présentes dans le parcours, dites autrement ---------

class Reconnue(BaseModel):
    numero: int = Field(description="numéro de la compétence demandée")
    phrase: int = Field(description="numéro de la phrase du parcours qui la montre, 0 si aucune")


class Reconnues(BaseModel):
    competences: list[Reconnue]


def lines_of(facts: list[dict]) -> list[tuple[dict, str]]:
    """Chaque phrase du profil, avec son fait : l'intitulé, puis chaque ligne du détail."""
    out = []
    for f in facts:
        for line in [f["label"], *f["detail"].splitlines()]:
            if len(line := " ".join(line.strip().removeprefix("- ").split())) >= 8:
                out.append((f, line))
    return out


def recognize(offer: dict, facts: list[dict]) -> list[dict]:
    """Compétences demandées que le profil montre sous d'autres mots (« Inventaires » <- « Inventaire et suivi du parc »).

    Le modèle désigne une phrase du profil par son numéro : la citation est donc exacte par construction. Un outil, un logiciel
    ou une marque (Microsoft 365, VPN, Intune…) n'est jamais déduit : il doit déjà être écrit dans le profil.
    """
    profile = facts_text(facts)
    asked = [k for k in dict.fromkeys(" ".join(c.split()) for c in offer["competences"] if c.strip())
             if not skill_known(k, profile) and tech_terms(k) <= tech_terms(profile)]
    lines = lines_of(facts)
    if not asked or not lines:
        return []
    schema = Reconnues.model_json_schema()
    item = schema["$defs"]["Reconnue"]["properties"]
    item["numero"] = {"type": "integer", "enum": list(range(1, len(asked) + 1))}
    item["phrase"] = {"type": "integer", "enum": list(range(len(lines) + 1))}
    r = llm.ask(
        "Tu es le Lecteur. Pour chaque compétence demandée par l'offre, dis si une phrase du parcours du candidat la montre déjà, "
        "même avec d'autres mots, ou montre qu'il en a fait une partie évidente dans ses expériences ou ses études. Donne le numéro "
        "de cette phrase. Mets 0 si seul le domaine est proche : avoir fait du support ne prouve pas la gestion d'imprimantes, "
        "avoir fait du réseau ne prouve pas un logiciel précis.\n"
        "Compétences demandées :\n" + "\n".join(f"{i}. {k}" for i, k in enumerate(asked, 1))
        + "\nPhrases du parcours :\n" + "\n".join(f"{i}. {t} ({f['label']})" for i, (f, t) in enumerate(lines, 1)),
        Reconnues, schema, agent="Lecteur", doing="Cherche dans votre parcours les compétences de l'annonce")
    found, seen = [], set()
    for x in r.competences:
        if not 0 < x.numero <= len(asked) or not 0 < x.phrase <= len(lines) or x.numero in seen:
            continue
        seen.add(x.numero)
        f, quote = lines[x.phrase - 1]
        found.append({"term": asked[x.numero - 1], "fact_id": f["id"], "quote": quote, "label": f["label"]})
    return found


# --- Stratège ---------------------------------------------------------------

class Strategie(BaseModel):
    taches: list[int] = Field(description="numéros des tâches du candidat")
    missions: list[int] = Field(description="numéros des missions de l'offre")
    envie: int = Field(description="numéro de la mission que le candidat aimerait découvrir")


def closest_job(offer: dict, jobs: list[dict]) -> dict | None:
    """Expérience qui couvre le plus de demandes de l'offre. Comparaison par mots, sans IA."""
    asked = offer["competences"] + offer["missions"]
    ranked = sorted(((sum(skill_known(c, facts_text([f])) for c in asked), f) for f in jobs), key=lambda x: -x[0])
    return ranked[0][1] if ranked and ranked[0][0] and (len(ranked) == 1 or ranked[0][0] > ranked[1][0]) else None


def plan_letter(offer: dict, facts: list[dict]) -> str:
    """Choisit par numéros ce que la lettre doit citer : le Stratège ne peut donc rien inventer. Renvoie la consigne au Rédacteur."""
    jobs = [f for f in facts if f["kind"] == "experience"]
    best = closest_job(offer, jobs)
    if best and best["detail"].count("- ") >= 3:
        jobs = [best]
    tasks = [(f, line.strip()[2:]) for f in jobs
             for line in f["detail"].splitlines() if line.strip().startswith("- ")]
    missions = offer["missions"] or offer["competences"]
    if len(tasks) < 2 or len(missions) < 2:
        return ""
    schema = Strategie.model_json_schema()
    # Les missions à citer sont celles que le profil couvre déjà, l'envie porte sur une autre : le code le voit mieux que le modèle.
    known = [i for i, m in enumerate(missions, 1) if skill_known(m, facts_text(jobs))]
    new = [i for i in range(1, len(missions) + 1) if i not in known]
    if len(known) < 2:
        known = list(range(1, len(missions) + 1))

    def numbers(allowed, least, most):
        return {"type": "array", "items": {"type": "integer", "enum": allowed}, "minItems": min(least, len(allowed)), "maxItems": most}
    schema["properties"].update(taches=numbers(list(range(1, len(tasks) + 1)), 4, 5), missions=numbers(known, 2, 3),
                                envie={"type": "integer", "enum": new or known})
    s = llm.ask(
        "Tu es le Stratège. Prépare la lettre de motivation de ce candidat.\n"
        "- taches : les 4 ou 5 tâches déjà faites les plus proches de l'offre, de préférence dans une seule expérience ;\n"
        "- missions : les 3 missions de l'offre qui leur ressemblent le plus ;\n"
        "- envie : une autre mission de l'offre, que le candidat n'a pas encore faite et qui prolonge ces tâches.\n"
        "Tâches du candidat :\n" + "\n".join(f"{i}. {t} ({f['label']})" for i, (f, t) in enumerate(tasks, 1))
        + "\nOffre :\n" + llm.quote(documents.offer_context(offer) + "\nMissions :\n"
                                    + "\n".join(f"{i}. {m}" for i, m in enumerate(missions, 1))),
        Strategie, schema, agent="Stratège", doing="Choisit ce que la lettre doit citer")
    picked = [tasks[i - 1] for i in dict.fromkeys(s.taches) if 0 < i <= len(tasks)]
    wanted = [missions[i - 1] for i in dict.fromkeys(s.missions) if 0 < i <= len(missions)]
    if not picked or not wanted:
        return ""
    wish = missions[s.envie - 1] if 0 < s.envie <= len(missions) else wanted[-1]
    brief = ("À citer de l'annonce : " + " ; ".join(wanted) + ".\nÀ raconter du parcours : "
             + " ; ".join(f"{t} (fait {f['id']}, {f['label']})" for f, t in picked) + f".\nEnvie à exprimer : {wish}.")
    say("Rédacteur", brief, "Stratège")
    return brief


# --- Relecteur --------------------------------------------------------------

class Avis(BaseModel):
    phrase: int
    preuve: str
    ajouts: list[str]


class Relecture(BaseModel):
    avis: list[Avis]


class Correction(BaseModel):
    numero: int
    texte: str


class Corrections(BaseModel):
    phrases: list[Correction]


def claims(text: str) -> list[str]:
    """Phrases où le candidat affirme quelque chose sur lui-même."""
    return [s for s in re.split(r"(?<=[.!?])\s+|\s*\n\s*", text.strip()) if ME.search(norm(s)) and (PROLONGS.search(norm(s)) or not WISH.search(norm(s)))]


def keep_wish(sentence: str) -> str:
    """« Je souhaite faire A, car cela prolonge B » -> « Je souhaite faire A. » ; "" si la phrase n'a pas cette forme."""
    head = re.split(r",?\s+(?:car|parce que|puisque)\s", sentence, maxsplit=1)[0]
    return head + "." if head != sentence and WISH.search(norm(head)) and not PROLONGS.search(norm(head)) else ""


def unknown_words(extract: str, source: str) -> list[str]:
    """Mots porteurs de sens d'un extrait que les faits cités ne contiennent pas."""
    def words(t):
        return [w for w in re.findall(r"[a-z0-9+#]{4,}", norm(t)) if w not in STOP]
    same = " ".join(v for c in concepts(source) & concepts(extract) for v in CONCEPTS[c])  # « tickets » et « incidents » se valent
    known = {w[:5] for w in words(source + " " + same)} | NEUTRAL
    for family in FAMILIES:
        if family & known:
            known |= family
    return [w for w in words(extract) if w[:5] not in known]


def review(paras: list[dict], facts: list[dict], about: str = "") -> list[dict]:
    """Le Relecteur relève les ajouts ; un ajout n'est retenu que si ses mots manquent vraiment aux faits cités.

    `about` : ce que l'on sait de l'entreprise par sa fiche (candidature spontanée : nom, secteur, ville). Ces mots ne sont pas
    un ajout sur le candidat."""
    by_id = {f["id"]: f for f in facts}
    always = [f for f in facts if f["kind"] in ("formation", "certification", "langue")]
    listed = []
    for n, p in enumerate(paras):
        cited = [by_id[i] for i in p["faits"] if i in by_id] or facts
        listed += [(n, s, facts_text(cited + always) + " " + about) for s in claims(p["texte"])]
    if not listed:
        return []
    found = llm.ask(
        "Tu es le Relecteur. Vérifie que chaque phrase n'affirme rien de plus que le profil du candidat.\nPour chaque phrase numérotée :\n"
        "- preuve : recopie mot pour mot la ligne du profil la plus proche, ou \"\" s'il n'y en a pas ;\n"
        "- ajouts : les mots de la phrase qui affirment quelque chose que le profil ne dit pas (tâche, objet, outil, fréquence, but, "
        "résultat, lieu). Liste vide si tout est dans le profil.\n"
        "Une reformulation fidèle n'est pas un ajout : « j'ai suivi les incidents dans GLPI » pour « Gestion et suivi des incidents "
        "via GLPI » est correct.\n"
        "Exemples d'ajouts, avec le profil « Installation de postes Windows » : « j'ai installé des imprimantes » ajoute "
        "\"des imprimantes\" ; « chaque jour, j'ai installé des postes Windows » ajoute \"chaque jour\".\n"
        "Profil :\n" + documents._facts_block(facts)
        + (f"\nCe que l'on sait de l'entreprise, par sa fiche publique (ce n'est pas un ajout) : {about}" if about else "")
        + "\nPhrases :\n" + "\n".join(f"{i}. {s}" for i, (_, s, _) in enumerate(listed, 1)),
        Relecture, agent="Relecteur", doing="Compare chaque phrase à votre profil").avis
    out = {}
    for a in found:
        if not 0 < a.phrase <= len(listed):
            continue
        n, s, source = listed[a.phrase - 1]
        bad = [x.strip(" .,") for x in a.ajouts if norm(x).strip(" .,") and norm(x).strip(" .,") in norm(s) and unknown_words(x, source)]
        if bad:
            out[s] = {"para": n, "phrase": s, "ajouts": list(dict.fromkeys(bad)), "preuve": a.preuve.strip()}
    return list(out.values())


def proofread(paras: list[dict], facts: list[dict], context: str, rounds: int = 2, least: int = 85, about: str = "") -> list[dict]:
    """Relecteur et Rédacteur échangent jusqu'à ce que chaque phrase soit prouvée. Ce qui résiste est retiré ou signalé."""
    issues, noted = [], {}
    for turn in range(rounds + 1):
        # Le modèle oublie parfois au second passage ce qu'il avait relevé au premier : le code s'en souvient.
        noted.update({i["phrase"]: i for i in review(paras, facts, about)})
        issues = [i for i in noted.values() if i["phrase"] in paras[i["para"]]["texte"]]
        if not issues:
            say("Rédacteur", "Les corrections sont bonnes, plus rien à redire." if turn
                else "Chaque phrase écrite à la première personne est appuyée par le profil." if any(claims(p["texte"]) for p in paras)
               else "Aucune phrase à la première personne : je n'ai rien comparé au profil. C'est un conseil, à juger vous-même.", "Relecteur")
            break
        say("Rédacteur", "\n".join(f"« {i['phrase']} »\nLe profil ne dit pas : {', '.join(i['ajouts'])}." for i in issues), "Relecteur")
        cut = [(i, keep_wish(i["phrase"])) for i in issues]
        for i, short in cut:
            if short:
                paras[i["para"]]["texte"] = paras[i["para"]]["texte"].replace(i["phrase"], short)
                say("Relecteur", f"« {short} »", "Contrôleur")
        issues = [i for i, short in cut if not short]
        if turn == rounds or not issues:
            break
        fixes = llm.ask(
            "Tu es le Rédacteur. Le Relecteur a relevé des affirmations absentes du profil. Réécris chaque phrase, à la première personne, "
            "en retirant ces affirmations et en gardant le reste. N'ajoute rien de nouveau, garde une phrase complète et naturelle.\n"
            "Profil :\n" + documents._facts_block(facts) + "\nPhrases à corriger :\n"
            + "\n".join(f"{n}. {i['phrase']}\n   À retirer : {', '.join(i['ajouts'])}" for n, i in enumerate(issues, 1)),
            Corrections, agent="Rédacteur", doing="Corrige les phrases relevées").phrases
        told = []
        for fix in fixes:
            if not 0 < fix.numero <= len(issues):
                continue
            issue, new = issues[fix.numero - 1], documents.plain(" ".join(fix.texte.split()))
            p = paras[issue["para"]]
            cited = [f for f in facts if f["id"] in p["faits"]] or facts
            # Une correction sans « je », ou qui commence par « que », est un fragment ou une phrase à côté : mieux vaut garder l'originale et la retirer.
            flagged = {w[:5] for w in unknown_words(" ".join(issue["ajouts"]), facts_text(cited))}
            kept = flagged & {w[:5] for w in unknown_words(new, facts_text(cited))}
            if not kept and re.search(r"\bj'|\bje\b", norm(new)) and not re.match(r"(que|qui|dont|car|parce que|ou|et|mais)\b|qu'", norm(new)) and len(new) < 1.6 * len(issue["phrase"]) and not qc.check_text(new, cited, context) \
                    and new not in documents.repeats([q["texte"].replace(issue["phrase"], "") for q in paras] + [new]):
                p["texte"] = p["texte"].replace(issue["phrase"], new)
                told.append(f"« {new} »")
        say("Relecteur", "\n".join(told) if told else "Je n'ai pas trouvé de meilleure formulation.", "Rédacteur")
    words = sum(len(p["texte"].split()) for p in paras)
    for i in issues:
        p = paras[i["para"]]
        rest, size = " ".join(p["texte"].replace(i["phrase"], "").split()), len(i["phrase"].split())
        wish = p is paras[-1] and documents.ASPIRE.search(norm(i["phrase"])) and len(paras) > 1
        if rest and words - size >= least and not wish:  # le souhait final est exigé : signalé, jamais retiré
            p["texte"], words = rest, words - size
            say("vous", f"J'ai retiré cette phrase, que le profil ne prouve pas : « {i['phrase']} »", "Contrôleur")
        else:
            p.setdefault("doutes", []).append({"phrase": i["phrase"], "ajouts": i["ajouts"]})
            say("vous", f"À vérifier vous-même : « {i['phrase']} » Le profil ne dit pas : {', '.join(i['ajouts'])}.", "Contrôleur")
    return paras


def write_letter(offer: dict, facts: list[dict], ident: dict, wish: str = "") -> list[dict]:
    brief = plan_letter(offer, facts)
    paras = documents.build_letter(offer, facts, ident, brief, wish)
    context = documents.check_context(offer)
    about = ", ".join(x for x in (offer["entreprise"], offer.get("secteur", ""), offer["ville"]) if x) if offer.get("spontanee") else ""
    paras = proofread(paras, facts, context, about=about)
    # Ce qui bloquerait encore l'envoi est réglé ici, pas laissé à la personne : l'IA retire la phrase fautive.
    if qc.check_letter(paras, facts, context) and (gone := documents.drop_blocking(paras, facts, context)):
        say("vous", "J'ai retiré ces phrases, que votre profil ne permet pas d'écrire :\n" + "\n".join(f"« {s} »" for s in gone), "Contrôleur")
    # Tous les mots-clés de l'annonce : ceux que le profil prouve sont dans le CV, les autres sont cités ici, sans être prêtés au candidat.
    from . import ats
    missing = [k for k in ats.proven(offer, facts)[1] if not ats.found(k, " ".join(p["texte"] for p in paras))]
    if paras and (learn := documents.learning_sentence(missing)):
        paras[-1]["texte"] = paras[-1]["texte"].rstrip() + " " + learn
    return paras


# --- Coach ------------------------------------------------------------------

class Question(BaseModel):
    question: str
    reponse: str


class Lacune(BaseModel):
    sujet: str
    reponse: str


class Fiche(BaseModel):
    presentation: str = Field(description="réponse à « présentez-vous », 4 à 6 phrases")
    questions: list[Question] = Field(max_length=6)
    lacunes: list[Lacune] = Field(max_length=4)
    a_demander: list[str] = Field(max_length=5)


def interview(offer: dict, facts: list[dict], missing: list[str]) -> dict:
    f = llm.ask(
        "Tu es le Coach. Prépare le candidat à un entretien pour cette offre, en français simple.\n"
        "- presentation : ce qu'il peut dire à « présentez-vous », à la première personne, 4 à 6 phrases ;\n"
        "- questions : 5 questions probables du recruteur sur ce poste précis, dont 2 techniques, avec une réponse de 2 à 4 phrases "
        "à la première personne ;\n"
        "- lacunes : pour chaque compétence demandée qu'il n'a pas, une réponse honnête qui dit qu'il ne l'a pas encore pratiquée "
        "et ce qu'il a fait de plus proche ;\n"
        "- a_demander : 4 questions utiles à poser au recruteur sur ce poste.\n"
        "N'affirme sur le candidat que ce qui est dans ses faits. N'invente ni anecdote, ni chiffre, ni outil. "
        "Une façon de faire qu'il n'a pas pratiquée se dit au conditionnel : « je commencerais par ». Jamais « je maîtrise », « passionné » ni « solide ».\n"
        "Faits du candidat :\n" + documents._facts_block(facts)
        + "\nCompétences demandées absentes de son profil :\n" + llm.quote(", ".join(missing[:6]) or "aucune")
        + "\nOffre :\n" + llm.quote(json.dumps(offer, ensure_ascii=False)),
        Fiche, temperature=0.3, num_predict=3000, agent="Coach", doing="Prépare l'entretien")
    say("Relecteur", "Présentation proposée :\n" + f.presentation + "\n\nQuestions préparées :\n"
        + "\n".join(q.question for q in f.questions), "Coach")
    answers = [{"texte": t, "faits": []} for t in (f.presentation, *(q.reponse for q in f.questions))]
    proofread(answers, facts, documents.offer_context(offer), rounds=1, least=10**6)
    return {"presentation": answers[0]["texte"], "doutes": answers[0].get("doutes", []),
            "questions": [{"question": q.question, "reponse": a["texte"], "doutes": a.get("doutes", [])}
                          for q, a in zip(f.questions, answers[1:])],
            "lacunes": [x.model_dump() for x in f.lacunes], "a_demander": f.a_demander}


# --- Chef : demandes libres -------------------------------------------------

class Etape(BaseModel):
    agent: Literal["Lecteur", "Rédacteur", "Coach"]
    consigne: str


class Plan(BaseModel):
    action: Literal["repondre", "reecrire_lettre", "preparer_entretien"]
    dossier: int = Field(description="numéro du dossier concerné, 0 si aucun")
    etapes: list[Etape] = Field(max_length=2)


class Texte(BaseModel):
    texte: str


PERSONA = {"Lecteur": "Tu es le Lecteur : tu analyses le profil et les annonces, et tu réponds par des constats précis.",
           "Rédacteur": "Tu es le Rédacteur : tu écris des textes courts, simples et directs, prêts à être utilisés.",
           "Coach": "Tu es le Coach : tu conseilles la personne pour ses candidatures et ses entretiens, concrètement."}


def plan_request(request: str, files: list[dict]) -> Plan:
    plan = llm.ask(
        "Tu es le Chef d'une équipe qui aide une personne à trouver un emploi. Répartis sa demande.\n"
        "- action : \"reecrire_lettre\" seulement si elle demande de changer la lettre d'un dossier ; \"preparer_entretien\" seulement si "
        "elle demande de préparer un entretien pour un dossier ; sinon \"repondre\" ;\n"
        "- dossier : le numéro du dossier dont elle parle, 0 si la demande n'en vise aucun ;\n"
        "- etapes : une seule étape si un agent suffit, sinon deux. Le Lecteur analyse, le Rédacteur écrit un texte à envoyer, le Coach conseille. "
        "L'agent reçoit déjà le profil et l'offre du dossier : la consigne dit seulement ce qu'il doit rendre.\n"
        "Dossiers :\n" + llm.quote("\n".join(f"{i}. {d['titre']}, {d['entreprise']}" for i, d in enumerate(files, 1)) or "aucun", 3000)
        + "\nDemande :\n" + request, Plan, agent="Chef", doing="Répartit la demande")
    # Une entreprise citée en toutes lettres désigne son dossier : le code le voit mieux que le modèle.
    named = [i for i, d in enumerate(files, 1) if d["entreprise"] and has(norm(d["entreprise"]), norm(request))]
    if named:
        plan.dossier = plan.dossier if plan.dossier in named else named[0]
    elif not 0 <= plan.dossier <= len(files):
        plan.dossier = 0
    if not plan.dossier:
        plan.action = "repondre"
    plan.etapes = plan.etapes[:2] or [Etape(agent="Rédacteur", consigne=request)]
    return plan


def answer(request: str, steps: list[Etape], facts: list[dict], offer: dict | None) -> dict:
    """Chaque agent travaille à partir de ce que le précédent a rendu ; le Relecteur passe en dernier."""
    done = ""
    for n, step in enumerate(steps):
        say(step.agent, step.consigne, "Chef")
        done = llm.ask(
            PERSONA[step.agent] + " Réponds en français, à la deuxième personne sauf si tu écris un texte à sa place, en moins de 200 mots, sans markdown. N'affirme sur la personne que ce qui est "
            "dans ses faits ; si une information manque, dis-le.\nFaits de la personne :\n" + documents._facts_block(facts)
            + ("\nOffre du dossier, déjà analysée :\n" + llm.quote(json.dumps(offer, ensure_ascii=False)) if offer else "")
            + (f"\nTravail de l'étape précédente :\n{done}" if done else "")
            + f"\nDemande d'origine : {request}\nTa tâche : {step.consigne}",
            Texte, temperature=0.3, agent=step.agent, doing=step.consigne[:90]).texte.strip()
        say(steps[n + 1].agent if n + 1 < len(steps) else "Relecteur", done, step.agent)
    para = [{"texte": done, "faits": []}]
    proofread(para, facts, documents.offer_context(offer) if offer else "", rounds=1, least=10**6)
    return {"texte": para[0]["texte"], "doutes": para[0].get("doutes", [])}
