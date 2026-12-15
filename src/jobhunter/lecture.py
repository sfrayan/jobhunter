"""Lecture d'une annonce à partir de son seul lien, dans un Edge invisible, une page à la fois, à la demande de la personne.

Jamais sur LinkedIn, Welcome to the Jungle ni Apec (règle de la personne), ni sur Indeed, qui bloque les logiciels
(« Requête bloquée », erreur 403, vérifié le 15/12/2026) : la personne y copie elle-même le texte. On ne contourne pas un blocage.
"""
import html
import json
import re
import tempfile
from urllib.parse import urlsplit

from .presse import looks_like_offer

FORBIDDEN = {"linkedin.com": "LinkedIn", "indeed.com": "Indeed", "welcometothejungle.com": "Welcome to the Jungle", "apec.fr": "Apec"}
HEADLESS = True
_FETCH = None  # remplacé par les tests


def forbidden(url: str) -> str:
    """Nom du site si Job Hunter ne doit pas y aller lui-même, sinon chaîne vide."""
    h = (urlsplit(url).hostname or "").lower()
    for domain, name in FORBIDDEN.items():
        if h == domain or h.endswith("." + domain) or (domain == "indeed.com" and ".indeed." in f".{h}"):
            return name
    return ""


def _plain(fragment: str) -> str:
    text = re.sub(r"<\s*(br|/p|/li|/h\d|/div)\s*/?>", "\n", fragment, flags=re.I)
    text = re.sub(r"<li[^>]*>", "- ", text, flags=re.I)
    return re.sub(r"\n\s*\n+", "\n\n", html.unescape(re.sub(r"<[^>]+>", "", text))).strip()


def from_ld(blocks: list[str]) -> str:
    """La fiche JobPosting que beaucoup de sites publient pour les moteurs de recherche, en texte lisible."""
    for raw in blocks:
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        for d in data if isinstance(data, list) else data.get("@graph", [data]) if isinstance(data, dict) else []:
            if not isinstance(d, dict) or d.get("@type") != "JobPosting":
                continue
            org = d.get("hiringOrganization") or {}
            places = d.get("jobLocation") or []
            places = places if isinstance(places, list) else [places]
            city = ", ".join(filter(None, ((p.get("address") or {}).get("addressLocality", "") for p in places if isinstance(p, dict))))
            pay = d.get("baseSalary") or {}
            value = pay.get("value") if isinstance(pay, dict) else None
            salary = (f"{value.get('minValue', '')} - {value.get('maxValue', '')} {pay.get('currency', '')} par {value.get('unitText', '')}"
                      if isinstance(value, dict) else "")
            lines = [f"Intitulé : {d.get('title', '')}", f"Entreprise : {org.get('name', '') if isinstance(org, dict) else org}",
                     f"Lieu : {city}", f"Contrat : {d.get('employmentType', '')}", f"Salaire : {salary}",
                     "", _plain(str(d.get("description", "")))]
            return "\n".join(line for line in lines if not line.endswith(": ") and line != "Salaire :  -  par ")
    return ""


def fetch(url: str) -> str:
    """Texte de l'annonce. ValueError avec une phrase pour la personne si la page ne se lit pas."""
    if name := forbidden(url):
        raise ValueError(f"{name} bloque les logiciels qui lisent ses annonces : copiez le texte de la page vous-même.")
    if _FETCH:
        return _FETCH(url)
    from playwright.sync_api import Error, sync_playwright
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, sync_playwright() as p:
            # Profil vide et jetable : aucune connexion, aucun cookie de la personne.
            ctx = p.chromium.launch_persistent_context(tmp, channel="msedge", headless=HEADLESS, locale="fr-FR")
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                blocked: list[str] = []

                def guard(route):  # jamais une seule requête vers un site qui interdit les logiciels
                    if name := forbidden(route.request.url):
                        blocked.append(name)
                        return route.abort()
                    return route.continue_()
                ctx.route("**/*", guard)
                try:
                    answer = page.goto(url, wait_until="domcontentloaded", timeout=45000)
                except Error:
                    if blocked:
                        raise ValueError(f"le lien mène à {blocked[0]}, qui bloque les logiciels : ouvrez l'annonce et "
                                         "utilisez le bouton « Envoyer à Job Hunter ».") from None
                    raise
                page.wait_for_timeout(2500)
                if name := forbidden(page.url):  # un lien de redirection peut mener à un site qui l'interdit
                    raise ValueError(f"le lien mène à {name}, qui bloque les logiciels : ouvrez l'annonce et utilisez le bouton « Envoyer à Job Hunter ».")
                if answer and answer.status >= 400:
                    raise ValueError(f"le site répond « erreur {answer.status} » : l'annonce a peut-être été retirée.")
                ld = from_ld(page.evaluate("[...document.querySelectorAll('script[type=\"application/ld+json\"]')].map(s => s.textContent)"))
                body = page.locator("main").first if page.locator("main").count() else page.locator("body")
                text = body.inner_text(timeout=8000)
            finally:
                ctx.close()
    except Error as e:
        raise ValueError("Edge n'a pas pu ouvrir la page." if "xecutable" in str(e) else "la page n'a pas pu être lue.") from e
    text = (ld + "\n\n" + text).strip() if ld else text.strip()
    if not looks_like_offer(text):
        raise ValueError("la page ne ressemble pas à une annonce (connexion ou vérification anti-robot demandée ?).")
    return text[:30000]
