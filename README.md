# Job Hunter

Assistant de candidature qui tourne entièrement sur votre PC, avec une IA locale (Ollama). Vous lui donnez le lien d'une annonce : il la lit, la note sur 100 face à votre profil, puis prépare un CV et une lettre adaptés. Vous relisez, et rien ne part sans votre validation et votre code PIN.

- **Tout reste chez vous** : vos données, votre CV et l'IA sont sur votre machine. Aucun service d'IA payant, aucun compte à créer.
- **Validation humaine obligatoire** : chaque envoi demande votre PIN, et les pièces validées sont figées et signées.
- **L'IA n'invente rien** : le CV ne contient que des faits de votre profil. Une compétence que l'IA croit voir dans votre parcours vous est proposée, jamais ajoutée seule.

Interface en français, pensée pour le marché de l'emploi en France (Hellowork, France Travail, La Bonne Boîte, Adzuna, Jooble).

## Ce qu'il vous faut

| | Minimum | Conseillé |
|---|---|---|
| Système | Windows 10 ou 11, avec Microsoft Edge | |
| Mémoire | 16 Go de RAM | une carte graphique NVIDIA avec 8 Go de mémoire ou plus |
| Disque | 10 Go libres | 25 Go pour le gros modèle |

Sans carte graphique, tout marche mais lentement : plusieurs minutes pour un dossier au lieu d'une.

## Installation

1. Téléchargez le projet : bouton vert **Code**, puis **Download ZIP**, et décompressez-le où vous voulez (ou `git clone`).
2. Dans le dossier, clic droit sur `installer.ps1`, puis **Exécuter avec PowerShell**. Ou dans un terminal PowerShell ouvert dans le dossier :

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\installer.ps1
   ```

L'installateur :

- installe [uv](https://docs.astral.sh/uv/) (gestionnaire Python) et [Ollama](https://ollama.com) (moteur d'IA local) avec `winget`, s'ils manquent ;
- regarde votre carte graphique et vous propose un modèle d'IA (voir le tableau ci-dessous), puis le télécharge ;
- prépare l'environnement Python dans `%USERPROFILE%\.jobhunter\venv` ;
- écrit vos réglages dans `%USERPROFILE%\.jobhunter\reglages.env` ;
- crée un raccourci « Job Hunter » sur le bureau, si vous le voulez.

| Modèle proposé | Taille | Pour qui |
|---|---|---|
| `qwen3.8:27b` | 18 Go | carte graphique de 20 Go ou plus : les meilleures lettres |
| `qwen3.5:9b` | 7 Go | carte graphique de 8 Go, ou 16 Go de RAM sans carte : le bon compromis |
| `qwen3.5:4b` | 3 Go | petites machines : plus rapide, lettres moins fines |

Pour choisir vous-même : `.\installer.ps1 -Modele qwen3.5:9b`.

## Démarrer

Double-cliquez sur le raccourci **Job Hunter** du bureau : Job Hunter s'allume en arrière-plan, sans fenêtre, et le navigateur s'ouvre sur http://127.0.0.1:8000. Le raccourci **Arreter Job Hunter** l'éteint. L'installateur propose aussi de l'allumer tout seul à l'ouverture de la session Windows.

Sans raccourci : `demarrer-discret.vbs` fait la même chose ; `demarrer.cmd` le lance dans une fenêtre noire (fermez-la pour l'arrêter). En cas de souci, le journal est dans `%USERPROFILE%\.jobhunter\journal.txt`.

À la première ouverture :

1. Choisissez votre PIN : il sera demandé à chaque envoi.
2. Ouvrez **Profil**, puis **Importer un CV** : l'IA lit votre CV (PDF ou Word) et vous propose vos expériences, que vous validez une à une. Le fichier n'est pas conservé.
3. Complétez vos critères dans le profil : votre métier (le titre du CV), villes, contrats, salaire minimum, exclusions.
4. Copiez le lien d'une annonce, puis **Nouvelle offre** et **Prendre l'annonce copiée**.

Le tableau de bord n'écoute que votre PC (adresse 127.0.0.1) : personne d'autre sur le réseau ne peut l'ouvrir.

**Depuis un autre appareil de la maison** (un portable) : lancez `ouvrir-au-reseau.ps1` (clic droit, Exécuter avec PowerShell), puis relancez Job Hunter. Il s'ouvre alors à l'adresse du PC (par exemple http://192.168.1.50:8000), pour le réseau local seulement. Chaque nouvel appareil tape votre PIN une fois. `ouvrir-au-reseau.ps1 -Fermer` revient en arrière.

## Ce qui part vraiment

| Offre | Au clic, après votre PIN |
|---|---|
| Hellowork | **Envoi réel.** Une fenêtre Edge s'ouvre, remplit le formulaire avec le CV et la lettre, puis envoie. |
| Autre site | Edge préremplit ce qu'il reconnaît. Vous relisez et envoyez vous-même. |
| LinkedIn, Indeed, Welcome to the Jungle, Apec, France Travail | Rien d'automatique : compte obligatoire ou logiciels refusés. Le lien et les documents sont prêts. |
| Adresse e-mail | **Simulation.** Un fichier `.eml` est écrit, aucun serveur n'est joint. |

Si le recruteur pose une question, si le site demande une connexion ou un captcha, ou si rien ne confirme l'envoi, Job Hunter s'arrête et vous laisse la fenêtre. Il ne renvoie jamais une candidature de lui-même.

**Attention, Hellowork** : ses conditions d'utilisation considèrent comme non légitimes les logiciels qui accèdent au site, et permettent de suspendre un compte qui envoie trop de candidatures en peu de temps. L'envoi automatique est probablement concerné : votre compte pourrait être suspendu. Job Hunter plafonne à 10 envois par jour. À vous de décider si vous vous en servez.

Indeed, LinkedIn, Welcome to the Jungle et Apec bloquent les logiciels : sur ces sites, ouvrez l'annonce dans votre navigateur et cliquez sur le favori « Envoyer à Job Hunter » (à installer depuis la page **Bouton du navigateur**), qui transmet la page que vous voyez.

## Les pages

- **Aujourd'hui** : les dossiers à valider (sur un radar, les meilleures notes au centre), les relances, les envois.
- **Offres trouvées** : les annonces de vos métiers, cherchées toutes les 6 heures dans les API officielles d'Adzuna et de Jooble. Les clés sont gratuites (developer.adzuna.com et fr.jooble.org/api/about) ; collez-les dans la page. Réglez-y aussi vos métiers et votre zone (par défaut : Île-de-France).
- **Entreprises qui recrutent** : La Bonne Boîte (France Travail) liste les entreprises qui devraient embaucher dans les 6 mois sur votre métier, même sans annonce, pour des candidatures spontanées. Demande une clé francetravail.io.
- **Profil** : vos expériences, compétences et critères. Seul ce qui y est écrit peut apparaître dans vos documents.
  Votre métier règle la note sur 100 (les missions qu'elle compte) et La Bonne Boîte (le code ROME cherché). Job Hunter le reconnaît d'après le titre de votre CV pour une trentaine de métiers courants : aide-soignant, comptable, vendeur, cuisinier, préparateur de commandes, électricien, technicien support, etc. Pour un autre métier, indiquez dans le profil son code ROME (sur sa fiche métier, francetravail.fr) et les missions que vous cherchez.
- **Atelier** : ce que l'IA écrit en direct, et chaque échange entre les agents (lecteur, stratège, rédacteur, relecteur, coach).
- **Discuter** : posez vos questions sur vos candidatures. Cette IA lit, mais n'envoie et ne modifie rien.

L'**autopilote** (atelier) prépare seul le dossier des offres notées 50 ou plus. Il n'envoie jamais rien.

## Garde-fous

- Le CV ne contient que des faits du profil ; l'IA n'en choisit que l'ordre.
- Une lettre qui cite une technologie, une durée ou un nombre absent du profil bloque l'envoi. Le contrôle ne voit pas toutes les formulations fausses : relisez toujours.
- Les compétences de l'annonce absentes du profil sont listées, jamais ajoutées : cochez celles que vous savez faire.
- La validation exige le PIN, fige les pièces et signe leurs empreintes. Le jeton sert une fois et expire en 5 minutes.
- Les agents qui lisent les annonces et écrivent les lettres n'ont aucun outil : une annonce piégée ne peut, au pire, que fausser un texte que vous relisez.
- Une sauvegarde par jour (7 gardées) dans `%USERPROFILE%\.jobhunter\data\sauvegardes`. Copiez-en une de temps en temps sur une clé USB ou un cloud.

## Limites connues

- Windows seulement : le presse-papiers et Edge sont pilotés par Windows.
- L'envoi d'e-mails réels n'est pas fait : il reste simulé.

## Réglages

Sans réglage, Job Hunter utilise Ollama sur votre PC et le premier modèle installé. Pour changer, éditez `%USERPROFILE%\.jobhunter\reglages.env` (modèle : [`reglages.exemple.env`](reglages.exemple.env)), puis relancez Job Hunter. On peut aussi y faire tourner l'IA sur un autre PC du réseau, avec un secours sur ce PC.

## Où sont les choses

| Quoi | Où |
|---|---|
| Vos données (base, documents, envois simulés) | `%USERPROFILE%\.jobhunter\data` |
| Sauvegardes | `%USERPROFILE%\.jobhunter\data\sauvegardes` |
| Navigateur réservé à Job Hunter (vos connexions aux sites) | `%USERPROFILE%\.jobhunter\data\navigateur` |
| Réglages | `%USERPROFILE%\.jobhunter\reglages.env` |
| Environnement Python | `%USERPROFILE%\.jobhunter\venv` |
| Modèles d'IA | dossier d'Ollama (`ollama list` pour les voir) |

Pour tout effacer : supprimez le dossier `%USERPROFILE%\.jobhunter`, puis les modèles avec `ollama rm <nom>`.

## Restaurer une sauvegarde

Fermez Job Hunter, ouvrez le zip, puis remettez `jobhunter.db` et le dossier `documents` dans `data` (supprimez `jobhunter.db-wal` et `jobhunter.db-shm` s'ils existent).

## Pour les développeurs

- Python 3.12, FastAPI, Jinja2, SQLite ; PDF avec Typst ; Edge piloté par Playwright ; IA par l'API d'Ollama.
- Code dans `src/jobhunter`, tests dans `tests`.
- Tests : `uv run --group dev pytest` (ils n'appellent aucune IA et ignorent vos réglages).
- Confier une tâche à l'équipe d'IA en ligne de commande, Job Hunter lancé : `uv run python -m jobhunter tache "votre demande"`.

## Licence

MIT : voir [LICENSE](LICENSE).
