"""Normalisation et éligibilité des numéros (section 5.1)."""
import re
from dataclasses import dataclass, field

MOTIF_FORMAT = "format invalide"
MOTIF_PLAGE = "plage exclue"
MOTIF_VIDE = "numéro absent"


@dataclass(frozen=True)
class ReglesNumero:
    prefixes_pays: tuple[str, ...] = ("00223", "223")
    longueur: int = 8
    prefixes_exclus: tuple[str, ...] = field(
        default=("1", "3", "4", "5", "6", "86", "87", "88", "89", "95", "96", "97", "98", "99", "90111010")
    )

    @classmethod
    def depuis_parametres(cls, valeur: dict | None) -> "ReglesNumero":
        if not valeur:
            return cls()
        return cls(
            prefixes_pays=tuple(valeur.get("prefixes_pays", cls.prefixes_pays)),
            longueur=int(valeur.get("longueur", 8)),
            prefixes_exclus=tuple(valeur.get("prefixes_exclus", cls().prefixes_exclus)),
        )


_A_RETIRER = re.compile(r"[\s\-.+]")


def normaliser(valeur, regles: ReglesNumero | None = None) -> tuple[str | None, str | None]:
    """Renvoie (numéro national, None) ou (None, motif de rejet)."""
    regles = regles or ReglesNumero()
    if valeur is None:
        return None, MOTIF_VIDE
    if isinstance(valeur, float):
        if valeur != valeur:  # NaN
            return None, MOTIF_VIDE
        valeur = f"{valeur:.0f}" if valeur.is_integer() else str(valeur)
    texte = str(valeur).strip()
    if not texte or texte.lower() in ("nan", "none", "null"):
        return None, MOTIF_VIDE
    if texte.endswith(".0"):
        texte = texte[:-2]
    texte = _A_RETIRER.sub("", texte)
    for prefixe in regles.prefixes_pays:
        if texte.startswith(prefixe) and len(texte) == len(prefixe) + regles.longueur:
            texte = texte[len(prefixe):]
            break
    if len(texte) != regles.longueur or not texte.isdigit():
        return None, MOTIF_FORMAT
    if any(texte.startswith(p) for p in regles.prefixes_exclus):
        return None, MOTIF_PLAGE
    return texte, None


def formater_paires(numero: str) -> str:
    """76123456 → 76 12 34 56 (affichage poste agent, 8.1)."""
    return " ".join(numero[i:i + 2] for i in range(0, len(numero), 2))
