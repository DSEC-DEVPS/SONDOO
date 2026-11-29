"""Sites et matrice des droits.

- site : sites (vision globale, site exécutant par défaut) ;
- profil, profil_permission : profils (les 6 rôles d'origine et ceux créés dans la matrice) et leurs permissions ;
- derogation_permission : droits accordés ou retirés à une personne, éventuellement jusqu'à une date ;
- utilisateur.profil, utilisateur.site_id, equipe.site_id ;
- campagne.site_id (site gestionnaire), campagne.site_executant_id (exception propre à la campagne) ;
- lancement.site_executant_id, lancement.equipes (liste vide : toutes les équipes du site).

Au démarrage, `python -m app.seed` crée les profils avec les droits d'avant la matrice, le site « Siège » (vision
globale, site exécutant par défaut) et y rattache comptes, équipes, campagnes et lancements existants.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-29 13:02:12.492377
"""
from alembic import op
import sqlalchemy as sa


revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('profil',
    sa.Column('code', sa.String(length=40), nullable=False),
    sa.Column('libelle', sa.String(length=120), nullable=False),
    sa.Column('famille', sa.String(length=20), nullable=False),
    sa.Column('systeme', sa.Boolean(), nullable=False),
    sa.Column('cree_le', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('code'),
    sa.UniqueConstraint('libelle')
    )
    op.create_table('site',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('nom', sa.String(length=100), nullable=False),
    sa.Column('vision_globale', sa.Boolean(), nullable=False),
    sa.Column('executant_defaut', sa.Boolean(), nullable=False),
    sa.Column('actif', sa.Boolean(), nullable=False),
    sa.Column('cree_le', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('nom')
    )
    op.create_table('profil_permission',
    sa.Column('profil', sa.String(length=40), nullable=False),
    sa.Column('permission', sa.String(length=60), nullable=False),
    sa.ForeignKeyConstraint(['profil'], ['profil.code'], ),
    sa.PrimaryKeyConstraint('profil', 'permission')
    )
    op.create_table('derogation_permission',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('utilisateur_id', sa.Integer(), nullable=False),
    sa.Column('permission', sa.String(length=60), nullable=False),
    sa.Column('effet', sa.String(length=10), nullable=False),
    sa.Column('expire_le', sa.DateTime(), nullable=True),
    sa.Column('motif', sa.String(length=500), nullable=True),
    sa.Column('cree_par', sa.Integer(), nullable=True),
    sa.Column('cree_le', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['cree_par'], ['utilisateur.id'], ),
    sa.ForeignKeyConstraint(['utilisateur_id'], ['utilisateur.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('utilisateur_id', 'permission')
    )
    op.create_index(op.f('ix_derogation_permission_utilisateur_id'), 'derogation_permission', ['utilisateur_id'], unique=False)
    op.add_column('campagne', sa.Column('site_id', sa.Integer(), nullable=True))
    op.add_column('campagne', sa.Column('site_executant_id', sa.Integer(), nullable=True))
    op.create_index(op.f('ix_campagne_site_id'), 'campagne', ['site_id'], unique=False)
    op.create_foreign_key('fk_campagne_site_executant_id', 'campagne', 'site', ['site_executant_id'], ['id'])
    op.create_foreign_key('fk_campagne_site_id', 'campagne', 'site', ['site_id'], ['id'])
    op.add_column('equipe', sa.Column('site_id', sa.Integer(), nullable=True))
    op.create_index(op.f('ix_equipe_site_id'), 'equipe', ['site_id'], unique=False)
    op.create_foreign_key('fk_equipe_site_id', 'equipe', 'site', ['site_id'], ['id'])
    op.add_column('lancement', sa.Column('site_executant_id', sa.Integer(), nullable=True))
    # Colonne JSON obligatoire : ajoutée vide, remplie, puis rendue obligatoire
    op.add_column('lancement', sa.Column('equipes', sa.JSON(), nullable=True))
    op.execute("UPDATE lancement SET equipes = '[]' WHERE equipes IS NULL")
    op.alter_column('lancement', 'equipes', existing_type=sa.JSON(), nullable=False)
    op.create_index(op.f('ix_lancement_site_executant_id'), 'lancement', ['site_executant_id'], unique=False)
    op.create_foreign_key('fk_lancement_site_executant_id', 'lancement', 'site', ['site_executant_id'], ['id'])
    op.add_column('utilisateur', sa.Column('profil', sa.String(length=40), nullable=True))
    op.add_column('utilisateur', sa.Column('site_id', sa.Integer(), nullable=True))
    op.create_index(op.f('ix_utilisateur_site_id'), 'utilisateur', ['site_id'], unique=False)
    op.create_foreign_key('fk_utilisateur_profil', 'utilisateur', 'profil', ['profil'], ['code'])
    op.create_foreign_key('fk_utilisateur_site_id', 'utilisateur', 'site', ['site_id'], ['id'])


def downgrade() -> None:
    op.execute("DELETE FROM parametre_global WHERE cle = '_permissions_connues'")
    op.drop_constraint('fk_utilisateur_site_id', 'utilisateur', type_='foreignkey')
    op.drop_constraint('fk_utilisateur_profil', 'utilisateur', type_='foreignkey')
    op.drop_index(op.f('ix_utilisateur_site_id'), table_name='utilisateur')
    op.drop_column('utilisateur', 'site_id')
    op.drop_column('utilisateur', 'profil')
    op.drop_constraint('fk_lancement_site_executant_id', 'lancement', type_='foreignkey')
    op.drop_index(op.f('ix_lancement_site_executant_id'), table_name='lancement')
    op.drop_column('lancement', 'equipes')
    op.drop_column('lancement', 'site_executant_id')
    op.drop_constraint('fk_equipe_site_id', 'equipe', type_='foreignkey')
    op.drop_index(op.f('ix_equipe_site_id'), table_name='equipe')
    op.drop_column('equipe', 'site_id')
    op.drop_constraint('fk_campagne_site_id', 'campagne', type_='foreignkey')
    op.drop_constraint('fk_campagne_site_executant_id', 'campagne', type_='foreignkey')
    op.drop_index(op.f('ix_campagne_site_id'), table_name='campagne')
    op.drop_column('campagne', 'site_executant_id')
    op.drop_column('campagne', 'site_id')
    # Supprimer une table emporte ses index
    op.drop_table('derogation_permission')
    op.drop_table('profil_permission')
    op.drop_table('site')
    op.drop_table('profil')
