"""Réglages. Tout se change par variable d'environnement, ou dans %USERPROFILE%\\.jobhunter\\reglages.env
(une ligne NOM=valeur par réglage ; voir reglages.exemple.env). Sans réglage, tout tourne sur ce PC."""
import os
from pathlib import Path

REGLAGES = Path(os.environ.get("JOBHUNTER_REGLAGES", Path.home() / ".jobhunter" / "reglages.env"))


def _charger(path: Path) -> None:
    """Lit le fichier de réglages. Une variable d'environnement déjà posée garde la priorité."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"'))


_charger(REGLAGES)
env = os.environ.get

DATA = Path(env("JOBHUNTER_DATA", Path.home() / ".jobhunter" / "data"))
DB_PATH = DATA / "jobhunter.db"
DOCS = DATA / "documents"
OUTBOX = DATA / "outbox"
KEY_FILE = DATA / "signature.key"
SIMULATED = DATA / "envois_simules"
BROWSER = DATA / "navigateur"
PORT = int(env("JOBHUNTER_PORT", "8000"))
# Par défaut, le tableau de bord n'écoute que ce PC (127.0.0.1). JOBHUNTER_HOTE=0.0.0.0 l'ouvre aux autres appareils
# du réseau local (un portable…) : chaque nouvel appareil doit alors taper le PIN une fois, et les adresses hors
# réseau local sont refusées. JOBHUNTER_NOMS : noms ou adresses de ce PC tapés dans le navigateur, en plus des siens.
HOTE = env("JOBHUNTER_HOTE", "127.0.0.1").strip()
RESEAU = HOTE not in ("127.0.0.1", "localhost", "::1")
NOMS = [n.strip() for n in env("JOBHUNTER_NOMS", "").split(",") if n.strip()]


def est_local(url: str) -> bool:
    return url.startswith(("http://127.0.0.1", "http://localhost", "http://[::1]"))


# L'IA : Ollama, sur ce PC par défaut. Les modèles sont essayés dans l'ordre ; aucun modèle indiqué = le premier installé.
IA_URL = env("JOBHUNTER_IA_URL", "http://127.0.0.1:11434").rstrip("/")
MODELES = [m.strip() for m in env("JOBHUNTER_MODELES", "").split(",") if m.strip()]
# Facultatif : un second Ollama, utilisé si le premier ne répond pas (s'il est sur ce PC, Job Hunter le démarre au besoin).
SECOURS = (env("JOBHUNTER_SECOURS_URL", "").rstrip("/"), env("JOBHUNTER_SECOURS_MODELE", ""))
# Facultatif : Atomic Chat (API au format OpenAI, adresse en /v1), essayé avant Ollama. Modèle vide = le premier « qwen4 » trouvé.
ATOMIC = (env("JOBHUNTER_ATOMIC_URL", "").rstrip("/"), env("JOBHUNTER_ATOMIC_MODEL", ""))

# Noms affichés. Sur un seul PC, tout s'appelle « Ce PC ».
NOM_LOCAL = env("JOBHUNTER_NOM_LOCAL", "") or "Ce PC"
NOM_IA = env("JOBHUNTER_NOM_IA", "") or (NOM_LOCAL if est_local(IA_URL) else "PC de l'IA")
NOM_SECOURS = env("JOBHUNTER_NOM_SECOURS", "") or (NOM_LOCAL if est_local(SECOURS[0]) else "PC de secours")
UN_SEUL_PC = est_local(IA_URL)

PRINCIPAL = (IA_URL, MODELES[0] if MODELES else "")
BACKENDS = ([ATOMIC] if ATOMIC[0] else []) + [(IA_URL, m) for m in MODELES or [""]] + ([SECOURS] if all(SECOURS) else [])


def atomic_headers() -> dict[str, str]:
    """Clé d'accès d'Atomic Chat, si vous en avez créé une : elle est lue dans un fichier, jamais affichée."""
    path = DATA / "atomic.cle"
    key = path.read_text(encoding="utf-8-sig").strip() if path.is_file() else ""
    return {"Authorization": f"Bearer {key}"} if key else {}


def machine(url: str) -> str:
    return {ATOMIC[0]: NOM_IA, IA_URL: NOM_IA, SECOURS[0]: NOM_SECOURS}.get(url, url)


NUM_CTX = 16384  # le même partout : en changer oblige Ollama à recharger le modèle
# Demandes envoyées à l'IA en même temps. 1 pour une seule carte graphique ; plus si l'IA sait en servir plusieurs à la fois
# (llama.cpp avec plusieurs places, plusieurs PC derrière un relais…).
PARALLELE = min(16, max(1, int(env("JOBHUNTER_IA_PARALLELE", "1") or 1)))
# Facultatif : des agents Hermes sur un autre PC, joints par SSH (nom d'hôte SSH, clé déjà en place). On peut alors leur
# poser une question depuis la page Discuter. L'agent qui reçoit la question peut la partager avec les autres.
AGENTS_SSH = env("JOBHUNTER_AGENTS_SSH", "").strip()
AGENTS_NOM = env("JOBHUNTER_AGENTS_NOM", "") or "les agents Hermes"
AGENTS_PROFIL = env("JOBHUNTER_AGENTS_PROFIL", "") or "default"
KEEP_ALIVE = "15m"  # un gros modèle met près d'une minute à se charger

APPROVAL_TTL_SECONDS = 300
DAILY_LIMIT = 10


def ensure_dirs() -> None:
    for d in (DATA, DOCS, OUTBOX, SIMULATED, BROWSER):
        d.mkdir(parents=True, exist_ok=True)
