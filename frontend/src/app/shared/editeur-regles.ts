import { HttpClient } from '@angular/common/http';
import { Component, computed, effect, inject, input, model, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { GroupeCondition, enGroupe, estGroupe, operateursPour, optionsDe, simplifier, valeurParDefaut } from './groupe-condition';
import { Condition, Definition, OPERATEURS, Question, Regle, toutesQuestions } from './moteur';

interface Analyse { structure: string[]; erreurs: string[]; avertissements: string[]; notes: string[] }
type Partie = 'si' | 'alors';

/** Règles de cohérence entre questions : « si … alors … doit être vrai », bloquantes ou à justifier. */
@Component({
  selector: 'app-editeur-regles',
  imports: [FormsModule, GroupeCondition],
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
            <div class="mot">{{ p[1] }}</div>
            <app-groupe-condition [noeud]="groupeDe(r[p[0]])" [questions]="questions()" [edition]="edition()"
              (changement)="majPartie(ri, p[0], $event)" />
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
    .partie { display: grid; grid-template-columns: 56px 1fr; gap: 8px; align-items: start; }
    .mot { font-weight: 700; padding-top: 8px; }
    .chk { display: inline-flex; gap: 6px; align-items: center; font-size: 13px; white-space: nowrap; }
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
  private nouvelle(code?: string): Condition {
    const q = this.question(code) ?? this.questions()[0];
    return valeurParDefaut({ question: q?.code, op: operateursPour(q)[0] as Condition['op'] }, q);
  }
  /** Chaque partie s'édite comme un groupe ET / OU, avec ses sous-groupes. */
  groupeDe(c?: Condition) {
    return enGroupe(c);
  }
  majPartie(ri: number, p: Partie, g: Condition) {
    this.modifier((r) => (r[ri][p] = simplifier(g)));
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
  /** Lecture en français de la règle, pour relire ce qu'on vient d'écrire. */
  phrase(r: Regle) {
    const decrire = (c: Condition | undefined, imbrique: boolean): string => {
      if (!c) return '…';
      if (estGroupe(c)) {
        const enfants = (c.tous ?? c.un_parmi)!;
        if (!enfants.length) return '…';
        const texte = enfants.map((x) => decrire(x, enfants.length > 1)).join(c.tous ? ' et ' : ' ou ');
        return imbrique && enfants.length > 1 ? `(${texte})` : texte;
      }
      const lib = (v: unknown) => `« ${optionsDe(this.question(c.question)).find((o) => o.valeur === v)?.libelle ?? String(v ?? '…')} »`;
      const op = c.op ?? 'eq';
      if (op === 'repondu') return `${c.question} a une réponse`;
      if (op === 'in' || op === 'not_in') {
        const vals = (c.valeurs ?? []).map(lib);
        const liste = vals.length ? vals.join(op === 'in' ? ' ou ' : ' ni ') : '…';
        const t = `${c.question} ${op === 'in' ? 'est' : "n'est ni"} ${liste}`;
        return imbrique && vals.length > 1 ? `(${t})` : t;
      }
      if (op === 'lte' || op === 'gte') return `${c.question} ${OPERATEURS[op]} ${c.valeur ?? '…'}`;
      return `${c.question} ${op === 'ne' ? "n'est pas" : 'est'} ${lib(c.valeur)}`;
    };
    return `Si ${decrire(r.si, false)}, alors ${decrire(r.alors, false)} — sinon : ${r.niveau === 'bloquante' ? '« Sondé » est refusé' : "l'agent justifie et le sondage part en relecture"}.`;
  }

}
