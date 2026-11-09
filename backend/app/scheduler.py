"""Planificateur (14.1), processus séparé : python -m app.scheduler"""
import logging

from apscheduler.schedulers.blocking import BlockingScheduler

from datetime import date, datetime, timedelta

from .db import SessionLocal

from .services import constitution, fichiers, file_appel, sources, surveillance
from .services.audit import dossier_partage

log = logging.getLogger("sondoo.planificateur")


_derniere_lecture: datetime | None = None


def lire_dossier(forcer: bool = False) -> None:
    """Parcourt le dossier partagé à l'intervalle choisi dans l'écran Paramètres (relu à chaque minute)."""
    global _derniere_lecture
    with SessionLocal() as db:
        d = dossier_partage(db)
        if not forcer and _derniere_lecture and datetime.now() - _derniere_lecture < timedelta(minutes=d["intervalle_min"]) - timedelta(seconds=5):
            return
        _derniere_lecture = datetime.now()
        for lot in sources.scruter_dossier(db, d["chemin"]):
            log.info("Fichier %s : %s (%s nouvelles lignes)", lot.nom_fichier, lot.statut, lot.nouvelles)
        for l in constitution.preparer_lancements_du_jour(db):
            log.info("Lancement #%s préparé automatiquement (%s), en attente de validation", l.id, l.campagne.nom)


def alertes() -> None:
    with SessionLocal() as db:
        r = surveillance.calculer_alertes(db)
        if r["nouvelles"] or r["resolues"]:
            log.info("Alertes : %s actives, %s nouvelles, %s résolues", r["actives"], r["nouvelles"], r["resolues"])


def rapport_mensuel() -> None:
    """F-05 : le 1er du mois, rapport du mois écoulé ; expiration des exports de plus de 30 jours."""
    mois = date.today().replace(day=1) - timedelta(days=1)
    with SessionLocal() as db:
        f = fichiers.rapport_mensuel(db, f"{mois:%Y-%m}")
        log.info("Rapport mensuel %s produit (%s)", f"{mois:%Y-%m}", f.nom)


def menage() -> None:
    with SessionLocal() as db:
        n = fichiers.purger_expires(db)
        if n:
            log.info("%s exports expirés effacés", n)


def entretien_file() -> None:
    with SessionLocal() as db:
        liberees = file_appel.liberer_reservations(db)
        expirees = file_appel.cloturer_expires(db)
        if liberees or expirees:
            log.info("Réservations libérées : %s ; entrées expirées : %s", liberees, expirees)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    planif = BlockingScheduler(timezone="Africa/Bamako")
    planif.add_job(lire_dossier, "interval", minutes=1, id="dossier", max_instances=1, coalesce=True)
    # La spécification prévoit 15 min ; la libération des réservations est plus fine pour respecter C-02.
    planif.add_job(rapport_mensuel, "cron", day=1, hour=6, id="rapport_mensuel", coalesce=True)
    planif.add_job(menage, "cron", hour=3, id="menage", coalesce=True)
    planif.add_job(alertes, "interval", minutes=5, id="alertes", max_instances=1, coalesce=True)
    planif.add_job(entretien_file, "interval", minutes=1, id="file", max_instances=1, coalesce=True)
    with SessionLocal() as db:
        log.info("Planificateur démarré (dossier : %s)", dossier_partage(db)["chemin"])
    lire_dossier(forcer=True)
    planif.start()


if __name__ == "__main__":
    main()
