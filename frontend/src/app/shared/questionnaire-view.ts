import { Component, computed, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { AUTRE, Definition, OPTIONS_NPS, OPTIONS_OUI_NON, Option, Question, Reponses, Violation, commentairesChoix, questionsVisibles, remplir } from './moteur';

export interface Changement {
  code: string; valeur: unknown; commentaire?: string | null; precision?: string | null;
  commentaires_choix?: Record<string, string>;
}

/** B-12 : liste longue (environ 140 motifs) avec recherche pendant la saisie. */
@Component({
  selector: 'app-liste-recherche',
  imports: [FormsModule],
  template: `
    @if (selection(); as s) {
      <div class="row"><span class="badge info choisi">{{ s }}</span>
        @if (!lectureSeule()) { <button type="button" class="ghost" (click)="choisir.emit(null)">Changer</button> }</div>
    } @else {
      <input class="recherche" placeholder="Tapez quelques lettres pour chercher…" [ngModel]="filtre()" (ngModelChange)="filtre.set($event)" [disabled]="lectureSeule()" />
      <div class="choix">
        @for (o of trouvees(); track o.valeur) {
          <button type="button" (click)="choisir.emit(o.valeur)" [disabled]="lectureSeule()">{{ o.libelle }}</button>
        } @empty { <span class="sub">{{ avecAutre() ? 'Aucun résultat : choisissez « Autre ».' : 'Aucun résultat.' }}</span> }
        @if (reste() > 0) { <span class="sub">… et {{ reste() }} autres, affinez la recherche</span> }
      </div>
    }
  `,
  styles: `
    .recherche { width: 100%; }
    .choix { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; max-height: 150px; overflow-y: auto; }
    .choix button { padding: 5px 10px; font-size: 13px; border-width: 1px; border-color: var(--border-fort); font-weight: 400; }
    .choix button:hover:not(:disabled) { background: var(--orange-pale); color: #000; border-color: #000; }
    .choisi { font-size: 13px; padding: 5px 10px; background: var(--orange); color: #000; }
  `,
})
export class ListeRecherche {
  options = input.required<Option[]>();
  valeur = input<unknown>(null);
  avecAutre = input(false);
  lectureSeule = input(false);
  choisir = output<string | null>();
  filtre = signal('');
  private sansAccent = (t: string) => t.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
  private correspondantes = computed(() => {
    // Chaque mot tapé doit apparaître dans le libellé, dans n'importe quel ordre
    const mots = this.sansAccent(this.filtre()).split(/\s+/).filter(Boolean);
    return mots.length ? this.options().filter((o) => mots.every((m) => this.sansAccent(o.libelle).includes(m))) : this.options();
  });
  trouvees = computed(() => this.correspondantes().slice(0, 30));
  reste = computed(() => this.correspondantes().length - this.trouvees().length);
  selection = computed(() => {
    const v = this.valeur();
    if (v === null || v === undefined || v === '' || v === AUTRE) return null;
    return this.options().find((o) => o.valeur === v)?.libelle ?? String(v);
  });
}

/** Affichage d'un questionnaire, commun à la prévisualisation (B-06) et au poste agent (D-02). */
@Component({
  selector: 'app-questionnaire',
  imports: [FormsModule, ListeRecherche],
  template: `
    @if (definition(); as d) {
      @if (d.accroche?.fr) {
        <div class="script">
          <div class="lbl">Accroche</div>
          <p>{{ texte(d.accroche!.fr) }}</p>
          @if (d.accroche!.bm) { <p class="bm">{{ texte(d.accroche!.bm) }}</p> }
        </div>
      }
      @if (d.consentement?.fr) {
        <div class="q consent">
          <div class="qt">{{ d.consentement!.fr }}</div>
          @if (d.consentement!.bm) { <div class="bm">{{ d.consentement!.bm }}</div> }
          <div class="opts">
            <button type="button" [class.sel]="consentement() === true" [disabled]="lectureSeule()" (click)="consentir.emit(true)">Oui, il accepte</button>
            <button type="button" class="danger" [disabled]="lectureSeule()" (click)="consentir.emit(false)">Non, il refuse d'être sondé</button>
          </div>
        </div>
      }
      @if (consentement() !== false) {
        @for (s of d.sections; track $index) {
          @if (visiblesDe(s.questions).length) {
            <h3 class="section">{{ s.titre }}</h3>
            @for (q of visiblesDe(s.questions); track q.code) {
              <div class="q" [id]="'q-' + q.code" [class.manque]="manque().includes(q.code)"
                [class.incoh-bloq]="niveauIncoherence(q.code) === 'bloquante'" [class.incoh-avert]="niveauIncoherence(q.code) === 'avertissement'">
                <div class="qt">
                  <span class="code">{{ q.code }}</span> {{ texte(q.texte.fr) }}
                  @if (q.obligatoire) { <span class="req" title="Obligatoire">*</span> }
                </div>
                @if (q.texte.bm) { <div class="bm">{{ texte(q.texte.bm) }}</div> }
                @switch (q.type) {
                  @case ('texte') {
                    <textarea rows="2" [ngModel]="val(q)" (ngModelChange)="maj(q, $event)" [disabled]="lectureSeule()"></textarea>
                  }
                  @case ('date') {
                    <input type="date" [ngModel]="val(q)" (ngModelChange)="maj(q, $event)" [disabled]="lectureSeule()" />
                  }
                  @case ('liste') {
                    <app-liste-recherche [options]="q.options ?? []" [valeur]="val(q)" [avecAutre]="!!q.avec_autre"
                      [lectureSeule]="lectureSeule()" (choisir)="maj(q, $event)" />
                    @if (q.avec_autre && val(q) !== autre) {
                      <div class="opts" style="margin-top:6px"><button type="button" [disabled]="lectureSeule()" (click)="maj(q, autre)">Autre…</button></div>
                    }
                  }
                  @case ('choix_multiple') {
                    <div class="opts">
                      @for (o of q.options; track o.valeur) {
                        <label class="chk"><input type="checkbox" [checked]="multi(q).includes(o.valeur)" [disabled]="lectureSeule()"
                          (change)="basculer(q, o.valeur)" /> {{ o.libelle }}</label>
                      }
                      @if (q.avec_autre) {
                        <label class="chk"><input type="checkbox" [checked]="multi(q).includes(autre)" [disabled]="lectureSeule()" (change)="basculer(q, autre)" /> Autre</label>
                      }
                    </div>
                  }
                  @default {
                    <div class="opts" [class.nps]="q.type === 'nps'">
                      @for (o of options(q); track o.valeur) {
                        <button type="button" [class.sel]="val(q) === o.valeur" [disabled]="lectureSeule()" (click)="maj(q, o.valeur)"
                          [title]="o.libelle_bm ?? ''">{{ o.libelle }}</button>
                      }
                      @if (q.avec_autre) {
                        <button type="button" [class.sel]="val(q) === autre" [disabled]="lectureSeule()" (click)="maj(q, autre)">Autre…</button>
                      }
                    </div>
                  }
                }
                @if (estAutre(q)) {
                  <input class="com precision" placeholder="Précisez « Autre » (obligatoire)" [ngModel]="reponses()[q.code]?.precision ?? ''"
                    (ngModelChange)="majPrecision(q, $event)" [disabled]="lectureSeule()" />
                }
                @for (c of choix(q); track c.option.valeur) {
                  <div class="com-choix" [class]="c.option.commentaire">
                    <div class="invite">
                      <span class="niv">{{ niveaux[c.option.commentaire!] }}</span>
                      « {{ c.option.libelle }} » : {{ c.option.invite?.fr || 'Commentez cette réponse' }}
                      @if (c.option.invite?.bm) { <span class="bm"> · {{ c.option.invite!.bm }}</span> }
                    </div>
                    <textarea rows="2" [ngModel]="c.texte" (ngModelChange)="majChoix(q, c.option.valeur, $event)" [disabled]="lectureSeule()"
                      [placeholder]="c.option.commentaire === 'obligatoire' ? 'Commentaire obligatoire pour « Sondé »' : 'Commentaire'"></textarea>
                  </div>
                }
                @if (q.type !== 'texte') {
                  <input class="com" placeholder="Commentaire sur la question (facultatif)" [ngModel]="reponses()[q.code]?.commentaire ?? ''"
                    (ngModelChange)="majCommentaire(q, $event)" [disabled]="lectureSeule()" />
                }
                @for (v of incoherencesApres(q.code); track v.code) {
                  <div class="incoh" [class]="v.niveau">
                    <div><strong>{{ v.niveau === 'bloquante' ? 'Réponses incohérentes' : 'Réponses à vérifier' }}</strong>
                      <span class="qs">({{ v.questions.join(', ') }})</span></div>
                    <div>{{ v.message.fr }}</div>
                    @if (v.message.bm) { <div class="bm">{{ v.message.bm }}</div> }
                    @if (v.niveau === 'bloquante') {
                      <div class="sub">Corrigez l'une des réponses avant « Sondé ».</div>
                    } @else {
                      <textarea rows="2" placeholder="Si le client confirme, justifiez (gardé avec le sondage, qui partira en relecture)"
                        [ngModel]="justifications()[v.code] ?? ''" (ngModelChange)="justifier.emit({ regle: v.code, texte: $event })"
                        [disabled]="lectureSeule()"></textarea>
                    }
                  </div>
                }
              </div>
            }
          }
        }
        @if (d.cloture?.fr) {
          <div class="script">
            <div class="lbl">Clôture</div>
            <p>{{ texte(d.cloture!.fr) }}</p>
            @if (d.cloture!.bm) { <p class="bm">{{ texte(d.cloture!.bm) }}</p> }
          </div>
        }
      }
    }
  `,
  styles: `
    .script { background: var(--surface-2); border-left: 4px solid var(--orange); padding: 12px 14px; margin-bottom: 16px; }
    .lbl { font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); margin-bottom: 4px; }
    .bm { color: var(--muted); font-style: italic; font-size: 13px; margin-top: 2px; }
    .section { margin: 18px 0 8px; color: var(--muted); font-size: 12px; text-transform: uppercase; letter-spacing: .04em; }
    .q { padding: 10px 0 14px; border-bottom: 1px solid var(--border); }
    .q.manque .qt { color: var(--danger); }
    .qt { font-weight: 500; margin-bottom: 8px; }
    .code { display: inline-block; min-width: 28px; color: var(--muted); font-size: 12px; }
    .req { color: var(--danger); }
    .opts { display: flex; flex-wrap: wrap; gap: 6px; }
    .opts button { padding: 7px 14px; border-width: 1px; border-color: var(--border-fort); font-weight: 400; }
    .opts button:hover:not(:disabled) { background: var(--orange-pale); color: #000; border-color: #000; }
    .opts.nps button { min-width: 38px; padding: 6px 0; }
    .opts button.sel, .opts button.sel:hover:not(:disabled) { background: var(--orange); border-color: var(--orange); color: #000; font-weight: 700; }
    .chk { display: flex; gap: 6px; align-items: center; margin-right: 12px; }
    textarea, .com { width: 100%; }
    .com { margin-top: 8px; font-size: 13px; }
    .precision { border-color: #000; }
    .com-choix { margin-top: 10px; padding: 8px 10px; background: var(--surface-2); border-left: 3px solid var(--border-fort); }
    .com-choix.obligatoire { border-left-color: #000; }
    .com-choix.demande { border-left-color: var(--orange); }
    .com-choix .invite { font-size: 13px; margin-bottom: 6px; }
    .niv { font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); margin-right: 6px; }
    .com-choix.obligatoire .niv { color: #000; font-weight: 700; }
    .q.incoh-bloq { border-left: 3px solid var(--danger); padding-left: 10px; }
    .q.incoh-avert { border-left: 3px solid var(--orange); padding-left: 10px; }
    .incoh { margin-top: 10px; padding: 10px 12px; font-size: 13px; display: grid; gap: 4px; }
    .incoh.bloquante { background: #fdecea; border: 1px solid var(--danger); }
    .incoh.avertissement { background: var(--orange-pale); border: 1px solid var(--orange); }
    .incoh .qs { color: var(--muted); font-size: 12px; margin-left: 6px; }
    .incoh textarea { margin-top: 4px; font-size: 13px; }
  `,
})
export class QuestionnaireView {
  definition = input.required<Definition>();
  donnees = input<Record<string, unknown>>({});
  reponses = input<Reponses>({});
  manque = input<string[]>([]);
  lectureSeule = input(false);
  consentement = input<boolean | null>(null);
  changement = output<Changement>();
  consentir = output<boolean>();
  /** Règles de cohérence non respectées, et justifications saisies pour les avertissements. */
  incoherences = input<Violation[]>([]);
  justifications = input<Partial<Record<string, string>>>({});
  justifier = output<{ regle: string; texte: string }>();
  autre = AUTRE;
  niveaux: Record<string, string> = { facultatif: 'Facultatif', demande: 'Demandé', obligatoire: 'Obligatoire' };

  /** Chaque incohérence s'affiche sous la dernière question qu'elle cite. */
  private incoherencesParQuestion = computed(() => {
    const ordre = questionsVisibles(this.definition(), this.reponses()).map((q) => q.code);
    const m = new Map<string, Violation[]>();
    for (const v of this.incoherences()) {
      const derniere = [...v.questions].sort((a, b) => ordre.indexOf(a) - ordre.indexOf(b)).at(-1)!;
      m.set(derniere, [...(m.get(derniere) ?? []), v]);
    }
    return m;
  });
  incoherencesApres(code: string) {
    return this.incoherencesParQuestion().get(code) ?? [];
  }
  niveauIncoherence(code: string) {
    const vs = this.incoherences().filter((v) => v.questions.includes(code));
    return vs.some((v) => v.niveau === 'bloquante') ? 'bloquante' : vs.length ? 'avertissement' : null;
  }
  choix(q: Question) {
    return commentairesChoix(q, this.reponses()[q.code]);
  }
  majChoix(q: Question, valeur: string, texte: string) {
    this.emettre(q, { commentaires_choix: { ...(this.reponses()[q.code]?.commentaires_choix ?? {}), [valeur]: texte } });
  }

  private visibles = computed(() => new Set(questionsVisibles(this.definition(), this.reponses()).map((q) => q.code)));

  visiblesDe(qs: Question[]) {
    return qs.filter((q) => this.visibles().has(q.code));
  }
  texte(t: string) {
    return remplir(t, this.donnees());
  }
  options(q: Question) {
    if (q.type === 'nps') return OPTIONS_NPS;
    if (q.type === 'oui_non' && !q.options?.length) return OPTIONS_OUI_NON;
    return q.options ?? [];
  }
  val(q: Question) {
    return this.reponses()[q.code]?.valeur ?? null;
  }
  multi(q: Question): string[] {
    const v = this.val(q);
    return Array.isArray(v) ? (v as string[]) : [];
  }
  estAutre(q: Question) {
    const v = this.val(q);
    return v === AUTRE || (Array.isArray(v) && v.includes(AUTRE));
  }
  private emettre(q: Question, champs: Partial<Changement>) {
    const r = this.reponses()[q.code];
    this.changement.emit({ code: q.code, valeur: r?.valeur ?? null, commentaire: r?.commentaire ?? null,
      precision: r?.precision ?? null, commentaires_choix: r?.commentaires_choix ?? {}, ...champs });
  }
  maj(q: Question, valeur: unknown) {
    const garde = valeur === AUTRE || (Array.isArray(valeur) && valeur.includes(AUTRE));
    this.emettre(q, { valeur, ...(garde ? {} : { precision: null }) });
  }
  majCommentaire(q: Question, commentaire: string) {
    this.emettre(q, { commentaire });
  }
  majPrecision(q: Question, precision: string) {
    this.emettre(q, { precision });
  }
  basculer(q: Question, v: string) {
    const actuel = this.multi(q);
    this.maj(q, actuel.includes(v) ? actuel.filter((x) => x !== v) : [...actuel, v]);
  }
}
