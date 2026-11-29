"""Génère des exports fictifs de la veille pour essayer les 5 campagnes de SONDOO.

Clôtures et créations (froid, chaud), créations de la semaine précédente (OE), tickets digitaux, e-mail et
interventions Dimelo (Dimelo), export SVI (SVI), et souscriptions Max It (source déclarée de l'exemple).

Usage : python scripts/generer_demo.py <dossier> [nombre_de_clotures] [date AAAA-MM-JJ]
Les fichiers ont les en-têtes réels des exports (cahier des charges, 3.2).
"""
import csv
import random
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ENTETES = ["Numéro du case", "IWS Interaction Id", "Numéro Appelant (Connecté à) (Case)", "Lignes du clients", "Créé par",
           "Description", "Créé le", "Commentaire de la solution apporte", "Groupe de traitement de l'agent", "Statut", "Sujet",
           "Catégorie", "Motif", "Service", "Site", "Modifier le", "Modifier Par", "Propriétaire"]

GROUPES_CLOTURE = {"BACKOFFICE_CM": 30, "BACKOFFICE RESIDENTIEL": 18, "BACKOFFICE_TCC": 12, "BACKOFFICE_HV": 9,
                   "BACKOFFICE RESIDENTIEL CM": 8, "BACKOFFICE RESIDENTIEL TCC": 8, "SAV B2B": 6, "EXPERT_N3": 7,
                   "SAV DEDIE B2B": 2}
GROUPES_CREATION = {"Plateau_7444": 6, "PLATEAU_CM_7414": 3, "PLATEAU_TCC_7414": 3, "PLATEAU_7400": 40}
MOTIFS = ["Réclamation facture", "Problème de connexion internet", "Activation forfait", "Transfert d'argent non reçu",
          "Changement de SIM", "Résiliation", "Portabilité", "Coupure réseau", "Demande d'information offre"]
SERVICES = [("7400", "CM"), ("7400", "TCC"), ("7400", "HV"), ("37070", "CM"), ("37070", "TCC"), ("37171", "CM"),
            ("37171", "TCC"), ("7414", "CM"), ("7414", "TCC")]
POIDS_SERVICES = [36, 36, 6, 8, 8, 2, 2, 4, 4]
MOTIFS_OE = ["OE – souscription", "OE – facture électricité", "Réclamation OE", "OE – coupure", "OE – kit solaire"]
CONSEILLERS = ["Konaté A.", "Diallo B.", "Touré C.", "Cissé D.", "Sidibé E.", "Dembélé F."]


def numero(rng: random.Random) -> str:
    n = rng.choice(["7", "9", "2"]) + "".join(rng.choice("0123456789") for _ in range(7))
    if n.startswith("9") and n[1] in "56789":
        n = "9" + rng.choice("01234") + n[2:]
    forme = rng.random()
    if forme < 0.15:
        return "00223" + n
    if forme < 0.3:
        return "+223 " + " ".join(n[i:i + 2] for i in range(0, 8, 2))
    if forme < 0.35:
        return n + ".0"
    if forme < 0.37:
        return n[:6]  # format invalide
    return n


def lignes(rng: random.Random, groupes: dict[str, int], n: int, jour: date, prefixe: str) -> list[list[str]]:
    poids = list(groupes.values())
    noms = list(groupes)
    res = []
    deja: list[str] = []
    for i in range(n):
        g = rng.choices(noms, poids)[0]
        num = rng.choice(deja) if deja and rng.random() < 0.05 else numero(rng)
        deja.append(num)
        motif = rng.choice(MOTIFS)
        if g == "Plateau_7444" and rng.random() < 0.25:
            motif = "APPEL DEST. " + motif
        service, site = rng.choices(SERVICES, POIDS_SERVICES)[0]
        if rng.random() < 0.04:
            motif = rng.choice(MOTIFS_OE)
        cree = datetime.combine(jour, datetime.min.time()) + timedelta(minutes=rng.randint(7 * 60, 19 * 60))
        modifie = cree + timedelta(minutes=rng.randint(5, 180))
        res.append([f"{prefixe}-{jour:%y%m%d}-{i:05d}", str(rng.randint(10**8, 10**9)), num, "", rng.choice(CONSEILLERS), "",
                    cree.strftime("%d/%m/%Y %H:%M:%S"), "Traité", g, "Clôturé", "", "", motif, service, site,
                    modifie.strftime("%d/%m/%Y %H:%M:%S"), rng.choice(CONSEILLERS), ""])
    return res


def ecrire(chemin: Path, contenu: list[list[str]]) -> None:
    with chemin.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(ENTETES)
        w.writerows(contenu)
    print(f"{chemin} : {len(contenu)} lignes")


def _ecrire(chemin: Path, entetes: list[str], contenu: list[list[str]]) -> None:
    with chemin.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(entetes)
        w.writerows(contenu)
    print(f"{chemin} : {len(contenu)} lignes")


def svi(rng: random.Random, n: int, jour: date) -> list[list[str]]:
    entetes = ["RESOURCE_NAME", "EMPLOYEE_ID", "SERVICE", "DIM_ATTRIBUTE_1", "DIM_ATTRIBUTE_2", "INTERACTION_ID", "DATE_DEBUT",
               "DATE_FIN", "INTERACTION_TYPE", "SOURCE_ADDRESS", "TARGET_ADDRESS", "STATUS", "NUMERO"]
    res = []
    for i in range(n):
        t = rng.random()
        d1, d2 = ("none", "none") if t < 0.12 else ("PARLER_TELECONSEILLER", "1") if t < 0.16 else (
            rng.choice(["SOLDE", "FORFAIT", "ORANGE_MONEY", "PUK"]), rng.choice(["1", "2", "3"]))
        debut = datetime.combine(jour, datetime.min.time()) + timedelta(seconds=rng.randint(7 * 3600, 21 * 3600))
        res.append(["SVI", "", rng.choices(["7400", "37070", "37171", "7414"], [72, 16, 3, 9])[0], d1, d2, f"SVI{jour:%y%m%d}{i:06d}",
                    debut.strftime("%Y-%m-%d %H:%M:%S"), (debut + timedelta(seconds=rng.randint(20, 400))).strftime("%Y-%m-%d %H:%M:%S"),
                    "Inbound", numero(rng), "7400", "Terminé", "7400"])
    return [entetes] + res


def dimelo(rng: random.Random, n: int, jour: date):
    social = ["Canal Social", "Source", "ID Conversation", "Numéro du case", "Motif", "Créé le (Case)",
              "Groupe de traitement de l'agent", "Statut", "Lignes du clients (Connecté de) (Réseau Social)"]
    mail = ["Canal Social", "Source", "ID de la conversation DIMELO", "Numéro du case", "Motif", "Créé le (Case)",
            "Groupe de traitement de l'agent", "Statut", "Lignes du clients (Connecté de) (Courrier électronique)"]
    inter = ["created_at", "updated_at", "source_id", "source_type", "source_name", "content_thread_id", "id", "status"]
    tickets_s, tickets_m, interventions = [], [], []
    for i in range(n):
        cree = datetime.combine(jour, datetime.min.time()) + timedelta(minutes=rng.randint(7 * 60, 22 * 60))
        fil = f"TH{jour:%y%m%d}{i:05d}"
        if rng.random() < 0.75:
            canal = rng.choice(["Facebook", "Messenger", "Twitter", "Instagram"])
            tickets_s.append([canal, "Page Orange", fil, f"DIG-{i:05d}", rng.choice(MOTIFS), cree.strftime("%d/%m/%Y %H:%M:%S"),
                              "SOCIAL_MEDIA", "Clôturé", numero(rng)])
            if rng.random() < 0.6:
                interventions.append([(cree + timedelta(minutes=3)).strftime("%Y-%m-%d %H:%M:%S"), "", "s1",
                                      rng.choice(["dimelo_sdk", "messenger", "facebook"]), "Orange Mali", fil, f"IV{i:05d}", "closed"])
        else:
            tickets_m.append(["", "", fil, f"MAIL-{i:05d}", rng.choice(MOTIFS), cree.strftime("%d/%m/%Y %H:%M:%S"), "EMAIL",
                              "Clôturé", numero(rng)])
            interventions.append([(cree + timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S"), "", "m1", "email",
                                  "contact@", fil, f"IV{i:05d}", "closed"])
    return [social] + tickets_s, [mail] + tickets_m, [inter] + interventions


def maxit(rng: random.Random, n: int, jour: date) -> list[list[str]]:
    """Export fictif « Souscriptions Max It », pour l'exemple de campagne créée par paramétrage (source déclarée)."""
    entetes = ["N° Souscription", "MSISDN", "Date souscription", "Offre", "Canal de souscription", "Statut", "Agence"]
    offres = ["Max It Pro", "Max It Famille", "Max It Jeunes", "Max It Test interne"]
    lignes = [entetes]
    for i in range(n):
        h = datetime.combine(jour, datetime.min.time()) + timedelta(minutes=rng.randrange(8 * 60, 20 * 60))
        lignes.append([f"MX{jour:%y%m%d}{i:05d}", numero(rng), h.strftime("%d/%m/%Y %H:%M:%S"),
                       rng.choices(offres, [50, 30, 18, 2])[0], rng.choices(["USSD", "Application", "Agence"], [50, 35, 15])[0],
                       rng.choices(["Validée", "Annulée", "En attente"], [85, 10, 5])[0], f"Bamako {rng.randrange(1, 7)}"])
    return lignes


def main() -> None:
    dossier = Path(sys.argv[1] if len(sys.argv) > 1 else "depot")
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 2500
    dossier.mkdir(parents=True, exist_ok=True)
    hier = date.fromisoformat(sys.argv[3]) if len(sys.argv) > 3 else date.today() - timedelta(days=1)
    rng = random.Random(hier.toordinal())
    ecrire(dossier / f"clotures_{hier:%Y%m%d}.csv", lignes(rng, GROUPES_CLOTURE, n, hier, "CLO"))
    ecrire(dossier / f"creations_{hier:%Y%m%d}.csv", lignes(rng, GROUPES_CREATION, n // 2, hier, "CRE"))
    # Semaine précédente pour l'OE (une création sur 25 porte un motif OE)
    lundi = hier - timedelta(days=hier.weekday() + (7 if hier.weekday() < 6 else 0))
    semaine = [l for j in range(7) for l in lignes(rng, GROUPES_CREATION, n // 5, lundi + timedelta(days=j), f"S{j}")]
    ecrire(dossier / f"creations_semaine_{lundi:%Y%m%d}.csv", semaine)
    e = svi(rng, n, hier)
    _ecrire(dossier / f"export_svi_{hier:%Y%m%d}.csv", e[0], e[1:])
    s_, m_, i_ = dimelo(rng, n // 3, hier)
    _ecrire(dossier / f"tickets_digitaux_{hier:%Y%m%d}.csv", s_[0], s_[1:])
    _ecrire(dossier / f"tickets_email_{hier:%Y%m%d}.csv", m_[0], m_[1:])
    _ecrire(dossier / f"interventions_dimelo_{hier:%Y%m%d}.csv", i_[0], i_[1:])
    # Source déclarée de l'exemple Max It (chargée seulement si la source est déclarée : scripts/exemple_max_it.py)
    x = maxit(rng, n // 4, hier)
    _ecrire(dossier / f"souscriptions_maxit_{hier:%Y%m%d}.csv", x[0], x[1:])


if __name__ == "__main__":
    main()
