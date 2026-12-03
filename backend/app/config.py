from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SONDOO_", env_file=".env", extra="ignore")

    database_url: str = "mysql+pymysql://sondoo:sondoo@localhost:3306/sondoo?charset=utf8mb4"
    jwt_secret: str = "a-remplacer-en-production-par-une-cle-aleatoire-longue"
    jwt_algo: str = "HS256"
    access_minutes: int = 15
    refresh_hours: int = 8
    inactivite_minutes: int = 30
    echecs_avant_verrouillage: int = 5
    cookie_secure: bool = False

    # Dossier partagé des exports (lecture seule)
    dossier_partage: str = "/depot"
    intervalle_lecture_min: int = 5
    # Fichiers produits par SONDOO (exports de conservation, rapports mensuels) : jamais dans le dossier partagé
    dossier_fichiers: str = "/data/fichiers"
    conservation_exports_jours: int = 30

    # Comptes initiaux créés au premier démarrage
    admin_login: str = "admin"
    admin_mot_de_passe: str = "Admin123!"
    donnees_demo: bool = True
 

@lru_cache
def get_settings() -> Settings:
    return Settings()
