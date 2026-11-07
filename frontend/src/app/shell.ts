import { HttpClient } from '@angular/common/http';
import { Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { Auth, LIBELLES_ROLES, Role } from './core/auth';

interface Lien { lien: string; libelle: string; roles: Role[] }

const MENU: { titre: string; liens: Lien[] }[] = [
  {
    titre: 'Pilotage',
    liens: [
      { lien: '/lancements', libelle: 'Lancements', roles: ['admin', 'gestionnaire', 'responsable', 'superviseur'] },
      { lien: '/sources', libelle: 'Données sources', roles: ['admin', 'gestionnaire', 'responsable'] },
      { lien: '/referentiels', libelle: 'Référentiels', roles: ['admin', 'gestionnaire', 'responsable', 'superviseur'] },
    ],
  },
  {
    titre: 'Équipe sondage',
    liens: [
      { lien: '/poste', libelle: 'Poste agent', roles: ['agent', 'superviseur'] },
      { lien: '/equipe', libelle: 'Supervision', roles: ['superviseur', 'gestionnaire', 'responsable', 'admin'] },
    ],
  },
  {
    titre: 'Reporting',
    liens: [{ lien: '/reporting', libelle: 'Tableaux de bord', roles: ['admin', 'gestionnaire', 'responsable', 'superviseur', 'agent', 'lecteur'] }],
  },
  {
    titre: 'Administration',
    liens: [
      { lien: '/conservation', libelle: 'Conservation des données', roles: ['admin', 'responsable'] },
      { lien: '/admin/utilisateurs', libelle: 'Comptes et équipes', roles: ['admin'] },
      { lien: '/admin/exclusions', libelle: 'PERMANENT et DEJA SONDE', roles: ['admin'] },
      { lien: '/admin/journal', libelle: "Journal d'audit", roles: ['admin', 'responsable'] },
    ],
  },
];

@Component({
  selector: 'app-shell',
  imports: [RouterOutlet, RouterLink, RouterLinkActive],
  template: `
    <div class="layout">
      <nav>
        <a class="logo" routerLink="/">SONDOO</a>
        @for (s of menu(); track s.titre) {
          <div class="grp">{{ s.titre }}</div>
          @for (l of s.liens; track l.lien) {
            <a [routerLink]="l.lien" routerLinkActive="on">{{ l.libelle }}</a>
          }
          @if (s.titre === 'Pilotage') {
            @for (c of campagnes(); track c.id) {
              <a [routerLink]="['/campagnes', c.id]" routerLinkActive="on" class="sub-l">Campagne {{ c.nom }}</a>
            }
          }
        }
        <div class="spacer"></div>
        <div class="moi">
          <div class="nom">{{ auth.utilisateur()?.nom }}</div>
          <div class="role">{{ libelleRole() }}</div>
          <button class="ghost" (click)="auth.deconnecter()">Se déconnecter</button>
        </div>
      </nav>
      <main>
        @if (alertes().length) {
          <div class="bandeau" [class.ouvert]="alertesOuvertes()">
            <button class="ghost resume" (click)="alertesOuvertes.set(!alertesOuvertes())">
              <span class="badge" [class.danger]="graves() > 0" [class.warn]="graves() === 0">{{ alertes().length }}</span>
              {{ alertes().length > 1 ? 'alertes' : 'alerte' }} : {{ alertes()[0].message }} {{ alertesOuvertes() ? '▲' : '▼' }}
            </button>
            @if (alertesOuvertes()) {
              <ul>
                @for (a of alertes(); track a.id) {
                  <li [class.grave]="a.niveau === 'danger'">
                    <span class="type">{{ types[a.type] ?? a.type }}</span> {{ a.message }}
                    @if (a.lancement_id) { <a [routerLink]="['/lancements', a.lancement_id]">voir le lancement</a> }
                  </li>
                }
              </ul>
            }
          </div>
        }
        <router-outlet />
      </main>
    </div>
  `,
  styles: `
    .layout { display: flex; min-height: 100vh; }
    nav { width: 220px; flex-shrink: 0; background: #17202c; color: #c9d1dc; display: flex; flex-direction: column; padding: 16px 10px; position: sticky; top: 0; height: 100vh; overflow-y: auto; }
    .logo { color: #fff; font-weight: 700; font-size: 18px; letter-spacing: .08em; text-decoration: none; padding: 4px 10px 14px; }
    .grp { font-size: 11px; text-transform: uppercase; letter-spacing: .06em; color: #7f8b9b; padding: 14px 10px 4px; }
    nav a:not(.logo) { color: #c9d1dc; text-decoration: none; padding: 7px 10px; border-radius: 6px; display: block; }
    nav a.sub-l { font-size: 13px; }
    nav a:hover { background: #222d3b; }
    nav a.on { background: #2a3a50; color: #fff; }
    .spacer { flex: 1; }
    .moi { border-top: 1px solid #2a3442; padding: 12px 10px 0; }
    .nom { color: #fff; font-weight: 600; }
    .role { font-size: 12px; color: #8a96a6; margin-bottom: 6px; }
    .moi button { padding: 4px 0; color: #9cc0ff; }
    main { flex: 1; min-width: 0; }
    .bandeau { background: var(--warn-soft); border-bottom: 1px solid #f0d9a8; padding: 4px 16px; }
    .bandeau .resume { color: var(--warn); text-align: left; white-space: normal; padding: 6px 0; }
    .bandeau ul { margin: 0 0 8px; padding-left: 18px; font-size: 13px; }
    .bandeau li { margin: 4px 0; }
    .bandeau li.grave { color: var(--danger); }
    .bandeau .type { font-weight: 600; margin-right: 4px; }
    .bandeau a { margin-left: 6px; }
  `,
})
export class Shell {
  auth = inject(Auth);
  private http = inject(HttpClient);
  campagnes = signal<{ id: number; nom: string }[]>([]);
  alertes = signal<any[]>([]);
  alertesOuvertes = signal(false);
  graves = computed(() => this.alertes().filter((a) => a.niveau === 'danger').length);
  types: Partial<Record<string, string>> = {
    ligne_en_retard: 'Ligne en retard', file_bientot_vide: 'File bientôt vide', rappel_en_souffrance: 'Rappel en souffrance',
    joignabilite_anormale: 'Joignabilité anormale', issues_suspectes: 'Issues suspectes', donnees_manquantes: 'Données manquantes',
  };

  menu = computed(() => {
    const r = this.auth.role();
    return MENU.map((s) => ({ ...s, liens: s.liens.filter((l) => r && l.roles.includes(r)) })).filter((s) => s.liens.length);
  });
  libelleRole = computed(() => (this.auth.role() ? LIBELLES_ROLES[this.auth.role()!] : ''));

  constructor() {
    if (this.auth.a('admin', 'gestionnaire', 'responsable', 'superviseur')) {
      this.http.get<{ id: number; nom: string }[]>('/api/campagnes').subscribe((c) => this.campagnes.set(c));
      // Les alertes sont calculées par le serveur ; l'écran les relit au rythme des autres écrans de suivi
      const lire = () => this.http.get<any[]>('/api/supervision/alertes').subscribe({ next: (a) => this.alertes.set(a), error: () => {} });
      lire();
      const t = setInterval(lire, 30_000);
      inject(DestroyRef).onDestroy(() => clearInterval(t));
    }
  }
}
