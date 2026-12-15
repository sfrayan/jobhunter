"""Offres trouvées : annonces du métier cherchées dans les API officielles, puis dossier en un clic."""
import re
from urllib.parse import unquote

import httpx
from test_parcours import env, post  # noqa: F401

from jobhunter import db, lecture, recherche

FT = {"resultats": [
    {"id": "201ABC", "intitule": "Technicien support informatique H/F", "description": "Missions : support aux utilisateurs, "
     "gestion des incidents et tickets dans GLPI, déploiement de postes de travail. Compétences : Windows 11, Active Directory, "
     "Cisco. Débutant accepté, Bac+2. Salaire : 2 000 € brut par mois.", "dateCreation": "2026-12-14T08:00:00.000Z",
     "lieuTravail": {"libelle": "92 - NANTERRE"}, "entreprise": {"nom": "Exemplia"}, "typeContrat": "CDI",
     "salaire": {"libelle": "Mensuel de 2000 Euros"}, "origineOffre": {"urlOrigine": "https://candidat.francetravail.fr/offres/recherche/detail/201ABC"}},
    {"id": "201DEF", "intitule": "Technicien support informatique H/F", "description": "Même annonce, autre site.",
     "entreprise": {"nom": "Exemplia"}, "typeContrat": "CDI", "lieuTravail": {"libelle": "Nanterre"}},
    {"id": "201GHI", "intitule": "Technicien saisonnier", "description": "Saison d'hiver.", "typeContrat": "SAI",
     "entreprise": {"nom": "Station"}, "lieuTravail": {"libelle": "75 - Paris"}}]}
AZ = {"results": [{"id": "999", "title": "<strong>Technicien</strong> helpdesk", "description": "Support N1, Windows, Intune…",
                   "redirect_url": "https://www.adzuna.fr/land/ad/999", "company": {"display_name": "Helpco"},
                   "location": {"display_name": "Paris"}, "created": "2026-12-15T06:00:00Z", "contract_type": "permanent",
                   "salary_min": 30000, "salary_max": 34000}]}
LBB = {"hits": 2, "items": [
    {"siret": "12345678900011", "company_name": "INFOGERANCE EXEMPLE", "office_name": "", "naf_label": "Conseil en systèmes et logiciels informatiques",
     "city": "Nanterre", "postcode": "92000", "department": "Hauts-de-Seine", "headcount_min": "20", "headcount_max": "49",
     "hiring_potential": 81.5, "is_high_potential": True, "rome": "I1401"},
    {"siret": "98765432100022", "company_name": "PETIT CABINET", "naf_label": "Activités comptables", "city": "Paris",
     "postcode": "75011", "headcount_min": "3", "headcount_max": "5", "hiring_potential": 12.0, "is_high_potential": False}]}


def fake_http(monkeypatch, calls):
    def fake_post(url, data=None, **k):
        calls.append(("token", data["scope"]))
        return httpx.Response(200, json={"access_token": "t"}, request=httpx.Request("POST", url))

    def fake_get(url, params=None, headers=None, **k):
        calls.append((url, dict(params)))
        body = LBB if "labonneboite" in url else FT if "francetravail" in url else AZ
        return httpx.Response(200, json=body, request=httpx.Request("GET", url))
    monkeypatch.setattr(recherche.httpx, "post", fake_post)
    monkeypatch.setattr(recherche.httpx, "get", fake_get)
    monkeypatch.setattr(recherche.time, "sleep", lambda s: None)


def csrf(env):
    return re.search(r'name="csrf" value="([^"]+)"', env.get("/recherche").text)[1]


def test_sans_cle_la_page_explique(env):
    r = env.get("/recherche")
    assert "Offres trouvées" in r.text and "réservée aux organismes" in r.text and "La Bonne Boîte" in r.text and "developer.adzuna.com" in r.text
    assert 'href="/recherche" aria-current="page"' in r.text  # dans le menu de gauche


def test_recherche_liste_puis_dossier_en_un_clic(env, monkeypatch):
    calls = []
    fake_http(monkeypatch, calls)
    monkeypatch.setattr(recherche, "run_in_background", recherche.run)
    secret = "cleSecrete-123456"
    r = env.post("/recherche/cles", data={"csrf": csrf(env), "source": "francetravail", "ident": "PAR_jobhunter_123", "cle": secret})
    assert "Clé enregistrée" in unquote(str(r.url))
    env.post("/recherche/cles", data={"csrf": csrf(env), "source": "adzuna", "ident": "abcd1234", "cle": "efgh5678ijkl"})
    page = env.get("/recherche").text
    assert secret not in page  # jamais réaffichée
    assert ("token", "api_offresdemploiv2 o2dsoffre") in calls
    ft = [p for u, p in calls if "offresdemploi" in str(u)]
    assert {p["departement"] for p in ft} == {"75,77,78,91,92", "93,94,95"} and ft[0]["publieeDepuis"] == "7"
    assert page.count("Technicien support informatique H/F") == 1  # même annonce sur deux sites : une seule ligne
    assert "Technicien saisonnier" not in page  # contrat absent de vos contrats souhaités
    assert "Technicien helpdesk</a>" in page and "30000 à 34000 € par an" in page
    assert 'href="https://candidat.francetravail.fr/offres/recherche/detail/201ABC" target="_blank" rel="noopener noreferrer"' in page
    # France Travail donne le texte complet : dossier sans lire de page
    r = env.post("/trouvees/ft:201ABC/preparer", data={"csrf": csrf(env)})
    assert "/offres/" in str(r.url)
    with db.connect() as con:
        o = con.execute("SELECT * FROM offers").fetchone()
        assert "GLPI" in o["raw_text"] and o["url"].endswith("201ABC")
        assert con.execute("SELECT offer_id FROM trouvees WHERE id='ft:201ABC'").fetchone()[0] == o["id"]
    assert "enregistré" in env.get("/recherche").text
    # relancer la recherche n'ajoute pas de doublon
    assert recherche.run()["nouvelles"] == 0


def test_resume_seul_l_ia_lit_la_page(env, monkeypatch):
    fake_http(monkeypatch, [])
    monkeypatch.setattr(recherche, "run_in_background", recherche.run)
    lus = []
    monkeypatch.setattr(lecture, "_FETCH", lambda url: lus.append(url) or FT["resultats"][0]["description"])
    env.post("/recherche/cles", data={"csrf": csrf(env), "source": "adzuna", "ident": "abcd1234", "cle": "efgh5678ijkl"})
    env.post("/trouvees/az:999/preparer", data={"csrf": csrf(env)})
    assert lus == ["https://www.adzuna.fr/land/ad/999"]
    with db.connect() as con:
        assert con.execute("SELECT offer_id FROM trouvees WHERE id='az:999'").fetchone()[0]


def test_masquer_et_cle_refusee(env, monkeypatch):
    fake_http(monkeypatch, [])
    monkeypatch.setattr(recherche, "run_in_background", recherche.run)
    env.post("/recherche/cles", data={"csrf": csrf(env), "source": "adzuna", "ident": "abcd1234", "cle": "efgh5678ijkl"})
    env.post("/trouvees/az:999/masquer", data={"csrf": csrf(env)})
    assert "Technicien helpdesk</a>" not in env.get("/recherche").text and "Technicien helpdesk</a>" in env.get("/recherche?tout=1").text
    r = env.post("/recherche/cles", data={"csrf": csrf(env), "source": "adzuna", "ident": "a b", "cle": "x"})
    assert "invalide" in unquote(str(r.url))

    def refuse(url, **k):
        return httpx.Response(401, request=httpx.Request("GET", url))
    monkeypatch.setattr(recherche.httpx, "get", refuse)
    out = recherche.run()
    assert out["erreurs"] and "Adzuna refuse" in out["erreurs"][0]


def test_api_offres_non_abonnee_le_dit(monkeypatch):
    def scope(url, data=None, **k):
        return httpx.Response(400, json={"error": "invalid_scope"}, request=httpx.Request("POST", url))
    monkeypatch.setattr(recherche.httpx, "post", scope)
    # Sans l'API des offres (réservée aux organismes), la clé sert à La Bonne Boîte : pas d'erreur côté offres…
    assert recherche.francetravail({"id": "PAR_x", "cle": "y"}, ["Technicien"], "idf", 7) == []
    try:  # … mais sans La Bonne Boîte non plus, on dit quoi faire
        recherche.companies({"id": "PAR_x", "cle": "y"}, "idf", ("I1401",))
    except ValueError as e:
        assert "La Bonne Boîte" in str(e) and "francetravail.io" in str(e)
    else:
        raise AssertionError("erreur attendue")

    def client(url, data=None, **k):
        return httpx.Response(400, json={"error": "invalid_client"}, request=httpx.Request("POST", url))
    monkeypatch.setattr(recherche.httpx, "post", client)
    try:
        recherche._ft_token({"id": "PAR_x", "cle": "y"})
    except ValueError as e:
        assert "refuse le couple identifiant + clé" in str(e) and "même application" in str(e)


def test_jooble_une_seule_cle(env, monkeypatch):
    sent = []

    def fake_post(url, json=None, **k):
        sent.append((str(url), json))
        recent = recherche.datetime.now(recherche.timezone.utc).isoformat(timespec="seconds")[:19]
        body = {"totalCount": 2, "jobs": [
            {"id": 77, "title": "Technicien <b>support</b> N1", "location": "Paris", "snippet": "Support Windows, GLPI…",
             "salary": "2 000 € - 2 300 €", "source": "hellowork.com", "type": "CDI", "link": "https://fr.jooble.org/desc/77",
             "company": "Jcorp", "updated": recent},
            {"id": 78, "title": "Vieille annonce", "location": "Paris", "snippet": "", "salary": "", "source": "x", "type": "",
             "link": "https://fr.jooble.org/desc/78", "company": "Old", "updated": "2020-01-01T00:00:00.0000000"}]}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))
    monkeypatch.setattr(recherche.httpx, "post", fake_post)
    monkeypatch.setattr(recherche, "run_in_background", recherche.run)
    page = env.get("/recherche").text
    assert "fr.jooble.org/api/about" in page and "Clé API" in page
    r = env.post("/recherche/cles", data={"csrf": csrf(env), "source": "jooble", "ident": "", "cle": "jbkey-1234abcd"})
    assert "Clé enregistrée" in unquote(str(r.url))
    assert sent and sent[0][0] == "https://fr.jooble.org/api/jbkey-1234abcd" and sent[0][1]["location"] == "Paris" and sent[0][1]["radius"] == "40"
    assert all(u == sent[0][0] for u, _ in sent)  # une seule adresse, celle de la France
    page = env.get("/recherche").text
    assert "Technicien support N1</a>" in page and "via hellowork.com" in page and "CDI" in page
    assert "Vieille annonce" not in page and "jbkey-1234abcd" not in page

    def quota(url, json=None, **k):
        return httpx.Response(429, request=httpx.Request("POST", url))
    monkeypatch.setattr(recherche.httpx, "post", quota)
    assert "limite de 100" in recherche.run()["erreurs"][0]


def test_jooble_cle_d_un_autre_pays(monkeypatch):
    urls = []

    def refuse(url, **k):
        urls.append(url)
        return httpx.Response(403, request=httpx.Request("POST", url))
    monkeypatch.setattr(recherche.httpx, "post", refuse)
    try:
        recherche.jooble({"cle": "k-1234"}, ["a"], "idf", 7)
    except ValueError as e:
        assert "fr.jooble.org/api/about" in str(e)
    else:
        raise AssertionError("erreur attendue")
    assert urls == ["https://fr.jooble.org/api/k-1234"]  # jamais les annonces américaines de jooble.org


def test_jooble_hors_sujet_ecarte():
    assert not recherche.on_topic("Technicien(ne) de Maintenance Industrielle", "équipes maintenance", "Technicien de maintenance informatique")
    assert not recherche.on_topic("Chef(fe) de produit junior", "plan omnicanal", "Technicien support informatique")
    assert recherche.on_topic("Administrateur Systèmes &amp; Réseaux H/F", "", "Administrateur systèmes et réseaux")
    assert recherche.on_topic("Technicien de proximité", "Support utilisateurs, GLPI, Windows 11", "Technicien support informatique")
    assert recherche._plain("&nbsp;...Support <b>N1</b>") == "...Support N1"


def test_la_bonne_boite_entreprises_et_suivi(env, monkeypatch):
    """Les entreprises qui devraient recruter : listées, triées, suivies ; un nouveau passage ne perd pas le statut."""
    calls = []
    fake_http(monkeypatch, calls)
    monkeypatch.setattr(recherche, "run_in_background", recherche.run)
    assert "ajoutez-lui l&#39;API" in env.get("/entreprises").text or "Ajoutez-lui l'API" in env.get("/entreprises").text
    env.post("/recherche/cles", data={"csrf": csrf(env), "source": "francetravail", "ident": "PAR_jobhunter_123", "cle": "cleSecrete-123456"})
    assert ("token", "api_labonneboitev2 search office") in calls
    lbb = [p for u, p in calls if "labonneboite" in str(u)]
    assert {p["rome"] for p in lbb} == {"I1401", "M1810", "M1801", "M1802"}
    assert lbb[0]["department_number"] == recherche.IDF
    page = env.get("/entreprises").text
    assert page.index("INFOGERANCE EXEMPLE") < page.index("PETIT CABINET")  # fort potentiel d'abord
    assert "Fort potentiel d'embauche" in page and "20 à 49 salariés" in page
    assert 'href="https://annuaire-entreprises.data.gouv.fr/etablissement/12345678900011"' in page
    env.post("/entreprises/12345678900011/statut", data={"csrf": csrf(env), "statut": "contactee"})
    recherche.run()  # l'entreprise revient dans les résultats : son statut reste
    with db.connect() as con:
        assert con.execute("SELECT statut FROM entreprises WHERE siret='12345678900011'").fetchone()[0] == "contactee"
        assert con.execute("SELECT count(*) FROM entreprises").fetchone()[0] == 2
    assert "INFOGERANCE EXEMPLE" not in env.get("/entreprises").text  # plus « à traiter »
    assert "INFOGERANCE EXEMPLE" in env.get("/entreprises?statut=contactee").text
    assert env.post("/entreprises/12345678900011/statut", data={"csrf": csrf(env), "statut": "pirate"}).status_code == 400


def test_cle_france_travail_refusee_une_seule_erreur(env, monkeypatch):
    """Identifiant et clé qui ne vont pas ensemble : un seul message, qui dit quoi recopier."""
    def refuse(url, data=None, **k):
        return httpx.Response(400, json={"error": "invalid_client"}, request=httpx.Request("POST", url))
    monkeypatch.setattr(recherche.httpx, "post", refuse)
    monkeypatch.setattr(recherche, "keys", lambda: {"francetravail": {"id": "PAR_x", "cle": "y"}})
    out = recherche.run()
    assert len(out["erreurs"]) == 1 and out["erreurs"][0].startswith("La Bonne Boîte : France Travail refuse le couple")
