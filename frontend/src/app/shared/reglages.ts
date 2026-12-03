import { Component, input, model } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Parametre } from '../core/campagnes';

/** Saisie des réglages d'une campagne : les paramètres viennent de son modèle, l'écran n'en connaît aucun d'avance. */
@Component({
  selector: 'app-reglages',
  imports: [FormsModule],
  template: `
    @for (p of parametres(); track p.cle) {
      <div class="reglage">
        @switch (p.type) {
          @case ('texte') {
            <label class="field">{{ p.libelle }}
              <input [ngModel]="valeur(p) ?? ''" (ngModelChange)="maj(p, $event)" [disabled]="lectureSeule()" /></label>
          }
          @case ('nombre') {
            <label class="field">{{ p.libelle }}
              <input type="number" class="num" [ngModel]="valeur(p)" (ngModelChange)="maj(p, $event === '' || $event === null ? null : +$event)" [disabled]="lectureSeule()" /></label>
          }
          @case ('booleen') {
            <label class="chk"><input type="checkbox" [ngModel]="!!valeur(p)" (ngModelChange)="maj(p, $event)" [disabled]="lectureSeule()" /> {{ p.libelle }}</label>
          }
          @case ('liste') {
            <label class="field">{{ p.libelle }} <span class="aide">une valeur par ligne</span>
              <textarea rows="3" [ngModel]="(valeur(p) ?? []).join('\\n')" (ngModelChange)="majListe(p, $event)" [disabled]="lectureSeule()"></textarea></label>
          }
          @case ('renommages') {
            <div class="field"><span>{{ p.libelle }}</span>
              <table class="renommages">
                @for (r of paires(p); track $index) {
                  <tr><td><input [ngModel]="r[0]" (ngModelChange)="majPaire(p, $index, 0, $event)" [disabled]="lectureSeule()" placeholder="valeur reçue" /></td>
                    <td>→</td><td><input [ngModel]="r[1]" (ngModelChange)="majPaire(p, $index, 1, $event)" [disabled]="lectureSeule()" placeholder="devient" /></td>
                    <td>@if (!lectureSeule()) { <button class="ghost danger" (click)="retirerPaire(p, $index)">retirer</button> }</td></tr>
                }
              </table>
              @if (!lectureSeule()) { <button class="ghost" (click)="ajouterPaire(p)">+ ajouter un renommage</button> }
            </div>
          }
        }
        @if (defautDifferent(p)) { <span class="sub defaut">Valeur du modèle : {{ afficher(p.defaut) }} @if (!lectureSeule()) { · <button class="ghost" (click)="maj(p, copie(p.defaut))">rétablir</button> }</span> }
      </div>
    } @empty { <p class="sub">Le modèle de cette campagne n'a pas de réglage propre.</p> }
  `,
  styles: `
    :host { display: flex; flex-direction: column; gap: 14px; }
    .reglage { display: flex; flex-direction: column; gap: 4px; }
    .field textarea { font-size: 14px; font-weight: 400; min-width: 320px; }
    .field input:not(.num) { min-width: 320px; }
    .aide { font-weight: 400; color: var(--muted); }
    .renommages { width: auto; }
    .renommages td { border: none; padding: 2px 4px; }
    .defaut { font-size: 12px; }
    .chk { display: flex; align-items: center; gap: 8px; font-weight: 700; font-size: 13px; }
  `,
})
export class Reglages {
  parametres = input<Parametre[]>([]);
  valeurs = model<Record<string, any>>({});
  lectureSeule = input(false);

  valeur(p: Parametre) {
    return this.valeurs()[p.cle];
  }
  maj(p: Parametre, v: any) {
    this.valeurs.set({ ...this.valeurs(), [p.cle]: v });
  }
  majListe(p: Parametre, texte: string) {
    this.maj(p, texte.split(/\r?\n/).map((x) => x.trim()).filter(Boolean));
  }
  paires(p: Parametre): [string, string][] {
    return Object.entries(this.valeur(p) ?? {}) as [string, string][];
  }
  private ecrirePaires(p: Parametre, paires: [string, string][]) {
    this.maj(p, Object.fromEntries(paires));
  }
  majPaire(p: Parametre, i: number, k: 0 | 1, v: string) {
    const paires = this.paires(p);
    paires[i] = k === 0 ? [v, paires[i][1]] : [paires[i][0], v];
    this.ecrirePaires(p, paires);
  }
  ajouterPaire(p: Parametre) {
    this.ecrirePaires(p, [...this.paires(p), ['', '']]);
  }
  retirerPaire(p: Parametre, i: number) {
    this.ecrirePaires(p, this.paires(p).filter((_, j) => j !== i));
  }
  defautDifferent(p: Parametre) {
    return JSON.stringify(this.valeur(p) ?? null) !== JSON.stringify(p.defaut ?? null) && p.defaut !== undefined;
  }
  afficher(v: any): string {
    if (Array.isArray(v)) return v.length ? v.join(', ') : '(aucune)';
    if (v && typeof v === 'object') return Object.entries(v).map(([a, b]) => `${a} → ${b}`).join(', ') || '(aucun)';
    return v === '' || v === null || v === undefined ? '(vide)' : String(v);
  }
  copie(v: any) {
    return v === undefined ? null : JSON.parse(JSON.stringify(v));
  }
}
