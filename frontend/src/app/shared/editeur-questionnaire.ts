import { HttpClient } from '@angular/common/http';
import { SlicePipe } from '@angular/common';
import { Component, computed, inject, input, model, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import {
  AUTRE, AVEC_OPTIONS, Condition, Definition, INDICATEURS, LIBELLES_TYPES, OPTIONS_NPS, OPTIONS_OUI_NON, Option, Question,
  Texte, TypeQuestion, VARIABLES, toutesQuestions,
} from './moteur';

type Script = 'accroche' | 'consentement' | 'cloture';
interface Position { s: number; q: number }

const OPERATEURS: Record<string, string> = {
  in: 'est l’une de', not_in: 'n’est aucune de', eq: 'est égale à', repondu: 'a reçu une réponse',
  lte: 'est inférieure ou égale à', gte: 'est supérieure ou égale à',
};

/** Toutes les conditions simples : affichage des questions et règles de cohérence. */
function conditionsSimples(d: Definition): Condition[] {
  const res: Condition[] = [];
  const parcourir = (c?: Condition) => {
    if (!c) return;
    if (c.tous || c.un_parmi) (c.tous ?? c.un_parmi)!.forEach(parcourir);
    else res.push(c);
  };
  toutesQuestions(d).forEach((q) => parcourir(q.condition));
  (d.regles ?? []).forEach((r) => { parcourir(r.si); parcourir(r.alors); });
  return res;
}

/** B-01 : construction d'un questionnaire sans développement. */
@Component({
  selector: 'app-editeur-questionnaire',
  imports: [FormsModule, SlicePipe],
  template: `
    @let d = definition();
    <details class="bloc" open>
      <summary>Scripts lus par l'agent</summary>
      <p class="sub">Variables remplies depuis l'entrée : @for (v of variables(); track v) { <code>{{ '{' + v + '}' }}</code> }</p>
      @for (s of scripts; track s[0]) {
        <div class="script">
          <div class="lbl">{{ s[1] }}</div>
          <textarea rows="2" placeholder="Texte en français" [ngModel]="d[s[0]]?.fr ?? ''" (ngModelChange)="majScript(s[0], 'fr', $event)" [disabled]="lectureSeule()"></textarea>
          <textarea rows="2" class="bm" placeholder="Version en bambara" [ngModel]="d[s[0]]?.bm ?? ''" (ngModelChange)="majScript(s[0], 'bm', $event)" [disabled]="lectureSeule()"></textarea>
        </div>
      }
      <p class="sub">Une réponse négative au consentement classe l'entrée en « Refus ».</p>
    </details>

    @for (sec of d.sections; track $index; let si = $index) {
      <div class="section">
        <div class="row tete">
          <input class="titre" [ngModel]="sec.titre" (ngModelChange)="renommerSection(si, $event)" [disabled]="lectureSeule()" />
          <span class="spacer"></span>
          @if (!lectureSeule()) {
            <button class="ghost" [disabled]="si === 0" (click)="deplacerSection(si, -1)" title="Monter">↑</button>
            <button class="ghost" [disabled]="si === d.sections.length - 1" (click)="deplacerSection(si, 1)" title="Descendre">↓</button>
            <button class="ghost danger" (click)="supprimerSection(si)">Supprimer la section</button>
          }
        </div>
        @for (q of sec.questions; track q.code; let qi = $index) {
          <div class="ligne" [class.ouverte]="estOuverte(si, qi)" (click)="ouvrir(si, qi)">
            <span class="code">{{ q.code }}</span>
            <span class="txt">{{ q.texte.fr || '(sans texte)' }}</span>
            <span class="badge">{{ libellesTypes[q.type] }}</span>
            @if (q.obligatoire) { <span class="badge warn">obligatoire</span> }
            @if (q.indicateur) { <span class="badge info">{{ q.indicateur }}</span> }
            @if (q.condition) { <span class="badge" [title]="resume(q.condition)">si {{ resume(q.condition) }}</span> }
            @if (!q.texte.bm) { <span class="badge" title="Texte en bambara à saisir">bm ?</span> }
          </div>
          @if (estOuverte(si, qi)) {
            <div class="edition">
              <div class="row">
                <label class="field">Code <input class="court" [ngModel]="q.code" (change)="renommer(si, qi, $any($event.target).value)" [disabled]="lectureSeule()" /></label>
                <label class="field">Type
                  <select [ngModel]="q.type" (ngModelChange)="changerType(si, qi, $event)" [disabled]="lectureSeule()">
                    @for (t of types; track t[0]) { <option [value]="t[0]">{{ t[1] }}</option> }
                  </select></label>
                <label class="field">Indicateur
                  <select [ngModel]="q.indicateur ?? ''" (ngModelChange)="majQ(si, qi, 'indicateur', $event || undefined)" [disabled]="lectureSeule()">
                    <option value="">—</option>@for (i of indicateurs; track i) {
                      <option [value]="i" [disabled]="!!porteur(i, q.code)">{{ i }}@if (porteur(i, q.code); as p) { · déjà sur {{ p }} }</option> }
                  </select></label>
                <label class="chk"><input type="checkbox" [ngModel]="!!q.obligatoire" (ngModelChange)="majQ(si, qi, 'obligatoire', $event)" [disabled]="lectureSeule()" /> Obligatoire</label>
                @if (q.type !== 'texte') { <span class="sub" title="Proposé à l'agent sur toutes les questions sauf le texte libre">Commentaire facultatif toujours proposé</span> }
              </div>
              <label class="field">Texte en français <textarea rows="2" [ngModel]="q.texte.fr" (ngModelChange)="majTexte(si, qi, 'fr', $event)" [disabled]="lectureSeule()"></textarea></label>
              <label class="field">Version en bambara <textarea rows="2" [ngModel]="q.texte.bm ?? ''" (ngModelChange)="majTexte(si, qi, 'bm', $event)" [disabled]="lectureSeule()"></textarea></label>

              @if (avecOptions(q.type)) {
                <div class="options">
                  <div class="row">
                    <strong>Réponses</strong>
                    @if (q.type === 'liste') {
                      <select [disabled]="lectureSeule()" (change)="chargerListe(si, qi, $any($event.target).value); $any($event.target).value = ''">
                        <option value="">Charger une liste du référentiel…</option>
                        @for (l of listes(); track l.id) { <option [value]="l.id">{{ l.nom }} ({{ l.nombre }})</option> }
                      </select>
                    } @else {
                      <select [disabled]="lectureSeule()" (change)="appliquerEchelle(si, qi, $any($event.target).value); $any($event.target).value = ''">
                        <option value="">Appliquer une échelle du référentiel…</option>
                        @for (e of echelles(); track e.id) { <option [value]="e.id">{{ e.nom }}</option> }
                      </select>
                    }
                    @if (q.type !== 'echelle') {
                      <label class="chk"><input type="checkbox" [ngModel]="!!q.avec_autre" (ngModelChange)="majQ(si, qi, 'avec_autre', $event || undefined)" [disabled]="lectureSeule()" /> Choix « Autre » à préciser</label>
                    }
                  </div>
                  <table>
                    <tr><th>Libellé affiché</th><th>Valeur enregistrée</th><th>Bambara</th>@if (q.type === 'echelle') { <th class="n">Rang</th> }<th title="Commentaire demandé à l'agent quand cette réponse est choisie">Commentaire</th><th></th></tr>
                    @for (o of (q.options ?? []).slice(0, limite(q)); track $index; let oi = $index) {
                      <tr>
                        <td><input [ngModel]="o.libelle" (ngModelChange)="majOption(si, qi, oi, 'libelle', $event)" [disabled]="lectureSeule()" /></td>
                        <td><input class="court" [ngModel]="o.valeur" (change)="majOption(si, qi, oi, 'valeur', $any($event.target).value)" [disabled]="lectureSeule()" /></td>
                        <td><input [ngModel]="o.libelle_bm ?? ''" (ngModelChange)="majOption(si, qi, oi, 'libelle_bm', $event)" [disabled]="lectureSeule()" /></td>
                        @if (q.type === 'echelle') { <td class="n"><input type="number" min="1" max="5" class="num" [ngModel]="o.rang" (ngModelChange)="majOption(si, qi, oi, 'rang', +$event)" [disabled]="lectureSeule()" /></td> }
                        <td><select [ngModel]="o.commentaire ?? ''" (ngModelChange)="majCommentaireOption(si, qi, oi, $event)" [disabled]="lectureSeule()">
                          <option value="">—</option><option value="facultatif">Facultatif</option><option value="demande">Demandé</option><option value="obligatoire">Obligatoire</option>
                        </select></td>
                        <td>@if (!lectureSeule()) { <button class="ghost danger" (click)="supprimerOption(si, qi, oi)">✕</button> }</td>
                      </tr>
                      @if (o.commentaire) {
                        <tr class="invite">
                          <td colspan="3"><input [placeholder]="'Invite affichée à l’agent pour « ' + o.libelle + ' »'" [ngModel]="o.invite?.fr ?? ''" (ngModelChange)="majInvite(si, qi, oi, 'fr', $event)" [disabled]="lectureSeule()" /></td>
                          <td [attr.colspan]="q.type === 'echelle' ? 3 : 2"><input class="bm" placeholder="Invite en bambara" [ngModel]="o.invite?.bm ?? ''" (ngModelChange)="majInvite(si, qi, oi, 'bm', $event)" [disabled]="lectureSeule()" /></td>
                        </tr>
                      }
                    }
                  </table>
                  @if ((q.options?.length ?? 0) > limite(q)) {
                    <button class="ghost" (click)="toutAfficher.set(q.code)">Afficher les {{ q.options!.length }} réponses</button>
                  }
                  @if (!lectureSeule()) { <button class="ghost" (click)="ajouterOption(si, qi)">+ Ajouter une réponse</button> }
                  @if (q.type === 'echelle') { <p class="sub">Le rang (5 = le plus favorable) sert au calcul du CSAT : part des rangs 4 et 5.</p> }
                </div>
              }

              <div class="cond">
                <label class="chk"><input type="checkbox" [checked]="!!q.condition" (change)="basculerCondition(si, qi)" [disabled]="lectureSeule() || precedentes(si, qi).length === 0" />
                  Afficher cette question seulement si…</label>
                @if (q.condition && !q.condition.question) { <span class="sub">Condition combinée : modifiable en mode JSON.</span> }
                @if (q.condition?.question) {
                  <div class="row">
                    <select [ngModel]="q.condition!.question" (ngModelChange)="majCondition(si, qi, { question: $event, op: 'repondu' })" [disabled]="lectureSeule()">
                      @for (p of precedentes(si, qi); track p.code) { <option [value]="p.code">{{ p.code }} · {{ p.texte.fr | slice: 0 : 50 }}</option> }
                    </select>
                    <select [ngModel]="q.condition!.op" (ngModelChange)="majCondition(si, qi, { op: $event })" [disabled]="lectureSeule()">
                      @for (o of operateursPour(q.condition!.question!); track o) { <option [value]="o">{{ operateurs[o] }}</option> }
                    </select>
                    @switch (q.condition!.op) {
                      @case ('eq') {
                        <select [ngModel]="q.condition!.valeur" (ngModelChange)="majCondition(si, qi, { valeur: $event })" [disabled]="lectureSeule()">
                          @for (o of optionsDe(q.condition!.question!); track o.valeur) { <option [value]="o.valeur">{{ o.libelle }}</option> }
                        </select>
                      }
                      @case ('lte') { <input type="number" class="num" [ngModel]="q.condition!.valeur" (ngModelChange)="majCondition(si, qi, { valeur: $event })" [disabled]="lectureSeule()" /> }
                      @case ('gte') { <input type="number" class="num" [ngModel]="q.condition!.valeur" (ngModelChange)="majCondition(si, qi, { valeur: $event })" [disabled]="lectureSeule()" /> }
                      @case ('repondu') {}
                      @default {
                        @for (o of optionsDe(q.condition!.question!); track o.valeur) {
                          <label class="chk"><input type="checkbox" [checked]="(q.condition!.valeurs ?? []).includes(o.valeur)" (change)="basculerValeur(si, qi, o.valeur)" [disabled]="lectureSeule()" /> {{ o.libelle }}</label>
                        }
                      }
                    }
                  </div>
                }
              </div>

              @if (!lectureSeule()) {
                <div class="row actions">
                  <button (click)="deplacerQuestion(si, qi, -1)" [disabled]="si === 0 && qi === 0">↑ Monter</button>
                  <button (click)="deplacerQuestion(si, qi, 1)" [disabled]="si === d.sections.length - 1 && qi === sec.questions.length - 1">↓ Descendre</button>
                  @if (d.sections.length > 1) {
                    <select (change)="changerSection(si, qi, +$any($event.target).value)">
                      <option value="-1">Déplacer vers la section…</option>
                      @for (s2 of d.sections; track $index) { @if ($index !== si) { <option [value]="$index">{{ s2.titre }}</option> } }
                    </select>
                  }
                  <button (click)="dupliquerQuestion(si, qi)">Dupliquer</button>
                  <button (click)="versBibliotheque(q)">Ajouter à la bibliothèque</button>
                  <span class="spacer"></span>
                  <button class="danger" (click)="supprimerQuestion(si, qi)">Supprimer</button>
                </div>
              }
              @if (dependantes(q.code).length) { <p class="sub">Questions qui dépendent de celle-ci : {{ dependantes(q.code).join(', ') }}.</p> }
            </div>
          }
        } @empty { <p class="sub vide">Aucune question dans cette section.</p> }
        @if (!lectureSeule()) {
          <div class="row ajout">
            <button (click)="ajouterQuestion(si)">+ Nouvelle question</button>
            <select (change)="depuisBibliotheque(si, +$any($event.target).value); $any($event.target).value = ''">
              <option value="">+ Depuis la bibliothèque…</option>
              @for (b of bibliotheque(); track b.id) { <option [value]="b.id">{{ b.libelle }}</option> }
            </select>
          </div>
        }
      </div>
    }
    @if (!lectureSeule()) { <button (click)="ajouterSection()">+ Nouvelle section</button> }
    @if (message()) { <div class="alert ok" style="margin-top:8px">{{ message() }}</div> }
  `,
  styles: `
    .bloc { border: 1px solid var(--border); border-radius: 6px; padding: 10px 12px; margin-bottom: 12px; }
    .bloc summary { cursor: pointer; font-weight: 600; }
    code { background: var(--surface-2); border: 1px solid var(--border); border-radius: 4px; padding: 0 4px; margin-right: 4px; font-size: 12px; }
    .script { margin-top: 10px; }
    .lbl { font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); }
    textarea { width: 100%; margin-top: 4px; }
    textarea.bm, input.bm { font-style: italic; }
    .section { border: 1px solid var(--border); border-radius: 6px; margin-bottom: 12px; background: var(--surface); }
    .tete { padding: 8px 10px; background: var(--surface-2); border-bottom: 1px solid var(--border); border-radius: 6px 6px 0 0; }
    .titre { font-weight: 600; min-width: 260px; }
    .ligne { display: flex; gap: 8px; align-items: center; padding: 8px 10px; border-bottom: 1px solid var(--border); cursor: pointer; flex-wrap: wrap; }
    .ligne:hover { background: var(--surface-2); }
    .ligne.ouverte { background: var(--accent-soft); }
    .code { font-weight: 600; min-width: 36px; color: var(--muted); }
    .txt { flex: 1; min-width: 200px; }
    .edition { padding: 12px 14px; border-bottom: 1px solid var(--border); background: var(--surface-2); display: flex; flex-direction: column; gap: 10px; }
    .chk { display: flex; gap: 6px; align-items: center; font-size: 13px; }
    .court { width: 110px; }
    .options table input:not(.num):not(.court) { width: 100%; }
    tr.invite td { padding-top: 0; }
    .options select { max-width: 130px; }
    .cond { border-top: 1px dashed var(--border); padding-top: 8px; }
    .actions { border-top: 1px dashed var(--border); padding-top: 8px; }
    .ajout { padding: 8px 10px; }
    .vide { padding: 8px 10px; margin: 0; }
  `,
})
export class EditeurQuestionnaire {
  private http = inject(HttpClient);
  definition = model.required<Definition>();
  lectureSeule = input(false);
  erreur = output<string>();

  scripts: [Script, string][] = [['accroche', 'Accroche'], ['consentement', 'Question de consentement'], ['cloture', 'Clôture']];
  /** Données gardées sur l'entrée par le modèle de la campagne, plus le nom de l'agent. */
  variables = input<string[]>(VARIABLES);
  indicateurs = INDICATEURS;
  libellesTypes = LIBELLES_TYPES;
  types = Object.entries(LIBELLES_TYPES);
  operateurs = OPERATEURS;
  ouverte = signal<Position | null>(null);
  toutAfficher = signal<string | null>(null);
  message = signal('');
  echelles = signal<{ id: number; nom: string; valeurs: Option[] }[]>([]);
  listes = signal<{ id: number; nom: string; nombre: number; avec_autre: boolean }[]>([]);
  bibliotheque = signal<{ id: number; libelle: string; definition: Question }[]>([]);
  private questions = computed(() => toutesQuestions(this.definition()));

  constructor() {
    this.http.get<any[]>('/api/referentiels/echelles').subscribe((e) => this.echelles.set(e));
    this.http.get<any[]>('/api/referentiels/listes').subscribe((l) => this.listes.set(l));
    this.chargerBibliotheque();
  }

  private chargerBibliotheque() {
    this.http.get<any[]>('/api/referentiels/bibliotheque').subscribe((b) => this.bibliotheque.set(b));
  }

  modifier(fn: (d: Definition) => void) {
    const copie: Definition = structuredClone(this.definition());
    copie.sections ??= [];
    fn(copie);
    this.definition.set(copie);
  }

  private q(d: Definition, p: Position) {
    return d.sections[p.s].questions[p.q];
  }

  estOuverte(s: number, q: number) {
    const o = this.ouverte();
    return !!o && o.s === s && o.q === q;
  }
  ouvrir(s: number, q: number) {
    this.ouverte.set(this.estOuverte(s, q) ? null : { s, q });
  }
  avecOptions(t: TypeQuestion) {
    return AVEC_OPTIONS.includes(t);
  }
  limite(q: Question) {
    return q.type === 'liste' && this.toutAfficher() !== q.code ? 12 : 1000;
  }

  majScript(cle: Script, langue: keyof Texte, v: string) {
    this.modifier((d) => (d[cle] = { ...(d[cle] ?? { fr: '' }), [langue]: v }));
  }
  majQ(s: number, i: number, champ: keyof Question, v: unknown) {
    this.modifier((d) => {
      const q: any = d.sections[s].questions[i];
      if (v === undefined || v === false) delete q[champ];
      else q[champ] = v;
      if (champ === 'obligatoire') q.obligatoire = !!v;
      if (champ === 'commentaire') q.commentaire = !!v;
    });
  }
  majTexte(s: number, i: number, langue: keyof Texte, v: string) {
    this.modifier((d) => (d.sections[s].questions[i].texte = { ...d.sections[s].questions[i].texte, [langue]: v }));
  }

  private nouveauCode(d: Definition) {
    const n = Math.max(0, ...toutesQuestions(d).map((q) => parseInt(q.code.replace(/\D/g, ''), 10) || 0));
    let code = `Q${n + 1}`;
    while (toutesQuestions(d).some((q) => q.code === code)) code += 'b';
    return code;
  }

  renommerSection(s: number, titre: string) {
    this.modifier((d) => (d.sections[s].titre = titre));
  }
  ajouterSection() {
    this.modifier((d) => d.sections.push({ titre: `Section ${d.sections.length + 1}`, questions: [] }));
  }
  supprimerSection(s: number) {
    const sec = this.definition().sections[s];
    if (sec.questions.length && !confirm(`Supprimer la section « ${sec.titre} » et ses ${sec.questions.length} questions ?`)) return;
    this.modifier((d) => d.sections.splice(s, 1));
    this.ouverte.set(null);
  }
  deplacerSection(s: number, sens: number) {
    this.modifier((d) => d.sections.splice(s + sens, 0, d.sections.splice(s, 1)[0]));
    this.ouverte.set(null);
  }

  ajouterQuestion(s: number) {
    this.modifier((d) => d.sections[s].questions.push({ code: this.nouveauCode(d), type: 'echelle', texte: { fr: '', bm: '' },
      obligatoire: true, options: structuredClone(this.echelles().find((e) => e.nom === 'Satisfaction')?.valeurs ?? []) }));
    this.ouverte.set({ s, q: this.definition().sections[s].questions.length - 1 });
  }
  depuisBibliotheque(s: number, id: number) {
    const b = this.bibliotheque().find((x) => x.id === id);
    if (!b) return;
    this.modifier((d) => {
      const q = structuredClone(b.definition);
      if (toutesQuestions(d).some((x) => x.code === q.code)) q.code = this.nouveauCode(d);
      if (q.indicateur && toutesQuestions(d).some((x) => x.indicateur === q.indicateur)) delete q.indicateur; // déjà porté
      d.sections[s].questions.push(q);
    });
    this.ouverte.set({ s, q: this.definition().sections[s].questions.length - 1 });
  }
  dupliquerQuestion(s: number, i: number) {
    this.modifier((d) => {
      const q = structuredClone(d.sections[s].questions[i]);
      q.code = this.nouveauCode(d);
      delete q.indicateur; // l'indicateur reste sur l'original : une seule question par indicateur
      d.sections[s].questions.splice(i + 1, 0, q);
    });
    this.ouverte.set({ s, q: i + 1 });
  }
  supprimerQuestion(s: number, i: number) {
    const q = this.definition().sections[s].questions[i];
    const dep = this.dependantes(q.code);
    const regles = (this.definition().regles ?? []).filter((r) => [...this.refs(r.si), ...this.refs(r.alors)].includes(q.code)).map((r) => r.code);
    if (!confirm(`Supprimer ${q.code} ?` + (dep.length ? `\nLes conditions de ${dep.join(', ')} seront retirées.` : '')
      + (regles.length ? `\nLes règles de cohérence ${regles.join(', ')} seront supprimées.` : ''))) return;
    this.modifier((d) => {
      d.sections[s].questions.splice(i, 1);
      for (const x of toutesQuestions(d)) if (this.refs(x.condition).includes(q.code)) delete x.condition;
      if (d.regles) d.regles = d.regles.filter((r) => !regles.includes(r.code));
      if (!d.regles?.length) delete d.regles;
    });
    this.ouverte.set(null);
  }

  /** Déplace en gardant les conditions valables : une question ne peut dépendre que d'une question placée avant elle. */
  deplacerQuestion(s: number, i: number, sens: number) {
    const d0 = this.definition();
    let cible: Position;
    if (sens < 0) cible = i > 0 ? { s, q: i - 1 } : { s: s - 1, q: d0.sections[s - 1].questions.length };
    else cible = i < d0.sections[s].questions.length - 1 ? { s, q: i + 1 } : { s: s + 1, q: 0 };
    this.deplacer({ s, q: i }, cible);
  }
  changerSection(s: number, i: number, cible: number) {
    if (cible < 0) return;
    this.deplacer({ s, q: i }, { s: cible, q: this.definition().sections[cible].questions.length });
  }
  private deplacer(de: Position, vers: Position) {
    const avant = this.definition();
    this.modifier((d) => {
      const [q] = d.sections[de.s].questions.splice(de.q, 1);
      d.sections[vers.s].questions.splice(vers.q, 0, q);
    });
    const probleme = this.conditionsInvalides();
    if (probleme.length) {
      this.definition.set(avant);
      alert(`Déplacement impossible : ${probleme.join(' ; ')}.`);
      return;
    }
    this.ouverte.set(vers);
  }
  /** Une seule question par indicateur : code de l'autre question qui porte déjà cet indicateur. */
  porteur(indicateur: string, code: string): string | null {
    return toutesQuestions(this.definition()).find((x) => x.indicateur === indicateur && x.code !== code)?.code ?? null;
  }
  private conditionsInvalides() {
    const vues: string[] = [];
    const erreurs: string[] = [];
    for (const q of toutesQuestions(this.definition())) {
      for (const r of this.refs(q.condition)) if (!vues.includes(r)) erreurs.push(`${q.code} dépend de ${r}, qui doit rester avant`);
      vues.push(q.code);
    }
    return erreurs;
  }

  renommer(s: number, i: number, code: string) {
    code = code.trim();
    const ancien = this.definition().sections[s].questions[i].code;
    if (!code || code === ancien) return;
    if (this.questions().some((q) => q.code === code)) {
      alert(`Le code ${code} existe déjà.`);
      this.modifier(() => {});
      return;
    }
    this.modifier((d) => {
      d.sections[s].questions[i].code = code;
      const renommer = (c?: Condition) => {
        if (!c) return;
        if (c.question === ancien) c.question = code;
        c.tous?.forEach(renommer);
        c.un_parmi?.forEach(renommer);
      };
      toutesQuestions(d).forEach((q) => renommer(q.condition));
      (d.regles ?? []).forEach((r) => { renommer(r.si); renommer(r.alors); });
    });
  }

  changerType(s: number, i: number, type: TypeQuestion) {
    this.modifier((d) => {
      const q = d.sections[s].questions[i];
      q.type = type;
      if (!AVEC_OPTIONS.includes(type)) delete q.options;
      else if (type === 'oui_non' && !q.options?.length) q.options = structuredClone(OPTIONS_OUI_NON);
      else q.options ??= [];
      if (type === 'echelle') delete q.avec_autre;
      if (type === 'nps') q.indicateur ??= 'NPS';
    });
  }

  appliquerEchelle(s: number, i: number, id: string) {
    const e = this.echelles().find((x) => x.id === +id);
    if (e) this.modifier((d) => (d.sections[s].questions[i].options = structuredClone(e.valeurs)));
  }
  async chargerListe(s: number, i: number, id: string) {
    if (!id) return;
    const l = await firstValueFrom(this.http.get<any>(`/api/referentiels/listes/${id}`));
    this.modifier((d) => {
      const q = d.sections[s].questions[i];
      q.options = l.valeurs.map((v: Option) => ({ valeur: v.valeur, libelle: v.libelle }));
      if (l.avec_autre) q.avec_autre = true;
    });
  }
  majOption(s: number, i: number, oi: number, champ: keyof Option, v: any) {
    this.modifier((d) => {
      const o: any = d.sections[s].questions[i].options![oi];
      const ancienne = o.valeur;
      o[champ] = v;
      // Une valeur qui change doit suivre dans les conditions qui la citent
      if (champ === 'valeur') {
        for (const c of conditionsSimples(d)) {
          if (c.question !== d.sections[s].questions[i].code) continue;
          if (c.valeur === ancienne) c.valeur = v;
          if (c.valeurs) c.valeurs = c.valeurs.map((x) => (x === ancienne ? v : x));
        }
      }
    });
  }
  majCommentaireOption(s: number, i: number, oi: number, niveau: string) {
    this.modifier((d) => {
      const o = d.sections[s].questions[i].options![oi];
      if (niveau) {
        o.commentaire = niveau as Option['commentaire'];
        o.invite ??= { fr: '', bm: '' };
      } else {
        delete o.commentaire;
        delete o.invite;
      }
    });
  }
  majInvite(s: number, i: number, oi: number, langue: keyof Texte, v: string) {
    this.modifier((d) => {
      const o = d.sections[s].questions[i].options![oi];
      o.invite = { fr: '', ...o.invite, [langue]: v };
    });
  }
  ajouterOption(s: number, i: number) {
    this.modifier((d) => {
      const q = d.sections[s].questions[i];
      const n = (q.options ?? []).length + 1;
      (q.options ??= []).push({ valeur: `Réponse ${n}`, libelle: `Réponse ${n}`, ...(q.type === 'echelle' ? { rang: 1 } : {}) });
    });
  }
  supprimerOption(s: number, i: number, oi: number) {
    this.modifier((d) => d.sections[s].questions[i].options!.splice(oi, 1));
  }

  // --- Conditions --------------------------------------------------------------

  precedentes(s: number, i: number): Question[] {
    const d = this.definition();
    const res: Question[] = [];
    for (let a = 0; a <= s; a++) {
      const qs = d.sections[a].questions;
      for (let b = 0; b < (a === s ? i : qs.length); b++) res.push(qs[b]);
    }
    return res;
  }
  private refs(c?: Condition): string[] {
    if (!c) return [];
    return [...(c.question ? [c.question] : []), ...(c.tous ?? []).flatMap((x) => this.refs(x)), ...(c.un_parmi ?? []).flatMap((x) => this.refs(x))];
  }
  dependantes(code: string) {
    return this.questions().filter((q) => this.refs(q.condition).includes(code)).map((q) => q.code);
  }
  private source(code: string) {
    return this.questions().find((q) => q.code === code);
  }
  optionsDe(code: string): Option[] {
    const q = this.source(code);
    if (!q) return [];
    const base = q.type === 'nps' ? OPTIONS_NPS : q.type === 'oui_non' && !q.options?.length ? OPTIONS_OUI_NON : q.options ?? [];
    return q.avec_autre ? [...base, { valeur: AUTRE, libelle: 'Autre' }] : base;
  }
  operateursPour(code: string) {
    const q = this.source(code);
    if (!q) return ['repondu'];
    if (q.type === 'nps') return ['lte', 'gte', 'in', 'repondu'];
    if (q.type === 'texte' || q.type === 'date') return ['repondu'];
    return ['in', 'not_in', 'eq', 'repondu'];
  }
  basculerCondition(s: number, i: number) {
    const prec = this.precedentes(s, i);
    this.modifier((d) => {
      const q = d.sections[s].questions[i];
      if (q.condition) delete q.condition;
      else q.condition = { question: prec[prec.length - 1].code, op: 'repondu' };
    });
  }
  majCondition(s: number, i: number, champs: Partial<Condition>) {
    this.modifier((d) => {
      const q = d.sections[s].questions[i];
      const c: Condition = { ...q.condition, ...champs };
      if (champs.question) c.op = this.operateursPour(champs.question)[0] as Condition['op'];
      if (champs.question || champs.op) {
        delete c.valeur;
        delete c.valeurs;
        if (c.op === 'in' || c.op === 'not_in') c.valeurs = [];
        if (c.op === 'eq') c.valeur = this.optionsDe(c.question!)[0]?.valeur;
        if (c.op === 'lte' || c.op === 'gte') c.valeur = 6;
      }
      q.condition = c;
    });
  }
  basculerValeur(s: number, i: number, v: string) {
    this.modifier((d) => {
      const c = d.sections[s].questions[i].condition!;
      const vals = (c.valeurs ?? []) as string[];
      c.valeurs = vals.includes(v) ? vals.filter((x) => x !== v) : [...vals, v];
    });
  }
  resume(c: Condition): string {
    if (!c.question) return 'condition combinée';
    const libelle = (v: unknown) => this.optionsDe(c.question!).find((o) => o.valeur === v)?.libelle ?? String(v);
    switch (c.op) {
      case 'repondu': return `${c.question} répondue`;
      case 'eq': return `${c.question} = ${libelle(c.valeur)}`;
      case 'lte': return `${c.question} ≤ ${c.valeur}`;
      case 'gte': return `${c.question} ≥ ${c.valeur}`;
      case 'not_in': return `${c.question} ∉ ${(c.valeurs ?? []).map(libelle).join(', ')}`;
      default: return `${c.question} ∈ ${(c.valeurs ?? []).map(libelle).join(', ')}`;
    }
  }

  async versBibliotheque(q: Question) {
    try {
      await firstValueFrom(this.http.post('/api/referentiels/bibliotheque', { libelle: q.texte.fr, definition: q }));
      this.chargerBibliotheque();
      this.message.set(`${q.code} ajoutée à la bibliothèque (sans sa condition).`);
      setTimeout(() => this.message.set(''), 3000);
    } catch (e: any) {
      this.erreur.emit(e?.error?.detail ?? 'Ajout à la bibliothèque impossible.');
    }
  }
}
