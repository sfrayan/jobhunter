"""Import d'un CV : le LLM local propose des faits, le code les recoupe, l'humain les accepte."""
import io
import re
from typing import Literal

from docx import Document
from pydantic import BaseModel, Field
from pypdf import PdfReader

from . import analysis, db, llm
from .text import STOP, norm

PHONE = re.compile(r"(?:\+33 ?|0)[1-9](?:[\s.-]*\d{2}){4}\b")
MAX_CHARS = 12000


class Fait(BaseModel):
    kind: Literal["experience", "competence", "certification", "formation", "langue", "projet"]
    label: str = Field(description="intitulé court : poste et entreprise, diplôme, ou nom de la compétence")
    detail: str = Field(description="missions ou précisions recopiées du CV, vide sinon")
    start: str = Field(description="AAAA-MM ou AAAA, vide si absent")
    end: str = Field(description="AAAA-MM ou AAAA, vide si absent ou en cours")


class CV(BaseModel):
    nom: str
    titre: str = Field(description="titre ou métier visé écrit en tête du CV, vide si absent")
    ville: str
    faits: list[Fait]


MONTHS = [("janv", 1), ("jan", 1), ("fev", 2), ("mars", 3), ("avr", 4), ("mai", 5), ("juin", 6), ("juil", 7),
          ("aou", 8), ("sept", 9), ("oct", 10), ("nov", 11), ("dec", 12)]
ONGOING = re.compile(r"en cours|aujourd'hui|actuel|present\b|\bdepuis\b|a ce jour")


def _run(node) -> str:
    return node.text or "" if node.tag.endswith("}t") else "\n" if node.tag.endswith("}br") else " "


def parse_date(value: str, years: set[str]) -> str:
    """« Janv. 2025 », « 01/2025 », « 2025-01 » -> 2025-01. Vide si l'année n'est pas dans le CV."""
    v = norm(value)
    year = re.search(r"(?:19|20)\d{2}", v)
    if not year or year[0] not in years:
        return ""
    rest = v.replace(year[0], " ")
    month = next((n for name, n in MONTHS if re.search(rf"\b{name}", rest)), None)
    if month is None and (m := re.search(r"\b(0?[1-9]|1[0-2])\b", rest)) and not re.search(r"\d\D+\d", rest):
        month = int(m[1])
    return f"{year[0]}-{month:02d}" if month else year[0]


def page_text(page) -> str:
    """Texte dans l'ordre de lecture. Un PDF en deux colonnes ou en zones de texte sort sinon mélangé."""
    parts = []

    def visit(t, cm, tm, _font, size):
        if t.strip("\r\n"):
            parts.append((tm[4] * cm[0] + tm[5] * cm[2] + cm[4], tm[4] * cm[1] + tm[5] * cm[3] + cm[5], t.replace("\n", ""), size or 10))
    plain = page.extract_text(visitor_text=visit) or ""
    width = float(page.mediabox.width)

    def rows(items):
        out = []
        for it in sorted(items, key=lambda i: -i[1]):
            if out and abs(out[-1][0][1] - it[1]) < 2.5:
                out[-1].append(it)
            else:
                out.append([it])
        return out

    def edge():  # bord gauche d'une seconde colonne : plusieurs lignes y commencent au même endroit
        for x in sorted({round(p[0]) for p in parts if p[2].strip() and .2 * width < p[0] < .65 * width}):
            if sum(abs(p[0] - x) <= 2 for p in parts if p[2].strip()) >= 5:
                return x - 4
        return None
    cut = edge()  # les fragments d'espaces comptent pour le texte, pas pour repérer les colonnes
    columns = [parts]
    if cut:
        left, right = [p for p in parts if p[0] < cut], [p for p in parts if p[0] >= cut]
        ys = [r[0][1] for r in rows(right)]
        lrows = rows(left)
        # Dates à gauche, texte à droite : les lignes se répondent, il ne faut pas les séparer.
        paired = sum(any(abs(r[0][1] - y) < 2.5 for y in ys) for r in lrows)
        if len(lrows) >= 5 and paired <= .6 * len(lrows):
            columns = [right, left]
    lines = []
    for column in columns:
        for row in rows(column):
            line, end = "", 0.0
            for x, _, t, size in sorted(row, key=lambda i: i[0]):
                line += (" " if line and not line.endswith(" ") and x > end else "") + t
                end = x + len(t) * size * .8 + 4
            lines.append(line.strip())
    text = "\n".join(lines)
    return text if len("".join(text.split())) >= .9 * len("".join(plain.split())) else plain


MONTH = r"(?:janv|jan|f[ée]v|mars|avr|mai|juin|juil|ao[uû]t|sept|oct|nov|d[ée]c)[a-zé]*\.?"
RANGE = re.compile(rf"\b({MONTH})(?: +(\d{{4}}))? *(?:[–—-]|à|au) *({MONTH}) +(\d{{4}})", re.I)


def explicit_ranges(text: str) -> str:
    """« Mars – Juin 2026 » -> « 2026-03 à 2026-06 » : le LLM perdait la fin."""
    def fix(m):
        start, end = f"{m[1]} {m[2] or m[4]}", f"{m[3]} {m[4]}"
        years = {m[2] or m[4], m[4]}
        return f"{parse_date(start, years)} à {parse_date(end, years)}"
    return RANGE.sub(fix, text)


class Rubrique(BaseModel):
    rubrique: str = Field(description="nom de la rubrique tel qu'écrit dans le CV")
    contenu: str = Field(description="toute la liste de cette rubrique, recopiée, séparée par des virgules")


class Competences(BaseModel):
    rubriques: list[Rubrique]


def skills(text: str) -> list[Fait]:
    """Second appel ciblé : dans un long CV, le modèle saute parfois toute la partie compétences."""
    found = llm.ask("Relève uniquement les compétences techniques de ce CV, rubrique par rubrique, en recopiant ses mots. "
                    "Ignore expériences, formations, certifications et projets.\n" + llm.quote(text, MAX_CHARS), Competences,
                    doing="Relève les compétences du CV")
    return [Fait(kind="competence", label=r.rubrique.strip(" :"), detail=r.contenu.strip(" ."), start="", end="")
            for r in found.rubriques if r.contenu.strip()
            and not re.match(r"(experience|certification|formation|projet|langue|profil|activite)", norm(r.rubrique))]


DATE_PART = re.compile(r"\s*[|,(]?\s*\d{4}-\d{2} à \d{4}-\d{2}\)?\s*")


def tidy(f: Fait) -> None:
    """Première ligne : entreprise et lieu. Lignes suivantes : missions en puces. Les dates ont leurs propres champs."""
    lines = [x for x in (DATE_PART.sub(" ", line).strip() for line in f.detail.splitlines()) if x]
    if f.kind in ("experience", "projet") and len(lines) > 1:
        start = 0 if f.kind == "projet" else 1
        lines[start:] = ["- " + x.lstrip("-•* ").rstrip(" .") for x in lines[start:]]
        f.detail = "\n".join(lines)
    else:
        f.detail = " ".join(lines)


def read_text(name: str, data: bytes) -> str:
    """Texte d'un PDF ou d'un DOCX. Le fichier n'est jamais enregistré."""
    try:
        if name.lower().endswith(".pdf"):
            text = "\n".join(page_text(p) for p in PdfReader(io.BytesIO(data)).pages[:6])
        elif name.lower().endswith(".docx"):
            doc = Document(io.BytesIO(data))
            # //w:p couvre aussi les tableaux et zones de texte, fréquents dans les CV.
            text = "\n".join("".join(_run(t) for t in p.iter("{*}t", "{*}br", "{*}tab")) for p in doc.element.body.iter("{*}p"))
        else:
            raise ValueError("Choisissez un fichier PDF ou DOCX.")
    except ValueError:
        raise
    except Exception as e:
        raise ValueError("Ce fichier est illisible ou protégé. Collez plutôt le texte du CV.") from e
    text = re.sub(r"[ \t]+", " ", text).strip()
    if len(text) < 150:
        raise ValueError("Aucun texte dans ce fichier (CV scanné ou image ?). Collez plutôt le texte du CV.")
    return text


def doubts(f: Fait, source: str) -> list[str]:
    """Ce que le fait contient et que le CV ne contient pas."""
    words = set(re.findall(r"[a-z0-9+#]{2,}|\d+", norm(f"{f.label} {f.detail}"))) - STOP
    known = set(re.findall(r"[a-z0-9+#]+", source))
    return sorted(words - known)


def left_out(text: str, ident: dict, faits: list[dict]) -> list[str]:
    """Lignes du CV dont la moitié des mots utiles n'apparaît dans aucune proposition."""
    def words(s):
        return set(re.findall(r"[a-z0-9+#]{2,}", norm(s))) - STOP
    covered = words(" ".join([*ident.values(), *(f"{f['label']} {f['detail']} {f['start']} {f['end']}" for f in faits)]))
    lines = [x.strip() for x in text.splitlines()]
    return [x for x in lines if len(w := words(x)) >= 2 and len(w & covered) <= len(w) / 2][:40]


def propose(text: str) -> dict:
    text = explicit_ranges(text)
    cv = llm.ask(
        "Découpe ce CV en faits. Recopie les mots du CV sans reformuler, sans résumer et sans rien ajouter.\n"
        "- une expérience, un diplôme, une certification, un projet ou une langue = un fait ;\n"
        "- compétences : un fait par rubrique du CV, la rubrique en intitulé et la liste complète en détail ;\n"
        "- expériences et projets : le détail contient l'entreprise et le lieu, puis TOUTES les missions, "
        "une par ligne commençant par « - » ;\n"
        "- l'intitulé d'une expérience contient le poste puis l'entreprise ;\n"
        "- n'ajoute pas les centres d'intérêt.\n" + llm.quote(text, MAX_CHARS), CV, num_predict=4000, doing="Lit le CV")
    if not any(f.kind == "competence" for f in cv.faits):
        cv.faits += skills(text)
    source = norm(text)
    digits = set(re.findall(r"\d{4}", source))
    faits, seen = [], set()
    for f in cv.faits:
        f.label = " ".join(f.label.split())
        tidy(f)
        if norm(f.detail) in norm(f.label):
            f.detail = ""  # le modèle a recopié l'intitulé
        key = (f.kind, norm(f.label))
        if not f.label or key in seen:
            continue
        seen.add(key)
        missing = doubts(f, source)
        for field in ("start", "end"):
            given, parsed = getattr(f, field), parse_date(getattr(f, field), digits)
            if given and not parsed and not (field == "end" and ONGOING.search(norm(given))):
                missing.append(f"date {given}")
            setattr(f, field, parsed)
        if f.start and f.end in ("", f.start) and (m := re.search(rf"{f.start} a (\d{{4}}(?:-\d{{2}})?)", source)):
            f.end = m[1]
        if f.kind == "experience" and "\n" not in f.detail:
            missing.append("missions (aucune n'a été reprise)")
        if f.start and not f.end:  # date unique : « en cours » seulement si le CV le dit
            if ONGOING.search(source):
                if f.kind in ("experience", "formation"):
                    missing.append("date de fin (laissez vide si c'est en cours)")
            else:
                f.end = f.start
        faits.append({**f.model_dump(), "doutes": missing})
    if m := re.search(r"\b\d{5} +(.+)$", cv.ville):
        cv.ville = m[1]
    mails, phone = analysis.emails_in(text), PHONE.search(text)
    ident = {"nom": cv.nom if norm(cv.nom) in source else "",
             "titre": cv.titre if norm(cv.titre) in source else "",
             "ville": cv.ville if norm(cv.ville) in source else "",
             "email": mails[0] if mails else "", "telephone": " ".join(phone[0].split()) if phone else "",
             "permis_b": "oui" if re.search(r"permis b\b", source) else ""}
    return {"identite": ident, "faits": faits, "oublis": left_out(text, ident, faits)}


def run(text: str) -> None:
    try:
        result = {"etat": "pret", **propose(text)}
    except Exception as e:
        result = {"etat": "erreur", "erreur": str(e)[:500]}
    with db.connect() as con:
        db.put_setting(con, "import_cv", result)
        db.log(con, "ia", "cv_lu", "profil", etat=result["etat"], faits=len(result.get("faits", [])))
    if result["etat"] == "erreur":
        raise RuntimeError(result["erreur"])


def accept(con, ident: dict, faits: list[dict]) -> int:
    """Enregistre les faits cochés ; l'identité ne remplace jamais un champ déjà rempli."""
    current = db.identity(con)
    db.put_setting(con, "identite", {**current, **{k: v for k, v in ident.items() if v and not current[k]}})
    known = {(f["kind"], norm(f["label"])) for f in db.facts(con)}
    n = 0
    for f in faits:
        if (f["kind"], norm(f["label"])) in known:
            continue
        fid = con.execute("INSERT INTO facts (kind,label,detail,start,end) VALUES (:kind,:label,:detail,:start,:end)", f).lastrowid
        db.log(con, "humain", "fait", str(fid), origine="import du CV", **f)
        n += 1
    con.execute("DELETE FROM settings WHERE key='import_cv'")
    return n
