"""Service d'envoi. E-mails : SIMULATION, un .eml est écrit, aucun serveur SMTP n'est joint. Sites : envoi réel."""
import hashlib
import hmac
import json
import time
from email.message import EmailMessage
from email.policy import SMTP

from . import approval, config, db, postuler


def send(nonce: str) -> str:
    """Revérifie tout depuis les fichiers gelés. Renvoie le .eml écrit, ou "" si la fenêtre du site s'ouvre."""
    with db.connect() as con:
        row = con.execute("SELECT * FROM approvals WHERE nonce=?", (nonce,)).fetchone()
        if not row:
            raise approval.Refused("Approbation inconnue.")
        # Consommation atomique d'abord : un rejeu ou un second appel simultané échoue ici.
        if con.execute("UPDATE approvals SET consumed=? WHERE nonce=? AND consumed IS NULL",
                       (db.now(), nonce)).rowcount != 1:
            raise approval.Refused("Jeton déjà utilisé.")
    app_id = row["application_id"]
    try:
        content = _verify(row)
        msg = json.loads(content["message.json"])
        if msg["mode"] != "email":
            with db.connect() as con:
                db.set_state(con, app_id, "sur_site", "envoi", nonce=nonce, url=msg["url"])
            postuler.launch(app_id, content)
            return ""
        mail = EmailMessage(policy=SMTP)
        mail["From"], mail["To"], mail["Subject"] = msg["de"], msg["a"], msg["objet"]
        mail["X-JobHunter-Simulation"] = "non envoye"
        mail.set_content(msg["corps"])
        for name, data in content.items():
            if name != "message.json":
                mail.add_attachment(data, maintype="application", subtype="pdf", filename=name)
        path = config.SIMULATED / f"{app_id}_{nonce[:8]}.eml"
        path.write_bytes(mail.as_bytes())
    except Exception as e:
        with db.connect() as con:
            db.set_state(con, app_id, "a_revalider", "envoi", str(e)[:300], nonce=nonce)
        raise approval.Refused(f"Envoi refusé : {e}") from e
    with db.connect() as con:
        db.set_state(con, app_id, "envoi_simule", "envoi", nonce=nonce, fichier=path.name)
    return path.name


def _verify(row) -> dict[str, bytes]:
    if not hmac.compare_digest(approval.sign(row["payload"]), row["token"]):
        raise approval.Refused("signature invalide.")
    p = json.loads(row["payload"])
    if p["nonce"] != row["nonce"] or p["candidature"] != row["application_id"]:
        raise approval.Refused("jeton d'un autre dossier.")
    if time.time() > p["expire"]:
        raise approval.Refused("validation expirée.")
    folder = config.OUTBOX / row["nonce"]
    if {f.name for f in folder.iterdir()} != set(p["fichiers"]):
        raise approval.Refused("liste des pièces modifiée après validation.")
    # Lire une seule fois : ce qui est vérifié est exactement ce qui part.
    content = {name: (folder / name).read_bytes() for name in p["fichiers"]}
    for name, data in content.items():
        if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), p["fichiers"][name]):
            raise approval.Refused(f"« {name} » a été modifié après validation.")
    return content
