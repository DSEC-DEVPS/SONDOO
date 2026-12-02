"""Contre-appel : essais, heure de rappel demandée, lien vers l'anomalie qu'il vient trancher ; DSAT mensuel.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-02 16:30:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('controle', sa.Column('essais', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('controle', sa.Column('rappel_a', sa.DateTime(), nullable=True))
    op.add_column('controle', sa.Column('relecture_id', sa.Integer(), nullable=True))
    op.create_foreign_key('fk_controle_relecture', 'controle', 'controle', ['relecture_id'], ['id'])
    # Ancien circuit : un contre-appel « injoignable » pouvait encore être repris ; il compte désormais comme fini
    # après un essai (il reste visible, avec son statut, dans l'onglet Contrôles).
    op.execute("UPDATE controle SET essais = 1 WHERE type = 'contre_appel' AND statut = 'injoignable'")
    # DSAT : vide pour les mois déjà agrégés ; recalculé tant que leurs entrées existent, sinon affiché « — »
    op.add_column('indicateur_mensuel', sa.Column('dsat_defavorables', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column('indicateur_mensuel', 'dsat_defavorables')
    op.drop_constraint('fk_controle_relecture', 'controle', type_='foreignkey')
    op.drop_column('controle', 'relecture_id')
    op.drop_column('controle', 'rappel_a')
    op.drop_column('controle', 'essais')
