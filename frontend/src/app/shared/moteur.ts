/** Moteur de questionnaire : portage fidèle de backend/app/engine/questionnaire.py. */

export interface Texte { fr: string; bm?: string }
export interface Option { valeur: string; libelle: string; libelle_bm?: string; rang?: number }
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
}
export interface Reponse { valeur: unknown; commentaire?: string | null; precision?: string | null }
export type Reponses = Record<string, Reponse>;

const vide = (v: unknown) => v === null || v === undefined || v === '' || (Array.isArray(v) && v.length === 0);

export function remplir(texte: string | undefined, donnees: Record<string, unknown>): string {
  return (texte ?? '').replace(/\{(\w+)\}/g, (m, k) => (donnees[k] ? String(donnees[k]) : m));
}

export function toutesQuestions(d: Definition): Question[] {
  return (d?.sections ?? []).flatMap((s) => s.questions ?? []);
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
    case 'lte': return Number(v) <= Number(c.valeur);
    case 'gte': return Number(v) >= Number(c.valeur);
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
      return autre && !(r?.precision ?? '').trim();
    })
    .map((q) => q.code);
}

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
