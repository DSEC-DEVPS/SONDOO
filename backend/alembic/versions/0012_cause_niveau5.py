"""Causes d'insatisfaction : 5 niveaux par arborescence (colonne niveau5 des analyses).

Le droit « Voir l'onglet Arborescence des causes » est ajouté par le référentiel des droits au démarrage.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-03 11:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0012'
down_revision = '0011'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('analyse_cause', sa.Column('niveau5', sa.String(length=200), nullable=True))


def downgrade() -> None:
    # Le 5e niveau des analyses est perdu ; les options de niveau 5 aussi (l'arborescence revient à 4 niveaux)
    op.drop_column('analyse_cause', 'niveau5')
    op.execute("DELETE FROM cause_option WHERE niveau = 5")
    op.execute("DELETE FROM profil_permission WHERE permission = 'causes.arborescence'")
    op.execute("DELETE FROM derogation_permission WHERE permission = 'causes.arborescence'")
