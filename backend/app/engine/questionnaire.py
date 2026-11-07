"""Moteur de questionnaire (module B) : variables, logique conditionnelle, contrôle des réponses.

Définition JSON d'une version :
{
  "accroche": {"fr": "Bonjour, vous avez contacté notre service {service} le {date_ticket}…", "bm": "…"},
  "consentement": {"fr": "Acceptez-vous de répondre à quelques questions ?", "bm": "…"},
  "sections": [
    {"titre": "Satisfaction", "questions": [
      {"code": "Q1", "type": "echelle", "texte": {"fr": "…", "bm": "…"},
       "options": [{"valeur": "TS", "libelle": "Très satisfait", "rang": 5}, …],
       "obligatoire": true, "indicateur": "CSAT", "commentaire": true,
       "condition": {"question": "Q0", "op": "in", "valeurs": ["Oui"]}}
    ]}
  ],
  "cloture": {"fr": "Merci…", "bm": "…"}
}
Types : echelle (options avec rang 1-5), nps (0 à 10), oui_non, choix_unique, choix_multiple, texte, date,
liste (liste longue avec recherche). « avec_autre » ajoute le choix « Autre », dont la précision est obligatoire.
Le même moteur (porté en TypeScript côté front) sert à la prévisualisation et au poste agent.
"""
import re

TYPES = ("echelle", "nps", "oui_non", "choix_unique", "choix_multiple", "texte", "date", "liste")
AUTRE = "__autre__"
INDICATEURS = ("CSAT", "NPS", "FCR")
OPERATEURS = ("eq", "ne", "in", "not_in", "repondu", "lte", "gte")
VARIABLES = ("service", "site", "motif", "date_ticket", "canal", "groupe")

_VAR = re.compile(r"\{(\w+)\}")


def remplir(texte: str | None, donnees: dict) -> str:
    if not texte:
        return ""
    return _VAR.sub(lambda m: str(donnees.get(m.group(1)) or f"{{{m.group(1)}}}"), texte)


def questions(definition: dict) -> list[dict]:
    return [q for s in definition.get("sections", []) for q in s.get("questions", [])]


def _valeur_condition(reponse):
    if isinstance(reponse, dict):
        return reponse.get("valeur")
    return reponse


def condition_remplie(condition: dict | None, reponses: dict) -> bool:
    if not condition:
        return True
    if "tous" in condition:
        return all(condition_remplie(c, reponses) for c in condition["tous"])
    if "un_parmi" in condition:
        return any(condition_remplie(c, reponses) for c in condition["un_parmi"])
    v = _valeur_condition(reponses.get(condition["question"]))
    op = condition.get("op", "eq")
    cible = condition.get("valeur")
    valeurs = condition.get("valeurs", [])
    if op == "repondu":
        return v not in (None, "", [])
    if v in (None, "", []):
        return False
    if op == "eq":
        return v == cible
    if op == "ne":
        return v != cible
    if op == "in":
        return (any(x in valeurs for x in v) if isinstance(v, list) else v in valeurs)
    if op == "not_in":
        return (not any(x in valeurs for x in v) if isinstance(v, list) else v not in valeurs)
    try:
        if op == "lte":
            return float(v) <= float(cible)
        if op == "gte":
            return float(v) >= float(cible)
    except (TypeError, ValueError):
        return False
    return False


def questions_visibles(definition: dict, reponses: dict) -> list[dict]:
    """Applique les conditions dans l'ordre : une question masquée ne compte pas comme réponse."""
    visibles = []
    effectives: dict = {}
    for q in questions(definition):
        if condition_remplie(q.get("condition"), effectives):
            visibles.append(q)
            if q["code"] in reponses:
                effectives[q["code"]] = reponses[q["code"]]
    return visibles


def questions_manquantes(definition: dict, reponses: dict) -> list[str]:
    """Codes des questions obligatoires visibles encore vides (D-02 : bloque l'issue « Sondé »)."""
    manquantes = []
    for q in questions_visibles(definition, reponses):
        rep = reponses.get(q["code"])
        valeur = _valeur_condition(rep)
        if q.get("obligatoire") and valeur in (None, "", []):
            manquantes.append(q["code"])
        elif (valeur == AUTRE or (isinstance(valeur, list) and AUTRE in valeur)) and not (
                isinstance(rep, dict) and (rep.get("precision") or "").strip()):
            manquantes.append(q["code"])
    return manquantes


def valider_definition(definition: dict) -> list[str]:
    erreurs = []
    codes: list[str] = []
    for q in questions(definition):
        code = q.get("code")
        if not code:
            erreurs.append("Une question n'a pas de code.")
            continue
        if code in codes:
            erreurs.append(f"Le code {code} est utilisé deux fois.")
        if q.get("type") not in TYPES:
            erreurs.append(f"{code} : type inconnu « {q.get('type')} ».")
        if q.get("indicateur") and q["indicateur"] not in INDICATEURS:
            erreurs.append(f"{code} : indicateur inconnu « {q['indicateur']} ».")
        if q.get("type") in ("echelle", "choix_unique", "choix_multiple", "liste") and not q.get("options"):
            erreurs.append(f"{code} : la liste de réponses est vide.")
        cond = q.get("condition")
        if cond:
            refs = [c["question"] for c in cond.get("tous", cond.get("un_parmi", [cond]))]
            for r in refs:
                if r not in codes:
                    erreurs.append(f"{code} : la condition porte sur {r}, qui n'est pas une question précédente.")
        codes.append(code)
    return erreurs


def rang(question: dict, valeur):
    """Rang (1 à 5) d'une valeur d'échelle, utilisé pour le CSAT (6.4)."""
    for o in question.get("options", []):
        if o.get("valeur") == valeur:
            return o.get("rang")
    return None
