import { HttpClient } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { Auth, messageErreur } from '../../core/auth';
import { LIBELLES_TYPES } from '../../shared/moteur';

@Component({
  selector: 'app-referentiels',
  imports: [FormsModule],
  template: `
    <div class="page">
      <div class="page-head"><div><h1>Référentiels des questionnaires</h1>
        <p class="sub">Échelles et listes de réponses réutilisables, bibliothèque de questions. Modifier un référentiel ne change pas les questionnaires déjà publiés.</p></div></div>
      <div class="tabs">
        <button [class.active]="onglet() === 'echelles'" (click)="onglet.set('echelles')">Échelles ({{ echelles().length }})</button>
        <button [class.active]="onglet() === 'listes'" (click)="onglet.set('listes')">Listes longues ({{ listes().length }})</button>
        <button [class.active]="onglet() === 'bibliotheque'" (click)="onglet.set('bibliotheque')">Bibliothèque de questions ({{ bibliotheque().length }})</button>
      </div>
      @if (message()) { <div class="alert ok">{{ message() }}</div> }
      @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }

      @switch (onglet()) {
        @case ('echelles') {
          <div class="grid-2">
            <div class="card">
              <div class="row"><h2 style="margin:0">Échelles</h2><span class="spacer"></span>
                @if (pilote()) { <button (click)="nouvelleEchelle()">Nouvelle échelle</button> }</div>
              <table style="margin-top:8px">
                @for (e of echelles(); track e.id) {
                  <tr [class.sel]="echelle()?.id === e.id" (click)="echelle.set(clone(e))" style="cursor:pointer"><td><strong>{{ e.nom }}</strong></td>
                    <td class="sub">{{ libelles(e.valeurs) }}</td></tr>
                }
              </table>
            </div>
            @if (echelle(); as e) {
              <div class="card">
                <label class="field">Nom <input [(ngModel)]="e.nom" [disabled]="!pilote()" /></label>
                <table style="margin-top:12px">
                  <tr><th>Libellé</th><th>Bambara</th><th class="n">Rang (5 = favorable)</th><th></th></tr>
                  @for (v of e.valeurs; track $index) {
                    <tr><td><input [(ngModel)]="v.libelle" (ngModelChange)="v.valeur = $event" [disabled]="!pilote()" /></td>
                      <td><input [(ngModel)]="v.libelle_bm" [disabled]="!pilote()" /></td>
                      <td class="n"><input type="number" min="1" max="5" class="num" [(ngModel)]="v.rang" [disabled]="!pilote()" /></td>
                      <td>@if (pilote()) { <button class="ghost danger" (click)="e.valeurs.splice($index, 1)">✕</button> }</td></tr>
                  }
                </table>
                @if (pilote()) {
                  <div class="row" style="margin-top:8px">
                    <button class="ghost" (click)="e.valeurs.push({ valeur: '', libelle: '', libelle_bm: '', rang: 1 })">+ Valeur</button>
                    <span class="spacer"></span>
                    @if (e.id) { <button class="danger" (click)="supprimer('echelles', e)">Supprimer</button> }
                    <button class="primary" (click)="enregistrer('echelles', e)">Enregistrer</button>
                  </div>
                }
                <p class="sub" style="margin-top:8px">Le rang rend les échelles comparables entre campagnes : le CSAT compte les rangs 4 et 5.</p>
              </div>
            }
          </div>
        }
        @case ('listes') {
          <div class="grid-2">
            <div class="card">
              <div class="row"><h2 style="margin:0">Listes longues</h2><span class="spacer"></span>
                @if (pilote()) { <button (click)="nouvelleListe()">Nouvelle liste</button> }</div>
              <table style="margin-top:8px">
                @for (l of listes(); track l.id) {
                  <tr [class.sel]="liste()?.id === l.id" (click)="ouvrirListe(l.id)" style="cursor:pointer"><td><strong>{{ l.nom }}</strong></td>
                    <td class="n">{{ l.nombre }} valeurs</td><td>@if (l.avec_autre) { <span class="badge">+ Autre</span> }</td></tr>
                }
              </table>
            </div>
            @if (liste(); as l) {
              <div class="card">
                <label class="field">Nom <input [(ngModel)]="l.nom" [disabled]="!pilote()" /></label>
                <label class="chk"><input type="checkbox" [(ngModel)]="l.avec_autre" [disabled]="!pilote()" /> Proposer « Autre » à préciser</label>
                <label class="field" style="margin-top:12px">Valeurs, une par ligne ({{ nbLignes() }}) — collez directement une colonne copiée depuis Excel
                  <textarea rows="18" [ngModel]="texteListe()" (ngModelChange)="texteListe.set($event)" [disabled]="!pilote()"></textarea></label>
                @if (doublons().length) { <div class="alert warn">En double : {{ doublons().join(', ') }}</div> }
                @if (pilote()) {
                  <div class="row" style="margin-top:8px"><span class="spacer"></span>
                    @if (l.id) { <button class="danger" (click)="supprimer('listes', l)">Supprimer</button> }
                    <button class="primary" [disabled]="doublons().length > 0" (click)="enregistrerListe(l)">Enregistrer</button></div>
                }
                <p class="sub" style="margin-top:8px">Une question déjà construite garde ses réponses : rechargez la liste depuis l'éditeur du questionnaire pour prendre en compte la nouvelle version.</p>
              </div>
            }
          </div>
        }
        @case ('bibliotheque') {
          <div class="card">
            <p class="sub">Questions réutilisables d'une campagne à l'autre : ajoutez-les depuis l'éditeur (« Ajouter à la bibliothèque ») et insérez-les dans n'importe quel questionnaire.</p>
            <table>
              <tr><th>Question</th><th>Type</th><th>Indicateur</th><th></th></tr>
              @for (b of bibliotheque(); track b.id) {
                <tr><td><strong>{{ b.libelle }}</strong><div class="sub">{{ b.definition.texte?.fr }}</div></td><td>{{ type(b.definition.type) }}</td>
                  <td>{{ b.definition.indicateur ?? '' }}</td>
                  <td>@if (pilote()) { <button class="ghost danger" (click)="retirer(b)">Retirer</button> }</td></tr>
              } @empty { <tr><td colspan="4" class="empty">La bibliothèque est vide.</td></tr> }
            </table>
          </div>
        }
      }
    </div>
  `,
  styles: `
    tr.sel td { background: var(--accent-soft); }
    td input:not(.num) { width: 100%; }
    textarea { width: 100%; font-size: 13px; }
    .chk { display: flex; gap: 6px; align-items: center; margin-top: 10px; }
  `,
})
export class Referentiels {
  private auth = inject(Auth);
  private http = inject(HttpClient);
  onglet = signal<'echelles' | 'listes' | 'bibliotheque'>('echelles');
  echelles = signal<any[]>([]);
  listes = signal<any[]>([]);
  bibliotheque = signal<any[]>([]);
  echelle = signal<any>(null);
  liste = signal<any>(null);
  texteListe = signal('');
  message = signal('');
  erreur = signal('');
  pilote = computed(() => this.auth.a('gestionnaire', 'responsable'));
  private valeursListe = computed(() => this.texteListe().split(/\r?\n/).map((l) => l.split('\t')[0].trim()).filter(Boolean));
  nbLignes = computed(() => this.valeursListe().length);
  doublons = computed(() => {
    const vus = new Set<string>();
    const d = new Set<string>();
    for (const v of this.valeursListe()) (vus.has(v.toLowerCase()) ? d : vus).add(v.toLowerCase());
    return [...d];
  });

  constructor() {
    this.charger();
  }

  charger() {
    this.http.get<any[]>('/api/referentiels/echelles').subscribe((e) => this.echelles.set(e));
    this.http.get<any[]>('/api/referentiels/listes').subscribe((l) => this.listes.set(l));
    this.http.get<any[]>('/api/referentiels/bibliotheque').subscribe((b) => this.bibliotheque.set(b));
  }
  clone(x: any) {
    return structuredClone(x);
  }
  libelles(v: any[]) {
    return v.map((x) => x.libelle).join(' · ');
  }
  type(t: string) {
    return (LIBELLES_TYPES as any)[t] ?? t;
  }
  private ok(m: string) {
    this.erreur.set('');
    this.message.set(m);
    setTimeout(() => this.message.set(''), 3000);
  }
  private ko(e: unknown) {
    this.message.set('');
    this.erreur.set(messageErreur(e));
  }

  nouvelleEchelle() {
    this.echelle.set({ nom: '', valeurs: [5, 4, 3, 2, 1].map((rang) => ({ valeur: '', libelle: '', libelle_bm: '', rang })) });
  }
  nouvelleListe() {
    this.liste.set({ nom: '', avec_autre: true });
    this.texteListe.set('');
  }
  async ouvrirListe(id: number) {
    const l = await firstValueFrom(this.http.get<any>(`/api/referentiels/listes/${id}`));
    this.liste.set(l);
    this.texteListe.set(l.valeurs.map((v: any) => v.libelle).join('\n'));
  }

  async enregistrer(type: 'echelles' | 'listes', corps: any) {
    try {
      const r = await firstValueFrom(corps.id
        ? this.http.put<any>(`/api/referentiels/${type}/${corps.id}`, corps)
        : this.http.post<any>(`/api/referentiels/${type}`, corps));
      if (type === 'echelles') this.echelle.set(this.clone(r));
      else this.liste.set(r);
      this.ok('Enregistré.');
      this.charger();
    } catch (e) { this.ko(e); }
  }
  enregistrerListe(l: any) {
    this.enregistrer('listes', { id: l.id, nom: l.nom, avec_autre: l.avec_autre,
      valeurs: this.valeursListe().map((v) => ({ valeur: v, libelle: v })) });
  }
  async supprimer(type: 'echelles' | 'listes', x: any) {
    if (!confirm(`Supprimer « ${x.nom} » ? Les questionnaires qui l'utilisent gardent leurs réponses.`)) return;
    try {
      await firstValueFrom(this.http.delete(`/api/referentiels/${type}/${x.id}`));
      this.echelle.set(null);
      this.liste.set(null);
      this.charger();
    } catch (e) { this.ko(e); }
  }
  async retirer(b: any) {
    await firstValueFrom(this.http.delete(`/api/referentiels/bibliotheque/${b.id}`));
    this.charger();
  }
}
