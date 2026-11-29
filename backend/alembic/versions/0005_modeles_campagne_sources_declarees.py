"""Modèles de campagne et sources déclarées.

- type_source : catalogue des sources (les 6 sources du système et celles déclarées sans code) ;
- src_generique : lignes des sources déclarées ;
- modele_campagne, modele_version : modèles de campagne versionnés ;
- campagne.modele_id ; campagne.type élargi (code du modèle d'origine, indicatif) ;
- parametre_quota.planchers : plancher par ligne.

Le catalogue des sources du système, les 5 modèles livrés et le rattachement des campagnes existantes à leur
modèle sont faits au démarrage par `python -m app.seed` (idempotent), comme les autres données initiales.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-29 12:22:39.679650
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('modele_campagne',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('code', sa.String(length=40), nullable=False),
    sa.Column('nom', sa.String(length=120), nullable=False),
    sa.Column('description', sa.String(length=1000), nullable=True),
    sa.Column('systeme', sa.Boolean(), nullable=False),
    sa.Column('actif', sa.Boolean(), nullable=False),
    sa.Column('cree_par', sa.Integer(), nullable=True),
    sa.Column('cree_le', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['cree_par'], ['utilisateur.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('code'),
    sa.UniqueConstraint('nom')
    )
    op.create_table('type_source',
    sa.Column('code', sa.String(length=30), nullable=False),
    sa.Column('nom', sa.String(length=120), nullable=False),
    sa.Column('description', sa.String(length=500), nullable=True),
    sa.Column('systeme', sa.Boolean(), nullable=False),
    sa.Column('actif', sa.Boolean(), nullable=False),
    sa.Column('colonnes', sa.JSON(), nullable=False),
    sa.Column('colonne_numero', sa.String(length=60), nullable=True),
    sa.Column('colonnes_date', sa.JSON(), nullable=False),
    sa.Column('signature', sa.JSON(), nullable=False),
    sa.Column('mots_nom_fichier', sa.JSON(), nullable=False),
    sa.Column('ordre', sa.Integer(), nullable=False),
    sa.Column('cree_par', sa.Integer(), nullable=True),
    sa.Column('cree_le', sa.DateTime(), nullable=False),
    sa.Column('modifie_le', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['cree_par'], ['utilisateur.id'], ),
    sa.PrimaryKeyConstraint('code'),
    sa.UniqueConstraint('nom')
    )
    op.create_table('modele_version',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('modele_id', sa.Integer(), nullable=False),
    sa.Column('numero', sa.Integer(), nullable=False),
    sa.Column('statut', sa.String(length=20), nullable=False),
    sa.Column('definition', sa.JSON(), nullable=False),
    sa.Column('commentaire', sa.String(length=500), nullable=True),
    sa.Column('cree_par', sa.Integer(), nullable=True),
    sa.Column('cree_le', sa.DateTime(), nullable=False),
    sa.Column('publiee_par', sa.Integer(), nullable=True),
    sa.Column('publiee_le', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['cree_par'], ['utilisateur.id'], ),
    sa.ForeignKeyConstraint(['modele_id'], ['modele_campagne.id'], ),
    sa.ForeignKeyConstraint(['publiee_par'], ['utilisateur.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('modele_id', 'numero')
    )
    op.create_index(op.f('ix_modele_version_modele_id'), 'modele_version', ['modele_id'], unique=False)
    op.create_table('src_generique',
    sa.Column('type_source', sa.String(length=30), nullable=False),
    sa.Column('date_ref', sa.DateTime(), nullable=True),
    sa.Column('valeurs', sa.JSON(), nullable=False),
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('empreinte', sa.String(length=64), nullable=False),
    sa.Column('lot_id', sa.Integer(), nullable=False),
    sa.Column('numero_brut', sa.String(length=60), nullable=True),
    sa.Column('numero', sa.String(length=8), nullable=True),
    sa.Column('motif_rejet_numero', sa.String(length=40), nullable=True),
    sa.Column('autres', sa.JSON(), nullable=False),
    sa.ForeignKeyConstraint(['lot_id'], ['import_lot.id'], ),
    sa.ForeignKeyConstraint(['type_source'], ['type_source.code'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('empreinte')
    )
    op.create_index(op.f('ix_src_generique_date_ref'), 'src_generique', ['date_ref'], unique=False)
    op.create_index(op.f('ix_src_generique_lot_id'), 'src_generique', ['lot_id'], unique=False)
    op.create_index(op.f('ix_src_generique_numero'), 'src_generique', ['numero'], unique=False)
    op.create_index('ix_src_generique_type_date', 'src_generique', ['type_source', 'date_ref'], unique=False)
    op.add_column('campagne', sa.Column('modele_id', sa.Integer(), nullable=True))
    op.alter_column('campagne', 'type',
               existing_type=mysql.VARCHAR(length=10),
               type_=sa.String(length=40),
               existing_nullable=False)
    op.create_index(op.f('ix_campagne_modele_id'), 'campagne', ['modele_id'], unique=False)
    op.create_foreign_key('fk_campagne_modele_id', 'campagne', 'modele_campagne', ['modele_id'], ['id'])
    op.alter_column('import_lot', 'type_source',
               existing_type=mysql.VARCHAR(length=20),
               type_=sa.String(length=30),
               existing_nullable=True)
    # Colonne JSON obligatoire : ajoutée vide, remplie, puis rendue obligatoire (pas de défaut littéral en JSON)
    op.add_column('parametre_quota', sa.Column('planchers', sa.JSON(), nullable=True))
    op.execute("UPDATE parametre_quota SET planchers = '{}' WHERE planchers IS NULL")
    op.alter_column('parametre_quota', 'planchers', existing_type=sa.JSON(), nullable=False)


def downgrade() -> None:
    op.drop_column('parametre_quota', 'planchers')
    op.alter_column('import_lot', 'type_source',
               existing_type=sa.String(length=30),
               type_=mysql.VARCHAR(length=20),
               existing_nullable=True)
    op.drop_constraint('fk_campagne_modele_id', 'campagne', type_='foreignkey')
    op.drop_index(op.f('ix_campagne_modele_id'), table_name='campagne')
    op.alter_column('campagne', 'type',
               existing_type=sa.String(length=40),
               type_=mysql.VARCHAR(length=10),
               existing_nullable=False)
    op.drop_column('campagne', 'modele_id')
    # Supprimer une table emporte ses index (MySQL refuse de retirer seul un index utilisé par une clé étrangère)
    op.drop_table('src_generique')
    op.drop_table('modele_version')
    op.drop_table('type_source')
    op.drop_table('modele_campagne')
