"""Validation humaine : PIN, gel du dossier, jeton signé à usage unique."""
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import stat
import time

from . import config, db, pipeline, postuler

ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


class Refused(ValueError):
    pass


def hash_secret(value: str) -> str:
    salt = os.urandom(16)
    return salt.hex() + ":" + hashlib.scrypt(value.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=2**26).hex()


def verify_secret(value: str, stored: str) -> bool:
    salt, digest = stored.split(":")
    got = hashlib.scrypt(value.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=1, maxmem=2**26).hex()
    return hmac.compare_digest(got, digest)


def check_secret(name: str, value: str) -> None:
    """Vérifie mot de passe ou PIN ; 5 échecs bloquent 15 minutes."""
    with db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        stored = db.get_setting(con, name)
        fails = db.get_setting(con, name + "_echecs", {"n": 0, "jusqu_a": 0})
        if time.time() < fails["jusqu_a"]:
            raise Refused("Trop d'essais : réessayez dans quelques minutes.")
        ok = bool(stored) and verify_secret(value, stored)
        n = 0 if ok else fails["n"] + 1
        db.put_setting(con, name + "_echecs", {"n": n % 5, "jusqu_a": time.time() + 900 if n >= 5 else 0})
        if not ok:
            db.log(con, "inconnu", "secret_refuse", name)
    if not ok:
        raise Refused("Code incorrect.")


def _key() -> bytes:
    """Clé de signature. En mode réel, seul le compte Windows du service d'envoi pourra la lire."""
    try:
        with open(config.KEY_FILE, "xb") as f:
            f.write(secrets.token_bytes(32))
    except FileExistsError:
        pass
    return config.KEY_FILE.read_bytes()


def sign(payload: str) -> str:
    return hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()


def sha(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def approve(app_id: str, pin: str, seen: str, cgu: bool = False) -> str:
    """`seen` = empreinte du dossier affiché à l'écran : on ne valide que ce qu'on a vu."""
    check_secret("pin", pin)
    with db.connect() as con:
        con.execute("BEGIN IMMEDIATE")
        app = con.execute("SELECT * FROM applications WHERE id=?", (app_id,)).fetchone()
        if not app or app["state"] not in pipeline.EDITABLE:
            raise Refused("Ce dossier n'est pas en attente de validation.")
        if not hmac.compare_digest(seen, fingerprint(con, app_id)):
            raise Refused("Le dossier a changé depuis son affichage : relisez-le avant de valider.")
        offer = con.execute("SELECT url FROM offers WHERE id=?", (app["offer_id"],)).fetchone()
        via = postuler.channel(offer["url"]) if not app["recipient"] else {"mode": "email"}
        if via["mode"] == "email" and not ADDRESS.fullmatch(app["recipient"]):
            raise Refused("Adresse du destinataire invalide.")
        if via["mode"] in ("manuel", "aucun"):
            raise Refused("Pas d'envoi possible pour cette offre : ajoutez un destinataire ou postulez vous-même.")
        if via.get("cgu") and not cgu:
            raise Refused(f"Cochez l'accord sur les conditions de {via['site']} pour postuler.")
        problems = pipeline.blockers(con, app_id)
        if problems:
            raise Refused("Envoi bloqué : " + problems[0])
        today = con.execute("SELECT COUNT(*) c FROM approvals WHERE substr(consumed,1,10)=?", (db.now()[:10],)).fetchone()["c"]
        if today >= config.DAILY_LIMIT:
            raise Refused(f"Plafond quotidien atteint ({config.DAILY_LIMIT} envois).")

        nonce = secrets.token_hex(16)
        frozen = config.OUTBOX / nonce
        frozen.mkdir(parents=True)
        for kind, name in (("cv", "CV.pdf"), ("lettre", "Lettre_de_motivation.pdf")):
            version = db.latest_doc(con, app_id, kind)["version"]
            shutil.copyfile(config.DOCS / app_id / f"{kind}_v{version}.pdf", frozen / name)
        ident = db.identity(con)
        email = json.loads(db.latest_doc(con, app_id, "email")["content"])
        (frozen / "message.json").write_text(json.dumps(
            {"de": ident["email"], "a": app["recipient"], **email, "mode": via["mode"], "url": offer["url"],
             "nom": ident["nom"], "telephone": ident["telephone"], "cgu_acceptees": bool(cgu),
             "message_site": site_message(con, app_id)}, ensure_ascii=False), encoding="utf-8")
        files = {p.name: sha(p) for p in sorted(frozen.iterdir())}
        for p in frozen.iterdir():
            p.chmod(stat.S_IREAD)
        payload = json.dumps({"candidature": app_id, "nonce": nonce, "fichiers": files,
                              "expire": int(time.time()) + config.APPROVAL_TTL_SECONDS}, sort_keys=True)
        con.execute("INSERT INTO approvals VALUES (?,?,?,?,?,NULL)", (nonce, app_id, payload, sign(payload), db.now()))
        db.set_state(con, app_id, "validee", "humain", nonce=nonce, fichiers=files, destinataire=app["recipient"] or via["site"])
    return nonce


def site_message(con, app_id: str) -> str:
    """Texte du champ « message au recruteur » : la lettre, sans en-tête."""
    paras = [p["texte"] for p in json.loads(db.latest_doc(con, app_id, "lettre")["content"])]
    return "\n\n".join(["Madame, Monsieur,", *paras, "Je reste à votre disposition pour un entretien.",
                        "Cordialement,\n" + db.identity(con)["nom"]])


def fingerprint(con, app_id: str) -> str:
    """Empreinte de ce qui partira : dernières versions, fichiers PDF, destinataire ou adresse de l'annonce."""
    h = hashlib.sha256()
    row = con.execute("SELECT a.recipient, o.url FROM applications a JOIN offers o ON o.id=a.offer_id WHERE a.id=?", (app_id,)).fetchone()
    h.update(f"{row['recipient']}|{row['url']}".encode())
    for kind in ("cv", "lettre", "email"):
        d = db.latest_doc(con, app_id, kind)
        if d:
            h.update(f"|{kind}{d['version']}{d['sha256']}".encode())
            if kind != "email":
                h.update(sha(config.DOCS / app_id / f"{kind}_v{d['version']}.pdf").encode())
    return h.hexdigest()
