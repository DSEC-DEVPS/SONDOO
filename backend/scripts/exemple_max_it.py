"""Installe l'exemple « Max It » (source déclarée, modèle, campagne et questionnaire) : python scripts/exemple_max_it.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from app.db import SessionLocal  # noqa: E402
from app.exemple_max_it import installer  # noqa: E402
from app.models import Utilisateur  # noqa: E402

if __name__ == "__main__":
    with SessionLocal() as db:
        admin = db.scalar(select(Utilisateur).where(Utilisateur.role == "admin").limit(1))
        c = installer(db, admin.id if admin else None)
        print(f"Exemple installé : campagne « {c.nom} » (n° {c.id}).")
