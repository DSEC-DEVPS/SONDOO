import { HttpClient } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';
import { Auth, LIBELLES_ROLES, messageErreur } from '../../core/auth';

const VIDE = { id: null, login: '', nom: '', role: 'agent', profil: 'agent', site_id: null as number | null, matricule: '', equipe_id: null,
  mot_de_passe: '', actif: true, campagnes_autorisees: [] as number[], langues: [] as string[], objectif_jour: null };

/** Fiche d'un compte, sur sa propre page (création ou modification). */
@Component({
  selector: 'app-compte',
  imports: [FormsModule, RouterLink],
  template: `
    <div class="page">
      <a class="retour" [routerLink]="['/admin/utilisateurs']" [queryParams]="retour">‹ Retour aux comptes</a>
      @if (u(); as u) {
        <div class="page-head"><div><h1>{{ u.id ? u.login : 'Nouveau compte' }}</h1>
          @if (u.id) { <p class="sub">{{ u.nom }} · {{ nomSite(u.site_id) }}@if (u.verrouille) { · <span class="badge danger">Verrouillé</span> }</p> }</div>
          @if (u.id && auth.peut('admin.droits') && u.role !== 'admin') { <a [routerLink]="['/admin/droits', u.id]">Droits de ce compte ›</a> }
        </div>
        @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }
        @if (message()) { <div class="alert ok">{{ message() }}</div> }
        <div class="card">
          <div class="grille">
            <label class="field">Identifiant <input [(ngModel)]="u.login" [disabled]="!!u.id" /></label>
            <label class="field">Nom <input [(ngModel)]="u.nom" /></label>
            <label class="field">Matricule <input [(ngModel)]="u.matricule" /></label>
            <label class="field">Rôle (famille) <select [ngModel]="u.role" (ngModelChange)="u.role = $event; u.profil = $event">@for (r of roles; track r[0]) { <option [value]="r[0]">{{ r[1] }}</option> }</select></label>
            <label class="field">Profil des droits <select [(ngModel)]="u.profil">@for (p of profilsDe(u.role); track p.code) { <option [value]="p.code">{{ p.libelle }}</option> }</select></label>
            <label class="field">Site
              <select [ngModel]="u.site_id" (ngModelChange)="u.site_id = $event; u.equipe_id = null" [disabled]="!globale()">
                @for (s of sites(); track s.id) { <option [ngValue]="s.id" [disabled]="!s.actif">{{ s.nom }}</option> }</select></label>
            <label class="field">Équipe <select [(ngModel)]="u.equipe_id"><option [ngValue]="null">—</option>@for (e of equipesDu(u.site_id); track e.id) { <option [ngValue]="e.id">{{ e.nom }}</option> }</select></label>
            <label class="field">Objectif journalier <input type="number" class="num" [(ngModel)]="u.objectif_jour" /></label>
            <label class="field">{{ u.id ? 'Réinitialiser le mot de passe' : 'Mot de passe initial' }} <input type="password" [(ngModel)]="u.mot_de_passe" placeholder="8 caractères minimum" /></label>
            <label class="row coche"><input type="checkbox" [(ngModel)]="u.actif" /> Actif</label>
          </div>
          @if (u.role === 'agent') {
            <div class="field" style="margin-top:12px"><span>Campagnes autorisées (aucune cochée = toutes)</span>
              <div class="row">@for (c of campagnes(); track c.id) {
                <label class="row"><input type="checkbox" [checked]="u.campagnes_autorisees.includes(c.id)" (change)="basculer(u, c.id)" /> {{ c.nom }}</label> }</div>
            </div>
          }
          <div class="row" style="margin-top:16px">
            <button class="primary" (click)="enregistrer(u)">Enregistrer</button>
            @if (u.id && u.verrouille) { <button (click)="deverrouiller(u)">Déverrouiller</button> }
            <a [routerLink]="['/admin/utilisateurs']" [queryParams]="retour">Annuler</a>
          </div>
          <p class="sub" style="margin-top:8px">Un mot de passe défini ici devra être changé par l'utilisateur à sa prochaine connexion.</p>
        </div>
      }
    </div>
  `,
  styles: `
    .retour { display: inline-block; margin-bottom: 8px; }
    .grille { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 12px; }
    .coche { align-self: flex-end; }
  `,
})
export class Compte {
  auth = inject(Auth);
  private http = inject(HttpClient);
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  roles = Object.entries(LIBELLES_ROLES);
  u = signal<any>(null);
  erreur = signal('');
  message = signal('');
  sites = signal<any[]>([]);
  equipes = signal<any[]>([]);
  profils = signal<any[]>([]);
  campagnes = signal<any[]>([]);
  retour = this.route.snapshot.queryParams;
  globale = computed(() => !!this.auth.utilisateur()?.vision_globale);

  constructor() {
    this.http.get<any[]>('/api/admin/equipes').subscribe({ next: (e) => this.equipes.set(e), error: () => {} });
    this.http.get<any[]>('/api/droits/profils').subscribe({ next: (p) => this.profils.set(p), error: () => {} });
    this.http.get<any[]>('/api/campagnes').subscribe({ next: (c) => this.campagnes.set(c), error: () => {} });
    const id = this.route.snapshot.paramMap.get('id');
    this.http.get<any[]>('/api/admin/sites').subscribe((s) => {
      this.sites.set(s);
      if (id === 'nouveau') {
        const site = this.globale() ? s.find((x) => x.vision_globale)?.id : this.auth.utilisateur()?.site?.id;
        this.u.set({ ...VIDE, site_id: site ?? s[0]?.id ?? null });
      }
    });
    if (id !== 'nouveau') {
      this.http.get<any>(`/api/admin/utilisateurs/${id}`).subscribe({
        next: (u) => this.u.set({ ...u, mot_de_passe: '' }),
        error: (e) => this.erreur.set(messageErreur(e)),
      });
    }
  }

  profilsDe(role: string) {
    return this.profils().filter((p) => p.famille === role);
  }
  equipesDu(site: number | null) {
    return this.equipes().filter((e) => e.site_id === site);
  }
  nomSite(id: number | null) {
    return this.sites().find((s) => s.id === id)?.nom ?? '—';
  }
  basculer(u: any, id: number) {
    u.campagnes_autorisees = u.campagnes_autorisees.includes(id) ? u.campagnes_autorisees.filter((x: number) => x !== id) : [...u.campagnes_autorisees, id];
  }

  async enregistrer(u: any) {
    this.erreur.set('');
    this.message.set('');
    const corps = { ...u, mot_de_passe: u.mot_de_passe || null };
    try {
      if (u.id) {
        const r: any = await firstValueFrom(this.http.put(`/api/admin/utilisateurs/${u.id}`, corps));
        this.u.set({ ...r, mot_de_passe: '' });
        this.message.set('Compte enregistré.' + (r.entrees_liberees ? ` ${r.entrees_liberees} entrée(s) qu'il tenait sont retournées dans la file.` : ''));
      } else {
        const r: any = await firstValueFrom(this.http.post('/api/admin/utilisateurs', corps));
        this.router.navigate(['/admin/utilisateurs', r.id], { queryParams: this.retour, replaceUrl: true });
        this.u.set({ ...r, mot_de_passe: '' });
        this.message.set('Compte créé.');
      }
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }

  async deverrouiller(u: any) {
    try {
      const r: any = await firstValueFrom(this.http.post(`/api/admin/utilisateurs/${u.id}/deverrouiller`, {}));
      this.u.set({ ...r, mot_de_passe: '' });
      this.message.set('Compte déverrouillé.');
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }
}
