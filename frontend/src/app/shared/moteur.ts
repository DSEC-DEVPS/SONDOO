/** Moteur de questionnaire : portage fidèle de backend/app/engine/questionnaire.py. */

export interface Texte { fr: string; bm?: string }
export type NiveauCommentaire = 'facultatif' | 'demande' | 'obligatoire';
export interface Option {
  valeur: string; libelle: string; libelle_bm?: string; rang?: number;
  /** Commentaire appelé quand cette réponse est choisie, avec son invite. */
  commentaire?: NiveauCommentaire; invite?: Texte;
}
export type TypeQuestion = 'echelle' | 'nps' | 'oui_non' | 'choix_unique' | 'choix_multiple' | 'texte' | 'date' | 'liste';

export const AUTRE = '__autre__';

export interface Condition {
  question?: string;
  op?: 'eq' | 'ne' | 'in' | 'not_in' | 'repondu' | 'lte' | 'gte';
  valeur?: unknown;
  valeurs?: unknown[];
  tous?: Condition[];
  un_parmi?: Condition[];
}
export interface Question {
  code: string;
  type: TypeQuestion;
  texte: Texte;
  options?: Option[];
  obligatoire?: boolean;
  indicateur?: string;
  commentaire?: boolean;
  avec_autre?: boolean;
  condition?: Condition;
}
export interface Section { titre: string; questions: Question[] }
export interface Definition {
  accroche?: Texte;
  consentement?: Texte;
  sections: Section[];
  cloture?: Texte;
  regles?: Regle[];
}
export type NiveauRegle = 'bloquante' | 'avertissement';
/** Quand « si » est vrai, « alors » doit l'être aussi. */
export interface Regle {
  code: string; libelle?: string; niveau: NiveauRegle; si: Condition; alors: Condition;
  message?: Texte; a_valider_metier?: boolean;
}
export interface Violation { code: string; niveau: NiveauRegle; libelle: string; message: Texte; questions: string[] }
export interface Reponse {
  valeur: unknown; commentaire?: string | null; precision?: string | null;
  commentaires_choix?: Record<string, string>;
}
export type Reponses = Record<string, Reponse>;

const vide = (v: unknown) => v === null || v === undefined || v === '' || (Array.isArray(v) && v.length === 0);

export function remplir(texte: string | undefined, donnees: Record<string, unknown>): string {
  return (texte ?? '').replace(/\{(\w+)\}/g, (m, k) => (donnees[k] ? String(donnees[k]) : m));
}

export function toutesQuestions(d: Definition): Question[] {
  return (d?.sections ?? []).flatMap((s) => s.questions ?? []);
}

/** Comme float() côté serveur : un nombre ou un texte numérique, sinon rien. */
function nombre(v: unknown): number | null {
  if (typeof v === 'number') return Number.isFinite(v) ? v : null;
  if (typeof v !== 'string' || !v.trim()) return null;
  const n = Number(v.trim());
  return Number.isFinite(n) ? n : null;
}

export function conditionRemplie(c: Condition | undefined, reponses: Reponses): boolean {
  if (!c) return true;
  if (c.tous) return c.tous.every((x) => conditionRemplie(x, reponses));
  if (c.un_parmi) return c.un_parmi.some((x) => conditionRemplie(x, reponses));
  const v = reponses[c.question!]?.valeur;
  const op = c.op ?? 'eq';
  if (op === 'repondu') return !vide(v);
  if (vide(v)) return false;
  const valeurs = c.valeurs ?? [];
  switch (op) {
    case 'eq': return v === c.valeur;
    case 'ne': return v !== c.valeur;
    case 'in': return Array.isArray(v) ? v.some((x) => valeurs.includes(x)) : valeurs.includes(v);
    case 'not_in': return Array.isArray(v) ? !v.some((x) => valeurs.includes(x)) : !valeurs.includes(v);
    case 'lte': return nombre(v) !== null && nombre(v)! <= Number(c.valeur);
    case 'gte': return nombre(v) !== null && nombre(v)! >= Number(c.valeur);
  }
  return false;
}

/** Applique les conditions dans l'ordre : une question masquée ne compte pas comme réponse. */
export function questionsVisibles(d: Definition, reponses: Reponses): Question[] {
  const effectives: Reponses = {};
  const visibles: Question[] = [];
  for (const q of toutesQuestions(d)) {
    if (conditionRemplie(q.condition, effectives)) {
      visibles.push(q);
      if (reponses[q.code]) effectives[q.code] = reponses[q.code];
    }
  }
  return visibles;
}

export function manquantes(d: Definition, reponses: Reponses): string[] {
  return questionsVisibles(d, reponses)
    .filter((q) => {
      const r = reponses[q.code];
      if (q.obligatoire && vide(r?.valeur)) return true;
      const autre = r?.valeur === AUTRE || (Array.isArray(r?.valeur) && r!.valeur.includes(AUTRE));
      if (autre && !(r?.precision ?? '').trim()) return true;
      return commentairesChoix(q, r).some((c) => c.option.commentaire === 'obligatoire' && !c.texte);
    })
    .map((q) => q.code);
}

export function optionsChoisies(q: Question, r: Reponse | undefined): Option[] {
  const v = r?.valeur;
  const choisies = Array.isArray(v) ? v : [v];
  return (q.options ?? []).filter((o) => choisies.includes(o.valeur));
}

/** Réponses choisies qui appellent un commentaire, avec le texte saisi. */
export function commentairesChoix(q: Question, r: Reponse | undefined): { option: Option; texte: string }[] {
  return optionsChoisies(q, r)
    .filter((o) => o.commentaire === 'facultatif' || o.commentaire === 'demande' || o.commentaire === 'obligatoire')
    .map((o) => ({ option: o, texte: (r?.commentaires_choix?.[o.valeur] ?? '').trim() }));
}

function refs(c: Condition | undefined): string[] {
  if (!c) return [];
  if (c.tous || c.un_parmi) return (c.tous ?? c.un_parmi ?? []).flatMap(refs);
  return c.question ? [c.question] : [];
}

export function questionsDeRegle(r: Regle): string[] {
  return [...new Set([...refs(r.si), ...refs(r.alors)])];
}

/** Règles de cohérence non respectées (même calcul que le serveur, qui revérifie à l'issue).
 * Pendant la saisie, une règle attend les réponses de « alors » ; avec final (au moment de « Sondé »), une question
 * de « alors » visible mais vide compte comme non respectée : on ne contourne pas une règle en la laissant vide. */
export function violations(d: Definition, reponses: Reponses, final = false): Violation[] {
  const visibles = new Set(questionsVisibles(d, reponses).map((q) => q.code));
  const effectives: Reponses = {};
  for (const [c, r] of Object.entries(reponses)) if (visibles.has(c)) effectives[c] = r;
  const estVide = (c: string) => vide(effectives[c]?.valeur);
  const res: Violation[] = [];
  for (const r of d?.regles ?? []) {
    const si = refs(r.si), alors = refs(r.alors);
    if (!si.length || !alors.length || si.some((c) => !visibles.has(c) || estVide(c)) || alors.some((c) => !visibles.has(c))) continue;
    if (!final && alors.some(estVide)) continue;
    if (conditionRemplie(r.si, effectives) && !conditionRemplie(r.alors, effectives))
      res.push({ code: r.code, niveau: r.niveau ?? 'bloquante', libelle: r.libelle ?? '', message: r.message ?? { fr: '' }, questions: questionsDeRegle(r) });
  }
  return res;
}

export const OPERATEURS: Record<string, string> = {
  eq: 'est', ne: "n'est pas", in: "est l'une de", not_in: "n'est aucune de", repondu: 'a une réponse', lte: '≤', gte: '≥',
};

export const OPTIONS_NPS: Option[] = Array.from({ length: 11 }, (_, i) => ({ valeur: String(i), libelle: String(i) }));
export const OPTIONS_OUI_NON: Option[] = [
  { valeur: 'Oui', libelle: 'Oui' },
  { valeur: 'Non', libelle: 'Non' },
];

export const LIBELLES_TYPES: Record<TypeQuestion, string> = {
  echelle: 'Échelle (1 à 5)', nps: 'Note de 0 à 10 (NPS)', oui_non: 'Oui / Non', choix_unique: 'Choix unique',
  choix_multiple: 'Choix multiple', liste: 'Liste longue avec recherche', texte: 'Texte libre', date: 'Date',
};
export const AVEC_OPTIONS: TypeQuestion[] = ['echelle', 'oui_non', 'choix_unique', 'choix_multiple', 'liste'];
export const VARIABLES = ['service', 'site', 'motif', 'date_ticket', 'canal', 'groupe', 'agent'];
export const INDICATEURS = ['CSAT', 'NPS', 'FCR'];
