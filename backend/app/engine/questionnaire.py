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
  "cloture": {"fr": "Merci…", "bm": "…"},
  "regles": [
    {"code": "R1", "libelle": "Satisfait mais ne recommande pas", "niveau": "avertissement",
     "si": {"question": "Q1", "op": "in", "valeurs": ["TS", "S"]},
     "alors": {"question": "Q2", "op": "gte", "valeur": 5},
     "message": {"fr": "Le client se dit satisfait mais donne une note très basse.", "bm": "…"},
     "a_valider_metier": true}
  ]
}
Commentaires : chaque question, sauf le texte libre, porte un commentaire facultatif. Une option peut demander
un commentaire quand elle est choisie : "commentaire": "facultatif" | "demande" | "obligatoire", avec une invite
"invite": {"fr", "bm"} (« obligatoire » bloque l'issue « Sondé », « demandé » le rappelle sans bloquer).

Règles de cohérence : quand « si » est vrai, « alors » doit l'être aussi. Une règle ne s'applique que si toutes les
questions qu'elle cite sont visibles et répondues. Une règle « bloquante » empêche l'issue « Sondé » ; une règle
« avertissement » demande une justification à l'agent, gardée avec le sondage, qui part alors en relecture.
Types : echelle (options avec rang 1-5), nps (0 à 10), oui_non, choix_unique, choix_multiple, texte, date,
liste (liste longue avec recherche). « avec_autre » ajoute le choix « Autre », dont la précision est obligatoire.
Le même moteur (porté en TypeScript côté front) sert à la prévisualisation et au poste agent.
"""
import re

TYPES = ("echelle", "nps", "oui_non", "choix_unique", "choix_multiple", "texte", "date", "liste")
AUTRE = "__autre__"
INDICATEURS = ("CSAT", "NPS", "FCR")
OPERATEURS = ("eq", "ne", "in", "not_in", "repondu", "lte", "gte")
NIVEAUX = ("bloquante", "avertissement")
COMMENTAIRES_OPTION = ("facultatif", "demande", "obligatoire")
AVEC_OPTIONS = ("echelle", "oui_non", "choix_unique", "choix_multiple", "liste")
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
        elif any(n == "obligatoire" and not texte for _, n, texte in commentaires_choix(q, rep)):
            manquantes.append(q["code"])
    return manquantes


def options_choisies(question: dict, reponse) -> list[dict]:
    valeur = _valeur_condition(reponse)
    choisies = valeur if isinstance(valeur, list) else [valeur]
    return [o for o in question.get("options") or [] if o.get("valeur") in choisies]


def commentaires_choix(question: dict, reponse) -> list[tuple[str, str, str]]:
    """(valeur, niveau, texte saisi) pour chaque option choisie qui appelle un commentaire."""
    saisis = (reponse.get("commentaires_choix") or {}) if isinstance(reponse, dict) else {}
    return [(o["valeur"], o["commentaire"], (saisis.get(o["valeur"]) or "").strip())
            for o in options_choisies(question, reponse) if o.get("commentaire") in COMMENTAIRES_OPTION]


def _refs(condition: dict | None) -> list[str]:
    if not condition:
        return []
    if "tous" in condition or "un_parmi" in condition:
        return [r for c in condition.get("tous", condition.get("un_parmi", [])) for r in _refs(c)]
    return [condition["question"]] if condition.get("question") else []


def questions_de_regle(regle: dict) -> list[str]:
    return list(dict.fromkeys(_refs(regle.get("si")) + _refs(regle.get("alors"))))


def _vide(v) -> bool:
    return v in (None, "", [])


def violations(definition: dict, reponses: dict, final: bool = False) -> list[dict]:
    """Règles de cohérence non respectées par les réponses visibles (même calcul côté poste agent et serveur).

    Une règle s'examine quand les questions de « si » sont visibles et répondues et que « si » est vrai. Pendant la
    saisie, elle attend aussi les réponses de « alors » ; au moment de « Sondé » (final=True), une question de « alors »
    visible mais laissée vide compte comme non respectée : on ne contourne pas une règle en laissant une question vide."""
    visibles = {q["code"] for q in questions_visibles(definition, reponses)}
    effectives = {c: r for c, r in reponses.items() if c in visibles}
    vide = lambda c: _vide(_valeur_condition(effectives.get(c)))  # noqa: E731
    resultat = []
    for r in definition.get("regles") or []:
        si, alors = _refs(r.get("si")), _refs(r.get("alors"))
        if not si or not alors or any(c not in visibles or vide(c) for c in si) or any(c not in visibles for c in alors):
            continue
        if not final and any(vide(c) for c in alors):
            continue
        if condition_remplie(r.get("si"), effectives) and not condition_remplie(r.get("alors"), effectives):
            resultat.append({"code": r["code"], "niveau": r.get("niveau", "bloquante"), "libelle": r.get("libelle", ""),
                             "message": r.get("message") or {}, "questions": questions_de_regle(r)})
    return resultat


def valider_definition(definition: dict) -> list[str]:
    erreurs = []
    codes: list[str] = []
    porteurs: dict[str, str] = {}  # indicateur → question qui le porte : une seule par questionnaire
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
        elif q.get("indicateur") in porteurs:
            erreurs.append(f"{code} : l'indicateur {q['indicateur']} est déjà porté par {porteurs[q['indicateur']]}. "
                           "Une seule question par indicateur : retirez l'indicateur de l'une des deux.")
        elif q.get("indicateur"):
            porteurs[q["indicateur"]] = code
        if q.get("type") in ("echelle", "choix_unique", "choix_multiple", "liste") and not q.get("options"):
            erreurs.append(f"{code} : la liste de réponses est vide.")
        cond = q.get("condition")
        if cond:
            refs = [c["question"] for c in cond.get("tous", cond.get("un_parmi", [cond]))]
            for r in refs:
                if r not in codes:
                    erreurs.append(f"{code} : la condition porte sur {r}, qui n'est pas une question précédente.")
        for o in q.get("options") or []:
            if o.get("commentaire") and o["commentaire"] not in COMMENTAIRES_OPTION:
                erreurs.append(f"{code} : commentaire de réponse inconnu « {o['commentaire']} ».")
        codes.append(code)
    erreurs += _valider_regles(definition, codes)
    return erreurs


def _valeurs_possibles(q: dict) -> set | None:
    if q.get("type") == "nps":
        return {str(i) for i in range(11)}
    if q.get("type") in AVEC_OPTIONS:
        return {o.get("valeur") for o in q.get("options") or []} | ({AUTRE} if q.get("avec_autre") else set())
    return None


NIVEAUX_GROUPES = 3  # groupes ET / OU imbriqués au plus (l'éditeur ne propose pas davantage)


def _valider_condition(cond, codes: list[str], ou: str, par_code: dict | None = None, niveau: int = 0) -> list[str]:
    if not isinstance(cond, dict) or not cond:
        return [f"{ou} est vide."]
    if "tous" in cond or "un_parmi" in cond:
        sous = cond.get("tous", cond.get("un_parmi"))
        if not isinstance(sous, list) or not sous:
            return [f"{ou} contient un groupe vide."]
        if niveau >= NIVEAUX_GROUPES and par_code is not None:
            return [f"{ou} imbrique plus de {NIVEAUX_GROUPES} niveaux de groupes ET / OU."]
        return [e for c in sous for e in _valider_condition(c, codes, ou, par_code, niveau + 1)]
    if cond.get("question") not in codes:
        return [f"{ou} porte sur {cond.get('question') or '(aucune question)'}, qui n'existe pas."]
    op = cond.get("op", "eq")
    if op not in OPERATEURS:
        return [f"{ou} : opérateur inconnu « {cond.get('op')} »."]
    # Règles : une valeur qui n'est plus une réponse possible (option renommée ou retirée) ne doit pas passer inaperçue
    possibles = _valeurs_possibles(par_code[cond["question"]]) if par_code else None
    if possibles is not None and op in ("eq", "ne", "in", "not_in"):
        citees = (cond.get("valeurs") or []) if op in ("in", "not_in") else [cond.get("valeur")]
        inconnues = [str(v) for v in citees if v not in possibles]
        if inconnues:
            return [f"{ou} cite « {', '.join(inconnues)} », qui n'est plus une réponse possible de {cond['question']}."]
    return []


def _valider_regles(definition: dict, codes: list[str]) -> list[str]:
    erreurs, vus = [], set()
    par_code = {q["code"]: q for q in questions(definition)}
    for r in definition.get("regles") or []:
        code = r.get("code")
        if not code or not isinstance(code, str):
            erreurs.append("Une règle de cohérence n'a pas de code.")
            continue
        if len(code) > 40:
            erreurs.append(f"Le code de règle {code[:40]}… dépasse 40 caractères.")
        if code in vus:
            erreurs.append(f"Le code de règle {code} est utilisé deux fois.")
        vus.add(code)
        if r.get("niveau", "bloquante") not in NIVEAUX:
            erreurs.append(f"Règle {code} : niveau inconnu « {r.get('niveau')} ».")
        erreurs += _valider_condition(r.get("si"), codes, f"Règle {code} : la condition « si »", par_code)
        erreurs += _valider_condition(r.get("alors"), codes, f"Règle {code} : la condition « alors »", par_code)
        if not (r.get("message") or {}).get("fr"):
            erreurs.append(f"Règle {code} : le message affiché à l'agent est vide.")
    return erreurs


# --- Analyse des règles (éditeur) ---------------------------------------------------------

LIMITE_COMBINAISONS = 200_000


def _domaine(q: dict) -> list | None:
    """Réponses possibles d'une question pour l'analyse ; None si le domaine n'est pas énumérable."""
    if q.get("type") == "nps":
        return [str(i) for i in range(11)]
    if q.get("type") == "oui_non":
        return [o["valeur"] for o in q.get("options") or []] or ["Oui", "Non"]
    if q.get("type") in ("echelle", "choix_unique", "liste"):
        return [o["valeur"] for o in q.get("options") or []] + ([AUTRE] if q.get("avec_autre") else [])
    if q.get("type") == "choix_multiple":  # approximation : une option à la fois
        return [[o["valeur"]] for o in q.get("options") or []]
    return None


def _libelle_valeur(q: dict, v) -> str:
    if isinstance(v, list):
        return ", ".join(_libelle_valeur(q, x) for x in v)
    if v == AUTRE:
        return "Autre"
    return next((o.get("libelle") or str(v) for o in q.get("options") or [] if o.get("valeur") == v), str(v))


def _respecte(r: dict, reps: dict) -> bool:
    return not condition_remplie(r.get("si"), reps) or condition_remplie(r.get("alors"), reps)


def analyser_regles(definition: dict) -> dict:
    """Détecte les règles contradictoires : réponses rendues impossibles, questionnaire impossible à terminer,
    règles qui ne se déclenchent jamais ou toujours. Erreurs = bloquent la publication."""
    erreurs, avertissements, notes = [], [], []
    regles = definition.get("regles") or []
    if not regles or valider_definition(definition):
        return {"erreurs": erreurs, "avertissements": avertissements, "notes": notes}
    par_code = {q["code"]: q for q in questions(definition)}
    domaines = {}
    for r in regles:
        for c in questions_de_regle(r):
            d = _domaine(par_code[c])
            if d is None:
                notes.append(f"Règle {r['code']} : {c} ({par_code[c]['type']}) n'est pas analysable, elle sera seulement "
                             "vérifiée pendant la saisie.")
            else:
                domaines[c] = d
    analysables = [r for r in regles if all(c in domaines for c in questions_de_regle(r))]

    # Groupes de questions liées par des règles : l'analyse énumère chaque groupe séparément
    groupes: list[set] = []
    for r in analysables:
        qs = set(questions_de_regle(r))
        lies = [g for g in groupes if g & qs]
        for g in lies:
            groupes.remove(g)
            qs |= g
        groupes.append(qs)

    from itertools import product

    for g in groupes:
        codes = [c for c in par_code if c in g]
        rg = [r for r in analysables if set(questions_de_regle(r)) <= g]
        taille = 1
        for c in codes:
            taille *= len(domaines[c]) or 1
        if taille > LIMITE_COMBINAISONS or any(not domaines[c] for c in codes):
            notes.append(f"Questions {', '.join(codes)} : trop de combinaisons, les règles {', '.join(r['code'] for r in rg)} "
                         "seront seulement vérifiées pendant la saisie.")
            continue
        bloquantes = [r for r in rg if r.get("niveau", "bloquante") == "bloquante"]
        possibles = {c: set() for c in codes}
        declenchees = {r["code"]: False for r in rg}
        respectees = {r["code"]: False for r in rg}
        une_possible = False
        for combo in product(*(domaines[c] for c in codes)):
            reps = {c: {"valeur": v} for c, v in zip(codes, combo)}
            for r in rg:
                if condition_remplie(r.get("si"), reps):
                    declenchees[r["code"]] = True
                    if condition_remplie(r.get("alors"), reps):
                        respectees[r["code"]] = True
            if all(_respecte(r, reps) for r in bloquantes):
                une_possible = True
                for c, v in zip(codes, combo):
                    possibles[c].add(repr(v))
        if bloquantes and not une_possible:
            erreurs.append(f"Les règles bloquantes {', '.join(r['code'] for r in bloquantes)} se contredisent : aucune "
                           f"combinaison de réponses à {', '.join(codes)} ne les respecte toutes.")
            continue
        for c in codes:
            interdites = [v for v in domaines[c] if repr(v) not in possibles[c]]
            if bloquantes and interdites:
                fautives = [r["code"] for r in bloquantes if c in questions_de_regle(r)]
                avertissements.append(f"{c} : la réponse « {', '.join(_libelle_valeur(par_code[c], v) for v in interdites)} » "
                                      f"est impossible à cause des règles bloquantes {', '.join(fautives)}.")
        for r in rg:
            if not declenchees[r["code"]]:
                avertissements.append(f"Règle {r['code']} : la condition « si » n'est jamais vraie, la règle ne sert à rien.")
            elif not respectees[r["code"]]:
                avertissements.append(f"Règle {r['code']} : quand « si » est vrai, « alors » ne peut jamais l'être ; "
                                      "les réponses de « si » sont donc toujours refusées.")
    return {"erreurs": erreurs, "avertissements": avertissements, "notes": notes}


def rang(question: dict, valeur):
    """Rang (1 à 5) d'une valeur d'échelle, utilisé pour le CSAT (6.4)."""
    for o in question.get("options", []):
        if o.get("valeur") == valeur:
            return o.get("rang")
    return None
