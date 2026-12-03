"""Causes d'insatisfaction : arborescence par campagne et indicateur, analyses par entrée et indicateur.

L'ancien suivi des « clients très insatisfaits » est repris : chaque client déjà traité devient une analyse
(DSAT pour une note de satisfaction au plus bas, NPS pour un NPS bas) avec son action et le commentaire
« Repris de l'ancien suivi », sans cause. Les clients encore ouverts réapparaissent d'eux-mêmes dans
« À analyser ». La table suivi_client et le droit « Suivre les clients très insatisfaits » sont retirés.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-03 10:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None

REPRISE = "Repris de l'ancien suivi des clients très insatisfaits."


def upgrade() -> None:
    op.create_table('cause_option',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('campagne_id', sa.Integer(), nullable=False),
    sa.Column('indicateur', sa.String(length=10), nullable=False),
    sa.Column('parent_id', sa.Integer(), nullable=True),
    sa.Column('niveau', sa.Integer(), nullable=False),
    sa.Column('libelle', sa.String(length=200), nullable=False),
    sa.Column('ordre', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['campagne_id'], ['campagne.id'], ),
    sa.ForeignKeyConstraint(['parent_id'], ['cause_option.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_cause_option_campagne_id'), 'cause_option', ['campagne_id'], unique=False)
    op.create_index(op.f('ix_cause_option_parent_id'), 'cause_option', ['parent_id'], unique=False)
    op.create_table('analyse_cause',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('entree_id', sa.Integer(), nullable=False),
    sa.Column('indicateur', sa.String(length=10), nullable=False),
    sa.Column('valeur', sa.String(length=100), nullable=True),
    sa.Column('niveau1', sa.String(length=200), nullable=True),
    sa.Column('niveau2', sa.String(length=200), nullable=True),
    sa.Column('niveau3', sa.String(length=200), nullable=True),
    sa.Column('niveau4', sa.String(length=200), nullable=True),
    sa.Column('commentaire', sa.Text(), nullable=False),
    sa.Column('action', sa.String(length=500), nullable=True),
    sa.Column('auteur_id', sa.Integer(), nullable=True),
    sa.Column('cree_le', sa.DateTime(), nullable=False),
    sa.Column('modifie_par', sa.Integer(), nullable=True),
    sa.Column('modifie_le', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['auteur_id'], ['utilisateur.id'], ),
    sa.ForeignKeyConstraint(['entree_id'], ['entree.id'], ),
    sa.ForeignKeyConstraint(['modifie_par'], ['utilisateur.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('entree_id', 'indicateur', name='uq_analyse_entree_indicateur')
    )
    op.create_index(op.f('ix_analyse_cause_entree_id'), 'analyse_cause', ['entree_id'], unique=False)

    # Reprise des suivis déjà traités : un motif « Q1 : Très insatisfait ; Q3 : NPS 2 » donne deux analyses
    conn = op.get_bind()
    suivis = conn.execute(sa.text("SELECT entree_id, motif, cree_le, traite_par, traite_le, action FROM suivi_client "
                                  "WHERE statut = 'traite'")).all()
    inserer = sa.text("INSERT INTO analyse_cause (entree_id, indicateur, valeur, commentaire, action, auteur_id, cree_le) "
                      "VALUES (:e, :i, :v, :c, :a, :u, :d)")
    for entree_id, motif, cree_le, traite_par, traite_le, action in suivis:
        vus = set()
        for morceau in (motif or "").split(" ; "):
            valeur = morceau.split(" : ", 1)[-1].strip()
            indicateur = "NPS" if valeur.startswith("NPS") else "DSAT"
            if indicateur in vus:
                continue
            vus.add(indicateur)
            conn.execute(inserer, {"e": entree_id, "i": indicateur, "v": valeur.removeprefix("NPS ")[:100], "c": REPRISE,
                                   "a": action, "u": traite_par, "d": traite_le or cree_le})
    op.drop_index(op.f('ix_suivi_client_statut'), table_name='suivi_client')
    op.drop_table('suivi_client')
    op.execute("DELETE FROM profil_permission WHERE permission = 'reporting.clients'")
    op.execute("DELETE FROM derogation_permission WHERE permission = 'reporting.clients'")


def downgrade() -> None:
    op.create_table('suivi_client',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('entree_id', sa.Integer(), nullable=False),
    sa.Column('motif', sa.String(length=255), nullable=False),
    sa.Column('statut', sa.String(length=20), nullable=False),
    sa.Column('cree_le', sa.DateTime(), nullable=False),
    sa.Column('traite_par', sa.Integer(), nullable=True),
    sa.Column('traite_le', sa.DateTime(), nullable=True),
    sa.Column('action', sa.String(length=500), nullable=True),
    sa.ForeignKeyConstraint(['entree_id'], ['entree.id'], ),
    sa.ForeignKeyConstraint(['traite_par'], ['utilisateur.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('entree_id')
    )
    op.create_index(op.f('ix_suivi_client_statut'), 'suivi_client', ['statut'], unique=False)
    # Les analyses reprises redeviennent des suivis traités (une ligne par entrée)
    conn = op.get_bind()
    vus = set()
    for entree_id, indicateur, valeur, action, auteur, cree_le in conn.execute(sa.text(
            "SELECT entree_id, indicateur, valeur, action, auteur_id, cree_le FROM analyse_cause "
            "WHERE indicateur IN ('DSAT', 'NPS') ORDER BY id")):
        if entree_id in vus:
            continue
        vus.add(entree_id)
        conn.execute(sa.text("INSERT INTO suivi_client (entree_id, motif, statut, cree_le, traite_par, traite_le, action) "
                             "VALUES (:e, :m, 'traite', :d, :u, :d, :a)"),
                     {"e": entree_id, "m": f"{indicateur} : {valeur or ''}"[:255], "d": cree_le, "u": auteur, "a": action})
    # drop_table emporte les index (MariaDB refuse de supprimer à part un index qui porte une clé étrangère)
    op.drop_table('analyse_cause')
    op.drop_table('cause_option')
    profils = {p for (p,) in conn.execute(sa.text("SELECT code FROM profil"))}
    for f in ('gestionnaire', 'responsable'):
        if f in profils:
            conn.execute(sa.text("INSERT INTO profil_permission (profil, permission) VALUES (:p, 'reporting.clients')"), {"p": f})
