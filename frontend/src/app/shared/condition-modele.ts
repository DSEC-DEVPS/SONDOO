import { Component, computed, input, model } from '@angular/core';
import { FormsModule } from '@angular/forms';

export interface Champ { cle: string; libelle: string }

export const OPERATEURS_MODELE: Record<string, string> = {
  egal: 'est égal à', different: 'est différent de', dans: 'est l’une de', hors: 'n’est aucune de',
  contient: 'contient', contient_mot: 'contient le mot', commence_par: 'commence par', vide: 'est vide', non_vide: 'est renseigné',
};
const SANS_VALEUR = ['vide', 'non_vide'];
const LISTES = ['dans', 'hors'];

/** Constructeur de condition d'un modèle : une condition, ou plusieurs combinées par « toutes » ou « l'une ». */
@Component({
  selector: 'app-condition-modele',
  imports: [FormsModule],
  template: `
    @if (avancee()) {
      <p class="sub">Condition imbriquée, modifiable dans le mode JSON avancé du modèle.</p>
      <code class="json">{{ json() }}</code>
    } @else {
      @if (elements().length > 1) {
        <div class="row combi">Retenir si
          <select [ngModel]="combinaison()" (ngModelChange)="changerCombinaison($event)" [disabled]="lectureSeule()">
            <option value="tous">toutes les conditions sont vraies</option><option value="un_parmi">l'une des conditions est vraie</option></select></div>
      }
      @for (c of elements(); track $index; let i = $index) {
        <div class="row cond">
          <select [ngModel]="c.champ" (ngModelChange)="maj(i, 'champ', $event)" [disabled]="lectureSeule()">
            <option [ngValue]="undefined" disabled>champ…</option>
            @for (ch of champs(); track ch.cle) { <option [ngValue]="ch.cle">{{ ch.libelle }}</option> }
            @if (c.champ && !connu(c.champ)) { <option [ngValue]="c.champ">{{ c.champ }} (inconnu)</option> }
          </select>
          <select [ngModel]="c.op ?? 'egal'" (ngModelChange)="maj(i, 'op', $event)" [disabled]="lectureSeule()">
            @for (o of operateurs; track o[0]) { <option [value]="o[0]">{{ o[1] }}</option> }
          </select>
          @if (!sansValeur(c)) {
            <select class="mode" [ngModel]="modeValeur(c)" (ngModelChange)="changerMode(i, $event)" [disabled]="lectureSeule()">
              <option value="fixe">valeur fixe</option>
              @for (p of parametres(); track p.cle) { <option [value]="'param:' + p.cle">réglage « {{ p.libelle }} »</option> }
            </select>
            @if (modeValeur(c) === 'fixe') {
              <input [ngModel]="texteValeur(c)" (ngModelChange)="majValeur(i, $event)" [disabled]="lectureSeule()"
                     [placeholder]="estListe(c) ? 'valeurs séparées par des virgules' : 'valeur'" />
            }
          }
          @if (!lectureSeule()) { <button class="ghost danger" (click)="retirer(i)">retirer</button> }
        </div>
      } @empty { <p class="sub">Aucune condition : toujours vrai.</p> }
      @if (!lectureSeule()) { <button class="ghost" (click)="ajouter()">+ ajouter une condition</button> }
      <p class="sub">Comparaisons sans tenir compte des majuscules ni des espaces autour.</p>
    }
  `,
  styles: `
    :host { display: block; }
    .cond { margin-bottom: 6px; }
    .cond select, .cond input { font-size: 13px; padding: 5px 8px; }
    .combi { margin-bottom: 8px; font-weight: 700; font-size: 13px; }
    .json { display: block; white-space: pre-wrap; font-size: 12px; background: var(--surface-2); padding: 8px; }
    .mode { max-width: 220px; }
  `,
})
export class ConditionModele {
  condition = model<any>(null);
  champs = input<Champ[]>([]);
  parametres = input<{ cle: string; libelle: string }[]>([]);
  lectureSeule = input(false);
  operateurs = Object.entries(OPERATEURS_MODELE);

  /** Une condition simple, ou un groupe « tous » / « un_parmi » de conditions simples ; sinon, mode JSON. */
  avancee = computed(() => {
    const c = this.condition();
    if (!c || c.champ) return false;
    const g = c.tous ?? c.un_parmi;
    return !Array.isArray(g) || g.some((x: any) => !x.champ);
  });
  elements = computed<any[]>(() => {
    const c = this.condition();
    if (!c) return [];
    if (c.champ) return [c];
    return c.tous ?? c.un_parmi ?? [];
  });
  combinaison = computed(() => (this.condition()?.un_parmi ? 'un_parmi' : 'tous'));
  json = computed(() => JSON.stringify(this.condition(), null, 1));

  connu(cle: string) {
    return this.champs().some((c) => c.cle === cle);
  }
  sansValeur(c: any) {
    return SANS_VALEUR.includes(c.op);
  }
  estListe(c: any) {
    return LISTES.includes(c.op);
  }
  modeValeur(c: any) {
    return c.valeur && typeof c.valeur === 'object' && !Array.isArray(c.valeur) && c.valeur.param ? `param:${c.valeur.param}` : 'fixe';
  }
  texteValeur(c: any) {
    return Array.isArray(c.valeur) ? c.valeur.join(', ') : c.valeur ?? '';
  }

  private ecrire(elements: any[], combinaison = this.combinaison()) {
    if (!elements.length) this.condition.set(null);
    else if (elements.length === 1) this.condition.set(elements[0]);
    else this.condition.set({ [combinaison]: elements });
  }
  private copie(): any[] {
    return this.elements().map((e) => ({ ...e }));
  }
  maj(i: number, cle: string, v: any) {
    const el = this.copie();
    el[i][cle] = v;
    if (cle === 'op') {
      if (SANS_VALEUR.includes(v)) delete el[i].valeur;
      else if (this.modeValeur(el[i]) === 'fixe') el[i].valeur = LISTES.includes(v) ? [].concat(el[i].valeur ?? []).filter(Boolean) : Array.isArray(el[i].valeur) ? el[i].valeur.join(', ') : el[i].valeur ?? '';
    }
    this.ecrire(el);
  }
  majValeur(i: number, texte: string) {
    const el = this.copie();
    el[i].valeur = this.estListe(el[i]) ? texte.split(',').map((x) => x.trim()).filter(Boolean) : texte;
    this.ecrire(el);
  }
  changerMode(i: number, mode: string) {
    const el = this.copie();
    el[i].valeur = mode === 'fixe' ? (this.estListe(el[i]) ? [] : '') : { param: mode.slice(6) };
    this.ecrire(el);
  }
  changerCombinaison(c: string) {
    this.ecrire(this.copie(), c);
  }
  ajouter() {
    this.ecrire([...this.copie(), { champ: undefined, op: 'egal', valeur: '' }]);
  }
  retirer(i: number) {
    this.ecrire(this.copie().filter((_, j) => j !== i));
  }
}
