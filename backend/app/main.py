from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from .db import SessionLocal
from .routers import admin, agent, auth, campagnes, causes, droits, lancements, modeles, referentiels, reporting, sources, supervision
from .seed import initialiser


@asynccontextmanager
async def cycle_de_vie(_: FastAPI):
    with SessionLocal() as db:
        try:
            initialiser(db)
        except IntegrityError:  # un autre worker a initialisé la base au même moment
            db.rollback()
    yield


app = FastAPI(title="SONDOO", description="Plateforme de gestion des sondages clients", version="1.0.0",
              docs_url="/api/docs", openapi_url="/api/openapi.json", lifespan=cycle_de_vie)

for r in (auth, admin, droits, sources, modeles, campagnes, referentiels, lancements, agent, supervision, reporting, causes):
    app.include_router(r.router)
app.include_router(reporting.conservation_router)


@app.get("/api/sante")
def sante():
    return {"ok": True}


@app.exception_handler(ValueError)
def erreur_valeur(_: Request, exc: ValueError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})
