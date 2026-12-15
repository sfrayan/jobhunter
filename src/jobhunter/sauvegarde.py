"""Une sauvegarde par jour : la base, les documents et le code, dans un zip. Les 7 dernières sont gardées.

Le code y est sous forme de « bundle » git (tout l'historique en un fichier) : `git clone jobhunter.bundle jobhunter`
le restaure. Ce qui n'est pas encore commité est joint à part (non_enregistre.patch, nouveaux/).
"""
import shutil
import sqlite3
import subprocess
import tempfile
import zipfile
from contextlib import closing
from datetime import date
from pathlib import Path

from . import config, db

KEEP = 7
ROOT = Path(__file__).resolve().parents[2]  # dossier du projet (src/jobhunter/ -> racine)


def folder() -> Path:
    return config.DATA / "sauvegardes"


def existing() -> list[Path]:
    return sorted(folder().glob("jobhunter_*.zip"), reverse=True)


def daily() -> Path | None:
    """Crée la sauvegarde du jour si elle manque. La connexion du navigateur et la clé de signature n'y sont pas."""
    path = folder() / f"jobhunter_{date.today().isoformat()}.zip"
    if path.exists():
        return None
    folder().mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        copy = Path(tmp) / "jobhunter.db"
        with closing(sqlite3.connect(config.DB_PATH)) as src, closing(sqlite3.connect(copy)) as dst:
            src.backup(dst)
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(copy, "jobhunter.db")
            for f in config.DOCS.rglob("*"):
                if f.is_file():
                    z.write(f, Path("documents") / f.relative_to(config.DOCS))
            code = add_code(z, Path(tmp))
    part.replace(path)
    for old in existing()[KEEP:]:
        old.unlink()
    with db.connect() as con:
        db.log(con, "systeme", "sauvegarde", path.name, code=code)
    return path


def add_code(z: zipfile.ZipFile, tmp: Path, root: Path = ROOT) -> bool:
    """Ajoute le code au zip s'il est dans un dépôt git. Sans git, la sauvegarde des données se fait quand même."""
    git = shutil.which("git")
    if not git or not (root / ".git").exists():
        return False

    def run(*args):
        return subprocess.run([git, "-C", str(root), *args], capture_output=True, timeout=120,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    bundle = tmp / "jobhunter.bundle"
    try:
        if run("bundle", "create", str(bundle), "--all").returncode != 0:
            return False
        z.write(bundle, "code/jobhunter.bundle")
        if diff := run("diff", "HEAD", "--binary").stdout:
            z.writestr("code/non_enregistre.patch", diff)
        for name in run("ls-files", "--others", "--exclude-standard", "-z").stdout.decode("utf-8", "replace").split("\0"):
            if name and (root / name).is_file():
                z.write(root / name, Path("code/nouveaux") / name)
    except (OSError, subprocess.SubprocessError) as e:
        print("sauvegarde du code :", e)
        return False
    return True
