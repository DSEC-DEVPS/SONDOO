import { HttpClient } from '@angular/common/http';
import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, effect, inject, input, model, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  AUTRE, Condition, Definition, OPERATEURS, OPTIONS_NPS, OPTIONS_OUI_NON, Option, Question, Regle, toutesQuestions,
} from './moteur';

interface Analyse { structure: string[]; erreurs: string[]; avertissements: string[]; notes: string[] }
type Partie = 'si' | 'alors';

/** Règles de cohérence entre questions : « si … alors … doit être vrai », bloquantes ou à justifier. */
@Component({
  selector: 'app-editeur-regles',
  imports: [FormsModule, NgTemplateOutlet],
  template: `
    <div class="intro sub">
      Une règle dit : <strong>quand « Si » est vrai, « Alors » doit l'être aussi</strong>. Elle s'applique dès que toutes ses
      questions ont une réponse. Une règle <strong>bloquante</strong> empêche « Sondé » tant que l'agent n'a pas corrigé ;
      un <strong>avertissement</strong> demande une justification, gardée avec le sondage, qui part alors en relecture.
      Le serveur revérifie les règles à l'enregistrement de l'issue.
    </div>
    @if (!droit()) { <div class="alert">Vous pouvez consulter les règles, pas les modifier (permission « Écrire les règles de cohérence »).</div> }

    <div class="analyse">
      <div class="lbl">Contrôle des règles</div>
      @if (analyse(); as a) {
        @for (e of a.structure; track $index) { <div class="ligne-a err">✕ {{ e }}</div> }
        @for (e of a.erreurs; track $index) { <div class="ligne-a err">✕ {{ e }} <em>(publication impossible)</em></div> }
        @for (e of a.avertissements; track $index) { <div class="ligne-a avert">! {{ e }}</div> }
        @for (e of a.notes; track $index) { <div class="ligne-a note">i {{ e }}</div> }
        @if (!a.structure.length && !a.erreurs.length && !a.avertissements.length) {
          <div class="ligne-a ok">✓ {{ regles().length ? 'Aucune contradiction détectée entre les règles.' : 'Aucune règle.' }}</div>
        }
      } @else { <div class="sub">Analyse en cours…</div> }
    </div>

    @for (r of regles(); track $index; let ri = $index) {
      <div class="regle" [class]="r.niveau">
        <div class="row tete">
          <input class="code" [ngModel]="r.code" (change)="maj(ri, { code: $any($event.target).value.trim() })" [disabled]="!edition()" title="Code de la règle" />
          <input class="libelle" placeholder="Nom de la règle" [ngModel]="r.libelle ?? ''" (ngModelChange)="maj(ri, { libelle: $event })" [disabled]="!edition()" />
          <select [ngModel]="r.niveau" (ngModelChange)="maj(ri, { niveau: $event })" [disabled]="!edition()">
            <option value="bloquante">Bloquante</option><option value="avertissement">Avertissement à justifier</option>
          </select>
          <label class="chk" title="Règle d'exemple à faire confirmer par le métier"><input type="checkbox" [ngModel]="!!r.a_valider_metier" (ngModelChange)="maj(ri, { a_valider_metier: $event || undefined })" [disabled]="!edition()" /> À valider métier</label>
          @if (r.a_valider_metier) { <span class="badge warn">à valider métier</span> }
          <span class="spacer"></span>
          @if (edition()) {
            <button class="ghost" (click)="dupliquer(ri)">Dupliquer</button>
            <button class="ghost danger" (click)="supprimer(ri)">Supprimer</button>
          }
        </div>
        <div class="phrase">{{ phrase(r) }}</div>
        @for (p of parties; track p[0]) {
          <div class="partie">
            <div class="row">
              <strong class="mot">{{ p[1] }}</strong>
              @if (complexe(r[p[0]])) {
                <span class="sub">Condition imbriquée : modifiable en mode JSON.</span>
              } @else {
                @if (liste(r[p[0]]).length > 1) {
                  <select [ngModel]="mode(r[p[0]])" (ngModelChange)="changerMode(ri, p[0], $event)" [disabled]="!edition()">
                    <option value="tous">toutes ces conditions</option><option value="un_parmi">au moins une de ces conditions</option>
                  </select>
                }
              }
            </div>
            @if (!complexe(r[p[0]])) {
              @for (c of liste(r[p[0]]); track $index; let ci = $index) {
                <div class="row cond">
                  <select [ngModel]="c.question" (ngModelChange)="majCond(ri, p[0], ci, { question: $event })" [disabled]="!edition()">
                    @for (q of questions(); track q.code) { <option [value]="q.code">{{ q.code }} · {{ court(q.texte.fr) }}</option> }
                  </select>
                  <select [ngModel]="c.op ?? 'eq'" (ngModelChange)="majCond(ri, p[0], ci, { op: $event })" [disabled]="!edition()">
                    @for (o of operateursPour(c.question); track o) { <option [value]="o">{{ libellesOp[o] }}</option> }
                  </select>
                  @switch (c.op ?? 'eq') {
                    @case ('repondu') {}
                    @case ('lte') { <input type="number" class="num" [ngModel]="c.valeur" (ngModelChange)="majCond(ri, p[0], ci, { valeur: +$event }, false)" [disabled]="!edition()" /> }
                    @case ('gte') { <input type="number" class="num" [ngModel]="c.valeur" (ngModelChange)="majCond(ri, p[0], ci, { valeur: +$event }, false)" [disabled]="!edition()" /> }
                    @case ('in') { <ng-container *ngTemplateOutlet="multi; context: { c, ri, p: p[0], ci }" /> }
                    @case ('not_in') { <ng-container *ngTemplateOutlet="multi; context: { c, ri, p: p[0], ci }" /> }
                    @default {
                      <select [ngModel]="c.valeur" (ngModelChange)="majCond(ri, p[0], ci, { valeur: $event }, false)" [disabled]="!edition()">
                        @for (o of optionsDe(c.question); track o.valeur) { <option [value]="o.valeur">{{ o.libelle }}</option> }
                      </select>
                    }
                  }
                  @if (edition() && liste(r[p[0]]).length > 1) { <button class="ghost danger" (click)="retirerCond(ri, p[0], ci)">✕</button> }
                </div>
              }
              @if (edition()) { <button class="ghost petit" (click)="ajouterCond(ri, p[0])">+ condition</button> }
            }
          </div>
        }
        <div class="row messages">
          <label class="field">Message affiché à l'agent
            <input [ngModel]="r.message?.fr ?? ''" (ngModelChange)="majMessage(ri, 'fr', $event)" [disabled]="!edition()" /></label>
          <label class="field">En bambara
            <input class="bm" [ngModel]="r.message?.bm ?? ''" (ngModelChange)="majMessage(ri, 'bm', $event)" [disabled]="!edition()" /></label>
        </div>
      </div>
    } @empty { <p class="sub">Aucune règle de cohérence.</p> }
    @if (edition()) { <button (click)="ajouter()" [disabled]="questions().length === 0">+ Nouvelle règle</button> }

    <ng-template #multi let-c="c" let-ri="ri" let-p="p" let-ci="ci">
      <span class="valeurs">
        @for (o of optionsDe(c.question); track o.valeur) {
          <label class="chk"><input type="checkbox" [checked]="(c.valeurs ?? []).includes(o.valeur)" (change)="basculer(ri, p, ci, o.valeur)" [disabled]="!edition()" /> {{ o.libelle }}</label>
        }
      </span>
    </ng-template>
  `,
  styles: `
    .intro { margin-bottom: 10px; line-height: 1.5; }
    .analyse { border: 1px solid var(--border); padding: 8px 10px; margin-bottom: 12px; background: var(--surface-2); display: grid; gap: 4px; font-size: 13px; }
    .lbl { font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); }
    .ligne-a.err { color: var(--danger); }
    .ligne-a.avert { color: #8a4b00; }
    .ligne-a.note { color: var(--muted); }
    .ligne-a.ok { color: var(--success, #2e7d32); }
    .regle { border: 1px solid var(--border); border-left: 4px solid var(--danger); padding: 10px 12px; margin-bottom: 12px; background: var(--surface); display: grid; gap: 8px; }
    .regle.avertissement { border-left-color: var(--orange); }
    .tete .code { width: 70px; font-weight: 600; }
    .tete .libelle { flex: 1; min-width: 180px; }
    .phrase { font-size: 13px; background: var(--surface-2); padding: 6px 8px; }
    .partie { display: grid; gap: 6px; padding-left: 4px; }
    .mot { min-width: 48px; }
    .cond { padding-left: 52px; flex-wrap: wrap; }
    .cond select { max-width: 280px; }
    .num { width: 70px; }
    .valeurs { display: inline-flex; flex-wrap: wrap; gap: 4px 12px; }
    .chk { display: inline-flex; gap: 6px; align-items: center; font-size: 13px; white-space: nowrap; }
    .petit { margin-left: 52px; justify-self: start; }
    .messages .field { flex: 1; }
    .messages input { width: 100%; }
    input.bm { font-style: italic; }
  `,
})
export class EditeurRegles {
  private http = inject(HttpClient);
  definition = model.required<Definition>();
  lectureSeule = input(false);
  /** Droit « questionnaires.regles_coherence » : sinon les règles sont en lecture seule. */
  droit = input(true);
  campagneId = input.required<number>();

  parties: [Partie, string][] = [['si', 'Si'], ['alors', 'Alors']];
  libellesOp = OPERATEURS;
  analyse = signal<Analyse | null>(null);
  questions = computed(() => toutesQuestions(this.definition()));
  regles = computed(() => this.definition().regles ?? []);
  edition = computed(() => !this.lectureSeule() && this.droit());
  private minuteur?: ReturnType<typeof setTimeout>;

  constructor() {
    // Analyse des contradictions par le serveur (même code que la vérification à la publication)
    effect(() => {
      const d = this.definition();
      const cid = this.campagneId();
      clearTimeout(this.minuteur);
      this.minuteur = setTimeout(() => {
        this.http.post<Analyse>(`/api/campagnes/${cid}/questionnaires/analyser-regles`, { definition: d })
          .subscribe({ next: (a) => this.analyse.set(a), error: () => this.analyse.set(null) });
      }, 400);
    });
  }

  private modifier(fn: (r: Regle[]) => void) {
    const d: Definition = structuredClone(this.definition());
    d.regles ??= [];
    fn(d.regles);
    if (!d.regles.length) delete d.regles;
    this.definition.set(d);
  }

  court(t: string) {
    return t.length > 40 ? t.slice(0, 40) + '…' : t;
  }
  private question(code?: string): Question | undefined {
    return this.questions().find((q) => q.code === code);
  }
  optionsDe(code?: string): Option[] {
    const q = this.question(code);
    if (!q) return [];
    const base = q.type === 'nps' ? OPTIONS_NPS : q.type === 'oui_non' && !q.options?.length ? OPTIONS_OUI_NON : q.options ?? [];
    return q.avec_autre ? [...base, { valeur: AUTRE, libelle: 'Autre' }] : base;
  }
  operateursPour(code?: string): string[] {
    const q = this.question(code);
    if (!q || q.type === 'texte' || q.type === 'date') return ['repondu'];
    if (q.type === 'nps') return ['gte', 'lte', 'eq', 'ne', 'in', 'not_in', 'repondu'];
    return ['eq', 'ne', 'in', 'not_in', 'repondu'];
  }

  // Une partie est une condition simple, ou « tous / un_parmi » de conditions simples
  complexe(c?: Condition) {
    return !!(c?.tous ?? c?.un_parmi)?.some((x) => x.tous || x.un_parmi);
  }
  liste(c?: Condition): Condition[] {
    if (!c) return [];
    return c.tous ?? c.un_parmi ?? [c];
  }
  mode(c?: Condition) {
    return c?.un_parmi ? 'un_parmi' : 'tous';
  }
  private assembler(conds: Condition[], mode: string): Condition {
    if (conds.length === 1) return conds[0];
    return mode === 'un_parmi' ? { un_parmi: conds } : { tous: conds };
  }
  private nouvelle(code?: string): Condition {
    const q = this.question(code) ?? this.questions()[0];
    const op = this.operateursPour(q?.code)[0] as Condition['op'];
    return this.valeurParDefaut({ question: q?.code, op });
  }
  private valeurParDefaut(c: Condition): Condition {
    delete c.valeur;
    delete c.valeurs;
    if (c.op === 'eq' || c.op === 'ne') c.valeur = this.optionsDe(c.question)[0]?.valeur;
    if (c.op === 'in' || c.op === 'not_in') c.valeurs = [];
    if (c.op === 'lte' || c.op === 'gte') c.valeur = 6;
    return c;
  }

  ajouter() {
    const qs = this.questions();
    const codes = new Set(this.regles().map((r) => r.code));
    let n = this.regles().length + 1;
    while (codes.has(`R${n}`)) n++;
    this.modifier((r) => r.push({
      code: `R${n}`, libelle: '', niveau: 'bloquante', message: { fr: '', bm: '' },
      si: this.nouvelle(qs[0]?.code), alors: this.nouvelle(qs[1]?.code ?? qs[0]?.code),
    }));
  }
  dupliquer(ri: number) {
    const codes = new Set(this.regles().map((r) => r.code));
    let n = this.regles().length + 1;
    while (codes.has(`R${n}`)) n++;
    this.modifier((r) => r.splice(ri + 1, 0, { ...structuredClone(r[ri]), code: `R${n}` }));
  }
  supprimer(ri: number) {
    if (confirm(`Supprimer la règle ${this.regles()[ri].code} ?`)) this.modifier((r) => r.splice(ri, 1));
  }
  maj(ri: number, champs: Partial<Regle>) {
    this.modifier((r) => Object.assign(r[ri], champs));
  }
  majMessage(ri: number, langue: 'fr' | 'bm', v: string) {
    this.modifier((r) => (r[ri].message = { fr: '', ...r[ri].message, [langue]: v }));
  }
  majCond(ri: number, p: Partie, ci: number, champs: Partial<Condition>, reinit = true) {
    this.modifier((r) => {
      const conds = this.liste(r[ri][p]).map((c) => ({ ...c }));
      let c: Condition = { ...conds[ci], ...champs };
      if (champs.question && !this.operateursPour(champs.question).includes(c.op ?? 'eq'))
        c.op = this.operateursPour(champs.question)[0] as Condition['op'];
      if (reinit && (champs.question || champs.op)) c = this.valeurParDefaut(c);
      conds[ci] = c;
      r[ri][p] = this.assembler(conds, this.mode(r[ri][p]));
    });
  }
  basculer(ri: number, p: Partie, ci: number, v: string) {
    const c = this.liste(this.regles()[ri][p])[ci];
    const vals = (c.valeurs ?? []) as string[];
    this.majCond(ri, p, ci, { valeurs: vals.includes(v) ? vals.filter((x) => x !== v) : [...vals, v] }, false);
  }
  ajouterCond(ri: number, p: Partie) {
    this.modifier((r) => {
      const conds = this.liste(r[ri][p]);
      r[ri][p] = this.assembler([...conds, this.nouvelle(conds.at(-1)?.question)], this.mode(r[ri][p]));
    });
  }
  retirerCond(ri: number, p: Partie, ci: number) {
    this.modifier((r) => {
      const conds = this.liste(r[ri][p]).filter((_, i) => i !== ci);
      r[ri][p] = this.assembler(conds, this.mode(r[ri][p]));
    });
  }
  changerMode(ri: number, p: Partie, mode: string) {
    this.modifier((r) => (r[ri][p] = this.assembler(this.liste(r[ri][p]), mode)));
  }

  /** Lecture en français de la règle, pour relire ce qu'on vient d'écrire. */
  phrase(r: Regle) {
    const decrire = (c?: Condition): string => {
      if (!c) return '…';
      if (c.tous || c.un_parmi)
        return (c.tous ?? c.un_parmi)!.map(decrire).join(c.tous ? ' et ' : ' ou ');
      const lib = (v: unknown) => this.optionsDe(c.question).find((o) => o.valeur === v)?.libelle ?? String(v ?? '…');
      const op = c.op ?? 'eq';
      if (op === 'repondu') return `${c.question} a une réponse`;
      if (op === 'in' || op === 'not_in')
        return `${c.question} ${op === 'in' ? 'est' : "n'est pas"} ${(c.valeurs ?? []).map(lib).join(' ou ') || '…'}`;
      return `${c.question} ${OPERATEURS[op]} « ${lib(c.valeur)} »`;
    };
    return `Si ${decrire(r.si)}, alors ${decrire(r.alors)} — sinon : ${r.niveau === 'bloquante' ? '« Sondé » est refusé' : "l'agent justifie et le sondage part en relecture"}.`;
  }
}
