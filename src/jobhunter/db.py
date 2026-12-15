"""SQLite (WAL) : profil, offres, candidatures, versions, approbations, journal."""
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS facts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL CHECK (kind IN ('experience','competence','certification','formation','langue','projet')),
  label TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
  start TEXT NOT NULL DEFAULT '', end TEXT NOT NULL DEFAULT '',
  proof TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS offers (
  id TEXT PRIMARY KEY, source TEXT NOT NULL, url TEXT NOT NULL DEFAULT '',
  raw_text TEXT NOT NULL, dedupe_key TEXT, duplicate_of TEXT,
  extracted TEXT, score INTEGER, score_detail TEXT,
  status TEXT NOT NULL DEFAULT 'decouverte', error TEXT, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS applications (
  id TEXT PRIMARY KEY, offer_id TEXT NOT NULL UNIQUE REFERENCES offers(id),
  state TEXT NOT NULL, recipient TEXT NOT NULL DEFAULT '', error TEXT, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS documents (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  application_id TEXT NOT NULL REFERENCES applications(id),
  kind TEXT NOT NULL CHECK (kind IN ('cv','lettre','email')), version INTEGER NOT NULL,
  content TEXT NOT NULL, sha256 TEXT NOT NULL, reason TEXT NOT NULL, created TEXT NOT NULL,
  UNIQUE (application_id, kind, version));
CREATE TABLE IF NOT EXISTS approvals (
  nonce TEXT PRIMARY KEY, application_id TEXT NOT NULL REFERENCES applications(id),
  payload TEXT NOT NULL, token TEXT NOT NULL, created TEXT NOT NULL, consumed TEXT);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, actor TEXT NOT NULL,
  action TEXT NOT NULL, subject TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, subject TEXT NOT NULL DEFAULT '', title TEXT NOT NULL,
  request TEXT NOT NULL DEFAULT '{}', author TEXT NOT NULL, status TEXT NOT NULL,
  result TEXT, error TEXT, created TEXT NOT NULL, started TEXT, ended TEXT);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL REFERENCES tasks(id),
  at TEXT NOT NULL, sender TEXT NOT NULL, recipient TEXT NOT NULL, text TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS chats (id TEXT PRIMARY KEY, title TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS chat_messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
  at TEXT NOT NULL, role TEXT NOT NULL, text TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT, at TEXT NOT NULL, agent TEXT NOT NULL, doing TEXT NOT NULL,
  machine TEXT NOT NULL, model TEXT NOT NULL, gpu INTEGER, prompt TEXT NOT NULL, output TEXT NOT NULL,
  tokens_in INTEGER, tokens_out INTEGER, seconds REAL, speed REAL, status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS deductions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, term TEXT NOT NULL, fact_id INTEGER NOT NULL REFERENCES facts(id),
  quote TEXT NOT NULL, offer_id TEXT NOT NULL DEFAULT '', created TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS trouvees (
  id TEXT PRIMARY KEY, source TEXT NOT NULL, site TEXT NOT NULL DEFAULT '', titre TEXT NOT NULL, entreprise TEXT NOT NULL DEFAULT '',
  lieu TEXT NOT NULL DEFAULT '', contrat TEXT NOT NULL DEFAULT '', salaire TEXT NOT NULL DEFAULT '', publie TEXT NOT NULL DEFAULT '',
  url TEXT NOT NULL, texte TEXT NOT NULL DEFAULT '', complet INTEGER NOT NULL DEFAULT 0, pertinence INTEGER,
  masquee INTEGER NOT NULL DEFAULT 0, offer_id TEXT, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS entreprises (
  siret TEXT PRIMARY KEY, nom TEXT NOT NULL, enseigne TEXT NOT NULL DEFAULT '', secteur TEXT NOT NULL DEFAULT '',
  ville TEXT NOT NULL DEFAULT '', cp TEXT NOT NULL DEFAULT '', departement TEXT NOT NULL DEFAULT '', effectif TEXT NOT NULL DEFAULT '',
  potentiel REAL NOT NULL DEFAULT 0, fort INTEGER NOT NULL DEFAULT 0, rome TEXT NOT NULL DEFAULT '',
  statut TEXT NOT NULL DEFAULT 'nouvelle', offer_id TEXT, vu TEXT NOT NULL, created TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
  BEGIN SELECT RAISE(ABORT, 'journal en ajout seul'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
  BEGIN SELECT RAISE(ABORT, 'journal en ajout seul'); END;
"""

# Transitions autorisées : toute autre transition est une erreur de programme.
TRANSITIONS = {
    "preparation": {"a_valider", "erreur"},
    "erreur": {"preparation", "refusee"},
    "a_valider": {"preparation", "validee", "refusee", "en_attente", "postulee_manuellement"},
    "en_attente": {"a_valider", "refusee"},
    "validee": {"envoi_simule", "sur_site", "a_revalider"},
    "sur_site": {"postulee_site", "a_terminer", "a_revalider"},
    "a_terminer": {"postulee_site", "postulee_manuellement", "a_revalider"},
    "a_revalider": {"preparation", "validee", "refusee", "en_attente", "postulee_manuellement"},
    "refusee": {"a_valider"},
    "envoi_simule": {"a_valider"},
    "postulee_manuellement": {"entretien", "refus_recu", "acceptee", "a_revalider"},
    "postulee_site": {"entretien", "refus_recu", "acceptee"},
    "entretien": {"refus_recu", "acceptee"},
    "refus_recu": {"entretien"},
    "acceptee": {"entretien"},
}
SENT = ("postulee_site", "postulee_manuellement", "entretien", "refus_recu", "acceptee")  # candidature réellement partie


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


_B32 = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def ulid() -> str:
    n = (int(time.time() * 1000) << 80) | int.from_bytes(os.urandom(10), "big")
    return "".join(_B32[(n >> s) & 31] for s in range(125, -1, -5))


@contextmanager
def connect():
    con = sqlite3.connect(config.DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        with con:
            yield con
    finally:
        con.close()


def init() -> None:
    config.ensure_dirs()
    with connect() as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(SCHEMA)
        # Ancien nom des compétences cochées, qui s'affichait tel quel sur le CV.
        con.execute("UPDATE facts SET label='Autres compétences' WHERE kind='competence' AND label='Compétences confirmées par vous'")
        if "offer_id" not in {r[1] for r in con.execute("PRAGMA table_info(entreprises)")}:  # table créée avant les candidatures spontanées
            con.execute("ALTER TABLE entreprises ADD COLUMN offer_id TEXT")
        # Les compétences déduites par l'IA s'ajoutaient seules et gonflaient le profil (« Support applicatif N2 » tiré d'un
        # dépannage de postes) : elles redeviennent des propositions, à confirmer une par une. Une seule fois.
        if not get_setting(con, "deductions_a_confirmer"):
            n = con.execute("UPDATE deductions SET active=? WHERE active=1", (PROPOSED,)).rowcount
            put_setting(con, "deductions_a_confirmer", {"fait": now(), "remises": n})
            if n:
                put_setting(con, "refaire_dossiers", "compétences déduites remises à confirmer")


def log(con, actor: str, action: str, subject: str, **detail) -> None:
    con.execute("INSERT INTO events (at,actor,action,subject,detail) VALUES (?,?,?,?,?)",
                (now(), actor, action, subject, json.dumps(detail, ensure_ascii=False)))


def set_state(con, app_id: str, new: str, actor: str, error: str | None = None, **detail) -> None:
    old = con.execute("SELECT state FROM applications WHERE id=?", (app_id,)).fetchone()["state"]
    if new not in TRANSITIONS[old]:
        raise ValueError(f"Transition interdite : {old} -> {new}")
    con.execute("UPDATE applications SET state=?, error=? WHERE id=?", (new, error, app_id))
    log(con, actor, "etat", app_id, de=old, vers=new, **detail)


def get_setting(con, key: str, default=""):
    row = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default


def put_setting(con, key: str, value) -> None:
    con.execute("INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value, ensure_ascii=False)))


# missions, projet, rome : réglages du métier (voir metiers.py) ; vides, ils sont déduits du titre du CV.
IDENTITY_DEFAULT = {"nom": "", "email": "", "telephone": "", "ville": "", "titre": "",
                    "permis_b": "", "salaire_min": "", "contrats": "CDI, CDD, alternance, POEI",
                    "villes_ok": "", "diplome": "", "exclusions": "", "missions": "", "projet": "", "rome": ""}


def identity(con) -> dict:
    return {**IDENTITY_DEFAULT, **get_setting(con, "identite", {})}


PROPOSED = 2  # deductions.active : 1 confirmée par vous, 0 retirée, 2 proposée par l'IA (jamais utilisée avant votre coche)


def proposals(con, offer_id: str = "") -> list[dict]:
    """Compétences que l'IA a reconnues dans le parcours, en attente de votre confirmation."""
    sql = ("SELECT d.id, d.term, d.quote, d.offer_id, f.label FROM deductions d JOIN facts f ON f.id=d.fact_id "
           "WHERE d.active=? AND f.active=1")
    args: tuple = (PROPOSED,)
    if offer_id:
        sql, args = sql + " AND d.offer_id=?", (PROPOSED, offer_id)
    return [dict(r) for r in con.execute(sql + " ORDER BY f.label, d.id", args)]


def facts(con) -> list[dict]:
    """Faits actifs. `ajouts` : compétences d'annonces que l'IA a reconnues dans ce fait, citation à l'appui."""
    out = [dict(r) for r in con.execute("SELECT * FROM facts WHERE active=1 ORDER BY kind, start DESC, id")]
    added: dict[int, list[dict]] = {}
    for r in con.execute("SELECT id,term,fact_id,quote FROM deductions WHERE active=1 ORDER BY id"):
        added.setdefault(r["fact_id"], []).append(dict(r))
    for f in out:
        f["ajouts"] = added.get(f["id"], [])
    return out


def latest_doc(con, app_id: str, kind: str):
    return con.execute("SELECT * FROM documents WHERE application_id=? AND kind=? "
                       "ORDER BY version DESC LIMIT 1", (app_id, kind)).fetchone()
