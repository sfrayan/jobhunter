"""Métiers : ce qui change d'un métier à l'autre dans la note sur 100 et dans La Bonne Boîte.

Trois réglages en dépendent : les missions visées (critère « Missions » de la note), le projet (critère « Projet ») et les
codes ROME des métiers cherchés dans La Bonne Boîte. Chacun vient d'abord du profil, s'il est rempli. Sinon, le titre du CV
(puis l'intitulé des expériences) est reconnu dans le catalogue ci-dessous. Un parcours plein d'outils informatiques sans
métier reconnu garde les réglages d'origine de Job Hunter : support, exploitation, systèmes et réseaux.

Rien n'est deviné au-delà : un métier absent du catalogue et sans réglage donne une note neutre sur ces critères, et la
personne est invitée à indiquer son code ROME.
"""
import re
from dataclasses import dataclass
from functools import lru_cache

from .text import facts_text, norm, tech_terms


@dataclass(frozen=True)
class Fiche:
    rome: str
    libelle: str  # « pour un poste de … » sur la page Entreprises qui recrutent
    noms: tuple[str, ...]  # façons de nommer le métier dans un titre de CV
    mots: tuple[str, ...]  # missions reconnues dans une annonce, écrites telles qu'on les compte (singulier, pluriel)
    missions: tuple[str, ...]  # missions habituelles, pour la lettre de candidature spontanée
    poste: str = ""  # poste demandé dans une candidature spontanée, s'il diffère du libellé
    famille: str = ""  # un métier d'une famille fait chercher toute la famille dans La Bonne Boîte

    @property
    def demande(self) -> str:
        return self.poste or self.libelle


# Réglages d'origine : un junior de l'informatique ne se présente pas comme « expert » ou « administrateur ».
_INFO = ("support", "N1", "N2", "niveau 1", "niveau 2", "helpdesk", "supervision", "déploiement", "incident", "ticket", "réseau",
         "système", "administration", "maintenance", "poste de travail", "postes de travail", "installation", "infrastructure",
         "NOC", "utilisateurs")
CYBER = ("cybersécurité", "sécurité informatique", "sécurité des systèmes", "SOC", "SIEM", "EDR", "pare-feu", "firewall",
         "vulnérabilités", "ISO 27001", "durcissement")
INFORMATIQUE = "informatique"

CATALOGUE = (
    Fiche("I1401", "technicien de maintenance informatique", (
        "technicien de maintenance informatique", "technicienne de maintenance informatique", "technicien informatique",
        "technicienne informatique", "technicien support", "technicienne support", "support informatique", "support utilisateurs",
        "technicien helpdesk", "technicienne helpdesk", "helpdesk", "service desk", "technicien de proximite",
        "technicienne de proximite", "technicien poste de travail", "technicien deploiement", "technicien micro"), _INFO, (
        "Assister et dépanner les utilisateurs", "Installer et configurer des postes de travail",
        "Diagnostiquer les pannes des postes et des périphériques", "Suivre les incidents jusqu'à leur résolution",
        "Tenir à jour l'inventaire du parc informatique"), famille=INFORMATIQUE),
    Fiche("M1810", "technicien d'exploitation informatique", (
        "technicien d exploitation", "technicienne d exploitation", "pilote d exploitation", "operateur d exploitation",
        "operatrice d exploitation", "technicien de production informatique"), _INFO, (
        "Surveiller le fonctionnement des serveurs et des réseaux", "Traiter les incidents d'exploitation",
        "Appliquer les procédures d'exploitation", "Assister les utilisateurs", "Rédiger la documentation technique"),
        famille=INFORMATIQUE),
    Fiche("M1801", "administrateur systèmes", (
        "administrateur systemes", "administratrice systemes", "administrateur systeme", "administratrice systeme",
        "administrateur reseau", "administrateur reseaux", "administratrice reseaux", "technicien systemes",
        "technicienne systemes", "sysadmin", "administrateur infrastructure"), _INFO, (
        "Administrer les serveurs et les comptes utilisateurs", "Gérer les droits d'accès", "Superviser le système d'information",
        "Appliquer les règles de sécurité", "Documenter les procédures"), poste="technicien systèmes", famille=INFORMATIQUE),
    Fiche("M1802", "expert systèmes et réseaux", (
        "expert systemes et reseaux", "technicien systemes et reseaux", "technicienne systemes et reseaux",
        "administrateur systemes et reseaux", "administratrice systemes et reseaux", "technicien reseau", "technicien reseaux",
        "technicienne reseaux", "technicien infrastructure", "ingenieur systemes et reseaux"), _INFO, (
        "Configurer les équipements réseau", "Analyser les incidents réseau et systèmes", "Mettre en place des règles de sécurité",
        "Superviser le réseau", "Documenter l'architecture technique"), poste="technicien systèmes et réseaux", famille=INFORMATIQUE),
    Fiche("M1805", "développeur", (
        "developpeur", "developpeuse", "concepteur developpeur", "conceptrice developpeuse", "ingenieur logiciel",
        "ingenieure logiciel", "programmeur", "programmeuse"), (
        "développement", "applications", "application", "code", "tests unitaires", "API", "base de données", "bases de données",
        "front-end", "back-end", "spécifications", "revue de code", "intégration continue", "maintenance évolutive",
        "fonctionnalités"), (
        "Développer de nouvelles fonctionnalités", "Écrire et maintenir les tests", "Corriger les anomalies",
        "Participer à la conception technique et aux revues de code", "Documenter le code et les API")),
    Fiche("J1501", "aide-soignant", (
        "aide soignant", "aide soignante", "aide soignant diplome d etat", "as diplome d etat"), (
        "soins", "soins d'hygiène", "hygiène", "confort", "toilette", "toilettes", "aide à la toilette", "patients", "patient",
        "résidents", "résident", "transmissions", "aide aux repas", "constantes", "EHPAD", "mobilité"), (
        "Réaliser les soins d'hygiène et de confort des patients", "Aider à la toilette, à l'habillage et aux repas",
        "Surveiller l'état de santé et relever les constantes", "Assurer les transmissions avec l'équipe soignante",
        "Entretenir l'environnement du patient")),
    Fiche("J1506", "infirmier", ("infirmier", "infirmiere", "ide", "infirmier diplome d etat", "infirmiere diplomee d etat"), (
        "soins infirmiers", "soins", "patients", "patient", "pansements", "prélèvements", "injections", "perfusions",
        "traitements", "transmissions", "dossier de soins", "surveillance", "protocoles"), (
        "Réaliser les soins infirmiers sur prescription", "Préparer et administrer les traitements",
        "Surveiller l'état de santé des patients", "Assurer les transmissions et tenir le dossier de soins",
        "Accompagner les patients et leur famille")),
    Fiche("K1302", "auxiliaire de vie", (
        "auxiliaire de vie", "auxiliaire de vie sociale", "aide a domicile", "assistant de vie", "assistante de vie",
        "accompagnant educatif et social", "accompagnante educative et sociale"), (
        "domicile", "personnes âgées", "personne âgée", "toilette", "aide à la toilette", "repas", "courses", "autonomie",
        "aide au lever", "aide au coucher", "handicap", "bénéficiaires", "bénéficiaire", "entretien du logement"), (
        "Aider la personne dans les gestes du quotidien (lever, toilette, repas)", "Préparer les repas et faire les courses",
        "Entretenir le logement et le linge", "Accompagner la personne dans ses sorties et ses activités",
        "Transmettre ses observations à la famille et à l'équipe")),
    Fiche("K1303", "garde d'enfants", (
        "garde d enfants", "assistante maternelle", "assistant maternel", "auxiliaire parentale", "auxiliaire parental",
        "baby sitter", "agent de creche", "agente de creche"), (
        "enfants", "enfant", "éveil", "activités d'éveil", "repas", "change", "sieste", "crèche", "petite enfance", "jeux",
        "parents"), (
        "Accueillir les enfants et leurs parents", "Veiller à la sécurité et au bien-être des enfants",
        "Organiser des activités d'éveil", "Préparer les repas et assurer les soins d'hygiène",
        "Échanger avec les parents sur la journée de l'enfant")),
    Fiche("K1207", "éducateur spécialisé", (
        "educateur specialise", "educatrice specialisee", "moniteur educateur", "monitrice educatrice"), (
        "accompagnement éducatif", "projet personnalisé", "projets personnalisés", "usagers", "jeunes", "handicap",
        "protection de l'enfance", "insertion", "écrits professionnels", "activités éducatives", "foyer", "autonomie"), (
        "Accompagner les personnes dans leur vie quotidienne et leur autonomie", "Construire et suivre les projets personnalisés",
        "Animer des activités éducatives", "Rédiger les écrits professionnels",
        "Travailler avec les familles et les partenaires")),
    Fiche("K2204", "agent d'entretien", (
        "agent d entretien", "agente d entretien", "agent de proprete", "agente de proprete", "agent de nettoyage",
        "agente de nettoyage", "agent de service", "agente de service", "agent de menage", "femme de menage", "homme de menage"), (
        "nettoyage", "entretien des locaux", "propreté", "ménage", "bureaux", "sanitaires", "sols", "lavage",
        "produits d'entretien", "désinfection", "vitres", "poubelles", "autolaveuse"), (
        "Nettoyer et entretenir les locaux et les sanitaires", "Laver les sols et vider les poubelles",
        "Utiliser les produits et le matériel d'entretien en sécurité", "Respecter le planning et les protocoles d'hygiène",
        "Signaler les anomalies constatées")),
    Fiche("M1203", "comptable", (
        "comptable", "aide comptable", "assistant comptable", "assistante comptable", "comptable fournisseurs",
        "comptable clients", "collaborateur comptable", "collaboratrice comptable", "gestionnaire comptable"), (
        "comptabilité", "saisie", "écritures", "écritures comptables", "rapprochements bancaires", "rapprochement bancaire",
        "factures", "facturation", "TVA", "déclarations fiscales", "bilan", "bilans", "clôture", "clôtures", "lettrage",
        "grand livre", "immobilisations"), (
        "Saisir et contrôler les écritures comptables", "Effectuer les rapprochements bancaires et le lettrage",
        "Suivre la facturation clients et fournisseurs", "Préparer les déclarations de TVA",
        "Participer aux clôtures et à la préparation du bilan")),
    Fiche("M1501", "assistant ressources humaines", (
        "assistant rh", "assistante rh", "assistant ressources humaines", "assistante ressources humaines", "gestionnaire rh",
        "gestionnaire de paie", "gestionnaire paie", "assistant paie", "assistante paie",
        "gestionnaire administration du personnel"), (
        "administration du personnel", "contrats de travail", "paie", "recrutement", "absences", "congés", "mutuelle",
        "visites médicales", "dossiers du personnel", "DPAE", "entrées et sorties", "SIRH"), (
        "Rédiger les contrats de travail et suivre les dossiers du personnel",
        "Gérer les absences, les congés et les visites médicales", "Préparer les éléments de paie",
        "Participer au recrutement et à l'accueil des nouveaux salariés", "Répondre aux questions des salariés")),
    Fiche("M1602", "assistant administratif", (
        "agent administratif", "agente administrative", "assistant administratif", "assistante administrative",
        "employe administratif", "employee administrative", "gestionnaire administratif", "gestionnaire administrative"), (
        "saisie", "dossiers", "classement", "archivage", "courrier", "tableaux de suivi", "suivi administratif", "accueil",
        "factures", "bons de commande", "relances", "Excel"), (
        "Saisir et mettre à jour les dossiers", "Traiter le courrier et les e-mails", "Classer et archiver les documents",
        "Préparer des tableaux de suivi", "Répondre aux demandes par téléphone et par e-mail")),
    Fiche("M1607", "secrétaire", ("secretaire", "secretaire administrative", "secretaire polyvalente", "secretaire de direction"), (
        "accueil", "standard", "standard téléphonique", "courrier", "agenda", "rendez-vous", "classement", "archivage",
        "comptes rendus", "compte rendu", "devis", "secrétariat", "planning"), (
        "Accueillir et orienter les visiteurs et les appels", "Gérer l'agenda, les rendez-vous et le courrier",
        "Rédiger et mettre en forme des documents", "Classer et archiver les dossiers",
        "Saisir des données et tenir des tableaux de suivi")),
    Fiche("M1609", "secrétaire médicale", (
        "secretaire medicale", "secretaire medical", "assistante medicale", "assistant medical"), (
        "patients", "rendez-vous", "prise de rendez-vous", "dossiers médicaux", "dossier médical", "accueil", "comptes rendus",
        "courriers médicaux", "secrétariat médical", "Doctolib", "facturation", "téléphone"), (
        "Accueillir les patients et gérer les rendez-vous", "Tenir à jour les dossiers médicaux",
        "Taper les comptes rendus et les courriers médicaux", "Gérer la facturation et la prise en charge",
        "Répondre au téléphone et orienter les patients")),
    Fiche("D1505", "hôte de caisse", (
        "caissier", "caissiere", "hote de caisse", "hotesse de caisse", "employe de caisse", "employee de caisse"), (
        "caisse", "encaissement", "encaissements", "fond de caisse", "paiements", "rendu de monnaie", "carte de fidélité",
        "fidélité", "accueil", "libre-service"), (
        "Accueillir les clients et enregistrer les achats", "Encaisser les paiements et rendre la monnaie",
        "Tenir et compter le fond de caisse", "Renseigner les clients et présenter la carte de fidélité",
        "Garder la zone de caisse propre et approvisionnée")),
    Fiche("D1507", "employé de libre-service", (
        "employe de libre service", "employee de libre service", "employe libre service", "employe de rayon",
        "employee de rayon", "agent de rayon", "equipier de magasin", "equipiere de magasin", "employe commercial",
        "employee commerciale", "employe polyvalent de magasin", "employee polyvalente de magasin"), (
        "mise en rayon", "rayons", "rayon", "réassort", "étiquetage", "facing", "réception des marchandises", "marchandises",
        "dates de péremption", "inventaire", "inventaires", "palettes", "linéaires"), (
        "Mettre en rayon les produits et faire le réassort", "Réceptionner et contrôler les marchandises",
        "Étiqueter les prix et vérifier les dates", "Tenir le rayon propre et attractif", "Renseigner les clients en magasin")),
    Fiche("D1214", "vendeur", (
        "vendeur", "vendeuse", "conseiller de vente", "conseillere de vente", "vendeur en pret a porter",
        "vendeuse en pret a porter", "conseiller vendeur", "conseillere vendeuse"), (
        "vente", "ventes", "conseil client", "encaissement", "mise en rayon", "réassort", "vitrine", "merchandising",
        "cabines", "objectifs de vente", "magasin", "boutique"), (
        "Accueillir et conseiller les clients", "Présenter et vendre les produits", "Encaisser les achats",
        "Mettre en rayon et tenir le magasin", "Participer à la mise en valeur de la vitrine")),
    Fiche("D1106", "vendeur en alimentation", (
        "vendeur en alimentation", "vendeuse en alimentation", "vendeur en boulangerie", "vendeuse en boulangerie",
        "vendeur en boulangerie patisserie", "vendeuse en boulangerie patisserie", "employe de commerce alimentaire",
        "vendeur en epicerie fine", "vendeuse en epicerie fine"), (
        "vente", "produits frais", "vitrine", "encaissement", "hygiène", "chaîne du froid", "étiquetage", "boulangerie",
        "fromagerie", "traçabilité", "comptoir"), (
        "Accueillir et servir les clients", "Conseiller sur les produits et leur conservation", "Encaisser les ventes",
        "Mettre en place la vitrine et l'étiquetage", "Respecter les règles d'hygiène et la chaîne du froid")),
    Fiche("D1402", "commercial", (
        "commercial", "commerciale", "attache commercial", "attachee commerciale", "commercial terrain", "commerciale terrain",
        "business developer", "charge d affaires", "chargee d affaires", "technico commercial", "technico commerciale"), (
        "prospection", "prospects", "portefeuille clients", "négociation", "devis", "rendez-vous", "fidélisation",
        "chiffre d'affaires", "objectifs", "CRM", "vente", "propositions commerciales", "relation client"), (
        "Prospecter de nouveaux clients", "Présenter les offres et négocier les contrats",
        "Établir les devis et les propositions commerciales", "Suivre et fidéliser le portefeuille clients",
        "Rendre compte de l'activité dans le CRM")),
    Fiche("D1408", "conseiller clientèle à distance", (
        "teleconseiller", "teleconseillere", "conseiller clientele a distance", "conseillere clientele a distance",
        "conseiller client", "conseillere client", "teleoperateur", "teleoperatrice", "televendeur", "televendeuse",
        "charge de clientele", "chargee de clientele"), (
        "appels", "appels entrants", "appels sortants", "téléphone", "relation client", "service client", "réclamations",
        "CRM", "satisfaction", "centre d'appels", "centre de contacts", "e-mails", "chat"), (
        "Répondre aux appels et aux e-mails des clients", "Identifier la demande et apporter une solution",
        "Traiter les réclamations", "Proposer les offres adaptées", "Enregistrer les échanges dans l'outil client")),
    Fiche("D1202", "coiffeur", ("coiffeur", "coiffeuse", "coiffeur mixte", "coiffeuse mixte"), (
        "coupe", "coupes", "coloration", "colorations", "brushing", "mèches", "shampoing", "shampoings", "soins capillaires",
        "barbe", "permanente", "balayage", "salon"), (
        "Accueillir et conseiller les clients", "Réaliser shampoings, coupes et brushings",
        "Réaliser colorations, mèches et balayages", "Vendre les produits et soins capillaires",
        "Entretenir le salon et le matériel")),
    Fiche("D1102", "boulanger", (
        "boulanger", "boulangere", "ouvrier boulanger", "ouvriere boulangere", "commis boulanger", "boulanger patissier"), (
        "pétrissage", "façonnage", "cuisson", "pain", "pains", "viennoiseries", "viennoiserie", "fournil", "pâte", "pâtes",
        "levain", "baguettes", "four"), (
        "Préparer et pétrir les pâtes", "Façonner les pains et les viennoiseries", "Surveiller la fermentation et la cuisson",
        "Respecter les règles d'hygiène et de sécurité", "Nettoyer le fournil et le matériel")),
    Fiche("D1104", "pâtissier", ("patissier", "patissiere", "commis patissier", "commis patissiere"), (
        "pâtisserie", "pâtisseries", "entremets", "crèmes", "pâte", "pâtes", "desserts", "tartes", "chocolat", "décoration",
        "laboratoire", "viennoiseries", "cuisson"), (
        "Préparer les pâtes, crèmes et garnitures", "Réaliser les entremets, tartes et desserts",
        "Décorer et dresser les pâtisseries", "Respecter les fiches techniques et les règles d'hygiène",
        "Nettoyer le laboratoire et le matériel")),
    Fiche("G1602", "cuisinier", (
        "cuisinier", "cuisiniere", "commis de cuisine", "chef de partie", "second de cuisine", "chef cuisinier",
        "cheffe cuisiniere", "cuisinier en collectivite", "cuisiniere en collectivite"), (
        "cuisine", "préparations", "préparation", "mise en place", "dressage", "cuisson", "HACCP", "plats", "menus",
        "fiches techniques", "produits frais", "chambre froide", "plonge"), (
        "Préparer les ingrédients et la mise en place", "Cuisiner et dresser les plats",
        "Respecter les fiches techniques et les règles d'hygiène (HACCP)", "Réceptionner et ranger les marchandises",
        "Nettoyer le poste et le matériel de cuisine")),
    Fiche("G1803", "serveur", ("serveur", "serveuse", "chef de rang", "commis de salle", "maitre d hotel", "runner"), (
        "service", "salle", "commandes", "prise de commande", "prise de commandes", "mise en place", "dressage des tables",
        "encaissement", "boissons", "plateaux", "débarrassage", "accueil des clients"), (
        "Mettre en place la salle et dresser les tables", "Accueillir les clients et prendre les commandes",
        "Servir les plats et les boissons", "Encaisser les additions", "Débarrasser et nettoyer la salle")),
    Fiche("G1703", "réceptionniste", (
        "receptionniste", "receptionniste d hotel", "receptionniste en hotellerie", "agent de reception", "agente de reception",
        "night auditor"), (
        "réception", "check-in", "check-out", "réservations", "réservation", "accueil", "facturation", "encaissement",
        "standard", "hôtel", "conciergerie", "anglais"), (
        "Accueillir les clients à leur arrivée et à leur départ", "Gérer les réservations et le planning des chambres",
        "Facturer et encaisser les séjours", "Renseigner les clients sur l'hôtel et les environs",
        "Répondre au téléphone et aux e-mails")),
    Fiche("G1501", "employé d'étage", (
        "femme de chambre", "valet de chambre", "agent d etage", "agente d etage", "employe d etage", "employee d etage"), (
        "chambres", "étage", "étages", "lits", "linge", "nettoyage", "salles de bains", "recouche", "hôtel", "minibar",
        "propreté"), (
        "Nettoyer et préparer les chambres", "Faire les lits et changer le linge",
        "Nettoyer les salles de bains et les parties communes", "Réapprovisionner les produits d'accueil",
        "Signaler les objets trouvés et les anomalies")),
    Fiche("N1103", "préparateur de commandes", (
        "preparateur de commandes", "preparatrice de commandes", "magasinier", "magasiniere", "agent logistique",
        "agente logistique", "agent de quai", "agente de quai", "manutentionnaire", "employe logistique", "employee logistique"), (
        "préparation de commandes", "commandes", "colis", "réception", "expédition", "expéditions", "stock", "stocks",
        "inventaire", "palettes", "manutention", "entrepôt", "picking", "emballage", "chargement", "déchargement"), (
        "Préparer les commandes à partir des bons de préparation", "Réceptionner, contrôler et ranger les marchandises",
        "Emballer et étiqueter les colis", "Charger et décharger les camions", "Participer aux inventaires")),
    Fiche("N1101", "cariste", ("cariste", "conducteur de chariot", "conductrice de chariot", "cariste caces"), (
        "CACES", "chariot", "chariot élévateur", "palettes", "chargement", "déchargement", "stockage", "entrepôt", "réception",
        "expédition", "gerbeur", "manutention", "quai"), (
        "Charger et décharger les camions au chariot élévateur", "Ranger les palettes en stock",
        "Approvisionner les lignes de préparation ou de production", "Contrôler les marchandises reçues et expédiées",
        "Vérifier l'état du chariot avant utilisation")),
    Fiche("N4101", "conducteur poids lourd", (
        "chauffeur poids lourd", "chauffeuse poids lourd", "conducteur poids lourd", "conductrice poids lourd", "chauffeur pl",
        "chauffeur spl", "conducteur routier", "conductrice routiere", "chauffeur routier"), (
        "permis C", "permis CE", "FIMO", "FCO", "poids lourd", "semi-remorque", "livraisons", "chargement", "déchargement",
        "tachygraphe", "chronotachygraphe", "transport de marchandises", "tournées"), (
        "Conduire un poids lourd en respectant la réglementation", "Charger, arrimer et décharger les marchandises",
        "Livrer les clients et faire signer les documents de transport", "Vérifier l'état du véhicule avant le départ",
        "Tenir à jour le chronotachygraphe")),
    Fiche("N4105", "chauffeur-livreur", (
        "livreur", "livreuse", "chauffeur livreur", "chauffeuse livreuse", "conducteur livreur", "conductrice livreuse",
        "coursier", "coursiere"), (
        "livraisons", "livraison", "tournée", "tournées", "colis", "permis B", "véhicule utilitaire", "chargement",
        "déchargement", "bons de livraison", "itinéraire"), (
        "Charger le véhicule et organiser la tournée", "Livrer les colis et faire signer les bons de livraison",
        "Encaisser les paiements à la livraison si besoin", "Vérifier et entretenir le véhicule",
        "Signaler les incidents de livraison")),
    Fiche("F1602", "électricien", (
        "electricien", "electricienne", "electricien batiment", "electricien du batiment", "aide electricien",
        "monteur electricien"), (
        "électricité", "câblage", "tableaux électriques", "tableau électrique", "habilitation électrique",
        "installation électrique", "installations électriques", "raccordement", "raccordements", "dépannage",
        "mise en conformité", "chantier", "chantiers", "schémas électriques"), (
        "Poser les câbles, les gaines et les appareillages", "Raccorder les tableaux électriques",
        "Lire les plans et les schémas électriques", "Mettre en service et contrôler l'installation",
        "Dépanner et mettre aux normes des installations")),
    Fiche("F1603", "plombier chauffagiste", (
        "plombier", "plombiere", "chauffagiste", "plombier chauffagiste", "installateur sanitaire", "installateur thermique"), (
        "plomberie", "sanitaires", "sanitaire", "chauffage", "chaudières", "chaudière", "tuyauterie", "soudure", "raccordement",
        "dépannage", "fuites", "fuite", "pompe à chaleur", "chantier", "chantiers", "salle de bains"), (
        "Installer les réseaux d'eau et les équipements sanitaires", "Poser et raccorder les appareils de chauffage",
        "Façonner et souder la tuyauterie", "Rechercher et réparer les fuites", "Entretenir et dépanner les installations")),
    Fiche("F1703", "maçon", ("macon", "maconne", "ouvrier macon", "aide macon", "chef d equipe macon"), (
        "maçonnerie", "parpaings", "béton", "coffrage", "ferraillage", "fondations", "enduits", "chantier", "chantiers",
        "gros œuvre", "gros oeuvre", "dalles", "chape", "mortier"), (
        "Monter les murs en parpaings, briques ou pierres", "Réaliser les fondations, les dalles et les chapes",
        "Mettre en place les coffrages et le ferraillage", "Préparer le mortier et le béton", "Appliquer les enduits")),
    Fiche("F1606", "peintre en bâtiment", (
        "peintre", "peintre en batiment", "peintre batiment", "peintre decorateur", "peintre decoratrice"), (
        "peinture", "enduits", "ponçage", "papier peint", "revêtements muraux", "revêtements de sol", "préparation des supports",
        "finitions", "chantier", "chantiers", "ravalement", "plafonds"), (
        "Protéger les lieux et préparer les supports", "Appliquer les enduits et poncer", "Peindre les murs, plafonds et boiseries",
        "Poser des revêtements muraux et de sol", "Nettoyer le chantier et le matériel")),
    Fiche("I1604", "mécanicien automobile", (
        "mecanicien automobile", "mecanicienne automobile", "mecanicien auto", "mecanicienne auto", "technicien automobile",
        "technicienne automobile", "technicien apres vente automobile", "mecanicien"), (
        "mécanique", "diagnostic", "réparation", "réparations", "vidange", "vidanges", "freinage", "distribution",
        "pneumatiques", "véhicules", "révision", "révisions", "valise de diagnostic", "embrayage", "garage"), (
        "Réaliser l'entretien et les révisions des véhicules", "Diagnostiquer les pannes avec la valise",
        "Réparer les freins, la distribution et l'embrayage", "Remplacer les pièces et les pneumatiques",
        "Expliquer les travaux au client ou au chef d'atelier")),
    Fiche("I1304", "technicien de maintenance industrielle", (
        "technicien de maintenance industrielle", "technicienne de maintenance industrielle", "technicien de maintenance",
        "technicienne de maintenance", "agent de maintenance industrielle", "electromecanicien", "electromecanicienne",
        "mecanicien de maintenance"), (
        "maintenance préventive", "maintenance curative", "dépannage", "pannes", "électromécanique", "automatismes",
        "hydraulique", "pneumatique", "lignes de production", "ligne de production", "GMAO", "habilitation électrique",
        "équipements industriels"), (
        "Réaliser la maintenance préventive des équipements", "Diagnostiquer et réparer les pannes",
        "Intervenir sur les parties mécaniques, électriques et pneumatiques", "Renseigner les interventions dans la GMAO",
        "Proposer des améliorations pour éviter les pannes")),
    Fiche("I1203", "agent de maintenance des bâtiments", (
        "agent de maintenance des batiments", "agent de maintenance batiment", "agent de maintenance", "agente de maintenance",
        "agent technique polyvalent", "agente technique polyvalente", "ouvrier polyvalent", "homme d entretien"), (
        "petits travaux", "plomberie", "électricité", "peinture", "menuiserie", "bâtiments", "locaux", "dépannage",
        "entretien des bâtiments", "espaces verts", "réparations"), (
        "Réaliser les petits travaux de plomberie, d'électricité et de peinture",
        "Dépanner et entretenir les équipements du bâtiment", "Vérifier l'état des locaux et signaler les risques",
        "Préparer les salles et déplacer le mobilier", "Suivre l'intervention des entreprises extérieures")),
    Fiche("K2503", "agent de sécurité", (
        "agent de securite", "agente de securite", "agent de surveillance", "agente de surveillance",
        "agent de securite incendie", "agent ssiap", "agent cynophile", "rondier"), (
        "surveillance", "rondes", "ronde", "contrôle d'accès", "contrôle des accès", "sécurité incendie", "SSIAP", "CQP APS",
        "carte professionnelle", "vidéosurveillance", "filtrage", "main courante", "alarmes", "sûreté"), (
        "Contrôler les accès et filtrer les entrées", "Effectuer des rondes de surveillance",
        "Surveiller les écrans de vidéosurveillance", "Intervenir en cas d'alarme ou d'incident", "Tenir la main courante")),
    Fiche("A1203", "jardinier paysagiste", (
        "jardinier", "jardiniere", "jardinier paysagiste", "ouvrier paysagiste", "ouvriere paysagiste", "paysagiste",
        "agent d entretien des espaces verts", "agent espaces verts", "agente espaces verts"), (
        "espaces verts", "tonte", "taille", "débroussaillage", "plantations", "plantation", "arrosage", "désherbage", "haies",
        "massifs", "élagage", "aménagement paysager", "gazon"), (
        "Tondre, tailler et désherber les espaces verts", "Planter les arbres, arbustes et massifs",
        "Débroussailler et entretenir les haies", "Entretenir le matériel et les engins",
        "Participer aux travaux d'aménagement paysager")),
)
PAR_CODE = {f.rome: f for f in CATALOGUE}
ROME = re.compile(r"\b([a-n])\s?(\d{4})\b", re.I)


def _forme(s: str) -> str:
    """Un titre comparable : sans accents, tirets ni apostrophes (« Aide-soignant(e) » -> « aide soignant(e) »)."""
    return " ".join(re.sub(r"[-'’]", " ", norm(s)).split())


@lru_cache(maxsize=256)
def _mots(words: tuple[str, ...], souple: bool) -> tuple[tuple[str, re.Pattern], ...]:
    """Mots comptés dans une annonce : (tel qu'affiché, motif cherché). Souple : ce qu'écrit la personne vaut au singulier
    comme au pluriel, mot par mot (« soin palliatif » trouve « soins palliatifs ») ; le catalogue, lui, est écrit avec ses
    deux formes et cherché tel quel."""
    out = []
    for w in dict.fromkeys(" ".join(w.split()) for w in words if w.strip()):
        if not (n := norm(w)):
            continue
        body = " ".join(re.escape(x[:-1] if x[-1] in "sx" else x) + "[sx]?" if len(x) > 3 else re.escape(x)
                        for x in n.split()) if souple else re.escape(n)
        out.append((w, re.compile(rf"(?<![a-z0-9]){body}(?![a-z0-9])")))
    return tuple(out)


def split(s: str) -> list[str]:
    return [x.strip() for x in re.split(r"[,;\n]", s) if x.strip()]


def cites(mots, normalized: str) -> list[str]:
    """Mots de la liste présents dans un texte déjà normalisé, dans l'ordre de la liste."""
    return [shown for shown, pattern in mots if pattern.search(normalized)]


def codes(text: str) -> list[str]:
    """Codes ROME écrits par la personne (« j1501, M1203 ») : six au plus, chacun une fois."""
    return list(dict.fromkeys(f"{a.upper()}{b}" for a, b in ROME.findall(text)))[:6]


_NOMS = [(re.compile(rf"(?<![a-z0-9]){re.escape(nom)}(?![a-z0-9])"), f)
         for f in CATALOGUE for nom in dict.fromkeys(_forme(x) for x in (*f.noms, f.libelle, f.demande))]


def recognize(title: str) -> tuple[Fiche, ...]:
    """Fiches du catalogue nommées dans un titre. Le nom le plus long l'emporte : « technicien de maintenance informatique »
    n'est pas aussi « technicien de maintenance » (industrielle), ni « vendeuse en boulangerie » aussi « vendeuse »."""
    t = _forme(title)
    spans = [(m.start(), m.end(), f) for pattern, f in _NOMS for m in pattern.finditer(t)]
    kept = [f for a, b, f in spans if not any(x <= a and b <= y and (y - x) > (b - a) for x, y, g in spans if g is not f)]
    return tuple(dict.fromkeys(kept))


@dataclass(frozen=True)
class Metier:
    """Réglages du métier de la personne, tels que la note et La Bonne Boîte s'en servent."""
    fiches: tuple[Fiche, ...] = ()
    romes: tuple[str, ...] = ()
    missions: tuple = ()  # mots des missions visées (voir _mots)
    projet: tuple = ()  # mots du projet
    projet_nom: str = "Projet professionnel"
    informatique: bool = False  # réglages d'origine de Job Hunter
    origine: str = ""  # d'où viennent ces réglages, en clair pour la personne
    titre: str = ""  # titre du CV, nom du métier pour un code ROME hors catalogue


def resolve(ident: dict, facts: list[dict]) -> Metier:
    """Le métier de la personne : son profil d'abord, puis le titre de son CV, puis ses expériences, puis ses outils."""
    typed = codes(ident.get("rome", ""))
    found, origine = (), ""
    if typed:
        found, origine = tuple(PAR_CODE[c] for c in typed if c in PAR_CODE), "d'après les codes ROME de votre profil"
    else:
        sources = [("le titre de votre CV", ident.get("titre", ""))] + [
            (f"votre expérience « {f['label']} »", f["label"]) for f in facts if f["kind"] == "experience"]
        for where, text in sources:
            if found := recognize(text):
                origine = f"d'après {where}"
                break
    family = {f.famille for f in found if f.famille}
    found = tuple(f for f in CATALOGUE if f in found or f.famille in family)  # dans l'ordre du catalogue
    it = INFORMATIQUE in family
    if not typed and not found and len(tech_terms(facts_text(facts))) >= 4:  # parcours d'informatique, titre non reconnu
        found, it, origine = tuple(f for f in CATALOGUE if f.famille == INFORMATIQUE), True, "d'après les outils de votre parcours"
    romes = tuple(typed) or tuple(f.rome for f in found)
    own_missions, own_project = split(ident.get("missions", "")), split(ident.get("projet", ""))
    missions = _mots(tuple(own_missions), True) if own_missions else _mots(tuple(w for f in found for w in f.mots), False)
    if own_project:
        projet, nom = _mots(tuple(own_project), True), "Projet professionnel"
    elif it:
        projet, nom = _mots(CYBER, False), "Projet cybersécurité"
    else:
        projet, nom = (), "Projet professionnel"
    return Metier(found, romes, missions, projet, nom, it, origine if found or typed else "", _clean(ident.get("titre", "")))


def _clean(title: str) -> str:
    """« Agent de quai H/F » -> « Agent de quai »."""
    return " ".join(re.sub(r"\s*[(\[]?\b[HF]\s*/\s*[HF]\b.*$", "", title, flags=re.I).split())


def label(rome: str, metier: Metier) -> str:
    """« technicien de maintenance informatique » ; pour un code hors catalogue, le titre du CV."""
    return PAR_CODE[rome].libelle if rome in PAR_CODE else metier.titre if rome in metier.romes and metier.titre else ""


def poste(rome: str, ident: dict) -> str:
    """Poste demandé dans une candidature spontanée : celui du catalogue, sinon le titre du CV."""
    if rome in PAR_CODE:
        return PAR_CODE[rome].demande
    title = _clean(ident.get("titre", ""))
    if not title:
        raise ValueError("Indiquez d'abord le titre de votre CV dans votre profil : c'est le poste que la lettre demandera.")
    first = title.split()[0]
    return title if first.isupper() and len(first) > 1 else title[0].lower() + title[1:]


def missions_of(rome: str) -> tuple[str, ...]:
    """Missions habituelles du métier, pour la lettre spontanée ; aucune pour un code hors catalogue (rien n'est inventé)."""
    return PAR_CODE[rome].missions if rome in PAR_CODE else ()


def summary(m: Metier) -> str:
    """Ce que Job Hunter a compris du métier, en clair, pour la page Profil."""
    if not m.romes:
        said = "Aucun métier reconnu : La Bonne Boîte ne cherche rien. Indiquez le titre de votre CV, ou le code ROME de votre métier."
    else:
        many = "s" if len(m.romes) > 1 else ""
        said = f"Métier{many} reconnu{many} {m.origine} : " + ", ".join(f"{label(r, m) or 'code'} ({r})" for r in m.romes) + "."
    if not m.missions:
        return said + " Pour la note, indiquez aussi les missions que vous cherchez."
    shown = ", ".join(w for w, _ in m.missions[:8])
    return f"{said} Missions comptées dans la note : {shown}{'…' if len(m.missions) > 8 else ''}."
