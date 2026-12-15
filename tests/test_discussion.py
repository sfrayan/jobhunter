"""La discussion : outils en lecture seule, proposition de tâche, deux formats de serveur."""
import contextlib
import json

import pytest
from test_parcours import dossier, env, post  # noqa: F401

from jobhunter import atelier, config, db, discussion, llm


@pytest.fixture
def scenario(monkeypatch):
    """Le modèle joue les tours donnés ; on garde ce qu'il a reçu."""
    tours, recus = [], []

    def fake(messages, tools=None, **k):
        recus.append(json.loads(json.dumps(messages)))
        return tours.pop(0)
    monkeypatch.setattr(llm, "chat", fake)
    return tours, recus


def appel(nom, **args):
    return {"function": {"name": nom, "arguments": args}}


def test_discussion_consulte_et_propose(env, scenario):
    tours, recus = scenario
    a = dossier(env)
    tours += [("", [appel("candidature", numero=1), appel("proposer_tache", demande="Réécris la lettre Testeo")]),
              ("", [appel("envoyer", numero=1)]), ("Voici où vous en êtes.", [])]
    r = post(env, "/discuter", message="Où en suis-je ?")
    chat = str(r.url).rsplit("/", 1)[1].split("?")[0]
    s = env.get(f"/discuter/{chat}/etat").json()
    assert [m["role"] for m in s["messages"]] == ["vous", "outil", "outil", "outil", "ia"] and not s["occupe"]
    assert s["messages"][1]["detail"]["lien"] == f"/dossiers/{a}"
    assert s["messages"][2]["detail"]["demande"] == "Réécris la lettre Testeo"
    assert "n'existe pas" in recus[-1][-1]["content"]
    with db.connect() as con:  # rien n'a bougé : proposer n'est pas faire
        assert con.execute("SELECT state FROM applications WHERE id=?", (a,)).fetchone()[0] == "a_valider"
        assert not con.execute("SELECT 1 FROM tasks WHERE kind='libre'").fetchone()
    tours.append(("Oui.", []))
    post(env, "/discuter", message="Et ensuite ?", discussion=chat)
    assert [m["role"] for m in recus[-1]] == ["system", "user", "assistant", "user"]
    post(env, f"/discuter/{chat}/supprimer")
    assert env.get(f"/discuter/{chat}").status_code == 404


def test_outils_sans_action():
    noms = {t["function"]["name"] for t in discussion.TOOLS}
    assert noms == {"candidature", "proposer_tache"}


def test_reponse_inventee_refusee(env, scenario):
    """Vu en vrai : « AWS : 5 offres sur 10 » sans avoir rien lu, puis « vous maîtrisez Docker »."""
    tours, recus = scenario
    dossier(env)
    tours += [("AWS : 5 offres sur 10.", []), ("Il vous manque Cisco, dans 1 offre sur 1.", [])]
    chat = str(post(env, "/discuter", message="Que me manque-t-il pour Exemplia ?").url).rsplit("/", 1)[1]
    s = env.get(f"/discuter/{chat}/etat").json()["messages"]
    assert [m["role"] for m in s] == ["vous", "outil", "ia"] and s[-1]["text"].startswith("Il vous manque")
    assert "Dossier numéro 1" in recus[0][0]["content"]  # ouvert d'office : l'entreprise est citée
    assert "5" in recus[1][-1]["content"]
    assert discussion.unproven("Vous maîtrisez Docker.", "", "GLPI") == ["docker"]
    assert discussion.unproven("Docker n'apparaît pas dans votre profil.\n2. Apprenez Docker en 3 étapes.", "", "GLPI") == []


def test_demande_claire_toujours_proposee(env, scenario):
    tours, _ = scenario
    tours.append(("Je ne peux pas l'envoyer moi-même.", []))
    chat = str(post(env, "/discuter", message="Réécris ma lettre en plus court et envoie-la").url).rsplit("/", 1)[1]
    s = env.get(f"/discuter/{chat}/etat").json()["messages"]
    assert s[-1]["detail"] == {"demande": "Réécris ma lettre en plus court et envoie-la"}


def test_lettre_figee_pas_de_bouton(env, scenario):
    """Vu en vrai : un bouton pour réécrire la lettre d'un dossier déjà envoyé, et la tâche échouait."""
    tours, recus = scenario
    a = dossier(env)
    post(env, f"/dossiers/{a}/action", action="postule")
    with db.connect() as con:
        assert con.execute("SELECT state FROM applications WHERE id=?", (a,)).fetchone()[0] == "postulee_manuellement"
    tours += [("", [appel("proposer_tache", demande="Réécrire la lettre Exemplia")]), ("Elle est déjà partie.", [])]
    chat = str(post(env, "/discuter", message="Réécris ma lettre Exemplia").url).rsplit("/", 1)[1]
    s = env.get(f"/discuter/{chat}/etat").json()["messages"]
    assert not any("demande" in m["detail"] for m in s) and s[-1]["text"] == "Elle est déjà partie."
    assert "n'est plus modifiable" in recus[-1][-1]["content"]


class Reponse:
    status_code = 200

    def __init__(self, lignes):
        self.lignes = lignes

    def raise_for_status(self):
        pass

    def iter_lines(self):
        return iter(self.lignes)


def test_format_atomic_chat(env, monkeypatch):
    """Atomic Chat parle le format d'OpenAI : morceaux « data: », arguments d'outils découpés."""
    vus = []

    @contextlib.contextmanager
    def stream(method, url, json, headers, timeout):
        vus.append((url, json, headers))
        yield Reponse(["data: " + __import__("json").dumps(d) for d in (
            {"choices": [{"delta": {"content": "Bon"}}]},
            {"choices": [{"delta": {"content": "jour", "tool_calls": [{"index": 0, "id": "x", "function": {"name": "candidature", "arguments": "{\"num"}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "ero\": 2}"}}]}, "finish_reason": "tool_calls"}]},
            {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 4}})] + ["data: [DONE]"])
    monkeypatch.setattr(llm.httpx, "stream", stream)
    monkeypatch.setattr(llm, "ready_backend", lambda *a: ("http://x/v1", "qwen4"))
    (config.DATA / "atomic.cle").write_text("cle-de-test\n", encoding="utf-8")
    avant = [{"role": "assistant", "content": "", "tool_calls": [appel("profil")]}, {"role": "tool", "tool_name": "profil", "tool_call_id": "profil", "content": "…"}]
    texte, outils = llm.chat(avant, discussion.TOOLS)
    assert texte == "Bonjour" and outils == [{"id": "x", "function": {"name": "candidature", "arguments": {"numero": 2}}}]
    url, corps, entetes = vus[0]
    assert entetes == {'Authorization': 'Bearer cle-de-test'}
    assert url == "http://x/v1/chat/completions" and corps["messages"][0]["tool_calls"][0]["function"]["arguments"] == "{}"
    assert "tool_name" not in corps["messages"][1]


def test_atomic_trop_lent_abandonne(env, monkeypatch):
    """Vu en vrai : contexte à 65536, la réponse n'arrivait pas en dix minutes."""
    @contextlib.contextmanager
    def stream(*a, **k):
        yield Reponse(['data: {"choices": [{"delta": {"content": "a"}}]}'] * 3)
    monkeypatch.setattr(llm.httpx, "stream", stream)
    monkeypatch.setattr(llm, "PATIENCE", -1)
    with pytest.raises(llm.LLMError, match="trop lent"):
        llm._stream_openai("http://x/v1", {"model": "q", "messages": [], "options": {"temperature": 0, "num_predict": 5}}, None)


def test_reponse_vide_signalee(env, monkeypatch):
    """Vu en vrai : le modèle use tous ses jetons à réfléchir et ne rend rien."""
    @contextlib.contextmanager
    def stream(*a, **k):
        yield Reponse(['data: {"choices": [{"delta": {"reasoning": "hmm"}, "finish_reason": "length"}]}', "data: [DONE]"])
    monkeypatch.setattr(llm.httpx, "stream", stream)
    with pytest.raises(llm.LLMError, match="vide"):
        llm._stream_openai("http://x/v1", {"model": "q", "messages": [], "options": {"temperature": 0, "num_predict": 5}}, None)


def test_atomic_chat_prioritaire_s_il_est_lance(monkeypatch):
    class R:
        def __init__(self, d):
            self.d = d

        def raise_for_status(self):
            pass

        def json(self):
            return self.d
    allume = {"oui": True}

    def get(url, **k):
        if url.endswith("/v1/models"):
            if not allume["oui"]:
                raise llm.httpx.ConnectError("éteint")
            return R({"data": [{"id": "gemma"}, {"id": "Qwen4-35B-A3B-Uncensored-AD-IQ2_XS"}]})
        return R({"models": [{"name": config.PRINCIPAL[1]}]})
    monkeypatch.setattr(llm.httpx, "get", get)
    atelier._atomic.clear()
    assert llm.pick_backend() == (config.ATOMIC[0], "Qwen4-35B-A3B-Uncensored-AD-IQ2_XS")
    allume["oui"] = False
    atelier._atomic.clear()
    assert llm.pick_backend() == config.PRINCIPAL
    atelier._atomic.clear()


def test_atomic_chat_en_panne_ollama_prend_la_suite(env, monkeypatch):
    """Présent mais en échec (mémoire pleine, bogue) : la demande repart sur Ollama, sans rien perdre."""
    atelier._atomic.clear()
    atelier._atomic[config.ATOMIC[0]] = (llm.time.time(), ["qwen4"])
    vus = []

    def stream(url, body, call):
        vus.append((url, body["model"]))
        if url == config.ATOMIC[0]:
            raise llm.httpx.ReadError("coupé")
        return "Bonjour", []
    monkeypatch.setattr(llm, "_stream", stream)
    monkeypatch.setattr(llm, "pick_backend", lambda *a: (config.ATOMIC[0], "qwen4") if atelier.atomic_model(*config.ATOMIC) else config.PRINCIPAL)
    for _ in range(2):
        assert llm.chat([{"role": "user", "content": "?"}])[0] == "Bonjour"
    assert vus == [(config.ATOMIC[0], "qwen4"), config.PRINCIPAL, config.PRINCIPAL]
    atelier._atomic.clear()


def test_demande_trop_longue_passe_a_ollama_sans_ecarter_atomic(env, monkeypatch):
    """Vu en vrai : contexte réglé à 4096 dans Atomic Chat, qui refuse (400) les longues demandes mais marche pour le reste."""
    atelier._atomic.clear()
    atelier._atomic[config.ATOMIC[0]] = (llm.time.time(), ["qwen4"])
    vus, req = [], llm.httpx.Request("POST", "http://x")

    def stream(url, body, call):
        vus.append(url)
        if url == config.ATOMIC[0] and len(body["messages"][0]["content"]) > 100:
            raise llm.httpx.HTTPStatusError("400", request=req, response=llm.httpx.Response(400, request=req))
        return "Bonjour", []
    monkeypatch.setattr(llm, "_stream", stream)
    monkeypatch.setattr(llm, "pick_backend", lambda skip="": (config.ATOMIC[0], "qwen4") if skip != config.ATOMIC[0] else config.PRINCIPAL)
    for texte in ("long " * 50, "court"):
        assert llm.chat([{"role": "user", "content": texte}])[0] == "Bonjour"
    assert vus == [config.ATOMIC[0], config.PRINCIPAL[0], config.ATOMIC[0]]
    assert atelier.atomic_model(*config.ATOMIC) == "qwen4"
    atelier._atomic.clear()


def test_cle_manquante_est_dite(env, monkeypatch):
    """Vu en vrai : clé activée dans Atomic Chat, l'app le croyait éteint."""
    req = llm.httpx.Request("GET", "http://x")

    def get(url, **k):
        if url.endswith("/v1/models"):
            return llm.httpx.Response(200 if k["headers"] else 401, json={"data": [{"id": "Qwen4"}]}, request=req)
        return llm.httpx.Response(200, json={"models": [{"name": config.PRINCIPAL[1]}]}, request=req)
    monkeypatch.setattr(llm.httpx, "get", get)
    atelier._atomic.clear()
    assert "attend sa clé" in env.get("/ia").json()["texte"]
    (config.DATA / "atomic.cle").write_text("x", encoding="utf-8")
    atelier._atomic.clear()
    texte = env.get("/ia").json()["texte"]
    assert "Qwen4" in texte and "attend" not in texte
    atelier._atomic.clear()


def test_mot_chinois_refuse(env, monkeypatch):
    """Défaut vu avec Qwen4 très compressé : un mot chinois au milieu d'une phrase."""
    sorties = ["une bonne记忆 des outils", "une bonne mémoire des outils"]
    monkeypatch.setattr(llm, "ready_backend", lambda *a: config.PRINCIPAL)
    monkeypatch.setattr(llm, "_stream", lambda *a: (sorties.pop(0), []))
    assert llm.chat([{"role": "user", "content": "?"}])[0] == "une bonne mémoire des outils"


def test_un_seul_pc_par_defaut(monkeypatch):
    """Sans aucun réglage : Ollama sur ce PC, le premier modèle installé (pas un modèle d'embedding), un seul poste."""
    import importlib
    for k in ("JOBHUNTER_IA_URL", "JOBHUNTER_MODELES", "JOBHUNTER_ATOMIC_URL", "JOBHUNTER_SECOURS_URL", "JOBHUNTER_SECOURS_MODELE"):
        monkeypatch.delenv(k)
    try:
        importlib.reload(config)
        assert config.BACKENDS == [("http://127.0.0.1:11434", "")] and config.UN_SEUL_PC and config.NOM_IA == "Ce PC"
        installes = {"models": [{"name": "nomic-embed-text:latest"}, {"name": "qwen3.5:9b"}]}
        monkeypatch.setattr(llm.httpx, "get", lambda url, **k: llm.httpx.Response(200, json=installes, request=llm.httpx.Request("GET", url)))
        assert llm.pick_backend() == ("http://127.0.0.1:11434", "qwen3.5:9b")
        assert [p["role"] for p in atelier.postes()] == ["tout"]
        installes["models"] = []
        with pytest.raises(llm.LLMError, match="aucun modèle installé"):
            llm.pick_backend()
    finally:
        monkeypatch.undo()
        importlib.reload(config)
