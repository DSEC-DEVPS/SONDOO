import { HttpClient } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { RouterLink } from '@angular/router';
import { Auth, LIBELLES_ROLES, messageErreur } from '../../core/auth';

const VIDE = { id: null, login: '', nom: '', role: 'agent', profil: 'agent', site_id: null as number | null, matricule: '', equipe_id: null,
  mot_de_passe: '', actif: true,
  campagnes_autorisees: [] as number[], langues: [] as string[], objectif_jour: null };

@Component({
  selector: 'app-utilisateurs',
  imports: [FormsModule, RouterLink],
  template: `
    <div class="page">
      <div class="page-head"><div><h1>Comptes et équipes</h1></div><button class="primary" (click)="nouveau()">Nouveau compte</button></div>
      @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }
      @if (edite(); as u) {
        <div class="card">
          <h2>{{ u.id ? 'Modifier ' + u.login : 'Nouveau compte' }}</h2>
          <div class="row">
            <label class="field">Identifiant <input [(ngModel)]="u.login" [disabled]="!!u.id" /></label>
            <label class="field">Nom <input [(ngModel)]="u.nom" /></label>
            <label class="field">Matricule <input [(ngModel)]="u.matricule" /></label>
            <label class="field">Rôle (famille) <select [ngModel]="u.role" (ngModelChange)="changerRole(u, $event)">@for (r of roles; track r[0]) { <option [value]="r[0]">{{ r[1] }}</option> }</select></label>
            <label class="field">Profil des droits <select [(ngModel)]="u.profil">@for (p of profilsDe(u.role); track p.code) { <option [value]="p.code">{{ p.libelle }}</option> }</select></label>
            <label class="field">Site <select [ngModel]="u.site_id" (ngModelChange)="u.site_id = $event; u.equipe_id = null">@for (s of sites(); track s.id) { <option [ngValue]="s.id" [disabled]="!s.actif">{{ s.nom }}</option> }</select></label>
            <label class="field">Équipe <select [(ngModel)]="u.equipe_id"><option [ngValue]="null">—</option>@for (e of equipesDu(u.site_id); track e.id) { <option [ngValue]="e.id">{{ e.nom }}</option> }</select></label>
            <label class="field">Objectif journalier <input type="number" class="num" [(ngModel)]="u.objectif_jour" /></label>
            <label class="field">{{ u.id ? 'Réinitialiser le mot de passe' : 'Mot de passe initial' }} <input type="password" [(ngModel)]="u.mot_de_passe" placeholder="8 caractères minimum" /></label>
            <label class="row" style="align-self:flex-end"><input type="checkbox" [(ngModel)]="u.actif" /> Actif</label>
          </div>
          @if (u.role === 'agent') {
            <div class="field" style="margin-top:12px"><span>Campagnes autorisées (aucune cochée = toutes)</span>
              <div class="row">@for (c of campagnes(); track c.id) {
                <label class="row"><input type="checkbox" [checked]="u.campagnes_autorisees.includes(c.id)" (change)="basculer(u, c.id)" /> {{ c.nom }}</label> }</div>
            </div>
          }
          <div class="row" style="margin-top:12px"><button class="primary" (click)="enregistrer(u)">Enregistrer</button><button (click)="edite.set(null)">Annuler</button></div>
          <p class="sub" style="margin-top:8px">Un mot de passe défini ici devra être changé par l'utilisateur à sa prochaine connexion.</p>
        </div>
      }
      <div class="card"><div class="table-wrap"><table>
        <tr><th>Identifiant</th><th>Nom</th><th>Profil</th><th>Site</th><th>Équipe</th><th>État</th><th></th></tr>
        @for (u of utilisateurs(); track u.id) {
          <tr><td>{{ u.login }}</td><td>{{ u.nom }}</td><td>{{ libelleProfil(u) }}</td><td>{{ nomSite(u.site_id) }}</td><td>{{ nomEquipe(u.equipe_id) }}</td>
            <td>@if (!u.actif) { <span class="badge">Désactivé</span> } @else if (u.verrouille) { <span class="badge danger">Verrouillé</span> } @else { <span class="badge ok">Actif</span> }</td>
            <td class="row">@if (u.verrouille) { <button (click)="deverrouiller(u)">Déverrouiller</button> }
              <button class="ghost" (click)="modifier(u)">Modifier</button>
              @if (auth.peut('admin.droits') && u.role !== 'admin') { <a [routerLink]="['/admin/droits', u.id]">Droits</a> }</td></tr>
        }
      </table></div></div>

      <div class="card">
        <h2>Équipes</h2>
        <table>
          <tr><th>Équipe</th><th>Site</th><th>Superviseur</th><th></th></tr>
          @for (e of equipes(); track e.id) {
            <tr><td><input [(ngModel)]="e.nom" /></td>
              <td><select [(ngModel)]="e.site_id">@for (s of sites(); track s.id) { <option [ngValue]="s.id">{{ s.nom }}</option> }</select></td>
              <td><select [(ngModel)]="e.superviseur_id"><option [ngValue]="null">—</option>@for (s of superviseurs(); track s.id) { <option [ngValue]="s.id">{{ s.nom }}</option> }</select></td>
              <td><button (click)="enregistrerEquipe(e)">Enregistrer</button></td></tr>
          }
          <tr><td><input [(ngModel)]="nouvelleEquipe" placeholder="Nouvelle équipe" /></td>
            <td><select [(ngModel)]="siteNouvelleEquipe">@for (s of sites(); track s.id) { <option [ngValue]="s.id">{{ s.nom }}</option> }</select></td><td></td>
            <td><button [disabled]="!nouvelleEquipe || !siteNouvelleEquipe" (click)="creerEquipe()">Créer</button></td></tr>
        </table>
      </div>
    </div>
  `,
})
export class Utilisateurs {
  private http = inject(HttpClient);
  vide = VIDE;
  roles = Object.entries(LIBELLES_ROLES);
  utilisateurs = signal<any[]>([]);
  equipes = signal<any[]>([]);
  campagnes = signal<any[]>([]);
  edite = signal<any>(null);
  erreur = signal('');
  nouvelleEquipe = '';
  siteNouvelleEquipe: number | null = null;
  auth = inject(Auth);
  sites = signal<any[]>([]);
  profils = signal<any[]>([]);

  constructor() {
    this.charger();
    this.http.get<any[]>('/api/campagnes').subscribe((c) => this.campagnes.set(c));
  }

  charger() {
    this.http.get<any[]>('/api/admin/utilisateurs').subscribe((u) => this.utilisateurs.set(u));
    this.http.get<any[]>('/api/admin/equipes').subscribe((e) => this.equipes.set(e));
    this.http.get<any[]>('/api/admin/sites').subscribe((s) => {
      this.sites.set(s);
      this.siteNouvelleEquipe ??= s.find((x) => x.vision_globale)?.id ?? s[0]?.id ?? null;
    });
    this.http.get<any[]>('/api/droits/profils').subscribe((p) => this.profils.set(p));
  }
  superviseurs() {
    return this.utilisateurs().filter((u) => u.role === 'superviseur');
  }
  libelleRole(r: string) {
    return (LIBELLES_ROLES as any)[r] ?? r;
  }
  profilsDe(role: string) {
    return this.profils().filter((p) => p.famille === role);
  }
  changerRole(u: any, role: string) {
    u.role = role;
    u.profil = role;
  }
  libelleProfil(u: any) {
    return this.profils().find((p) => p.code === u.profil)?.libelle ?? this.libelleRole(u.role);
  }
  nomSite(id: number | null) {
    return this.sites().find((s) => s.id === id)?.nom ?? '—';
  }
  equipesDu(site: number | null) {
    return this.equipes().filter((e) => e.site_id === site);
  }
  nomEquipe(id: number | null) {
    return this.equipes().find((e) => e.id === id)?.nom ?? '—';
  }
  nouveau() {
    this.edite.set({ ...VIDE, site_id: this.sites().find((s) => s.vision_globale)?.id ?? null });
  }
  modifier(u: any) {
    this.edite.set({ ...u, mot_de_passe: "" });
  }
  basculer(u: any, id: number) {
    u.campagnes_autorisees = u.campagnes_autorisees.includes(id) ? u.campagnes_autorisees.filter((x: number) => x !== id) : [...u.campagnes_autorisees, id];
  }

  async enregistrer(u: any) {
    this.erreur.set('');
    const corps = { ...u, mot_de_passe: u.mot_de_passe || null };
    try {
      if (u.id) await firstValueFrom(this.http.put(`/api/admin/utilisateurs/${u.id}`, corps));
      else await firstValueFrom(this.http.post('/api/admin/utilisateurs', corps));
      this.edite.set(null);
      this.charger();
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }
  async deverrouiller(u: any) {
    await firstValueFrom(this.http.post(`/api/admin/utilisateurs/${u.id}/deverrouiller`, {}));
    this.charger();
  }
  async enregistrerEquipe(e: any) {
    try {
      await firstValueFrom(this.http.put(`/api/admin/equipes/${e.id}`, { nom: e.nom, superviseur_id: e.superviseur_id, site_id: e.site_id }));
      this.erreur.set('');
    } catch (err) { this.erreur.set(messageErreur(err)); }
    this.charger();
  }
  async creerEquipe() {
    await firstValueFrom(this.http.post('/api/admin/equipes', { nom: this.nouvelleEquipe, site_id: this.siteNouvelleEquipe }));
    this.nouvelleEquipe = '';
    this.charger();
  }
}
