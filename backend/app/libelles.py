"""Libellés affichés et exportés : un seul vocabulaire pour les écrans, les exports et le journal."""

ISSUES = {
    "sonde": "Sondé", "a_rappeler": "À rappeler", "pas_de_reponse": "Pas de réponse", "occupe": "Occupé",
    "messagerie": "Messagerie", "refus": "Refus", "faux_numero": "Faux numéro", "hors_cible": "Hors cible",
}

# Relecture d'un questionnaire
STATUTS_RELECTURE = {
    "a_controler": "Non relu", "conforme": "Conforme", "a_verifier": "Anomalie à traiter", "corrige": "Corrigé",
    "anomalie_close": "Anomalie close",
}
# Contre-appel de contrôle
STATUTS_CONTRE_APPEL = {
    "a_controler": "À contre-appeler", "confirme": "Confirmé", "non_confirme": "Non confirmé", "injoignable": "Client injoignable",
}
RAISONS_CONTROLE = {
    "echantillon": "Tirage aléatoire", "questionnaire_court": "Questionnaire anormalement court",
    "demande": "Demande du superviseur", "incoherence": "Incohérence justifiée par l'agent",
    "anomalie": "Demandé pour trancher une anomalie", "contre_appel": "Non confirmé au contre-appel",
}


def statut_controle(type_: str, statut: str | None) -> str:
    table = STATUTS_CONTRE_APPEL if type_ == "contre_appel" else STATUTS_RELECTURE
    return table.get(statut or "", statut or "")

MOTIFS_SIGNALEMENT = {"client_mecontent": "Client mécontent", "donnees_erronees": "Données du ticket erronées", "autre": "Autre"}
# Suite donnée par la supervision à un signalement d'agent
ACTIONS_SIGNALEMENT = {
    "client_rappele": "Client rappelé par la supervision", "donnees_corrigees": "Données du ticket corrigées",
    "transmis": "Transmis au service concerné", "agent_accompagne": "Agent accompagné ou formé",
    "sans_suite": "Classé sans suite",
}
