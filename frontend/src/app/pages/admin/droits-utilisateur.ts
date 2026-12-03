import { DatePipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';
import { messageErreur } from '../../core/auth';

/** Droits d'une personne : ceux de son profil, plus ou moins des dérogations, éventuellement jusqu'à une date. */
@Component({
  selector: 'app-droits-utilisateur',
  imports: [FormsModule, RouterLink, DatePipe],
  template: `
    <div class="page">
      @if (f(); as u) {
        <div class="page-head">
          <div><p class="sub"><a routerLink="/admin/droits">Matrice des droits</a></p>
            <h1>Droits de {{ u.nom }}</h1></div>
        </div>
        @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }
        <div class="kpis">
          <div class="kpi"><div class="l">Profil</div><div class="v petit">{{ u.profil_libelle }}</div></div>
          <div class="kpi"><div class="l">Site</div><div class="v petit">{{ u.site ?? '—' }}</div></div>
          <div class="kpi"><div class="l">Droits effectifs</div><div class="v">{{ u.effectives.length }}</div></div>
          <div class="kpi"><div class="l">En plus / en moins</div><div class="v">+{{ u.en_plus }} / −{{ u.en_moins }}</div></div>
          <div class="kpi"><div class="l">Dérogations expirées</div><div class="v">{{ u.expirees }}</div></div>
        </div>
        @if (u.derniere; as d) {
          <p class="sub">Dernière dérogation : {{ libelle(d.permission) }} ({{ d.effet === 'autoriser' ? 'accordée' : 'retirée' }})
            par {{ d.auteur ?? '—' }} le {{ d.cree_le | date: 'dd/MM/yyyy HH:mm' }}.</p>
        }
        <div class="card">
          <div class="row" style="margin-bottom:10px">
            <input [ngModel]="recherche()" (ngModelChange)="recherche.set($event)" placeholder="Rechercher une permission…" style="min-width:260px" />
            <label class="chk"><input type="checkbox" [ngModel]="seulementDerogations()" (ngModelChange)="seulementDerogations.set($event)" /> Seulement les dérogations</label>
          </div>
          @for (mod of modules(); track mod.code) {
            <details class="module" [open]="mod.derogations > 0 || !!recherche()">
              <summary><strong>{{ mod.libelle }}</strong> <span class="sub">{{ mod.effectives }}/{{ mod.permissions.length }} effectives</span>
                @if (mod.derogations) { <span class="badge warn">{{ mod.derogations }} dérogation(s)</span> }</summary>
              @for (p of mod.permissions; track p.code) {
                <div class="perm" [class.derogee]="!!derogation(p.code)">
                  <div class="txt"><span>{{ p.libelle }}</span> <code>{{ p.code }}</code>
                    <div class="sub">Profil : {{ u.du_profil.includes(p.code) ? 'accordée' : 'non accordée' }} ·
                      <strong [class.ok]="u.effectives.includes(p.code)" [class.ko]="!u.effectives.includes(p.code)">
                        {{ u.effectives.includes(p.code) ? 'autorisée' : 'non autorisée' }}</strong>
                      @if (derogation(p.code); as d) { · {{ d.effet === 'autoriser' ? 'accordée' : 'retirée' }} par {{ d.auteur ?? '—' }}
                        @if (d.expire_le) { jusqu'au {{ d.expire_le | date: 'dd/MM/yyyy HH:mm' }} @if (d.expiree) { <span class="badge">expirée</span> } }
                        @if (d.motif) { · « {{ d.motif }} » } }</div></div>
                  <div class="choix">
                    @for (o of options; track o[0]) {
                      <button [class.on]="effet(p.code) === o[0]" (click)="ouvrir(p.code, o[0])">{{ o[1] }}</button>
                    }
                  </div>
                  @if (edition()?.code === p.code) {
                    <div class="edition row">
                      <label class="field">Jusqu'au (facultatif) <input type="datetime-local" [(ngModel)]="expire" /></label>
                      <label class="field" style="flex:1">Motif <input [(ngModel)]="motif" placeholder="ex. intérim du responsable" /></label>
                      <button class="primary" (click)="valider()">Enregistrer</button><button (click)="edition.set(null)">Annuler</button>
                    </div>
                  }
                </div>
              }
            </details>
          }
        </div>
      }
    </div>
  `,
  styles: `
    .kpi .v.petit { font-size: 18px; }
    .chk { display: inline-flex; gap: 6px; align-items: center; font-size: 13px; }
    .module { border-top: 1px solid var(--border); padding: 8px 0; }
    .module summary { cursor: pointer; padding: 4px 0; }
    .perm { display: grid; grid-template-columns: 1fr auto; gap: 6px 16px; padding: 8px 4px; border-bottom: 1px dashed var(--border); align-items: center; }
    .perm.derogee { background: var(--orange-pale); }
    .perm .edition { grid-column: 1 / -1; }
    .choix button { border-width: 1px; padding: 4px 10px; font-weight: 400; font-size: 12px; }
    .choix button.on { background: var(--noir); color: #fff; }
    code { font-size: 11px; color: var(--muted); margin-left: 6px; }
    .ok { color: var(--ok); }
    .ko { color: var(--danger-texte); }
  `,
})
export class DroitsUtilisateur {
  id = input.required<string>();
  private http = inject(HttpClient);
  f = signal<any>(null);
  erreur = signal('');
  recherche = signal('');
  seulementDerogations = signal(false);
  edition = signal<{ code: string; effet: string } | null>(null);
  expire = '';
  motif = '';
  options: [string, string][] = [['heriter', 'Hériter du profil'], ['autoriser', 'Autoriser'], ['refuser', 'Refuser']];

  modules = computed(() => {
    const u = this.f();
    if (!u) return [];
    const q = this.recherche().trim().toLowerCase();
    return u.modules.map((m: any) => {
      const permissions = u.permissions.filter((p: any) => p.module === m.code)
        .filter((p: any) => !q || p.libelle.toLowerCase().includes(q) || p.code.includes(q))
        .filter((p: any) => !this.seulementDerogations() || this.derogation(p.code));
      return { ...m, permissions, effectives: permissions.filter((p: any) => u.effectives.includes(p.code)).length,
        derogations: permissions.filter((p: any) => this.derogation(p.code)).length };
    }).filter((m: any) => m.permissions.length);
  });

  constructor() {
    effect(() => {
      this.id();
      untracked(() => this.charger());
    });
  }
  charger() {
    this.http.get<any>(`/api/droits/utilisateurs/${this.id()}`).subscribe({ next: (f) => this.f.set(f), error: (e) => this.erreur.set(messageErreur(e)) });
  }
  libelle(code: string) {
    return this.f()?.permissions.find((p: any) => p.code === code)?.libelle ?? code;
  }
  derogation(code: string) {
    return this.f()?.derogations.find((d: any) => d.permission === code) ?? null;
  }
  effet(code: string) {
    const d = this.derogation(code);
    return d && !d.expiree ? d.effet : 'heriter';
  }
  ouvrir(code: string, effet: string) {
    if (effet === 'heriter') {
      this.envoyer(code, { effet });
      return;
    }
    const d = this.derogation(code);
    this.expire = d?.expire_le && !d.expiree ? String(d.expire_le).slice(0, 16) : '';
    this.motif = d?.motif ?? '';
    this.edition.set({ code, effet });
  }
  valider() {
    const e = this.edition()!;
    this.envoyer(e.code, { effet: e.effet, expire_le: this.expire || null, motif: this.motif || null });
  }
  private async envoyer(code: string, corps: any) {
    try {
      this.f.set(await firstValueFrom(this.http.put<any>(`/api/droits/utilisateurs/${this.id()}/permissions/${code}`, corps)));
      this.edition.set(null);
      this.erreur.set('');
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
}
