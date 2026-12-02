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
    # Contre-appel : essais (sans réponse ou « rappeler plus tard ») avant « Client injoignable »
    "controle": {"taux_relecture": 0.05, "contre_appel_essais": 2},
    # Suivi de la majoration (5.11) : ligne signalée au-delà de 10 points d'écart
    "majoration": {"ecart_signale": 0.10, "jours_observation": 30},
    # Paramètres techniques (17) : chemin vu par le serveur ; vide = valeur de l'installation
    "dossier_partage": {"chemin": "", "intervalle_min": 5},
    "securite": {"echecs_avant_verrouillage": 5, "inactivite_minutes": 30},
    "conservation": {"exports_jours": 30},
}

# Valeurs exprimées en part (0 à 1), affichées en pourcentage à l'écran
PARTS = {"projection_min", "ecart_joignabilite", "ecart_non_joints_agent", "taux_relecture", "ecart_signale"}
BORNES = {"contre_appel_essais": (1, 5), "heure_donnees_manquantes": (0, 23), "longueur": (6, 12), "intervalle_min": (1, 1440),
          "echecs_avant_verrouillage": (1, 20), "inactivite_minutes": (5, 480), "exports_jours": (1, 365),
          "rafraichissement_s": (10, 600), "jours_observation": (7, 365)}


class ParametreInvalide(ValueError):
    pass


def _nombre(cle: str, v, defaut):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ParametreInvalide(f"« {cle} » doit être un nombre.")
    if isinstance(defaut, int) and not float(v).is_integer():
        raise ParametreInvalide(f"« {cle} » doit être un nombre entier.")
    v = int(v) if isinstance(defaut, int) else float(v)
    bas, haut = (0, 1) if cle in PARTS else BORNES.get(cle, (0, 10_000_000))
    if not bas <= v <= haut:
        if cle in PARTS:
            raise ParametreInvalide(f"« {cle} » doit être compris entre 0 et 100 %.")
        raise ParametreInvalide(f"« {cle} » doit être compris entre {bas} et {haut}.")
    return v


def _liste(cle: str, v) -> list[str]:
    if not isinstance(v, list) or not v or not all(isinstance(x, str) and x.strip() for x in v):
        raise ParametreInvalide(f"« {cle} » doit être une liste de valeurs non vides.")
    v = [x.strip() for x in v]
    if len(set(v)) != len(v):
        raise ParametreInvalide(f"« {cle} » contient des valeurs en double.")
    if cle in ("prefixes_pays", "prefixes_exclus") and not all(x.isdigit() for x in v):
        raise ParametreInvalide(f"« {cle} » ne doit contenir que des chiffres.")
    return v


def valider_parametre(cle: str, valeur):
    """Contrôle une nouvelle valeur d'après la forme de la valeur par défaut."""
    if cle not in PARAMETRES_DEFAUT:
        raise ParametreInvalide("Paramètre inconnu.")
    defaut = PARAMETRES_DEFAUT[cle]
    if isinstance(defaut, dict):
        if not isinstance(valeur, dict) or set(valeur) != set(defaut):
            raise ParametreInvalide(f"« {cle} » attend les champs : {', '.join(defaut)}.")
        res = {}
        for k, d in defaut.items():
            v = valeur[k]
            if isinstance(d, list):
                res[k] = _liste(k, v)
            elif isinstance(d, str):
                if not isinstance(v, str):
                    raise ParametreInvalide(f"« {k} » doit être un texte.")
                res[k] = v.strip()
            else:
                res[k] = _nombre(k, v, d)
        return res
    if isinstance(defaut, list):
        return _liste(cle, valeur)
    return _nombre(cle, valeur, defaut)


def journaliser(db: Session, utilisateur_id: int | None, action: str, objet: str, avant=None, apres=None,
                commentaire: str | None = None) -> None:
    db.add(JournalAudit(utilisateur_id=utilisateur_id, action=action, objet=objet, avant=avant, apres=apres,
                        commentaire=commentaire))


def parametre(db: Session, cle: str):
    p = db.get(ParametreGlobal, cle)
    defaut = PARAMETRES_DEFAUT.get(cle)
    if p is None:
        return defaut
    # Un champ ajouté par une version ultérieure prend sa valeur par défaut
    return {**defaut, **p.valeur} if isinstance(defaut, dict) and isinstance(p.valeur, dict) else p.valeur


def dossier_partage(db: Session) -> dict:
    from ..config import get_settings

    d = parametre(db, "dossier_partage")
    return {"chemin": d.get("chemin") or get_settings().dossier_partage, "intervalle_min": d["intervalle_min"]}
