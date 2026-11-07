import { HttpClient } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { LIBELLES_ROLES, messageErreur } from '../../core/auth';

const VIDE = { id: null, login: '', nom: '', role: 'agent', matricule: '', equipe_id: null, mot_de_passe: '', actif: true,
  campagnes_autorisees: [] as number[], langues: [] as string[], objectif_jour: null };

@Component({
  selector: 'app-utilisateurs',
  imports: [FormsModule],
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
            <label class="field">Rôle <select [(ngModel)]="u.role">@for (r of roles; track r[0]) { <option [value]="r[0]">{{ r[1] }}</option> }</select></label>
            <label class="field">Équipe <select [(ngModel)]="u.equipe_id"><option [ngValue]="null">—</option>@for (e of equipes(); track e.id) { <option [ngValue]="e.id">{{ e.nom }}</option> }</select></label>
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
        <tr><th>Identifiant</th><th>Nom</th><th>Rôle</th><th>Équipe</th><th>État</th><th></th></tr>
        @for (u of utilisateurs(); track u.id) {
          <tr><td>{{ u.login }}</td><td>{{ u.nom }}</td><td>{{ libelleRole(u.role) }}</td><td>{{ nomEquipe(u.equipe_id) }}</td>
            <td>@if (!u.actif) { <span class="badge">Désactivé</span> } @else if (u.verrouille) { <span class="badge danger">Verrouillé</span> } @else { <span class="badge ok">Actif</span> }</td>
            <td class="row">@if (u.verrouille) { <button (click)="deverrouiller(u)">Déverrouiller</button> }
              <button class="ghost" (click)="modifier(u)">Modifier</button></td></tr>
        }
      </table></div></div>

      <div class="card">
        <h2>Équipes</h2>
        <table>
          <tr><th>Équipe</th><th>Superviseur</th><th></th></tr>
          @for (e of equipes(); track e.id) {
            <tr><td><input [(ngModel)]="e.nom" /></td>
              <td><select [(ngModel)]="e.superviseur_id"><option [ngValue]="null">—</option>@for (s of superviseurs(); track s.id) { <option [ngValue]="s.id">{{ s.nom }}</option> }</select></td>
              <td><button (click)="enregistrerEquipe(e)">Enregistrer</button></td></tr>
          }
          <tr><td><input [(ngModel)]="nouvelleEquipe" placeholder="Nouvelle équipe" /></td><td></td><td><button [disabled]="!nouvelleEquipe" (click)="creerEquipe()">Créer</button></td></tr>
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

  constructor() {
    this.charger();
    this.http.get<any[]>('/api/campagnes').subscribe((c) => this.campagnes.set(c));
  }

  charger() {
    this.http.get<any[]>('/api/admin/utilisateurs').subscribe((u) => this.utilisateurs.set(u));
    this.http.get<any[]>('/api/admin/equipes').subscribe((e) => this.equipes.set(e));
  }
  superviseurs() {
    return this.utilisateurs().filter((u) => u.role === 'superviseur');
  }
  libelleRole(r: string) {
    return (LIBELLES_ROLES as any)[r] ?? r;
  }
  nomEquipe(id: number | null) {
    return this.equipes().find((e) => e.id === id)?.nom ?? '—';
  }
  nouveau() {
    this.edite.set({ ...VIDE });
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
    await firstValueFrom(this.http.put(`/api/admin/equipes/${e.id}`, { nom: e.nom, superviseur_id: e.superviseur_id }));
    this.charger();
  }
  async creerEquipe() {
    await firstValueFrom(this.http.post('/api/admin/equipes', { nom: this.nouvelleEquipe }));
    this.nouvelleEquipe = '';
    this.charger();
  }
}
