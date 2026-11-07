import { DatePipe, DecimalPipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { messageErreur } from '../../core/auth';

@Component({
  selector: 'app-exclusions',
  imports: [DatePipe, DecimalPipe, FormsModule],
  template: `
    <div class="page">
      <div class="page-head"><div><h1>Numéros PERMANENT et DEJA SONDE</h1>
        <p class="sub">Les numéros PERMANENT sont exclus de toutes les campagnes. Seul l'administrateur peut en retirer un, avec un motif.</p></div></div>
      @if (message()) { <div class="alert ok">{{ message() }}</div> }
      @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }

      <div class="grid-2">
        <div class="card">
          <h2>Reprise des fichiers DEJA SONDE existants</h2>
          <p class="sub">Fichier Excel ou CSV avec une colonne de numéros et, si possible, une colonne de date. Les numéros sont normalisés.</p>
          <div class="row">
            <select [(ngModel)]="campagneId">@for (c of campagnes(); track c.id) { <option [ngValue]="c.id">{{ c.nom }}</option> }</select>
            <label class="btn">Choisir le fichier<input type="file" hidden accept=".xlsx,.xls,.csv" (change)="importerDejaSonde($event)" /></label>
          </div>
          <div class="row" style="margin-top:12px">
            <input placeholder="Chercher un numéro" [(ngModel)]="numeroDs" /><button (click)="chercherDs()">Chercher</button>
            @if (ds()) { <span class="sub">{{ ds().total | number }} numéros actifs pour cette campagne</span> }
          </div>
          @for (l of ds()?.lignes ?? []; track $index) {
            <div class="sub">{{ l.numero }} · inscrit le {{ l.date | date: 'dd/MM/yyyy' }} @if (l.retire) { (retiré) } @if (l.repris) { (reprise) }</div>
          }
        </div>
        <div class="card">
          <h2>Ajouter un numéro PERMANENT</h2>
          <div class="row">
            <input placeholder="Numéro" [(ngModel)]="nouveau" />
            <input placeholder="Motif" [(ngModel)]="motif" />
            <button class="primary" [disabled]="!nouveau || !motif" (click)="ajouter()">Ajouter</button>
          </div>
          <div class="row" style="margin-top:12px">
            <label class="btn">Importer la liste PERMANENT existante<input type="file" hidden accept=".xlsx,.xls,.csv" (change)="importerPermanents($event)" /></label>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="tabs">
          <button [class.active]="statut() === 'propose'" (click)="filtrer('propose')">Faux numéros proposés</button>
          <button [class.active]="statut() === 'actif'" (click)="filtrer('actif')">PERMANENT actifs</button>
          <button [class.active]="statut() === 'retire'" (click)="filtrer('retire')">Retirés</button>
        </div>
        <table>
          <tr><th>Numéro</th><th>Motif</th><th>Date</th><th></th></tr>
          @for (p of permanents(); track p.id) {
            <tr><td class="mono">{{ p.numero }}</td><td>{{ p.motif }} @if (p.motif_retrait) { <span class="sub">— retiré : {{ p.motif_retrait }}</span> }</td>
              <td>{{ p.date | date: 'dd/MM/yyyy' }}</td>
              <td class="row">
                @if (p.statut === 'propose') { <button class="primary" (click)="valider(p)">Passer en PERMANENT</button> }
                @if (p.statut !== 'retire') { <button class="danger" (click)="retirer(p)">Retirer</button> }
              </td></tr>
          } @empty { <tr><td colspan="4" class="empty">Aucun numéro.</td></tr> }
        </table>
      </div>
    </div>
  `,
})
export class Exclusions {
  private http = inject(HttpClient);
  campagnes = signal<any[]>([]);
  permanents = signal<any[]>([]);
  statut = signal('propose');
  ds = signal<any>(null);
  message = signal('');
  erreur = signal('');
  campagneId: number | null = null;
  numeroDs = '';
  nouveau = '';
  motif = '';

  constructor() {
    this.http.get<any[]>('/api/campagnes').subscribe((c) => {
      this.campagnes.set(c);
      this.campagneId = c[0]?.id;
    });
    this.filtrer('propose');
  }

  private ok(m: string) {
    this.erreur.set('');
    this.message.set(m);
  }
  private ko(e: unknown) {
    this.message.set('');
    this.erreur.set(messageErreur(e));
  }

  filtrer(s: string) {
    this.statut.set(s);
    this.http.get<any[]>('/api/admin/permanents', { params: { statut: s } }).subscribe((p) => this.permanents.set(p));
  }
  async ajouter() {
    try {
      await firstValueFrom(this.http.post('/api/admin/permanents', { numero: this.nouveau, motif: this.motif }));
      this.ok(`${this.nouveau} ajouté aux numéros PERMANENT.`);
      this.nouveau = this.motif = '';
      this.filtrer('actif');
    } catch (e) { this.ko(e); }
  }
  async valider(p: any) {
    await firstValueFrom(this.http.post(`/api/admin/permanents/${p.id}/valider`, {}));
    this.filtrer(this.statut());
  }
  async retirer(p: any) {
    const motif = prompt(`Motif du retrait de ${p.numero} :`);
    if (!motif) return;
    try {
      await firstValueFrom(this.http.post(`/api/admin/permanents/${p.id}/retirer`, { motif }));
      this.filtrer(this.statut());
    } catch (e) { this.ko(e); }
  }
  private async envoyer(url: string, ev: Event, extra?: Record<string, string>) {
    const input = ev.target as HTMLInputElement;
    const f = input.files?.[0];
    input.value = '';
    if (!f) return;
    const fd = new FormData();
    fd.append('fichier', f);
    for (const [k, v] of Object.entries(extra ?? {})) fd.append(k, v);
    try {
      const r = await firstValueFrom(this.http.post<any>(url, fd));
      this.ok(`${f.name} : ${r.ajoutes} numéros ajoutés, ${r.rejetes} rejetés (format).`);
    } catch (e) { this.ko(e); }
  }
  importerDejaSonde(ev: Event) {
    this.envoyer('/api/admin/deja-sonde/import', ev, { campagne_id: String(this.campagneId) }).then(() => this.chercherDs());
  }
  importerPermanents(ev: Event) {
    this.envoyer('/api/admin/permanents/import', ev).then(() => this.filtrer('actif'));
  }
  chercherDs() {
    const params: any = { campagne_id: this.campagneId };
    if (this.numeroDs) params.numero = this.numeroDs;
    this.http.get('/api/admin/deja-sonde', { params }).subscribe((d) => this.ds.set(d));
  }
}
