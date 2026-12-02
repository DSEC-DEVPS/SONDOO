import { Component, computed, forwardRef, input, output } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { AUTRE, Condition, OPERATEURS, OPTIONS_NPS, OPTIONS_OUI_NON, Option, Question } from './moteur';

/** Niveaux d'imbrication permis : un groupe, ses sous-groupes, et leurs sous-groupes. */
export const NIVEAUX_MAX = 3;

export function estGroupe(c: Condition | undefined): boolean {
  return !!c && (Array.isArray(c.tous) || Array.isArray(c.un_parmi));
}

/** Toute condition s'édite comme un groupe (une condition seule devient un groupe d'un élément). */
export function enGroupe(c: Condition | undefined): Condition {
  if (!c) return { tous: [] };
  return estGroupe(c) ? c : { tous: [c] };
}

/** Forme enregistrée : un groupe d'un seul élément redevient cet élément ; les groupes vides disparaissent. */
export function simplifier(c: Condition): Condition {
  if (!estGroupe(c)) return c;
  const cle = c.un_parmi ? 'un_parmi' : 'tous';
  const enfants = (c[cle] ?? []).map(simplifier).filter((x) => !(estGroupe(x) && !(x.tous ?? x.un_parmi)!.length));
  if (enfants.length === 1) return enfants[0];
  return { [cle]: enfants } as Condition;
}

export function operateursPour(q: Question | undefined): string[] {
  if (!q || q.type === 'texte' || q.type === 'date') return ['repondu'];
  if (q.type === 'nps') return ['gte', 'lte', 'eq', 'ne', 'in', 'not_in', 'repondu'];
  return ['eq', 'ne', 'in', 'not_in', 'repondu'];
}

export function optionsDe(q: Question | undefined): Option[] {
  if (!q) return [];
  const base = q.type === 'nps' ? OPTIONS_NPS : q.type === 'oui_non' && !q.options?.length ? OPTIONS_OUI_NON : q.options ?? [];
  return q.avec_autre ? [...base, { valeur: AUTRE, libelle: 'Autre' }] : base;
}

/** Valeurs par défaut d'une condition simple selon son opérateur. */
export function valeurParDefaut(c: Condition, q: Question | undefined): Condition {
  const r: Condition = { question: c.question, op: c.op };
  if (r.op === 'eq' || r.op === 'ne') r.valeur = optionsDe(q)[0]?.valeur;
  if (r.op === 'in' || r.op === 'not_in') r.valeurs = [];
  if (r.op === 'lte' || r.op === 'gte') r.valeur = 6;
  return r;
}

/**
 * Un groupe de conditions liées par ET ou par OU, qui peut contenir des sous-groupes.
 * Exemple : (Q1 est l'une de « Très satisfait », « Satisfait ») ET (Q4 est l'une de « Mauvaise », « Très mauvaise »).
 */
@Component({
  selector: 'app-groupe-condition',
  imports: [FormsModule, forwardRef(() => GroupeCondition)],
  template: `
    <div class="groupe" [class.racine]="niveau() === 0" [class.ou]="mode() === 'un_parmi'">
      @if (enfants().length > 1) {
        <div class="tete-groupe">
          <span class="sub">{{ niveau() === 0 ? 'Il faut' : 'Ce groupe :' }}</span>
          <div class="bascule" role="group">
            <button [class.actif]="mode() === 'tous'" [disabled]="!edition()" (click)="changerMode('tous')"
              title="Toutes les conditions de ce groupe doivent être vraies">toutes (ET)</button>
            <button [class.actif]="mode() === 'un_parmi'" [disabled]="!edition()" (click)="changerMode('un_parmi')"
              title="Il suffit qu'une condition de ce groupe soit vraie">au moins une (OU)</button>
          </div>
        </div>
      }
      @for (c of enfants(); track $index; let i = $index) {
        @if (i > 0) {
          <button class="liant" [class.ou]="mode() === 'un_parmi'" [disabled]="!edition()" (click)="changerMode(mode() === 'tous' ? 'un_parmi' : 'tous')"
            title="Cliquer pour basculer entre ET et OU pour tout ce groupe">{{ mode() === 'tous' ? 'ET' : 'OU' }}</button>
        }
        @if (groupe(c)) {
          <div class="sous-groupe">
            <app-groupe-condition [noeud]="c" [questions]="questions()" [niveau]="niveau() + 1" [edition]="edition()"
              (changement)="majEnfant(i, $event)" />
            @if (edition()) { <button class="ghost danger retirer-groupe" title="Retirer ce groupe" (click)="retirer(i)">✕ groupe</button> }
          </div>
        } @else {
          <div class="cond">
            <select [ngModel]="c.question" (ngModelChange)="majFeuille(i, { question: $event }, true)" [disabled]="!edition()">
              @for (q of questions(); track q.code) { <option [value]="q.code">{{ q.code }} · {{ court(q.texte.fr) }}</option> }
            </select>
            <select [ngModel]="c.op ?? 'eq'" (ngModelChange)="majFeuille(i, { op: $event }, true)" [disabled]="!edition()">
              @for (o of operateurs(c.question); track o) { <option [value]="o">{{ libellesOp[o] }}</option> }
            </select>
            @switch (c.op ?? 'eq') {
              @case ('repondu') {}
              @case ('lte') { <input type="number" class="num" [ngModel]="c.valeur" (ngModelChange)="majFeuille(i, { valeur: +$event })" [disabled]="!edition()" /> }
              @case ('gte') { <input type="number" class="num" [ngModel]="c.valeur" (ngModelChange)="majFeuille(i, { valeur: +$event })" [disabled]="!edition()" /> }
              @case ('in') { <span class="valeurs">
                @for (o of options(c.question); track o.valeur) {
                  <label class="chk"><input type="checkbox" [checked]="(c.valeurs ?? []).includes(o.valeur)" (change)="cocher(i, o.valeur)" [disabled]="!edition()" /> {{ o.libelle }}</label>
                } </span> }
              @case ('not_in') { <span class="valeurs">
                @for (o of options(c.question); track o.valeur) {
                  <label class="chk"><input type="checkbox" [checked]="(c.valeurs ?? []).includes(o.valeur)" (change)="cocher(i, o.valeur)" [disabled]="!edition()" /> {{ o.libelle }}</label>
                } </span> }
              @default {
                <select [ngModel]="c.valeur" (ngModelChange)="majFeuille(i, { valeur: $event })" [disabled]="!edition()">
                  @for (o of options(c.question); track o.valeur) { <option [value]="o.valeur">{{ o.libelle }}</option> }
                </select>
              }
            }
            @if (edition() && (enfants().length > 1 || niveau() > 0)) { <button class="ghost danger" title="Retirer cette condition" (click)="retirer(i)">✕</button> }
          </div>
        }
      } @empty { <div class="sub vide">Aucune condition.</div> }
      @if (edition()) {
        <div class="ajouts">
          <button class="ghost petit" (click)="ajouterCondition()">+ condition</button>
          @if (niveau() < niveauxMax - 1) {
            <button class="ghost petit" (click)="ajouterGroupe()" title="Un groupe a son propre ET / OU : par exemple (A ou B) et C">+ groupe</button>
          }
        </div>
      }
    </div>
  `,
  styles: `
    .groupe { display: grid; gap: 6px; padding: 8px 10px; border-left: 3px solid #000; background: var(--surface); }
    .groupe.ou { border-left-color: var(--orange); }
    .groupe.racine { padding-left: 10px; }
    .tete-groupe { display: flex; gap: 8px; align-items: center; }
    .bascule { display: inline-flex; }
    .bascule button { padding: 3px 10px; font-size: 12px; font-weight: 400; border: 1px solid var(--border-fort); background: var(--surface); }
    .bascule button + button { border-left: none; }
    .bascule button.actif { background: #000; color: #fff; border-color: #000; }
    .liant { justify-self: start; padding: 1px 10px; font-size: 11px; font-weight: 700; letter-spacing: .06em; background: #000; color: #fff; border: none; }
    .liant.ou { background: var(--orange); color: #000; }
    .cond { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    .cond select { max-width: 280px; }
    .num { width: 70px; }
    .valeurs { display: inline-flex; flex-wrap: wrap; gap: 4px 12px; }
    .chk { display: inline-flex; gap: 6px; align-items: center; font-size: 13px; white-space: nowrap; }
    .sous-groupe { display: grid; gap: 4px; background: var(--surface-2); padding: 4px; }
    .sous-groupe > app-groupe-condition { display: block; }
    .retirer-groupe { justify-self: start; font-size: 12px; }
    .ajouts { display: flex; gap: 6px; }
    .petit { padding: 2px 8px; font-size: 12px; }
    .vide { padding: 4px 0; }
  `,
})
export class GroupeCondition {
  noeud = input.required<Condition>();
  questions = input.required<Question[]>();
  niveau = input(0);
  edition = input(true);
  changement = output<Condition>();

  libellesOp = OPERATEURS;
  niveauxMax = NIVEAUX_MAX;
  mode = computed(() => (this.noeud().un_parmi ? 'un_parmi' : 'tous'));
  enfants = computed(() => this.noeud().un_parmi ?? this.noeud().tous ?? []);

  groupe(c: Condition) {
    return estGroupe(c);
  }
  court(t: string) {
    return t.length > 40 ? t.slice(0, 40) + '…' : t;
  }
  private question(code?: string) {
    return this.questions().find((q) => q.code === code);
  }
  options(code?: string) {
    return optionsDe(this.question(code));
  }
  operateurs(code?: string) {
    return operateursPour(this.question(code));
  }

  private emettre(enfants: Condition[], mode = this.mode()) {
    this.changement.emit({ [mode]: enfants } as Condition);
  }
  changerMode(mode: string) {
    this.emettre([...this.enfants()], mode);
  }
  majEnfant(i: number, c: Condition) {
    const e = [...this.enfants()];
    e[i] = c;
    this.emettre(e);
  }
  majFeuille(i: number, champs: Partial<Condition>, reinitialiser = false) {
    let c: Condition = { ...this.enfants()[i], ...champs };
    const q = this.question(c.question);
    if (champs.question && !operateursPour(q).includes(c.op ?? 'eq')) c.op = operateursPour(q)[0] as Condition['op'];
    if (reinitialiser) c = valeurParDefaut(c, q);
    this.majEnfant(i, c);
  }
  cocher(i: number, v: string) {
    const vals = (this.enfants()[i].valeurs ?? []) as string[];
    this.majFeuille(i, { valeurs: vals.includes(v) ? vals.filter((x) => x !== v) : [...vals, v] });
  }
  retirer(i: number) {
    this.emettre(this.enfants().filter((_, k) => k !== i));
  }
  private nouvelle(): Condition {
    const derniere = [...this.enfants()].reverse().find((x) => !estGroupe(x));
    const q = this.question(derniere?.question) ?? this.questions()[0];
    return valeurParDefaut({ question: q?.code, op: operateursPour(q)[0] as Condition['op'] }, q);
  }
  ajouterCondition() {
    this.emettre([...this.enfants(), this.nouvelle()]);
  }
  ajouterGroupe() {
    // Un nouveau groupe prend le lien inverse : dans un groupe ET, on ajoute le plus souvent un « (A ou B) »
    const mode = this.mode() === 'tous' ? 'un_parmi' : 'tous';
    this.emettre([...this.enfants(), { [mode]: [this.nouvelle(), this.nouvelle()] } as Condition]);
  }
}
