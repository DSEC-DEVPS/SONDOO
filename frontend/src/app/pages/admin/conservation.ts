import { DatePipe, DecimalPipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { messageErreur } from '../../core/auth';
import { telecharger } from '../../shared/telechargement';

/** Section 3.3 : export Excel à la demande, puis libération de l'outil si on le souhaite. */
@Component({
  selector: 'app-conservation',
  imports: [DatePipe, DecimalPipe, FormsModule],
  template: `
    <div class="page">
      <div class="page-head"><div><h1>Conservation des données</h1>
        <p class="sub">Les données anciennes s'exportent en Excel et se téléchargent ici. Rien n'est déposé dans le dossier partagé, et rien n'est exporté automatiquement.</p></div></div>
      @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }
      @if (message()) { <div class="alert ok">{{ message() }}</div> }

      <div class="card">
        <h2>Nouvel export</h2>
        <div class="row">
          <div class="field"><span>Campagnes</span>
            <div class="row">@for (c of campagnes(); track c.id) {
              <label class="chk"><input type="checkbox" [checked]="choisies.has(c.id)" (change)="basculer(c.id)" /> {{ c.nom }}</label> }</div>
          </div>
        </div>
        <div class="row" style="margin-top:12px">
          <label class="field">Du <input type="date" [(ngModel)]="debut" (ngModelChange)="apercu()" /></label>
          <label class="field">au <input type="date" [(ngModel)]="fin" (ngModelChange)="apercu()" /></label>
        </div>
        @if (resume(); as r) {
          <p class="sub" style="margin-top:12px">{{ r.lancements }} lancements et {{ r.entrees | number }} entrées sur la période.
            @if (!r.sources_supprimables) { Les sources ne seront pas supprimées : elles servent aussi aux campagnes non cochées. }</p>
          @if (r.lancements_ouverts.length) { <div class="alert warn">Lancements encore ouverts : #{{ r.lancements_ouverts.join(', #') }}. Clôturez-les ou annulez-les avant de libérer l'outil.</div> }
        }
        <div class="modes">
          <label class="mode" [class.choisi]="mode === 'exporter'"><input type="radio" name="mode" value="exporter" [(ngModel)]="mode" />
            <strong>Exporter seulement</strong><span class="sub">Les fichiers sont produits ; les données restent dans SONDOO.</span></label>
          <label class="mode" [class.choisi]="mode === 'exporter_liberer'"><input type="radio" name="mode" value="exporter_liberer" [(ngModel)]="mode" />
            <strong>Exporter puis libérer l'outil</strong><span class="sub">Les fichiers sont produits, puis les données exportées sont supprimées, seulement si le nombre de lignes exportées est égal au nombre de lignes en base.</span></label>
        </div>
        <p class="sub">Restent toujours : les DEJA SONDE plus récents que le délai d'exclusion le plus long, les numéros PERMANENT et les indicateurs mensuels.</p>
        @if (mode === 'exporter_liberer') {
          <div class="alert warn">Après la suppression, le Reporting ne pourra plus recalculer ces mois en détail (agents, axes, verbatims, COPC) : seuls les indicateurs mensuels resteront.
            Avant de libérer, faites <strong>Reporting › Tout le tableau de bord</strong> sur chaque mois concerné (raccourci « Mois ») et conservez les classeurs.
            L'archive produite ici reste téléchargeable pendant le délai fixé dans Paramètres (30 jours par défaut).</div>
        }
        <button class="primary" [class.danger]="mode === 'exporter_liberer'" [disabled]="!choisies.size || enCours()" (click)="lancer()">
          {{ enCours() ? 'Export en cours…' : mode === 'exporter' ? 'Exporter' : 'Exporter puis supprimer' }}</button>
      </div>

      <div class="card">
        <h2>Historique des exports</h2>
        <div class="table-wrap"><table>
          <tr><th>Date</th><th>Campagnes</th><th>Période</th><th>Mode</th><th class="n">Lignes</th><th>Contrôle</th><th>Fichier</th></tr>
          @for (x of historique(); track x.id) {
            <tr><td>{{ x.cree_le | date: 'dd/MM/yyyy HH:mm' }}</td><td>{{ x.details.campagnes?.join(', ') }}</td>
              <td>{{ x.details.debut | date: 'dd/MM/yyyy' }} – {{ x.details.fin | date: 'dd/MM/yyyy' }}</td>
              <td>{{ x.details.mode === 'exporter' ? 'Export seul' : (x.details.supprime ? 'Exporté et supprimé' : 'Suppression annulée') }}</td>
              <td class="n">{{ x.details.lignes | number }}</td>
              <td>@if (x.details.controle === 'ok') { <span class="badge ok">conforme</span> } @else { <span class="badge danger">écart</span> }</td>
              <td>@if (x.disponible) { <button (click)="telecharger(x)">Télécharger</button> <span class="sub">jusqu'au {{ x.expire_le | date: 'dd/MM' }}</span> }
                @else { <span class="sub">expiré</span> }</td></tr>
          } @empty { <tr><td colspan="7" class="empty">Aucun export.</td></tr> }
        </table></div>
      </div>
    </div>
  `,
  styles: `
    .chk { display: flex; gap: 6px; align-items: center; color: var(--text); font-size: 14px; }
    .modes { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin: 14px 0 8px; }
    .mode { border: 1px solid var(--border); border-radius: 6px; padding: 10px 12px; display: flex; flex-direction: column; gap: 4px; cursor: pointer; }
    .mode.choisi { border-color: var(--accent); background: var(--accent-soft); }
    .mode input { align-self: flex-start; }
    button.primary.danger { background: var(--danger); border-color: var(--danger); color: #fff; }
  `,
})
export class Conservation {
  private http = inject(HttpClient);
  campagnes = signal<any[]>([]);
  historique = signal<any[]>([]);
  resume = signal<any>(null);
  erreur = signal('');
  message = signal('');
  enCours = signal(false);
  choisies = new Set<number>();
  debut = `${new Date().getFullYear() - 1}-01-01`;
  fin = `${new Date().getFullYear() - 1}-12-31`;
  mode = 'exporter';

  constructor() {
    this.http.get<any[]>('/api/campagnes').subscribe((c) => {
      this.campagnes.set(c);
      c.forEach((x) => this.choisies.add(x.id));
      this.apercu();
    });
    this.chargerHistorique();
  }

  chargerHistorique() {
    this.http.get<any[]>('/api/conservation/historique').subscribe((h) => this.historique.set(h));
  }
  basculer(id: number) {
    this.choisies.has(id) ? this.choisies.delete(id) : this.choisies.add(id);
    this.apercu();
  }
  apercu() {
    if (!this.choisies.size || !this.debut || !this.fin) return this.resume.set(null);
    this.http.get('/api/conservation/apercu', { params: { debut: this.debut, fin: this.fin, campagnes: [...this.choisies] } })
      .subscribe({ next: (r) => this.resume.set(r), error: () => this.resume.set(null) });
  }
  async lancer() {
    if (this.mode === 'exporter_liberer' && !confirm(`Exporter puis SUPPRIMER de SONDOO les données du ${this.debut} au ${this.fin} ?\n\nLa suppression n'a lieu que si l'export est complet. Elle est définitive : seul le fichier Excel la conservera.`)) return;
    this.enCours.set(true);
    this.erreur.set('');
    try {
      const f = await firstValueFrom(this.http.post<any>('/api/conservation/exporter', { campagnes: [...this.choisies], debut: this.debut, fin: this.fin, mode: this.mode }));
      this.message.set(f.details.controle !== 'ok' ? "Export produit, mais le nombre de lignes ne correspond pas : rien n'a été supprimé et l'administrateur est alerté."
        : f.details.supprime ? `Export produit (${f.details.lignes} lignes) et données supprimées de SONDOO.` : `Export produit (${f.details.lignes} lignes).`);
      await telecharger(this.http, `/api/reporting/fichiers/${f.id}`);
      this.chargerHistorique();
      this.apercu();
    } catch (e) {
      this.erreur.set(messageErreur(e));
    } finally {
      this.enCours.set(false);
    }
  }
  telecharger(x: any) {
    telecharger(this.http, `/api/reporting/fichiers/${x.id}`).catch((e) => this.erreur.set(messageErreur(e)));
  }
}
