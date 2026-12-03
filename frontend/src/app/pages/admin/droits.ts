import { HttpClient } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';
import { messageErreur } from '../../core/auth';

interface Perm { code: string; libelle: string; module: string }
interface Profil { code: string; libelle: string; famille: string; systeme: boolean; verrouille: boolean; utilisateurs: number; permissions: string[] }
interface Matrice { modules: { code: string; libelle: string }[]; permissions: Perm[]; profils: Profil[]; familles: { code: string; libelle: string }[] }
type Etat = 'enregistrement' | 'erreur';

/** Matrice des droits : profils × permissions, regroupées par module. Chaque case s'enregistre tout de suite. */
@Component({
  selector: 'app-matrice-droits',
  imports: [FormsModule, RouterLink],
  template: `
    <div class="page">
      <div class="page-head">
        <div><h1>Matrice des droits</h1>
          <p class="sub">Chaque profil reçoit des permissions, regroupées par module. Le périmètre vient de la famille du profil (un agent voit
            son travail, un superviseur son équipe, les autres leur site) et du site (un site à vision globale voit tout). Les droits d'une
            personne s'ajustent dans « Droits par utilisateur ».</p></div>
        <div class="row">
          <button (click)="formProfil.set(!formProfil())">Nouveau profil</button>
        </div>
      </div>
      @if (message()) { <div class="alert ok">{{ message() }}</div> }
      @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }

      @if (formProfil()) {
        <div class="card form">
          <h2>Nouveau profil</h2>
          <div class="row">
            <label class="field">Nom <input [(ngModel)]="nouveau.libelle" placeholder="ex. Superviseur qualité" /></label>
            <label class="field">Famille (périmètre et fonctionnement)
              <select [(ngModel)]="nouveau.famille">@for (f of familles(); track f.code) { <option [value]="f.code">{{ f.libelle }}</option> }</select></label>
            <label class="field">Partir des droits de
              <select [(ngModel)]="nouveau.copie_de"><option [ngValue]="null">aucun (profil vide)</option>
                @for (p of matrice()?.profils ?? []; track p.code) { <option [ngValue]="p.code">{{ p.libelle }}</option> }</select></label>
            <button class="primary" style="align-self:flex-end" [disabled]="!nouveau.libelle.trim()" (click)="creerProfil()">Créer</button>
          </div>
        </div>
      }

      <div class="card">
        <div class="row outils">
          <div class="tabs-mini">
            <button [class.on]="vue() === 'matrice'" (click)="vue.set('matrice')">Matrice</button>
            <button [class.on]="vue() === 'profil'" (click)="vue.set('profil')">Par profil</button>
          </div>
          <input class="recherche" [ngModel]="recherche()" (ngModelChange)="recherche.set($event)" placeholder="Rechercher une permission…" />
          @if (vue() === 'matrice') {
            <label class="chk"><input type="checkbox" [ngModel]="differences()" (ngModelChange)="differences.set($event)" /> Seulement les lignes où les profils diffèrent</label>
            <span class="spacer"></span>
            <details class="choix"><summary>Profils affichés ({{ affiches().length }})</summary>
              @for (p of matrice()?.profils ?? []; track p.code) {
                <label class="chk"><input type="checkbox" [checked]="estAffiche(p.code)" (change)="basculerAffiche(p.code)" /> {{ p.libelle }}</label> }
            </details>
          } @else {
            <select [ngModel]="profilVue()" (ngModelChange)="profilVue.set($event)">@for (p of matrice()?.profils ?? []; track p.code) { <option [value]="p.code">{{ p.libelle }}</option> }</select>
          }
        </div>

        @if (matrice(); as m) {
          @if (vue() === 'matrice') {
            <div class="table-wrap grille">
              <table>
                <thead><tr>
                  <th class="coin">Permission</th>
                  @for (p of profilsAffiches(); track p.code) {
                    <th class="profil" [class.croise]="survolProfil() === p.code">{{ p.libelle }}
                      <div class="sub">{{ p.utilisateurs }} compte(s)@if (!p.systeme) { · <button class="ghost danger mini" (click)="supprimerProfil(p)">supprimer</button> }</div></th>
                  }
                </tr></thead>
                @for (mod of modulesFiltres(); track mod.code) {
                  <tbody>
                    <tr class="module">
                      <td class="nom-module"><button class="ghost plier" (click)="plier(mod.code)">{{ replies().has(mod.code) ? '▸' : '▾' }}</button>
                        <strong>{{ mod.libelle }}</strong> <span class="sub">({{ mod.permissions.length }})</span></td>
                      @for (p of profilsAffiches(); track p.code) {
                        <td class="c" [class.croise]="survolProfil() === p.code">
                          <input type="checkbox" [checked]="etatModule(p, mod.code) === 'tout'" [indeterminate]="etatModule(p, mod.code) === 'partie'"
                                 [disabled]="p.verrouille" (change)="basculerModule(p, mod.code)" [title]="compteModule(p, mod.code)" />
                          <div class="sub mini">{{ compteModule(p, mod.code) }}</div></td>
                      }
                    </tr>
                    @if (!replies().has(mod.code)) {
                      @for (perm of mod.permissions; track perm.code) {
                        <tr (mouseenter)="survolPerm.set(perm.code)" (mouseleave)="survolPerm.set(null)" [class.croise]="survolPerm() === perm.code">
                          <td class="nom-perm"><span>{{ perm.libelle }}</span> <code>{{ perm.code }}</code></td>
                          @for (p of profilsAffiches(); track p.code) {
                            <td class="c case" [class.croise]="survolProfil() === p.code" [class.erreur]="etat(p.code, perm.code) === 'erreur'"
                                (mouseenter)="survolProfil.set(p.code)" (mouseleave)="survolProfil.set(null)"
                                [title]="p.libelle + ' — ' + perm.libelle + ' : ' + (a(p, perm.code) ? 'accordé' : 'refusé')">
                              <input type="checkbox" [checked]="a(p, perm.code)" [disabled]="p.verrouille || etat(p.code, perm.code) === 'enregistrement'"
                                     (change)="basculer(p, perm.code)" />
                            </td>
                          }
                        </tr>
                      }
                    }
                  </tbody>
                }
              </table>
            </div>
            <p class="sub" style="margin-top:8px">Le profil administrateur a toutes les permissions ; il ne se modifie pas.</p>
          } @else {
            @if (profilCourant(); as p) {
              <p class="sub">{{ p.libelle }} · famille {{ libelleFamille(p.famille) }} · {{ p.permissions.length }} permission(s) · {{ p.utilisateurs }} compte(s)</p>
              @for (mod of modulesFiltres(); track mod.code) {
                <div class="bloc-module">
                  <div class="row"><strong>{{ mod.libelle }}</strong><span class="sub">{{ compteModule(p, mod.code) }}</span><span class="spacer"></span>
                    @if (!p.verrouille) { <button class="ghost" (click)="basculerModule(p, mod.code)">{{ etatModule(p, mod.code) === 'tout' ? 'tout retirer' : 'tout accorder' }}</button> }</div>
                  @for (perm of mod.permissions; track perm.code) {
                    <label class="interrupteur" [class.erreur]="etat(p.code, perm.code) === 'erreur'">
                      <input type="checkbox" [checked]="a(p, perm.code)" [disabled]="p.verrouille" (change)="basculer(p, perm.code)" />
                      <span>{{ perm.libelle }}</span> <code>{{ perm.code }}</code></label>
                  }
                </div>
              }
            }
          }
        }
      </div>

      <div class="card">
        <h2>Droits par utilisateur</h2>
        <p class="sub">Accorder ou retirer une permission à une personne, en plus de son profil, éventuellement jusqu'à une date.</p>
        <div class="row"><input [ngModel]="chercheCompte()" (ngModelChange)="chercheCompte.set($event)" placeholder="Nom ou identifiant…" style="min-width:280px" /></div>
        <div class="comptes">
          @for (u of comptesFiltres(); track u.id) { <a [routerLink]="['/admin/droits', u.id]">{{ u.nom }} <span class="sub">({{ u.login }})</span></a> }
        </div>
      </div>
    </div>
  `,
  styles: `
    .form { border-top: 4px solid var(--orange); }
    .outils { margin-bottom: 12px; }
    .recherche { min-width: 260px; }
    .tabs-mini button { border-width: 1px; padding: 5px 12px; font-weight: 400; }
    .tabs-mini button.on { background: var(--noir); color: #fff; }
    .chk { display: inline-flex; gap: 6px; align-items: center; font-size: 13px; }
    .choix { position: relative; font-size: 13px; }
    .choix[open] > summary ~ * { display: flex; }
    .choix label { padding: 2px 0; }
    .choix[open] { background: #fff; border: 1px solid var(--border); padding: 8px; z-index: 6; }
    .grille { max-height: 70vh; overflow: auto; border: 1px solid var(--border); }
    .grille table { border-collapse: separate; border-spacing: 0; }
    .grille thead th { position: sticky; top: 0; background: #fff; z-index: 3; min-width: 120px; vertical-align: bottom; }
    .grille th.coin, .grille td.nom-perm, .grille td.nom-module { position: sticky; left: 0; background: #fff; z-index: 2; min-width: 360px; }
    .grille th.coin { z-index: 4; }
    .grille tr.module td { background: var(--surface-2); border-top: 2px solid var(--noir); }
    .grille tr.module td.nom-module { background: var(--surface-2); }
    .c { text-align: center; }
    .case { cursor: pointer; }
    td.croise, th.croise, tr.croise td { background: var(--orange-pale) !important; }
    td.erreur, .interrupteur.erreur { background: var(--danger-soft) !important; outline: 2px solid var(--danger); }
    code { font-size: 11px; color: var(--muted); margin-left: 6px; }
    .mini { font-size: 11px; }
    .plier { padding: 0 6px; text-decoration: none; }
    .bloc-module { border-left: 3px solid var(--border-fort); padding: 6px 12px; margin: 10px 0; }
    .interrupteur { display: flex; gap: 8px; align-items: center; padding: 4px 0; font-size: 13px; }
    .comptes { display: flex; flex-wrap: wrap; gap: 6px 16px; margin-top: 10px; }
  `,
})
export class MatriceDroits {
  private http = inject(HttpClient);
  matrice = signal<Matrice | null>(null);
  message = signal('');
  erreur = signal('');
  vue = signal<'matrice' | 'profil'>('matrice');
  recherche = signal('');
  differences = signal(false);
  replies = signal(new Set<string>());
  affiches = signal<string[]>([]);
  profilVue = signal<string>('gestionnaire');
  survolPerm = signal<string | null>(null);
  survolProfil = signal<string | null>(null);
  formProfil = signal(false);
  nouveau = { libelle: '', famille: 'superviseur', copie_de: null as string | null };
  comptes = signal<any[]>([]);
  chercheCompte = signal('');
  private etats = signal(new Map<string, Etat>());

  familles = computed(() => (this.matrice()?.familles ?? []).filter((f) => f.code !== 'admin'));
  profilsAffiches = computed(() => (this.matrice()?.profils ?? []).filter((p) => this.affiches().includes(p.code)));
  profilCourant = computed(() => this.matrice()?.profils.find((p) => p.code === this.profilVue()) ?? null);
  modulesFiltres = computed(() => {
    const m = this.matrice();
    if (!m) return [];
    const q = this.recherche().trim().toLowerCase();
    const profils = this.profilsAffiches();
    return m.modules.map((mod) => ({
      ...mod,
      permissions: m.permissions.filter((p) => p.module === mod.code)
        .filter((p) => !q || p.libelle.toLowerCase().includes(q) || p.code.includes(q) || mod.libelle.toLowerCase().includes(q))
        .filter((p) => this.vue() !== 'matrice' || !this.differences() || new Set(profils.map((x) => this.a(x, p.code))).size > 1),
    })).filter((mod) => mod.permissions.length);
  });
  comptesFiltres = computed(() => {
    const q = this.chercheCompte().trim().toLowerCase();
    return this.comptes().filter((u) => u.role !== 'admin' && (!q || u.nom.toLowerCase().includes(q) || u.login.toLowerCase().includes(q))).slice(0, 40);
  });

  constructor() {
    this.charger();
    this.http.get<any[]>('/api/admin/utilisateurs').subscribe({ next: (u) => this.comptes.set(u), error: () => {} });
  }

  charger() {
    this.http.get<Matrice>('/api/droits/matrice').subscribe((m) => {
      this.matrice.set(m);
      if (!this.affiches().length) this.affiches.set(m.profils.map((p) => p.code));
    });
  }
  a(p: Profil, code: string) {
    return p.verrouille || p.permissions.includes(code);
  }
  etat(profil: string, perm: string) {
    return this.etats().get(`${profil}|${perm}`);
  }
  private marquer(profil: string, perm: string, e: Etat | null) {
    const m = new Map(this.etats());
    if (e) m.set(`${profil}|${perm}`, e);
    else m.delete(`${profil}|${perm}`);
    this.etats.set(m);
  }
  estAffiche(code: string) {
    return this.affiches().includes(code);
  }
  basculerAffiche(code: string) {
    this.affiches.set(this.estAffiche(code) ? this.affiches().filter((c) => c !== code) : [...this.affiches(), code]);
  }
  plier(code: string) {
    const s = new Set(this.replies());
    if (s.has(code)) s.delete(code);
    else s.add(code);
    this.replies.set(s);
  }
  libelleFamille(f: string) {
    return this.matrice()?.familles.find((x) => x.code === f)?.libelle ?? f;
  }
  private permsModule(mod: string) {
    return (this.matrice()?.permissions ?? []).filter((p) => p.module === mod).map((p) => p.code);
  }
  compteModule(p: Profil, mod: string) {
    const perms = this.permsModule(mod);
    return `${perms.filter((c) => this.a(p, c)).length}/${perms.length}`;
  }
  etatModule(p: Profil, mod: string): 'tout' | 'partie' | 'rien' {
    const perms = this.permsModule(mod);
    const n = perms.filter((c) => this.a(p, c)).length;
    return n === perms.length ? 'tout' : n ? 'partie' : 'rien';
  }

  /** Enregistrement immédiat ; en cas d'échec, la case revient à son état et la cellule est signalée en rouge. */
  async basculer(p: Profil, code: string) {
    const accorde = !p.permissions.includes(code);
    this.appliquer(p, [code], accorde);
    this.marquer(p.code, code, 'enregistrement');
    try {
      await firstValueFrom(this.http.put(`/api/droits/profils/${p.code}/permissions/${code}`, { accorde }));
      this.marquer(p.code, code, null);
      this.erreur.set('');
    } catch (e) {
      this.appliquer(p, [code], !accorde);
      this.marquer(p.code, code, 'erreur');
      this.erreur.set(messageErreur(e));
    }
  }
  async basculerModule(p: Profil, mod: string) {
    const accorde = this.etatModule(p, mod) !== 'tout';
    const perms = this.permsModule(mod);
    const avant = [...p.permissions];
    this.appliquer(p, perms, accorde);
    try {
      await firstValueFrom(this.http.put(`/api/droits/profils/${p.code}/modules/${mod}`, { accorde }));
      this.erreur.set('');
    } catch (e) {
      p.permissions = avant;
      this.matrice.set({ ...this.matrice()! });
      perms.forEach((c) => this.marquer(p.code, c, 'erreur'));
      this.erreur.set(messageErreur(e));
    }
  }
  private appliquer(p: Profil, codes: string[], accorde: boolean) {
    const s = new Set(p.permissions);
    codes.forEach((c) => (accorde ? s.add(c) : s.delete(c)));
    p.permissions = [...s];
    this.matrice.set({ ...this.matrice()! });
  }
  async creerProfil() {
    try {
      const r = await firstValueFrom(this.http.post<any>('/api/droits/profils', this.nouveau));
      this.formProfil.set(false);
      this.affiches.set([...this.affiches(), r.code]);
      this.message.set(`Profil « ${r.libelle} » créé. Attribuez-le dans « Comptes et équipes ».`);
      this.nouveau = { libelle: '', famille: 'superviseur', copie_de: null };
      this.charger();
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
  async supprimerProfil(p: Profil) {
    if (!confirm(`Supprimer le profil « ${p.libelle} » ?`)) return;
    try {
      await firstValueFrom(this.http.delete(`/api/droits/profils/${p.code}`));
      this.charger();
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
}
