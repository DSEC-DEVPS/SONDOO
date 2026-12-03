"""Distribution des lancements en lots d'équipe : une entrée peut être réservée à une équipe.

Les lancements déjà confiés à des équipes gardent leur file commune (equipe_id vide) jusqu'à leur prochaine
distribution. Le droit « Distribuer les lancements » est ajouté par le référentiel des droits au démarrage.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-03 12:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0013'
down_revision = '0012'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('entree', sa.Column('equipe_id', sa.Integer(), nullable=True))
    op.create_index(op.f('ix_entree_equipe_id'), 'entree', ['equipe_id'], unique=False)
    op.create_foreign_key('fk_entree_equipe', 'entree', 'equipe', ['equipe_id'], ['id'])


def downgrade() -> None:
    # MariaDB : la clé étrangère d'abord, puis l'index qu'elle utilisait, puis la colonne
    op.drop_constraint('fk_entree_equipe', 'entree', type_='foreignkey')
    op.drop_index(op.f('ix_entree_equipe_id'), table_name='entree')
    op.drop_column('entree', 'equipe_id')
    op.execute("DELETE FROM profil_permission WHERE permission = 'lancements.distribuer'")
    op.execute("DELETE FROM derogation_permission WHERE permission = 'lancements.distribuer'")
