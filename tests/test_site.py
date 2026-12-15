"""Candidature sur site, jouée dans un vrai Edge (sans fenêtre) contre un faux Hellowork local."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from jobhunter import approval, config, db, documents, postuler, web
from test_parcours import RAW, env, last, post, seen, state  # noqa: F401

FORM = """<turbo-frame id="offer-detail-step-frame"><form id="f1"></form>
<label>Prénom<input form="f1" name="Firstname" required></label><label>Nom<input form="f1" name="LastName" required></label>
<label>Email<input form="f1" type="email" name="Email" required></label>
<form id="up" action="/fr-fr/uploadcv"><label>CV<input type="file" name="upload" required></label></form>
<input form="f1" name="JweHashResume" required style="width:1px">
<input type="checkbox" name="cover-letter-collapse-funnel" style="display:none">
<textarea form="f1" name="MotivationLetter" maxlength="2900"></textarea>
<label><input form="f1" type="checkbox" name="HasAcceptedCGU" required>J'accepte de créer un compte</label>
<button type="submit" form="f1">Continuer ma candidature</button></turbo-frame>
<button type="submit">Postuler à une autre offre</button>
<script>
const $ = s => document.querySelector(s), frame = $('#offer-detail-step-frame');
$('[name=upload]').onchange = e => setTimeout(() => { $('[name=JweHashResume]').value = 'jeton-' + e.target.files[0].name }, 200);
document.addEventListener('submit', async e => {
  e.preventDefault();
  const vals = Object.fromEntries([...document.querySelectorAll('[form=f1][name]')].map(x => [x.name, x.type == 'checkbox' ? x.checked : x.value]));
  const r = await fetch('/recu', {method: 'POST', body: JSON.stringify(vals)});
  frame.innerHTML = await r.text();
});</script>"""
DONE = "<h2>Merci ! Votre candidature a bien été envoyée</h2>"
STEP2 = '<form id="f2"></form><p>Dernière étape</p><button type="submit" form="f2">Envoyer ma candidature</button>'
QUESTION = '<form id="f2"><label>Vos prétentions salariales<input name="q1" required></label><button type="submit">Envoyer ma candidature</button></form>'


@pytest.fixture
def site(env, monkeypatch):  # noqa: F811
    received, replies, pages = [], [], {"/offre": FORM}

    class H(BaseHTTPRequestHandler):
        def _send(self, html):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html.encode())

        def do_GET(self):
            self._send("<!doctype html><body>" + pages.get(self.path, "vide"))

        def do_POST(self):
            received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self._send(replies.pop(0))

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(postuler, "HEADLESS", True)
    monkeypatch.setattr(postuler, "WAIT_HUMAN_SECONDS", 1)
    monkeypatch.setattr(postuler, "HELLOWORK", "127.0.0.1")
    monkeypatch.setitem(postuler.CGU, "127.0.0.1", "https://cgu.test")
    env.received, env.replies, env.pages = received, replies, pages
    env.url = f"http://127.0.0.1:{srv.server_port}/offre"
    yield env
    srv.shutdown()


def apply(c, cgu=True):
    """Valide puis attend la fin du fil d'envoi."""
    oid = last(post(c, "/offres", texte=RAW.replace("rh@exemplia.test", "notre site"), source="Hellowork", url=c.url))
    a = last(post(c, f"/offres/{oid}/preparer"))
    r = post(c, f"/dossiers/{a}/valider", pin="123456", empreinte=seen(a), **({"cgu": "1"} if cgu else {}))
    assert postuler._busy.acquire(timeout=60)
    postuler._busy.release()
    return a, r


def test_candidature_complete(site):
    site.replies += [STEP2, DONE]
    a, _ = apply(site)
    assert state(a) == "postulee_site"
    v = site.received[0]
    assert (v["Firstname"], v["LastName"], v["Email"]) == ("Camille", "Test", "camille@exemple.test")
    assert v["JweHashResume"] == "jeton-CV_Test.pdf" and v["HasAcceptedCGU"] is True
    assert v["MotivationLetter"].startswith("Madame, Monsieur,") and "Testeo" in v["MotivationLetter"]
    assert len(site.received) == 2


def test_question_du_recruteur_rend_la_main(site):
    site.replies += [QUESTION]
    a, _ = apply(site)
    assert state(a) == "a_terminer" and len(site.received) == 1
    assert "prétentions salariales" in site.get(f"/dossiers/{a}").text
    post(site, f"/dossiers/{a}/action", action="postule")
    assert state(a) == "postulee_manuellement"


def test_cgu_non_acceptees(site):
    a, r = apply(site, cgu=False)
    assert state(a) == "a_valider" and "conditions" in r.text and not site.received


@pytest.mark.parametrize("contenu, motif", [
    ("<input type=password>" + FORM, "connecter"), ("<p>Postulez sur le site du recruteur</p>", "formulaire Hellowork"),
    ('<p>Vous avez déjà postulé à cette offre</p>' + FORM, "déjà une candidature")])
def test_arret_avant_envoi(site, contenu, motif):
    site.pages["/offre"] = contenu
    a, _ = apply(site)
    assert state(a) == "a_terminer" and not site.received
    assert motif in site.get(f"/dossiers/{a}").text


def test_site_inconnu_prerempli_sans_envoi(site, monkeypatch):
    monkeypatch.setattr(postuler, "HELLOWORK", "hellowork.com")
    a, _ = apply(site)
    with db.connect() as con:
        e = con.execute("SELECT error FROM applications WHERE id=?", (a,)).fetchone()["error"]
    assert state(a) == "a_terminer" and "prérempli" in e and not site.received


def test_canaux():
    mode = {u: postuler.channel(u)["mode"] for u in (
        "https://www.hellowork.com/fr-fr/emplois/1.html", "https://fr.linkedin.com/jobs/1", "https://fr.indeed.com/x",
        "https://hellowork.com.pirate.test/x", "https://carrieres.exemplia.test/1", "", "javascript:alert(1)")}
    assert list(mode.values()) == ["auto", "manuel", "manuel", "assiste", "assiste", "aucun", "aucun"]
    assert postuler.split_name("CAMILLE DE TEST") == ("Camille", "De Test")


def test_message_et_titre(env):  # noqa: F811
    assert documents.clean_title("Technicien Support Informatique H/F") == "Technicien Support Informatique"
    assert documents.clean_title("Technicien (F/H/X) réseau") == "Technicien réseau"
    assert documents.of_title("Administrateur H/F") == "d'Administrateur" and documents.of_title("Technicien") == "de Technicien"
    offer = {"competences": ["Digital Bar", "Windows"], "missions": ["Escalade vers les pôles"]}
    facts = [{"label": "Support Windows", "detail": "tickets", "start": "", "end": ""}]
    assert documents.BLANKET.search("J'ai déjà pratiqué ces missions en stage.")
    assert not documents.weak_sentences("Metaline cherche une personne pour le digital bar.", offer, facts)
    text = "J'ai géré des tickets. J'ai tenu le digital bar. J'ai escaladé des demandes. Votre digital bar m'intéresse."
    assert documents.weak_sentences(text, offer, facts) == ["J'ai tenu le digital bar.", "J'ai escaladé des demandes."]
