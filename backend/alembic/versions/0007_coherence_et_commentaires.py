"""Règles de cohérence et commentaires par réponse.

- reponse.commentaires_choix : commentaire demandé par une réponse choisie ({valeur: texte}) ;
- justification_coherence : justifications des agents pour les règles « avertissement » non respectées.

Les règles elles-mêmes vivent dans la définition JSON des versions de questionnaire (aucune colonne).

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-29 14:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('reponse', sa.Column('commentaires_choix', sa.JSON(), nullable=True))
    op.create_table('justification_coherence',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('entree_id', sa.Integer(), nullable=False),
    sa.Column('tentative_id', sa.Integer(), nullable=True),
    sa.Column('regle', sa.String(length=40), nullable=False),
    sa.Column('libelle', sa.String(length=255), nullable=True),
    sa.Column('message', sa.String(length=500), nullable=True),
    sa.Column('questions', sa.JSON(), nullable=False),
    sa.Column('justification', sa.Text(), nullable=False),
    sa.Column('agent_id', sa.Integer(), nullable=False),
    sa.Column('cree_le', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['agent_id'], ['utilisateur.id'], name='fk_justif_agent'),
    sa.ForeignKeyConstraint(['entree_id'], ['entree.id'], name='fk_justif_entree'),
    sa.ForeignKeyConstraint(['tentative_id'], ['tentative.id'], name='fk_justif_tentative'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_justification_coherence_entree_id', 'justification_coherence', ['entree_id'])


def downgrade() -> None:
    op.drop_table('justification_coherence')
    op.drop_column('reponse', 'commentaires_choix')
