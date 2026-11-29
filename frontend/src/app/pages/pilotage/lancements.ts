import { DatePipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';
import { Auth, messageErreur } from '../../core/auth';
import { dateParDefaut } from '../../core/campagnes';

export const STATUTS_LANCEMENT: Record<string, [string, string]> = {
  calcule: ['À valider', 'warn'], valide: ['Ouvert', 'info'], cloture: ['Clôturé', ''], annule: ['Annulé', 'danger'],
};

@Component({
  selector: 'app-lancements',
  imports: [DatePipe, FormsModule, RouterLink],
  template: `
    <div class="page">
      <div class="page-head"><div><h1>Lancements</h1><p class="sub">Une exécution d'une campagne pour une date de référence.</p></div></div>
      @if (auth.peut('lancements.calculer')) {
        <div class="card">
          <h2>Nouveau lancement</h2>
          <div class="row">
            <label class="field">Campagne
              <select [ngModel]="campagneId" (ngModelChange)="choisirCampagne($event)">@for (c of campagnes(); track c.id) { <option [ngValue]="c.id">{{ c.nom }}</option> }</select></label>
            <label class="field">{{ cap()?.jours_fenetre === 7 ? 'Début de la semaine' : 'Date de référence' }} <input type="date" [(ngModel)]="jour" /></label>
            @if (cap()?.capacite) {
              <label class="field">Capacité de ce jour <input type="number" class="num" min="1" [(ngModel)]="capacite" [placeholder]="parametres()?.capacite ?? ''" /></label>
            }
            @if (cap()?.volume) {
              <label class="field">Volume à tirer <input type="number" class="num" min="1" [(ngModel)]="volume" [placeholder]="parametres()?.volume_oe ?? ''" /></label>
            }
            <button class="primary" style="align-self:flex-end" [disabled]="enCours()" (click)="lancer(false)">Calculer la base</button>
          </div>
          @if (cap() && !cap()!.calculette && !cap()!.volume) {
            <p class="sub" style="margin-top:8px">{{ cap()!.strategie_libelle }}.</p>
          }
          @if (cap()?.capacite) {
            <p class="sub" style="margin-top:8px">Laissez la capacité vide pour utiliser celle de la campagne ({{ parametres()?.capacite ?? 'non renseignée' }}). Une valeur saisie ici ne vaut que pour ce lancement, par exemple un jour où l'équipe est incomplète.</p>
          }
          @if (erreur()) {
            <div class="alert danger" style="margin-top:12px">{{ erreur() }}
              @if (forcable()) { <div style="margin-top:8px"><button (click)="lancer(true)">Calculer quand même</button></div> }</div>
          }
        </div>
      }
      <div class="card"><div class="table-wrap"><table>
        <tr><th>N°</th><th>Campagne</th><th>Traité par</th><th>Date de référence</th><th>Statut</th><th class="n">Entrées</th><th class="n">Sondées</th><th>Date limite</th><th>Créé le</th></tr>
        @for (l of lancements(); track l.id) {
          <tr>
            <td><a [routerLink]="['/lancements', l.id]">#{{ l.id }}</a></td><td>{{ l.campagne }}<div class="sub">géré par {{ l.site_gestionnaire }}</div></td>
            <td>{{ l.site_executant ?? '—' }}@if (l.equipes?.length) { <span class="sub"> · {{ l.equipes.length }} équipe(s)</span> }</td>
            <td>{{ l.date_reference | date: 'dd/MM/yyyy' }}</td>
            <td><span class="badge {{ statut(l.statut)[1] }}">{{ statut(l.statut)[0] }}</span> @if (l.en_pause) { <span class="badge warn">En pause</span> }
              @if (l.blocages?.length) { <span class="badge danger">Bloqué</span> }</td>
            <td class="n">{{ l.entrees }}</td><td class="n">{{ l.sondees }}</td>
            <td>{{ l.date_limite | date: 'dd/MM HH:mm' }}</td><td>{{ l.cree_le | date: 'dd/MM/yyyy HH:mm' }}</td>
          </tr>
        } @empty { <tr><td colspan="9" class="empty">Aucun lancement.</td></tr> }
      </table></div></div>
    </div>
  `,
})
export class Lancements {
  auth = inject(Auth);
  private http = inject(HttpClient);
  private router = inject(Router);
  campagnes = signal<any[]>([]);
  lancements = signal<any[]>([]);
  erreur = signal('');
  forcable = signal(false);
  enCours = signal(false);
  campagneId: number | null = null;
  jour = '';
  capacite: number | null = null;
  volume: number | null = null;
  parametres = signal<any>(null);
  /** Ce que le modèle de la campagne choisie demande au lancement (capacité, volume…). */
  cap = computed(() => this.campagnes().find((c) => c.id === this.campagneIdSig())?.capacites ?? null);
  private campagneIdSig = signal<number | null>(null);

  constructor() {
    this.http.get<any[]>('/api/campagnes').subscribe((c) => {
      // Seules les campagnes gérées par le site se lancent d'ici
      c = c.filter((x) => x.actif && x.capacites && x.geree !== false);
      this.campagnes.set(c);
      if (c[0]) this.choisirCampagne(c[0].id);
    });
    this.http.get<any[]>('/api/lancements').subscribe((l) => this.lancements.set(l));
  }

  choisirCampagne(id: number) {
    this.campagneId = id;
    this.campagneIdSig.set(id);
    this.capacite = this.volume = null;
    // J-1, ou le lundi de la semaine précédente selon le modèle
    this.jour = dateParDefaut(this.campagnes().find((c) => c.id === id)?.capacites);
    this.http.get<any>(`/api/campagnes/${id}`).subscribe((f) => this.parametres.set(f.parametres_quota));
  }

  statut(s: string) {
    return STATUTS_LANCEMENT[s] ?? [s, ''];
  }

  async lancer(forcer: boolean) {
    this.erreur.set('');
    this.forcable.set(false);
    this.enCours.set(true);
    try {
      const l = await firstValueFrom(this.http.post<any>('/api/lancements', {
        campagne_id: this.campagneId, date_reference: this.jour, forcer, capacite: this.capacite || null, volume: this.volume || null }));
      this.router.navigate(['/lancements', l.id]);
    } catch (e) {
      const m = messageErreur(e);
      this.erreur.set(m);
      this.forcable.set(m.includes('forçant'));
    } finally {
      this.enCours.set(false);
    }
  }
}
