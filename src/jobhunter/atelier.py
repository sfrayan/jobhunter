"""L'atelier : tâches confiées à l'équipe d'agents, messages qu'ils échangent, appels à l'IA suivis en direct.

Tout ce qui s'affiche ici vient d'un enregistrement réel : rien n'est simulé pour faire joli.
"""
import json
import re
import threading
import time
from contextlib import contextmanager

import httpx

from . import config, db

# Qui fait quoi. « ia » : le modèle local répond ; « programme » : des règles fixes ou un automate, sur le PC de Job Hunter.
AGENTS = {
    "Chef": ("ia", "répartit vos demandes"), "Lecteur": ("ia", "lit les annonces et les CV"),
    "Stratège": ("ia", "choisit quoi mettre en avant"), "Rédacteur": ("ia", "écrit"),
    "Relecteur": ("ia", "compare chaque phrase à votre profil"), "Coach": ("ia", "prépare l'entretien"),
    "Assistant": ("ia", "discute avec vous et consulte l'app"),
    "Contrôleur": ("programme", "applique les règles fixes"), "Navigateur": ("programme", "remplit les formulaires dans Edge"),
}
HANDLERS: dict = {}  # type de tâche -> fonction(tâche) -> résultat ; rempli par pipeline
KEEP_CALLS = 400

_here = threading.local()
_stop: set[str] = set()
LIVES: list["Call"] = []  # appels à l'IA en cours, du plus ancien au plus récent
_sujets: dict[str, threading.RLock] = {}
_sujets_lock = threading.Lock()


def live(task: str | None = None) -> "Call | None":
    """L'appel en cours le plus ancien, ou celui de cette tâche."""
    return next((c for c in list(LIVES) if task is None or c.task == task), None)


def seul(sujet: str) -> threading.RLock:
    """Verrou d'une offre ou d'un dossier : plusieurs tâches avancent ensemble, mais jamais deux sur le même."""
    with _sujets_lock:
        return _sujets.setdefault(sujet, threading.RLock())


class Stopped(RuntimeError):
    def __init__(self):
        super().__init__("Arrêté à votre demande.")


# --- Tâches -----------------------------------------------------------------

def create(kind: str, title: str, subject: str = "", request: dict | None = None, author: str = "vous", status: str = "attente") -> str:
    tid = db.ulid()
    with db.connect() as con:
        con.execute("INSERT INTO tasks (id,kind,subject,title,request,author,status,created) VALUES (?,?,?,?,?,?,?,?)",
                    (tid, kind, subject, title[:160], json.dumps(request or {}, ensure_ascii=False), author, status, db.now()))
    return tid


def run(tid: str) -> None:
    """Exécute une tâche en attente. Sans effet si elle a déjà été prise : on peut la proposer deux fois."""
    with db.connect() as con:
        if con.execute("UPDATE tasks SET status='en_cours', started=? WHERE id=? AND status='attente'", (db.now(), tid)).rowcount != 1:
            return
        task = dict(con.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone())
    task["request"] = json.loads(task["request"])
    with inside(tid):
        status, error, result = "finie", None, None
        try:
            with seul(task["subject"] or tid):
                check_stop()
                result = HANDLERS[task["kind"]](task)
        except Stopped as e:
            status, error = "arretee", str(e)
        except Exception as e:  # le fil de travail ne doit jamais mourir en silence
            status, error = "erreur", str(e)[:500]
        if error:
            say("vous", error, "Contrôleur")
    _stop.discard(tid)
    finish(tid, status, error, result)


def finish(tid: str, status: str, error: str | None = None, result: dict | None = None) -> None:
    with db.connect() as con:
        con.execute("UPDATE tasks SET status=?, error=?, result=?, ended=? WHERE id=?",
                    (status, error, json.dumps(result, ensure_ascii=False) if result else None, db.now(), tid))


@contextmanager
def inside(tid: str | None):
    before, _here.task = getattr(_here, "task", None), tid
    try:
        yield
    finally:
        _here.task = before


def stop(tid: str) -> None:
    _stop.add(tid)


def check_stop() -> None:
    if getattr(_here, "task", None) in _stop:
        raise Stopped


def say(to: str, text: str, sender: str, task: str | None = None) -> None:
    """Message d'un agent à un autre. Hors d'une tâche, il n'y a personne pour l'entendre."""
    task = task or getattr(_here, "task", None)
    if task and text.strip():
        with db.connect() as con:
            con.execute("INSERT INTO messages (task_id,at,sender,recipient,text) VALUES (?,?,?,?,?)",
                        (task, db.now(), sender, to, text.strip()[:6000]))


# --- Appels à l'IA ----------------------------------------------------------

def readable(output: str) -> str:
    """Texte lisible d'un JSON encore incomplet : les valeurs, sans les clés ni la ponctuation."""
    out = []
    for m in re.finditer(r'"((?:[^"\\]|\\.)*)("?)(\s*:)?', output, re.S):
        if m[3] or not m[1].strip():
            continue
        try:
            out.append(json.loads(f'"{m[1]}"', strict=False))
        except ValueError:
            out.append(m[1])
    return "\n\n".join(out)


class Call:
    """Un appel au modèle, visible pendant qu'il écrit puis conservé."""

    def __init__(self, agent: str, doing: str, url: str, model: str, prompt: str, raw: bool = False):
        self.agent, self.doing, self.url, self.model, self.prompt = agent, doing, url, model, prompt
        self.raw = raw  # texte libre, et non du JSON
        self.machine, self.task = config.machine(url), getattr(_here, "task", None)
        self.start, self.first, self.pieces, self.n = time.time(), 0.0, [], 0
        self.served = ""  # qui a répondu derrière un relais, s'il le dit
        check_stop()

    def __enter__(self):
        LIVES.append(self)
        return self

    def add(self, piece: str) -> None:
        check_stop()
        self.first = self.first or time.time()
        self.pieces.append(piece)
        self.n += 1

    def snapshot(self) -> dict:
        now, text = time.time(), "".join(self.pieces)
        wrote = now - self.first if self.first else 0
        return {"agent": self.agent, "quoi": self.doing, "machine": self.machine, "servi": self.served, "modele": self.model, "tache": self.task,
                "texte": (text if self.raw else readable(text))[-6000:], "jetons": self.n, "secondes": round(now - self.start),
                "vitesse": round(self.n / wrote) if wrote > .5 else 0}

    def done(self, stats: dict) -> None:
        self.stats = stats

    def __exit__(self, kind, error, _):
        LIVES.remove(self)
        s = getattr(self, "stats", {})
        eval_s = s.get("eval_duration", 0) / 1e9
        with db.connect() as con:
            con.execute("INSERT INTO calls (task_id,at,agent,doing,machine,model,gpu,prompt,output,tokens_in,tokens_out,seconds,speed,status) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (self.task, db.now(), self.agent, self.doing, self.machine, s.get("model") or self.model,
                         gpu_share(self.url, self.model) if s else None, self.prompt, "".join(self.pieces),
                         s.get("prompt_eval_count"), s.get("eval_count"), round(time.time() - self.start, 1),
                         round(s.get("eval_count", 0) / eval_s, 1) if eval_s else None,
                         "ok" if not kind else "arrete" if kind is Stopped else f"erreur : {error}"[:300]))
            con.execute("DELETE FROM calls WHERE id <= (SELECT MAX(id) FROM calls) - ?", (KEEP_CALLS,))


_atomic: dict[str, tuple[float, list[str]]] = {}
_locked: set[str] = set()  # serveurs Atomic Chat qui répondent, mais refusent notre clé


def atomic_model(url: str, wanted: str = "") -> str | None:
    """Modèle proposé par Atomic Chat, ou None s'il n'est pas lancé. Réponse gardée une minute : son absence ne doit rien ralentir."""
    at, names = _atomic.get(url, (0, []))
    if time.time() - at > 60:
        try:
            r = httpx.get(f"{url}/models", headers=config.atomic_headers(), timeout=httpx.Timeout(3, connect=.8))
            (_locked.add if getattr(r, "status_code", 200) in (401, 403) else _locked.discard)(url)
            r.raise_for_status()
            names = [m["id"] for m in r.json().get("data", [])]
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            names = []
        _atomic[url] = (time.time(), names)
    return next((n for n in names if n == wanted or not wanted and "qwen4" in n.lower()), None)


def atomic_locked(url: str) -> bool:
    """Atomic Chat tourne mais demande une clé absente ou fausse. À lire après atomic_model."""
    return url in _locked


def atomic_pause(url: str, seconds: int = 300) -> None:
    """Atomic Chat vient d'échouer : on l'ignore quelques minutes, Ollama prend la suite."""
    _atomic[url] = (time.time() + seconds - 60, [])


def loaded(url: str, timeout: float = 1.5) -> list[dict] | None:
    """Modèles en mémoire sur ce serveur Ollama, selon lui-même. None s'il ne répond pas."""
    try:
        r = httpx.get(f"{url}/api/ps", timeout=timeout)
        r.raise_for_status()
        return r.json().get("models") or []
    except (httpx.HTTPError, ValueError):
        return None


def gpu_share(url: str, model: str) -> int | None:
    """Part du modèle tenue dans la mémoire de la carte graphique, en %."""
    for m in loaded(url) or []:
        if m.get("name", "").removesuffix(":latest") == model.removesuffix(":latest") and m.get("size"):
            return round(100 * m.get("size_vram", 0) / m["size"])
    return None


_machines: tuple[float, list] = (0, [])
_probe = threading.Lock()


def postes() -> list[dict]:
    """Les PC à montrer dans l'atelier. Sur un seul PC : un seul poste, qui fait tout."""
    if config.UN_SEUL_PC:
        return [{"nom": config.NOM_IA, "role": "tout", "url": config.IA_URL, "modele": config.PRINCIPAL[1]}]
    local = config.SECOURS if config.est_local(config.SECOURS[0]) else ("", "")
    return [{"nom": config.NOM_IA, "role": "ia", "url": config.IA_URL, "modele": config.PRINCIPAL[1]},
            {"nom": config.NOM_LOCAL, "role": "local", "url": local[0], "modele": local[1]}]


def machines() -> list[dict]:
    """État des PC, rafraîchi au plus toutes les 4 secondes."""
    global _machines
    with _probe:
        if time.time() - _machines[0] > 4:
            out = []
            for p in postes():
                url = p["url"]
                ps = loaded(url, .8) if url else None
                m = next(iter(ps or []), None)
                atomic = atomic_model(*config.ATOMIC) if p["role"] != "local" and config.ATOMIC[0] else None
                base = {"nom": p["nom"], "role": p["role"]}
                if atomic:
                    out.append({**base, "joignable": True, "modele": atomic, "charge": None, "moteur": "Atomic Chat"})
                    continue
                out.append({**base, "joignable": ps is not None, "modele": p["modele"] or (m or {}).get("name", ""), "secours": bool(p["modele"]),
                            "charge": m and {"nom": m["name"], "go": round(m.get("size", 0) / 1e9, 1),
                                             "carte": round(100 * m.get("size_vram", 0) / m["size"]) if m.get("size") else 0}})
            _machines = (time.time(), out)
        return _machines[1]


# --- Lecture pour l'écran ---------------------------------------------------

def day_start() -> str:
    """Minuit, heure de ce PC, dans le format des dates enregistrées."""
    from datetime import datetime, timezone
    return datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat(timespec="seconds")


def state(after: int = 0) -> dict:
    calls = list(LIVES)
    with db.connect() as con:
        tasks = [dict(r) for r in con.execute(
            "SELECT id,kind,title,author,status,error,created,started,ended FROM tasks "
            "ORDER BY status='en_cours' DESC, status='attente' DESC, id DESC LIMIT 10")]
        msgs = [dict(r) for r in con.execute(
            "SELECT * FROM (SELECT m.*, t.title FROM messages m JOIN tasks t ON t.id=m.task_id WHERE m.id>? ORDER BY m.id DESC LIMIT 40) ORDER BY id",
            (after,))]
        today = {r["machine"]: dict(r) for r in con.execute(
            "SELECT machine, COUNT(*) appels, COALESCE(SUM(tokens_out),0) jetons, ROUND(AVG(speed)) vitesse, MIN(gpu) carte FROM calls WHERE at>=? "
            "AND status='ok' GROUP BY machine", (day_start(),))}
        site = con.execute("SELECT o.extracted, a.state FROM applications a JOIN offers o ON o.id=a.offer_id "
                           "WHERE a.state IN ('sur_site','a_terminer') ORDER BY a.state='sur_site' DESC LIMIT 1").fetchone()
    for m in msgs:
        m["genre"] = AGENTS.get(m["sender"], ("personne",))[0]
    direct = calls[0].snapshot() if calls else None
    if direct:
        direct["titre"] = next((t["title"] for t in tasks if t["id"] == direct["tache"]), "")
    return {"machines": machines(), "direct": direct, "autres": [{"agent": c.agent, "quoi": c.doing, "servi": c.served} for c in calls[1:]], "taches": tasks, "messages": msgs, "jour": today,
            "site": {"entreprise": json.loads(site["extracted"])["entreprise"], "etat": site["state"]} if site else None}
