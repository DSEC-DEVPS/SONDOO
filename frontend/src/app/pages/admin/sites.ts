import { HttpClient } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { messageErreur } from '../../core/auth';

interface Site {
  id: number; nom: string; vision_globale: boolean; executant_defaut: boolean; actif: boolean;
  utilisateurs: number; equipes: number; campagnes: number; lancements_ouverts: number;
}

/** Sites : qui gère quelles campagnes, qui traite leurs lancements par défaut, qui voit tout. */
@Component({
  selector: 'app-sites',
  imports: [FormsModule],
  template: `
    <div class="page">
      <div class="page-head">
        <div><h1>Sites</h1>
          <p class="sub">Un site gère ses campagnes et traite les lancements qu'on lui confie. Un site à vision globale voit et gère toutes
            les campagnes. Les lancements validés vont au site exécutant par défaut, sauf exception réglée dans la campagne.</p></div>
      </div>
      @if (message()) { <div class="alert ok">{{ message() }}</div> }
      @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }
      <div class="card">
        <table>
          <tr><th>Site</th><th>Vision globale</th><th>Exécutant par défaut</th><th>Actif</th><th class="n">Comptes</th><th class="n">Équipes</th>
            <th class="n">Campagnes gérées</th><th class="n">Lancements ouverts traités</th><th></th></tr>
          @for (s of sites(); track s.id) {
            <tr [class.inactif]="!s.actif">
              <td><input [(ngModel)]="s.nom" /></td>
              <td><label class="chk"><input type="checkbox" [(ngModel)]="s.vision_globale" /> voit tout</label></td>
              <td><label class="chk"><input type="radio" name="defaut" [checked]="s.executant_defaut" (change)="defaut(s)" [disabled]="!s.actif" />
                @if (s.executant_defaut) { <span class="badge info">par défaut</span> }</label></td>
              <td><input type="checkbox" [(ngModel)]="s.actif" /></td>
              <td class="n">{{ s.utilisateurs }}</td><td class="n">{{ s.equipes }}</td><td class="n">{{ s.campagnes }}</td><td class="n">{{ s.lancements_ouverts }}</td>
              <td><button (click)="enregistrer(s)">Enregistrer</button></td>
            </tr>
          }
          <tr>
            <td><input [(ngModel)]="nouveau.nom" placeholder="Nouveau site" /></td>
            <td><label class="chk"><input type="checkbox" [(ngModel)]="nouveau.vision_globale" /> voit tout</label></td>
            <td><label class="chk"><input type="checkbox" [(ngModel)]="nouveau.executant_defaut" /> par défaut</label></td>
            <td colspan="5"></td>
            <td><button class="primary" [disabled]="!nouveau.nom.trim()" (click)="creer()">Créer</button></td>
          </tr>
        </table>
        <p class="sub" style="margin-top:10px">Un site ne se désactive pas tant qu'il gère des campagnes actives, traite des lancements ouverts
          ou a des comptes actifs. Il reste toujours un site à vision globale et un site exécutant par défaut.</p>
      </div>
    </div>
  `,
  styles: `
    .chk { display: inline-flex; gap: 6px; align-items: center; font-size: 13px; white-space: nowrap; }
    tr.inactif td { opacity: .6; }
  `,
})
export class Sites {
  private http = inject(HttpClient);
  sites = signal<Site[]>([]);
  message = signal('');
  erreur = signal('');
  nouveau = { nom: '', vision_globale: false, executant_defaut: false };
  private initial = new Map<number, Site>();

  constructor() {
    this.charger();
  }
  charger() {
    this.http.get<Site[]>('/api/admin/sites').subscribe((s) => {
      this.sites.set(s);
      this.initial = new Map(s.map((x) => [x.id, { ...x }]));
    });
  }
  defaut(s: Site) {
    this.sites().forEach((x) => (x.executant_defaut = x.id === s.id));
  }
  async enregistrer(s: Site) {
    const avant = this.initial.get(s.id);
    if (avant?.vision_globale && !s.vision_globale &&
        !confirm(`Retirer la vision globale à « ${s.nom} » ? Ses ${s.utilisateurs} comptes ne verront plus que les campagnes de leur site et les lancements qu'il traite.`)) return;
    try {
      // Le site par défaut a pu changer : on l'enregistre d'abord pour le nouveau, l'ancien suit
      await firstValueFrom(this.http.put(`/api/admin/sites/${s.id}`, { nom: s.nom, vision_globale: s.vision_globale,
        executant_defaut: s.executant_defaut, actif: s.actif }));
      this.ok(`Site « ${s.nom} » enregistré.`);
    } catch (e) { this.erreur.set(messageErreur(e)); }
    this.charger();
  }
  async creer() {
    try {
      await firstValueFrom(this.http.post('/api/admin/sites', this.nouveau));
      this.ok(`Site « ${this.nouveau.nom} » créé.`);
      this.nouveau = { nom: '', vision_globale: false, executant_defaut: false };
    } catch (e) { this.erreur.set(messageErreur(e)); }
    this.charger();
  }
  private ok(m: string) {
    this.erreur.set('');
    this.message.set(m);
    setTimeout(() => this.message.set(''), 4000);
  }
}
