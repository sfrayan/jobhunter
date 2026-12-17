"""Sans argument : le tableau de bord.
« tache … » : confie une demande à l'équipe locale et attend la réponse.
« ia "consigne" fichier… » : fait lire ou écrire l'IA locale, pour économiser les jetons de Claude. Tout se voit dans l'atelier."""
import json
import sys
import time
from pathlib import Path


def task(request: str, kind: str = "libre", **more) -> int:
    """Dépose la demande dans la base ; c'est le tableau de bord, déjà lancé, qui la fait travailler."""
    from . import atelier, db
    db.init()
    tid = atelier.create(kind, request, request={"demande": request, **more}, author="claude")
    seen, end = 0, time.time() + 600
    while time.time() < end:
        time.sleep(1)
        with db.connect() as con:
            t = con.execute("SELECT status,result,error FROM tasks WHERE id=?", (tid,)).fetchone()
            for m in con.execute("SELECT * FROM messages WHERE task_id=? AND id>? ORDER BY id", (tid, seen)).fetchall():
                seen = m["id"]
                print(f"[{m['sender']} -> {m['recipient']}] {m['text']}\n", flush=True)
        if t["status"] in ("finie", "erreur", "arretee"):
            print("RÉPONSE :", json.loads(t["result"])["texte"] if t["result"] else t["error"])
            with db.connect() as con:
                used = con.execute("SELECT machine, SUM(tokens_in) lus, SUM(tokens_out) ecrits FROM calls WHERE task_id=? GROUP BY machine", (tid,)).fetchall()
            print("\n".join(f"({u['machine']} : {u['lus']} jetons lus, {u['ecrits']} écrits)" for u in used), file=sys.stderr)
            return t["status"] != "finie"
    print("Pas de réponse en 10 minutes : le tableau de bord est-il lancé ?")
    return 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["tache"] and len(sys.argv) > 2:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.exit(task(" ".join(sys.argv[2:])))
    if sys.argv[1:2] == ["ia"] and len(sys.argv) > 2:
        sys.stdout.reconfigure(encoding="utf-8")
        files = "\n\n".join(f"### {p}\n{Path(p).read_text(encoding='utf-8')}" for p in sys.argv[3:])
        if len(files) > 48000:
            sys.exit(f"Trop long : {len(files)} caractères, 48 000 au plus. Découpez.")
        sys.exit(task(sys.argv[2][:1500], "texte", consigne=sys.argv[2], documents=files))
    import uvicorn

    from . import config
    adresse = f"http://127.0.0.1:{config.PORT}"
    print(f"Job Hunter : {adresse}  (fermez cette fenêtre pour l'arrêter)")
    if config.RESEAU:
        print("Ouvert aussi aux autres appareils du réseau local (PIN demandé une fois par appareil).")
    if "--ouvrir" in sys.argv:  # ouvre le navigateur une fois le serveur prêt
        import threading
        import webbrowser
        threading.Timer(2.5, webbrowser.open, [adresse]).start()
    uvicorn.run("jobhunter.web:app", host=config.HOTE, port=config.PORT, log_level="warning", server_header=False)
