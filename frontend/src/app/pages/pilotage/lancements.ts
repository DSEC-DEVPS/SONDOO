import { DatePipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { Pagination } from '../../shared/pagination';
import { firstValueFrom } from 'rxjs';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { Auth, messageErreur } from '../../core/auth';
import { dateParDefaut } from '../../core/campagnes';

const TAILLE = 10; // lancements par page

export const STATUTS_LANCEMENT: Record<string, [string, string]> = {
  calcule: ['À valider', 'warn'], valide: ['Ouvert', 'info'], cloture: ['Clôturé', ''], annule: ['Annulé', 'danger'],
};

@Component({
  selector: 'app-lancements',
  imports: [DatePipe, FormsModule, RouterLink, Pagination],
  styles: `.filtres-liste { display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-end; margin-bottom: 12px; } tr.clic { cursor: pointer; } tr.clic:hover td { background: var(--accent-soft); }`,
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
      <div class="card">
        <div class="filtres-liste">
          <label class="field">Date de référence du <input type="date" [ngModel]="f().du" (ngModelChange)="filtrer({ du: $event })" /></label>
          <label class="field">au <input type="date" [ngModel]="f().au" (ngModelChange)="filtrer({ au: $event })" /></label>
          <label class="field">Statut
            <select [ngModel]="f().statut" (ngModelChange)="filtrer({ statut: $event })">
              <option value="">Tous</option>@for (s of options().statuts; track s) { <option [value]="s">{{ statut(s)[0] }}</option> }
            </select></label>
          @if (options().vision_globale || options().sites.length > 1) {
            <label class="field">Site (gestionnaire ou exécutant)
              <select [ngModel]="f().site" (ngModelChange)="filtrer({ site: $event })">
                <option value="">Tous</option>@for (s of options().sites; track s.id) { <option [value]="'' + s.id">{{ s.nom }}</option> }
              </select></label>
          }
          @if (f().du || f().au || f().statut || f().site) { <button class="ghost" (click)="effacer()">Effacer les filtres</button> }
        </div>
        <div class="table-wrap"><table>
        <tr><th>N°</th><th>Campagne</th><th>Traité par</th><th>Date de référence</th><th>Statut</th><th class="n">Entrées</th><th class="n">Sondées</th><th>Date limite</th><th>Créé le</th></tr>
        @for (l of lancements(); track l.id) {
          <tr class="clic" (click)="ouvrir(l.id, $event)" (auxclick)="ouvrir(l.id, $event)" title="Ouvrir le lancement #{{ l.id }}">
            <td><a [routerLink]="['/lancements', l.id]" (click)="$event.stopPropagation()">#{{ l.id }}</a></td><td>{{ l.campagne }}<div class="sub">géré par {{ l.site_gestionnaire }}</div></td>
            <td>{{ l.site_executant ?? '—' }}@if (l.equipes?.length) { <span class="sub"> · {{ l.equipes.length }} équipe(s)</span> }</td>
            <td>{{ l.date_reference | date: 'dd/MM/yyyy' }}</td>
            <td><span class="badge {{ statut(l.statut)[1] }}">{{ statut(l.statut)[0] }}</span> @if (l.en_pause) { <span class="badge warn">En pause</span> }
              @if (l.blocages?.length) { <span class="badge danger">Bloqué</span> }</td>
            <td class="n">{{ l.entrees }}</td><td class="n">{{ l.sondees }}</td>
            <td>{{ l.date_limite | date: 'dd/MM HH:mm' }}</td><td>{{ l.cree_le | date: 'dd/MM/yyyy HH:mm' }}</td>
          </tr>
        } @empty { <tr><td colspan="9" class="empty">{{ charge() ? 'Aucun lancement ne correspond à ces filtres.' : 'Chargement…' }}</td></tr> }
        </table></div>
        <app-pagination [page]="pagination().page" [pages]="pagination().pages" [total]="pagination().total" [taille]="pagination().taille" (changer)="filtrer({ page: '' + $event }, false)" />
      </div>
    </div>
  `,
})
export class Lancements {
  auth = inject(Auth);
  private http = inject(HttpClient);
  private router = inject(Router);
  campagnes = signal<any[]>([]);
  private route = inject(ActivatedRoute);
  lancements = signal<any[]>([]);
  options = signal<{ statuts: string[]; sites: { id: number; nom: string }[]; vision_globale?: boolean }>({ statuts: [], sites: [] });
  f = signal({ du: '', au: '', statut: '', site: '' });
  pagination = signal({ page: 1, pages: 1, total: 0, taille: TAILLE });
  charge = signal(false);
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
    this.http.get<any>('/api/lancements/filtres').subscribe({ next: (o) => this.options.set(o), error: (e) => this.erreur.set(messageErreur(e)) });
    // Filtres et page dans l'adresse : en revenant d'un lancement, la liste est celle qu'on avait laissée
    this.route.queryParamMap.pipe(takeUntilDestroyed()).subscribe((q) => {
      this.f.set({ du: q.get('du') ?? '', au: q.get('au') ?? '', statut: q.get('statut') ?? '', site: q.get('site') ?? '' });
      const params: any = { page: q.get('page') ?? '1', taille: TAILLE };
      for (const [cle, nom] of [['du', 'du'], ['au', 'au'], ['statut', 'statut'], ['site', 'site_id']]) if (q.get(cle)) params[nom] = q.get(cle);
      this.http.get<any>('/api/lancements/page', { params }).subscribe((r) => {
        this.lancements.set(r.lignes);
        this.pagination.set(r);
        this.charge.set(true);
      });
    });
  }

  /** Change un filtre (retour à la page 1) ou la page. */
  filtrer(changement: Record<string, string>, page1 = true) {
    const q: Record<string, string | null> = { ...this.route.snapshot.queryParams, ...changement, ...(page1 ? { page: null } : {}) };
    for (const k of Object.keys(q)) if (q[k] === '' || q[k] === '1' && k === 'page') q[k] = null;
    this.router.navigate([], { queryParams: q, replaceUrl: true });
  }

  effacer() {
    this.router.navigate([], { queryParams: {}, replaceUrl: true });
  }

  /** Un clic sur la ligne ouvre le lancement ; Ctrl/Cmd ou clic molette l'ouvrent dans un nouvel onglet. */
  ouvrir(id: number, ev: MouseEvent) {
    if (ev.type === 'auxclick' && ev.button !== 1) return;
    if (window.getSelection()?.toString()) return; // sélection de texte : on ne navigue pas
    if (ev.ctrlKey || ev.metaKey || ev.button === 1) window.open(this.router.serializeUrl(this.router.createUrlTree(['/lancements', id])), '_blank');
    else this.router.navigate(['/lancements', id]);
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
