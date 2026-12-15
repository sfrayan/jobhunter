"""Le code est sauvegardé avec les données : historique git complet, plus ce qui n'est pas encore commité."""
import shutil
import subprocess
import zipfile

import pytest

from jobhunter import sauvegarde

GIT = shutil.which("git")


def git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


@pytest.mark.skipif(not GIT, reason="git absent")
def test_code_sauvegarde_et_restaurable(tmp_path):
    repo = tmp_path / "projet"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.name", "test")
    git(repo, "config", "user.email", "test@localhost")
    (repo / "app.py").write_text("v = 1\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "premier")
    (repo / "app.py").write_text("v = 2\n", encoding="utf-8")  # modifié, pas commité
    (repo / "neuf.py").write_text("x = 0\n", encoding="utf-8")  # nouveau, pas commité
    work = tmp_path / "tmp"
    work.mkdir()
    zpath = tmp_path / "s.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        assert sauvegarde.add_code(z, work, repo)
    with zipfile.ZipFile(zpath) as z:
        names = set(z.namelist())
        assert {"code/jobhunter.bundle", "code/non_enregistre.patch", "code/nouveaux/neuf.py"} <= names
        assert "v = 2" in z.read("code/non_enregistre.patch").decode()
        z.extract("code/jobhunter.bundle", tmp_path / "x")
    clone = tmp_path / "restaure"
    subprocess.run(["git", "clone", "-q", str(tmp_path / "x" / "code" / "jobhunter.bundle"), str(clone)], check=True)
    assert (clone / "app.py").read_text(encoding="utf-8") == "v = 1\n"


def test_sans_depot_git_pas_de_code(tmp_path):
    with zipfile.ZipFile(tmp_path / "s.zip", "w") as z:
        assert not sauvegarde.add_code(z, tmp_path, tmp_path)
