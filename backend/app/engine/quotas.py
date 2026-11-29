"""Calcul des quotas (sections 5.5 à 5.9).

Les calculs intermédiaires ne sont pas arrondis ; seul le quota final l'est, par la
méthode des plus forts restes, pour que la somme tombe juste. Un quota est ensuite
plafonné au disponible et le manque est redistribué aux lignes qui ont du stock.
"""
import math
from dataclasses import dataclass


class ErreurQuota(Exception):
    pass


def echantillon(volume_journalier_majore: float | None) -> int:
    """Colonne « Ech. » : volume journalier majoré arrondi à l'entier le plus proche (0,5 → au-dessus)."""
    return int(math.floor((volume_journalier_majore or 0) + 0.5))


def plus_forts_restes(valeurs: dict[str, float], total: int) -> dict[str, int]:
    """Arrondit des valeurs réelles en entiers dont la somme vaut exactement `total`."""
    if not valeurs:
        return {}
    planchers = {k: math.floor(v) for k, v in valeurs.items()}
    reste = total - sum(planchers.values())
    ordre = sorted(valeurs, key=lambda k: (-(valeurs[k] - planchers[k]), list(valeurs).index(k)))
    if reste >= 0:
        for k in ordre[:reste]:
            planchers[k] += 1
    else:
        for k in reversed(ordre):
            if reste == 0:
                break
            if planchers[k] > 0:
                planchers[k] -= 1
                reste += 1
    return planchers


def plafonner(quotas: dict[str, int], disponibles: dict[str, int], minimums: dict[str, int] | None = None,
              poids: dict[str, float] | None = None, fixes: set[str] | None = None) -> dict[str, int]:
    """Ramène chaque quota à son disponible et répartit le manque entre les lignes qui ont encore du stock.

    `fixes` : lignes qui ne reçoivent pas de redistribution (ex. 7400 HV au chaud).
    """
    q = dict(quotas)
    fixes = fixes or set()
    poids = poids or {k: 1.0 for k in q}
    manque = 0
    for k in q:
        d = disponibles.get(k, 0)
        if q[k] > d:
            manque += q[k] - d
            q[k] = d
    while manque > 0:
        receveurs = {k: poids.get(k, 0) or 0 for k in q if k not in fixes and q[k] < disponibles.get(k, 0)}
        if not receveurs:
            break
        somme = sum(receveurs.values())
        if somme <= 0:
            receveurs = {k: 1.0 for k in receveurs}
            somme = float(len(receveurs))
        parts = plus_forts_restes({k: manque * w / somme for k, w in receveurs.items()}, manque)
        manque = 0
        for k, ajout in parts.items():
            libre = disponibles.get(k, 0) - q[k]
            pris = min(ajout, libre)
            q[k] += pris
            manque += ajout - pris
    return q


@dataclass
class LigneQuota:
    ligne: str
    echantillon: int
    disponible: int
    quota_calcule: int
    tout_prendre: bool = False
    detail: dict | None = None


# --- À froid (5.7) -----------------------------------------------------------


def quotas_froid(echantillons: dict[str, int], disponibles: dict[str, int],
                 tout_prendre: set[str] | None = None) -> list[LigneQuota]:
    """Q(k) = min(arrondi(V(k)), D(k)). Les lignes « tout prendre » reçoivent tout leur disponible."""
    tout_prendre = tout_prendre or set()
    lignes = []
    for k, e in echantillons.items():
        d = disponibles.get(k, 0)
        lignes.append(LigneQuota(k, e, d, min(e, d)))
    for k in sorted(tout_prendre):
        d = disponibles.get(k, 0)
        lignes.append(LigneQuota(k, 0, d, d, tout_prendre=True))
    return lignes


# --- À chaud (5.8) -----------------------------------------------------------


def quotas_chaud(echantillons: dict[tuple[str, str], int], effectifs: dict[tuple[str, str], int], capacite: int,
                 sites_repartis: tuple[str, ...] = ("CM", "TCC"),
                 disponibles: dict[tuple[str, str], int] | None = None) -> list[LigneQuota]:
    """Q(s,k) = E(s,k) + R × p(s) × q(k|s), avec R = C − ΣE.

    `effectifs` : nombre de clients du brut du jour par (service, site).
    Les sites hors `sites_repartis` (HV) ne reçoivent que leur échantillon.
    """
    total_e = sum(echantillons.values())
    reste = capacite - total_e
    if reste < 0:
        raise ErreurQuota(f"La capacité ({capacite}) ne couvre pas les échantillons ({total_e}).")
    total_clients = sum(effectifs.values())
    services = sorted({s for s, _ in echantillons})
    clients_service = {s: sum(n for (s2, _), n in effectifs.items() if s2 == s) for s in services}
    reels: dict[str, float] = {}
    details: dict[str, dict] = {}
    for (s, k), e in echantillons.items():
        cle = f"{s} {k}"
        if k not in sites_repartis:
            reels[cle] = float(e)
            details[cle] = {"reste_service": None, "part_site": None}
            continue
        p_s = clients_service[s] / total_clients if total_clients else 0.0
        reste_service = reste * p_s
        base_sites = sum(effectifs.get((s, kk), 0) for kk in sites_repartis)
        q_ks = effectifs.get((s, k), 0) / base_sites if base_sites else 0.0
        reels[cle] = e + reste_service * q_ks
        details[cle] = {"reste_service": reste_service, "part_site": q_ks, "part_service": p_s}
    fixes = {f"{s} {k}" for (s, k) in echantillons if k not in sites_repartis}
    a_arrondir = {c: v for c, v in reels.items() if c not in fixes}
    total_fixes = sum(int(reels[c]) for c in fixes)
    arrondis = plus_forts_restes(a_arrondir, capacite - total_fixes) if a_arrondir else {}
    arrondis.update({c: int(reels[c]) for c in fixes})
    if disponibles is not None:
        dispo = {f"{s} {k}": n for (s, k), n in disponibles.items()}
        arrondis = plafonner(arrondis, dispo, poids=reels, fixes=fixes)
    else:
        dispo = {f"{s} {k}": n for (s, k), n in effectifs.items()}
    return [
        LigneQuota(f"{s} {k}", e, dispo.get(f"{s} {k}", 0), arrondis[f"{s} {k}"], detail=details[f"{s} {k}"])
        for (s, k), e in echantillons.items()
    ]


# --- SVI (5.9) ---------------------------------------------------------------

ABANDON = "ABANDON"
AVEC_SORTIE = "AVEC SORTIE"


def quotas_planchers(echantillons: dict[str, int], effectifs_globale: dict[str, int], effectifs_planchers: dict[str, int],
                     capacite: int, planchers: dict[str, int]) -> list[LigneQuota]:
    """Réserve d'abord les lignes à plancher (au prorata du brut, au moins leur plancher), puis répartit le reste
    entre les lignes de la calculette. Au SVI : ABANDON et AVEC SORTIE, puis les services GLOBALE (5.9)."""
    total_e = sum(echantillons.values())
    reste = capacite - total_e
    if reste < 0:
        raise ErreurQuota(f"La capacité ({capacite}) ne couvre pas les échantillons ({total_e}).")
    total_brut = sum(effectifs_globale.values()) + sum(effectifs_planchers.values())
    parts = {k: n / total_brut if total_brut else 0.0 for k, n in effectifs_planchers.items()}
    reserves = {k: int(math.floor(max(reste * parts[k], planchers.get(k) or 0) + 0.5)) for k in effectifs_planchers}
    total_reserve = sum(reserves.values())
    reste_globale = reste - total_reserve
    total_globale = sum(effectifs_globale.values())
    reels = {}
    for s, e in echantillons.items():
        p_s = effectifs_globale.get(s, 0) / total_globale if total_globale else 0.0
        reels[s] = e + reste_globale * p_s
    services = plus_forts_restes(reels, capacite - total_reserve)
    quotas = {**reserves, **services}
    dispo = {**effectifs_planchers, **effectifs_globale}
    poids = {s: float(effectifs_globale.get(s, 0)) for s in echantillons}
    quotas = plafonner(quotas, dispo, poids=poids, fixes=set(effectifs_planchers))
    lignes = [LigneQuota(k, 0, n, quotas[k], detail={"part_brut": parts[k]}) for k, n in effectifs_planchers.items()]
    for s, e in echantillons.items():
        lignes.append(LigneQuota(s, e, effectifs_globale.get(s, 0), quotas[s],
                                 detail={"part_brut": effectifs_globale.get(s, 0) / total_globale if total_globale else 0}))
    return lignes


def quotas_svi(echantillons: dict[str, int], effectifs_globale: dict[str, int], effectif_abandon: int,
               effectif_avec_sortie: int, capacite: int, plancher_abandon: int,
               plancher_avec_sortie: int) -> list[LigneQuota]:
    """Réserve ABANDON et AVEC SORTIE (avec plancher), puis répartit le reste entre les services GLOBALE."""
    return quotas_planchers(echantillons, effectifs_globale, {ABANDON: effectif_abandon, AVEC_SORTIE: effectif_avec_sortie},
                            capacite, {ABANDON: plancher_abandon, AVEC_SORTIE: plancher_avec_sortie})


def classer_svi(dim1: str | None, dim2: str | None) -> str:
    """Identification SVI (5.4). « none » est la valeur texte, pas une case vide."""
    d1 = (dim1 or "").strip()
    d2 = (dim2 or "").strip()
    if d1.lower() == "none" and d2.lower() == "none":
        return ABANDON
    if d1.upper() == "PARLER_TELECONSEILLER" and d2 in ("1", "1.0"):
        return AVEC_SORTIE
    return "GLOBALE"


# --- Ajustement manuel (5.10) ------------------------------------------------


def controler_ajustement(lignes: list[dict], capacite: int | None) -> list[str]:
    """Renvoie la liste des erreurs qui empêchent la validation de la grille."""
    erreurs = []
    for l in lignes:
        if l.get("tout_prendre"):
            continue
        if l["quota_final"] < min(l["echantillon"], l["disponible"]):
            erreurs.append(f"{l['ligne']} : le quota ({l['quota_final']}) est inférieur à l'échantillon ({l['echantillon']}).")
        if l["quota_final"] > l["disponible"]:
            erreurs.append(f"{l['ligne']} : le quota ({l['quota_final']}) dépasse le disponible ({l['disponible']}).")
    if capacite is not None:
        total = sum(l["quota_final"] for l in lignes)
        if total != capacite:
            erreurs.append(f"La somme des quotas ({total}) doit être égale à la capacité ({capacite}).")
    return erreurs
