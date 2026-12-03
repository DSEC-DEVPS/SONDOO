"""Modules C et D : file d'appel, réservation, tentatives et issues (sections 7 à 9)."""
from datetime import date, datetime, timedelta

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from ..engine.questionnaire import questions_manquantes, violations
from ..models import (
    ISSUES,
    ISSUES_SANS_CONTACT,
    STATUTS_FINAUX,
    Campagne,
    JustificationCoherence,
    DejaSonde,
    Entree,
    Lancement,
    NumeroPermanent,
    QuestionnaireVersion,
    Quota,
    Reponse,
    StatutAgentHisto,
    Tentative,
    Utilisateur,
)
from .perimetre import lancements_servis
from .audit import journaliser, parametre

SERVABLES = ("disponible", "a_rappeler", "non_joint")


class ErreurFile(Exception):
    pass


def dans_heures_appel(c: Campagne, now: datetime) -> bool:
    return now.weekday() in (c.jours_appel or []) and c.heure_debut <= now.hour < c.heure_fin


def changer_statut_agent(db: Session, agent: Utilisateur, statut: str) -> None:
    if agent.statut_agent == statut:
        return
    now = datetime.now()
    ouvert = db.scalar(select(StatutAgentHisto).where(StatutAgentHisto.utilisateur_id == agent.id,
                                                      StatutAgentHisto.fin.is_(None)))
    if ouvert:
        ouvert.fin = now
    db.add(StatutAgentHisto(utilisateur_id=agent.id, statut=statut, debut=now))
    agent.statut_agent, agent.statut_depuis = statut, now


def entree_en_cours(db: Session, agent: Utilisateur) -> Entree | None:
    return db.scalar(select(Entree).where(Entree.reservee_par == agent.id, Entree.statut == "en_cours")
                     .order_by(Entree.maj_le.desc()).limit(1))


def servir_suivant(db: Session, agent: Utilisateur, now: datetime | None = None) -> Entree | None:
    """C-01 : sert l'entrée la plus prioritaire (7.2) et la réserve. Requête unique, verrouillée (SKIP LOCKED)."""
    now = now or datetime.now()
    actuelle = entree_en_cours(db, agent)
    if actuelle:
        return actuelle
    lancements = db.execute(select(Lancement, Campagne).join(Campagne, Campagne.id == Lancement.campagne_id)
                            .where(Lancement.statut == "valide", Lancement.en_pause.is_(False))).all()
    autorisees = set(agent.campagnes_autorisees or [])
    # Seulement les lancements traités par le site de l'agent (et par son équipe si des équipes sont retenues)
    servis = {l.id for l in lancements_servis(db, agent, [l for l, _ in lancements])}
    ids = [l.id for l, c in lancements
           if l.id in servis and (not autorisees or c.id in autorisees) and dans_heures_appel(c, now)]
    if not ids:
        return None
    reserve_rappel = timedelta(minutes=int(parametre(db, "rappel_reserve_min") or 15))
    ratio = Quota.sondes * 1.0 / func.nullif(Quota.quota_final, 0)
    # 1) Classement selon 7.2, sans verrou. Sous InnoDB, un SELECT … FOR UPDATE trié verrouille toutes
    #    les lignes parcourues : on ne verrouille donc qu'à l'étape 2, ligne par ligne.
    classement = (
        select(Entree.id)
        .join(Lancement, Lancement.id == Entree.lancement_id)
        .join(Quota, Quota.id == Entree.quota_id)
        .where(
            Entree.lancement_id.in_(ids),
            Entree.statut.in_(SERVABLES),
            or_(Entree.prochaine_tentative_a.is_(None), Entree.prochaine_tentative_a <= now),
            or_(Entree.attribuee_a.is_(None), Entree.attribuee_a == agent.id),
            # Lot d'équipe (distribution) : seulement les entrées de son équipe
            or_(Entree.equipe_id.is_(None), Entree.equipe_id == agent.equipe_id),
            or_(Entree.rappel_agent_id.is_(None), Entree.rappel_agent_id == agent.id,
                Entree.rappel_a <= now - reserve_rappel),
        )
        .order_by(
            case((Entree.statut == "a_rappeler", 0), else_=1),
            case((Entree.rappel_agent_id == agent.id, 0), else_=1),
            Lancement.priorite.desc(),
            Lancement.date_limite.asc(),
            ratio.asc(),
            case((Entree.nb_tentatives == 0, 0), else_=1),
            Entree.alea,
        )
        .limit(200)
    )
    candidats = list(db.scalars(classement))
    db.rollback()  # termine la lecture : l'étape 2 doit voir les réservations validées par les autres agents
    e = None
    # 2) Verrouillage par clé primaire (une seule ligne lue à chaque fois). Une ligne verrouillée par un autre
    #    agent est sautée sans attendre ; une ligne déjà réservée ne passe plus le filtre de statut.
    for eid in candidats:
        e = db.scalar(select(Entree).where(Entree.id == eid, Entree.statut.in_(SERVABLES))
                      .with_for_update(skip_locked=True))
        if e is not None:
            break
    if e is None:
        db.rollback()
        return None
    campagne = db.get(Campagne, db.get(Lancement, e.lancement_id).campagne_id)
    e.statut_precedent = e.statut
    e.statut = "en_cours"
    e.reservee_par = agent.id
    e.reservee_jusqua = now + timedelta(minutes=campagne.reservation_min)
    journaliser(db, agent.id, "entree.servie", f"entree:{e.id}")
    db.commit()
    return e


def _verifier_reservation(e: Entree, agent: Utilisateur) -> None:
    if e.statut != "en_cours" or e.reservee_par != agent.id:
        raise ErreurFile("Cette entrée ne vous est plus réservée.")


def _prolonger(db: Session, e: Entree, now: datetime) -> None:
    campagne = db.get(Campagne, db.get(Lancement, e.lancement_id).campagne_id)
    e.reservee_jusqua = now + timedelta(minutes=campagne.reservation_min)


def tentative_ouverte(db: Session, e: Entree) -> Tentative | None:
    return db.scalar(select(Tentative).where(Tentative.entree_id == e.id, Tentative.fin.is_(None))
                     .order_by(Tentative.id.desc()).limit(1))


def j_appelle(db: Session, e: Entree, agent: Utilisateur) -> Tentative:
    """8.1 : horodate le début de la tentative et active les issues."""
    _verifier_reservation(e, agent)
    t = tentative_ouverte(db, e)
    if t is None:
        t = Tentative(entree_id=e.id, agent_id=agent.id, debut=datetime.now())
        db.add(t)
    _prolonger(db, e, datetime.now())
    changer_statut_agent(db, agent, "en_appel")
    db.commit()
    return t


def sauvegarder(db: Session, e: Entree, agent: Utilisateur, reponses: dict, derniere_question: str | None,
                contexte: dict | None) -> None:
    """D-04 : sauvegarde automatique ; prolonge la réservation pendant la saisie."""
    _verifier_reservation(e, agent)
    existantes = {r.question: r for r in db.scalars(select(Reponse).where(Reponse.entree_id == e.id))}
    for code, rep in reponses.items():
        valeur = rep.get("valeur") if isinstance(rep, dict) else rep
        commentaire = rep.get("commentaire") if isinstance(rep, dict) else None
        precision = (rep.get("precision") or None) if isinstance(rep, dict) else None
        choix = rep.get("commentaires_choix") if isinstance(rep, dict) else None
        choix = {str(k): v.strip() for k, v in (choix or {}).items() if isinstance(v, str) and v.strip()} or None \
            if isinstance(choix, dict) else None
        r = existantes.get(code)
        if r is None:
            db.add(Reponse(entree_id=e.id, question=code, valeur=valeur, commentaire=commentaire, precision=precision,
                           commentaires_choix=choix, saisie_par=agent.id))
        else:
            r.valeur, r.commentaire, r.precision, r.saisie_le = valeur, commentaire, precision, datetime.now()
            r.commentaires_choix = choix
    if derniere_question:
        e.derniere_question = derniere_question
    if contexte is not None:
        e.contexte = {**(e.contexte or {}), **contexte}
    _prolonger(db, e, datetime.now())
    db.commit()


def reponses_dict(db: Session, entree_id: int) -> dict:
    return {r.question: {"valeur": r.valeur, "commentaire": r.commentaire, "precision": r.precision,
                         "commentaires_choix": r.commentaires_choix or {}}
            for r in db.scalars(select(Reponse).where(Reponse.entree_id == entree_id))}


def _deja_sonde(db: Session, e: Entree) -> DejaSonde | None:
    return db.scalar(select(DejaSonde).where(DejaSonde.entree_id == e.id))


def _finaliser(db: Session, e: Entree, statut: str, now: datetime, agent_id: int | None) -> None:
    """Cycle de vie (9) et effet sur DEJA SONDE (5.3)."""
    e.statut, e.final_le = statut, now
    e.reservee_par = e.reservee_jusqua = e.prochaine_tentative_a = None
    ds = _deja_sonde(db, e)
    if statut == "sondee":
        if ds:
            ds.date = now.date()
        quota = db.get(Quota, e.quota_id)
        quota.sondes += 1
    elif statut == "refus":
        if not db.scalar(select(NumeroPermanent).where(NumeroPermanent.numero == e.numero, NumeroPermanent.statut == "actif")):
            db.add(NumeroPermanent(numero=e.numero, statut="actif", motif="refus de sondage", entree_id=e.id,
                                   ajoute_par=agent_id))
    elif statut == "faux_numero":
        db.add(NumeroPermanent(numero=e.numero, statut="propose", motif="faux numéro", entree_id=e.id, ajoute_par=agent_id))
    elif statut in ("hors_cible", "injoignable", "expiree") and ds:
        ds.retire = True


def enregistrer_issue(db: Session, e: Entree, agent: Utilisateur, issue: str, rappel_a: datetime | None = None,
                      note: str | None = None, rappel_par_moi: bool = False, now: datetime | None = None,
                      justifications: dict | None = None) -> str:
    now = now or datetime.now()
    if issue not in ISSUES:
        raise ErreurFile(f"Issue inconnue : {issue}")
    _verifier_reservation(e, agent)
    t = tentative_ouverte(db, e)
    if t is None:
        raise ErreurFile("Cliquez d'abord sur « J'appelle » : l'issue horodate la fin de la tentative.")
    lancement = db.get(Lancement, e.lancement_id)
    campagne = db.get(Campagne, lancement.campagne_id)
    if issue == "sonde":
        version = db.get(QuestionnaireVersion, e.questionnaire_version_id)
        reponses = reponses_dict(db, e.id)
        manquantes = questions_manquantes(version.definition, reponses) if version else []
        if manquantes:
            raise ErreurFile("Questions obligatoires sans réponse : " + ", ".join(manquantes))
        # Règles de cohérence : vérifiées de nouveau ici, quoi que le poste ait affiché
        incoherences = violations(version.definition, reponses, final=True) if version else []
        bloquantes = [v for v in incoherences if v["niveau"] == "bloquante"]
        if bloquantes:
            raise ErreurFile("Réponses incohérentes : " + " ; ".join(v["message"].get("fr") or v["code"] for v in bloquantes))
        justifications = {k: v.strip() for k, v in (justifications or {}).items() if isinstance(v, str)}
        a_justifier = [v for v in incoherences if v["niveau"] == "avertissement"]
        sans = [v["code"] for v in a_justifier if len(justifications.get(v["code"], "")) < 5]
        if sans:
            raise ErreurFile("Justifiez les réponses signalées comme incohérentes (règles " + ", ".join(sans) + ").")
    if issue == "a_rappeler" and (rappel_a is None or rappel_a <= now):
        raise ErreurFile("Indiquez une date et une heure de rappel dans le futur.")

    t.fin, t.issue, t.note = now, issue, note
    duree = (now - t.debut).total_seconds()
    seuils = parametre(db, "controle_issue_rapide_s") or {}
    if issue in seuils and duree < seuils[issue]:
        t.signalee, t.motif_signalement = True, f"issue trop rapide ({int(duree)} s)"
    elif issue in ISSUES_SANS_CONTACT and duree < seuils.get("pas_de_reponse", 0):
        t.signalee, t.motif_signalement = True, f"issue trop rapide ({int(duree)} s)"

    if issue == "sonde":
        from .surveillance import apres_sondage  # imports locaux : ces modules dépendent de celui-ci

        _finaliser(db, e, "sondee", now, agent.id)
        for v in a_justifier:
            db.add(JustificationCoherence(entree_id=e.id, tentative_id=t.id, regle=v["code"], libelle=v["libelle"][:255],
                                          message=(v["message"].get("fr") or "")[:500], questions=v["questions"],
                                          justification=justifications[v["code"]], agent_id=agent.id))
        apres_sondage(db, e, t, raison_imposee="incoherence" if a_justifier else None)
    elif issue == "refus":
        _finaliser(db, e, "refus", now, agent.id)
    elif issue == "faux_numero":
        _finaliser(db, e, "faux_numero", now, agent.id)
    elif issue == "hors_cible":
        _finaliser(db, e, "hors_cible", now, agent.id)
    elif issue == "a_rappeler":
        # Un rappel demandé par le client ne compte pas comme tentative sans contact (7.3)
        t.rappel_pour = rappel_a
        e.statut, e.rappel_a, e.rappel_note = "a_rappeler", rappel_a, note
        e.rappel_agent_id = agent.id if rappel_par_moi else None
        e.prochaine_tentative_a = rappel_a
        e.reservee_par = e.reservee_jusqua = None
    else:
        e.nb_tentatives += 1
        if e.nb_tentatives >= campagne.max_tentatives:
            _finaliser(db, e, "injoignable", now, agent.id)
        else:
            delais = campagne.delais_tentatives_min or [120]
            delai = delais[min(e.nb_tentatives - 1, len(delais) - 1)]
            e.statut = "non_joint"
            e.prochaine_tentative_a = now + timedelta(minutes=delai)
            e.rappel_agent_id = e.rappel_a = None
            e.reservee_par = e.reservee_jusqua = None
    changer_statut_agent(db, agent, "disponible")
    journaliser(db, agent.id, "entree.issue", f"entree:{e.id}", apres={"issue": issue, "statut": e.statut})
    db.commit()
    return e.statut


def liberer_reservations(db: Session, now: datetime | None = None) -> int:
    """C-02 : libère les entrées réservées sans activité depuis le délai de réservation."""
    now = now or datetime.now()
    entrees = list(db.scalars(select(Entree).where(Entree.statut == "en_cours", Entree.reservee_jusqua < now)))
    for e in entrees:
        t = tentative_ouverte(db, e)
        if t:
            t.fin, t.issue = now, None
            t.signalee, t.motif_signalement = True, "tentative abandonnée sans issue"
        e.statut = e.statut_precedent or "disponible"
        e.reservee_par = e.reservee_jusqua = None
    db.commit()
    return len(entrees)


def cloturer_expires(db: Session, now: datetime | None = None) -> int:
    """C-07 : à la date limite, les entrées sans statut final passent en « Expirée »."""
    now = now or datetime.now()
    n = 0
    for l in db.scalars(select(Lancement).where(Lancement.statut == "valide", Lancement.date_limite < now)):
        for e in db.scalars(select(Entree).where(Entree.lancement_id == l.id, Entree.statut.not_in(STATUTS_FINAUX))):
            t = tentative_ouverte(db, e)
            if t:
                t.fin = now
            _finaliser(db, e, "expiree", now, None)
            n += 1
        l.statut, l.cloture_le = "cloture", now
    db.commit()
    return n


def mes_rappels(db: Session, agent: Utilisateur) -> list[Entree]:
    return list(db.scalars(select(Entree).where(Entree.statut == "a_rappeler", Entree.rappel_agent_id == agent.id)
                           .order_by(Entree.rappel_a)))


def compteur(db: Session, agent: Utilisateur) -> dict:
    debut = datetime.combine(date.today(), datetime.min.time())
    issues = dict(db.execute(select(Tentative.issue, func.count()).where(
        Tentative.agent_id == agent.id, Tentative.fin >= debut).group_by(Tentative.issue)).all())
    return {"sondes": issues.get("sonde", 0), "tentatives": sum(v for k, v in issues.items() if k),
            "objectif": agent.objectif_jour, "rappels": len(mes_rappels(db, agent))}
