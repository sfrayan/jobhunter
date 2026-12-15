"""Les tests ignorent les réglages de la machine (reglages.env, variables JOBHUNTER_*) : ils posent les leurs,
avant le premier import de jobhunter. Configuration à deux serveurs, pour éprouver aussi Atomic Chat et le secours."""
import os

for _k in [k for k in os.environ if k.startswith("JOBHUNTER_")]:
    del os.environ[_k]
os.environ.update({
    "JOBHUNTER_REGLAGES": os.path.join(os.path.dirname(__file__), "pas-de-reglages.env"),
    "JOBHUNTER_IA_URL": "http://ia.test:11434",
    "JOBHUNTER_MODELES": "modele-test",
    "JOBHUNTER_ATOMIC_URL": "http://ia.test:1337/v1",
    "JOBHUNTER_SECOURS_URL": "http://127.0.0.1:11434",
    "JOBHUNTER_SECOURS_MODELE": "secours-test",
})
