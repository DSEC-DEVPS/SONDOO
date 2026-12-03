"""Rapports mensuels retirés : « Tout exporter » sur le mois les remplace, dans le périmètre de chacun.

Les rapports déjà produits couvraient tous les sites et ignoraient le droit sur les numéros : ils sont effacés
(fichier et ligne), ainsi que les deux droits « Voir / Produire un rapport mensuel » dans la matrice.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-02 20:00:00
"""
import os

from alembic import op
import sqlalchemy as sa


revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None

DROITS = ('reporting.rapports', 'reporting.rapports_generer')
# Droits par défaut d'avant, remis par un retour arrière (l'administrateur les a toujours)
DEFAUTS = {'reporting.rapports': ('gestionnaire', 'responsable', 'lecteur'),
           'reporting.rapports_generer': ('gestionnaire', 'responsable')}


def upgrade() -> None:
    conn = op.get_bind()
    for (chemin,) in conn.execute(sa.text("SELECT chemin FROM fichier WHERE type = 'rapport_mensuel'")):
        if chemin:
            try:
                os.remove(chemin)
            except OSError:
                pass  # déjà absent, ou volume non monté : la ligne est retirée quand même
    op.execute("DELETE FROM fichier WHERE type = 'rapport_mensuel'")
    liste = ", ".join(f"'{d}'" for d in DROITS)
    op.execute(f"DELETE FROM profil_permission WHERE permission IN ({liste})")
    op.execute(f"DELETE FROM derogation_permission WHERE permission IN ({liste})")


def downgrade() -> None:
    conn = op.get_bind()
    profils = {p for (p,) in conn.execute(sa.text("SELECT code FROM profil"))}
    for droit, familles in DEFAUTS.items():
        for f in familles:
            if f in profils:
                conn.execute(sa.text("INSERT INTO profil_permission (profil, permission) VALUES (:p, :d)"), {"p": f, "d": droit})
