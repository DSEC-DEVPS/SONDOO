import { HttpClient } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';
import { Auth, LIBELLES_ROLES, messageErreur } from '../../core/auth';
import { Pagination } from '../../shared/pagination';

/** Comptes : recherche, filtres, pagination ; un site sans vision globale ne voit que ses comptes. */
@Component({
  selector: 'app-utilisateurs',
  imports: [FormsModule, RouterLink, Pagination],
  template: `
    <div class="page">
      <div class="page-head"><div><h1>Comptes</h1>
        <p class="sub">@if (globale()) { Tous les sites. } @else { Comptes de votre site. } Les équipes et l'assignation des agents se gèrent dans « Équipes ».</p></div>
        @if (auth.peut('admin.utilisateurs')) { <button class="primary" (click)="nouveau()">Nouveau compte</button> }
      </div>
      @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }
      <div class="card filtres">
        <label class="field">Rechercher <input type="search" [ngModel]="f().recherche" (ngModelChange)="filtrer({ recherche: $event })" placeholder="Identifiant, nom ou matricule" /></label>
        @if (globale()) {
          <label class="field">Site <select [ngModel]="f().site" (ngModelChange)="filtrer({ site: $event, equipe: '' })">
            <option value="">Tous</option>@for (s of sites(); track s.id) { <option [value]="'' + s.id">{{ s.nom }}</option> }</select></label>
        }
        <label class="field">Profil <select [ngModel]="f().profil" (ngModelChange)="filtrer({ profil: $event })">
          <option value="">Tous</option>@for (p of profils(); track p.code) { <option [value]="p.code">{{ p.libelle }}</option> }</select></label>
        <label class="field">Équipe <select [ngModel]="f().equipe" (ngModelChange)="filtrer({ equipe: $event })">
          <option value="">Toutes</option><option value="0">Sans équipe</option>
          @for (e of equipesFiltre(); track e.id) { <option [value]="'' + e.id">{{ e.nom }}</option> }</select></label>
        <label class="field">État <select [ngModel]="f().etat" (ngModelChange)="filtrer({ etat: $event })">
          <option value="">Tous</option><option value="actif">Actif</option><option value="verrouille">Verrouillé</option><option value="desactive">Désactivé</option></select></label>
        @if (filtresActifs()) { <button class="ghost" (click)="effacer()">Effacer les filtres</button> }
      </div>
      <div class="card"><div class="table-wrap"><table>
        <tr><th>Identifiant</th><th>Nom</th><th>Matricule</th><th>Profil</th><th>Site</th><th>Équipe</th><th>État</th><th></th></tr>
        @for (u of lignes(); track u.id) {
          <tr class="clic" (click)="ouvrir(u.id, $event)" (auxclick)="ouvrir(u.id, $event)">
            <td><strong>{{ u.login }}</strong></td><td>{{ u.nom }}</td><td>{{ u.matricule || '—' }}</td><td>{{ libelleProfil(u) }}</td>
            <td>{{ nomSite(u.site_id) }}</td><td>{{ nomEquipe(u.equipe_id) }}</td>
            <td>@if (!u.actif) { <span class="badge">Désactivé</span> } @else if (u.verrouille) { <span class="badge danger">Verrouillé</span> } @else { <span class="badge ok">Actif</span> }</td>
            <td class="row" (click)="$event.stopPropagation()">
              @if (u.verrouille && auth.peut('admin.utilisateurs')) { <button (click)="deverrouiller(u)">Déverrouiller</button> }
              @if (auth.peut('admin.droits') && u.role !== 'admin') { <a [routerLink]="['/admin/droits', u.id]">Droits</a> }</td>
          </tr>
        } @empty { <tr><td colspan="8" class="empty">{{ charge() ? 'Aucun compte ne correspond.' : 'Chargement…' }}</td></tr> }
      </table></div>
      <app-pagination [page]="pagination().page" [pages]="pagination().pages" [total]="pagination().total" [taille]="pagination().taille" (changer)="filtrer({ page: '' + $event }, false)" />
      </div>
    </div>
  `,
  styles: `
    .filtres { display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-end; }
    .filtres input[type=search] { min-width: 260px; }
    tr.clic { cursor: pointer; }
    tr.clic:hover td { background: var(--accent-soft); }
  `,
})
export class Utilisateurs {
  auth = inject(Auth);
  private http = inject(HttpClient);
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  lignes = signal<any[]>([]);
  pagination = signal({ page: 1, pages: 1, total: 0, taille: 20 });
  charge = signal(false);
  erreur = signal('');
  sites = signal<any[]>([]);
  equipes = signal<any[]>([]);
  profils = signal<any[]>([]);
  f = signal({ recherche: '', site: '', profil: '', equipe: '', etat: '' });
  globale = computed(() => !!this.auth.utilisateur()?.vision_globale);
  filtresActifs = computed(() => Object.values(this.f()).some((v) => !!v));
  equipesFiltre = computed(() => this.equipes().filter((e) => !this.f().site || '' + e.site_id === this.f().site));
  private minuteur: ReturnType<typeof setTimeout> | null = null;

  constructor() {
    this.http.get<any[]>('/api/admin/sites').subscribe((s) => this.sites.set(s));
    this.http.get<any[]>('/api/admin/equipes').subscribe({ next: (e) => this.equipes.set(e), error: () => {} });
    this.http.get<any[]>('/api/droits/profils').subscribe({ next: (p) => this.profils.set(p), error: () => {} });
    const q = this.route.snapshot.queryParamMap;
    this.f.set({ recherche: q.get('recherche') ?? '', site: q.get('site') ?? '', profil: q.get('profil') ?? '', equipe: q.get('equipe') ?? '', etat: q.get('etat') ?? '' });
    this.charger(Number(q.get('page') ?? 1));
  }

  /** Filtre changé : retour à la page 1 ; la recherche attend la fin de la frappe. */
  filtrer(changement: Record<string, string>, page1 = true) {
    const { page, ...reste } = changement;
    this.f.update((f) => ({ ...f, ...reste }));
    if (this.minuteur) clearTimeout(this.minuteur);
    const attente = 'recherche' in reste ? 300 : 0;
    this.minuteur = setTimeout(() => this.charger(page1 ? 1 : Number(page)), attente);
  }

  effacer() {
    this.f.set({ recherche: '', site: '', profil: '', equipe: '', etat: '' });
    this.charger(1);
  }

  charger(page: number) {
    const f = this.f();
    const p: Record<string, string | number> = { page };
    if (f.recherche.trim()) p['recherche'] = f.recherche.trim();
    if (f.site) p['site_id'] = f.site;
    if (f.profil) p['profil'] = f.profil;
    if (f.equipe) p['equipe_id'] = f.equipe;
    if (f.etat) p['etat'] = f.etat;
    this.http.get<any>('/api/admin/utilisateurs/page', { params: p }).subscribe({
      next: (r) => {
        this.lignes.set(r.lignes);
        this.pagination.set(r);
        this.charge.set(true);
        const q: Record<string, string | number> = {};
        for (const [k, v] of Object.entries(f)) if (v) q[k] = v;
        if (r.page > 1) q['page'] = r.page;
        this.router.navigate([], { queryParams: q, replaceUrl: true });
      },
      error: (e) => this.erreur.set(messageErreur(e)),
    });
  }

  nouveau() {
    this.router.navigate(['/admin/utilisateurs', 'nouveau'], { queryParams: this.route.snapshot.queryParams });
  }

  ouvrir(id: number, ev: MouseEvent) {
    if (!this.auth.peut('admin.utilisateurs')) return;
    if (ev.type === 'auxclick' && ev.button !== 1) return;
    const arbre = this.router.createUrlTree(['/admin/utilisateurs', id], { queryParams: this.route.snapshot.queryParams });
    if (ev.ctrlKey || ev.metaKey || ev.button === 1) window.open(this.router.serializeUrl(arbre), '_blank');
    else this.router.navigateByUrl(arbre);
  }

  libelleProfil(u: any) {
    return this.profils().find((p) => p.code === u.profil)?.libelle ?? (LIBELLES_ROLES as any)[u.role] ?? u.role;
  }
  nomSite(id: number | null) {
    return this.sites().find((s) => s.id === id)?.nom ?? '—';
  }
  nomEquipe(id: number | null) {
    return this.equipes().find((e) => e.id === id)?.nom ?? '—';
  }

  async deverrouiller(u: any) {
    try {
      await firstValueFrom(this.http.post(`/api/admin/utilisateurs/${u.id}/deverrouiller`, {}));
      this.charger(this.pagination().page);
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }
}
