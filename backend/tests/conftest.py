import os
import tempfile

_fichier = os.path.join(tempfile.mkdtemp(), "sondoo_test.db")
os.environ["SONDOO_DATABASE_URL"] = f"sqlite:///{_fichier}"
os.environ["SONDOO_DONNEES_DEMO"] = "true"
os.environ["SONDOO_DOSSIER_FICHIERS"] = os.path.join(tempfile.mkdtemp(), "fichiers")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def db():
    with SessionLocal() as s:
        yield s


def connecter(client, login, mdp="Sondoo2026!"):
    r = client.post("/api/auth/connexion", json={"login": login, "mot_de_passe": mdp})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['jeton']}"}
