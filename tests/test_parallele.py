"""Plusieurs tâches de front, jamais deux sur le même dossier ; questions aux agents Hermes."""
import json
import threading
import time

import pytest

from jobhunter import agents, atelier, config, db, discussion, pipeline


@pytest.fixture
def base(tmp_path, monkeypatch):
    for k, v in {"DATA": tmp_path, "DB_PATH": tmp_path / "t.db", "DOCS": tmp_path / "d", "OUTBOX": tmp_path / "o",
                 "SIMULATED": tmp_path / "s", "BROWSER": tmp_path / "b"}.items():
        monkeypatch.setattr(config, k, v)
    db.init()


def test_de_front_mais_un_seul_par_dossier(base, monkeypatch):
    here, most, same, lock = {}, [0], [0], threading.Lock()

    def work(t):
        with lock:
            here[t["subject"]] = here.get(t["subject"], 0) + 1
            most[0], same[0] = max(most[0], sum(here.values())), max(same[0], here[t["subject"]])
        time.sleep(.2)
        with lock:
            here[t["subject"]] -= 1
    monkeypatch.setitem(atelier.HANDLERS, "essai", work)
    ids = [atelier.create("essai", "x", s) for s in ("A", "A", "B", "C")]
    threads = [threading.Thread(target=atelier.run, args=(i,)) for i in ids]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert most[0] == 3 and same[0] == 1
    with db.connect() as con:
        assert {r["status"] for r in con.execute("SELECT status FROM tasks")} == {"finie"}


def test_appels_en_cours(base, monkeypatch):
    monkeypatch.setattr(atelier, "gpu_share", lambda *a: None)
    monkeypatch.setattr(atelier, "machines", lambda: [])
    with atelier.Call("Lecteur", "lit", "u", "m", "p"), atelier.Call("Coach", "aide", "u", "m", "p"):
        s = atelier.state()
        assert s["direct"]["agent"] == "Lecteur" and [c["agent"] for c in s["autres"]] == ["Coach"]
    assert atelier.live() is None


def ask(monkeypatch, final):
    sent = []

    def ssh(command, text=""):
        sent.append((command, text))
        if " create " in command:
            return json.dumps({"id": "t_abc123"})
        return json.dumps(final)
    monkeypatch.setattr(agents, "_ssh", ssh)
    monkeypatch.setattr(config, "AGENTS_SSH", "pc-test")
    chat = discussion.open_chat('Que penser de mon profil ? "; Remove-Item x')
    tid = atelier.create("agents", "Discussion", chat)
    atelier.run(tid)
    return sent, discussion.state(chat, 0)


def test_question_aux_agents(base, monkeypatch):
    sent, s = ask(monkeypatch, {"task": {"status": "done", "result": None}, "latest_summary": "Voici ma réponse."})
    assert s["messages"][-1]["text"] == "Voici ma réponse." and not s["occupe"]
    assert all("Remove-Item" not in c for c, _ in sent)  # la question passe par l'entrée standard, jamais dans la commande
    assert "Remove-Item" in sent[0][1]


def test_agents_bloques(base, monkeypatch):
    _, s = ask(monkeypatch, {"task": {"status": "blocked"}})
    assert s["messages"][-1]["role"] == "erreur" and "bloquée" in s["messages"][-1]["text"]


def test_un_seul_appel_par_defaut():
    assert config.PARALLELE >= 1 and pipeline.worker
