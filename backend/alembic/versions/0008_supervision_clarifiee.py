"""Supervision clarifiée : suite des anomalies, alertes sur tentatives « vues », suite donnée aux signalements.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-29 19:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('controle', sa.Column('suivi', sa.String(length=500), nullable=True))
    op.add_column('controle', sa.Column('suivi_par', sa.Integer(), nullable=True))
    op.add_column('controle', sa.Column('suivi_le', sa.DateTime(), nullable=True))
    op.create_foreign_key('fk_controle_suivi_par', 'controle', 'utilisateur', ['suivi_par'], ['id'])
    op.add_column('tentative', sa.Column('vue_par', sa.Integer(), nullable=True))
    op.add_column('tentative', sa.Column('vue_le', sa.DateTime(), nullable=True))
    op.create_foreign_key('fk_tentative_vue_par', 'tentative', 'utilisateur', ['vue_par'], ['id'])
    op.add_column('signalement', sa.Column('action', sa.String(length=40), nullable=True))


def downgrade() -> None:
    op.drop_column('signalement', 'action')
    op.drop_constraint('fk_tentative_vue_par', 'tentative', type_='foreignkey')
    op.drop_column('tentative', 'vue_le')
    op.drop_column('tentative', 'vue_par')
    op.drop_constraint('fk_controle_suivi_par', 'controle', type_='foreignkey')
    op.drop_column('controle', 'suivi_le')
    op.drop_column('controle', 'suivi_par')
    op.drop_column('controle', 'suivi')
