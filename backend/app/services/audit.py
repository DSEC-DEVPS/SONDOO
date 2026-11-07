from sqlalchemy.orm import Session

from ..models import JournalAudit, ParametreGlobal

PARAMETRES_DEFAUT: dict = {
    "regles_numero": {
        "prefixes_pays": ["00223", "223"],
        "longueur": 8,
        "prefixes_exclus": ["1", "3", "4", "5", "6", "86", "87", "88", "89", "95", "96", "97", "98", "99", "90111010"],
    },
    "rafraichissement_s": 30,
    "rappel_reserve_min": 15,
    "controle_issue_rapide_s": {"pas_de_reponse": 15, "sonde": 60},
    "regions": ["Bamako", "Kayes", "Koulikoro", "Sikasso", "Ségou", "Mopti", "Tombouctou", "Gao", "Kidal",
                "Taoudénit", "Ménaka"],
    "langues": ["Français", "Bambara", "Peulh", "Songhaï", "Autre"],
    # Déclencheurs des alertes (10.3)
    "alertes": {
        "projection_min": 0.9,  # ligne en retard : projection d'atteinte sous 90 % du quota
        "delai_avant_projection_min": 60,  # pas de projection dans la première heure d'un lancement
        "file_vide_min": 30,  # moins de 30 minutes de travail restant pour l'équipe
        "duree_moyenne_entree_s": 240,  # à défaut de mesure du jour
        "rappel_retard_min": 30,
        "ecart_joignabilite": 0.20,  # 20 points sous la moyenne des 30 derniers jours
        "min_entrees_joignabilite": 30,
        "ecart_non_joints_agent": 0.15,  # profil atypique (8.1)
        "min_tentatives_agent": 20,
        "heure_donnees_manquantes": 9,
    },
    # Contrôle des réponses saisies (10.4)
    "controle": {"taux_relecture": 0.05},
}


def journaliser(db: Session, utilisateur_id: int | None, action: str, objet: str, avant=None, apres=None,
                commentaire: str | None = None) -> None:
    db.add(JournalAudit(utilisateur_id=utilisateur_id, action=action, objet=objet, avant=avant, apres=apres,
                        commentaire=commentaire))


def parametre(db: Session, cle: str):
    p = db.get(ParametreGlobal, cle)
    return p.valeur if p else PARAMETRES_DEFAUT.get(cle)
