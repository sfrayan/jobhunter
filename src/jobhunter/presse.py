"""Presse-papiers Windows, lu seulement quand la personne clique sur « Prendre l'annonce copiée »."""
import ctypes
import re
import sys
import time

JOB = re.compile(r"\b(cdi|cdd|alternance|interim|int[ée]rim|poste|missions?|profil|recrut\w*|emploi|candidat\w*|postuler|salaire|exp[ée]rience)\b", re.I)


def source_url(html: bytes) -> str:
    """Adresse de la page d'où vient la copie : les navigateurs la notent dans l'en-tête « HTML Format »."""
    m = re.search(rb"^SourceURL:(https?://[^\r\n]+)", html[:4000], re.M)
    return m[1].decode("utf-8", "ignore").strip() if m else ""


def only_link(text: str) -> str:
    """Le lien, si la copie ne contient que lui."""
    return text if re.fullmatch(r"https?://[^\s<>\"]{4,2000}", text) else ""


def looks_like_offer(text: str) -> bool:
    return len(text) >= 150 and len({w.lower() for w in JOB.findall(text)}) >= 3


def read() -> tuple[str, str]:
    """(texte, adresse de la page). Chaînes vides si le presse-papiers ne contient pas de texte."""
    if sys.platform != "win32":
        return "", ""
    user, kernel = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    user.GetClipboardData.restype = kernel.GlobalLock.restype = ctypes.c_void_p
    user.OpenClipboard.argtypes = kernel.GlobalLock.argtypes = kernel.GlobalUnlock.argtypes = kernel.GlobalSize.argtypes = [ctypes.c_void_p]
    kernel.GlobalSize.restype = ctypes.c_size_t
    user.RegisterClipboardFormatW.argtypes = [ctypes.c_wchar_p]

    def get(fmt: int) -> bytes:
        handle = user.GetClipboardData(fmt)
        at = handle and kernel.GlobalLock(handle)
        if not at:
            return b""
        try:
            return ctypes.string_at(at, kernel.GlobalSize(handle))
        finally:
            kernel.GlobalUnlock(handle)

    for _ in range(10):  # une autre application peut le tenir un instant
        if user.OpenClipboard(None):
            break
        time.sleep(.05)
    else:
        return "", ""
    try:
        text = get(13).decode("utf-16-le", "ignore").split("\0")[0]
        return text.replace("\r", "").strip(), source_url(get(user.RegisterClipboardFormatW("HTML Format")))
    finally:
        user.CloseClipboard()


def _empty() -> None:
    if sys.platform != "win32":
        return
    user = ctypes.WinDLL("user32")
    user.OpenClipboard.argtypes = [ctypes.c_void_p]
    for _ in range(10):
        if user.OpenClipboard(None):
            break
        time.sleep(.05)
    else:
        return
    try:
        user.EmptyClipboard()
    finally:
        user.CloseClipboard()


def forget_page() -> None:
    """Le bouton « Envoyer à Job Hunter » copie la page et sa clé : on les efface une fois reçues."""
    if read()[0].startswith("JOBHUNTER:"):
        _empty()
