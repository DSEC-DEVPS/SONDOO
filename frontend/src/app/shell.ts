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
        <a class="logo" routerLink="/" aria-label="SONDOO, accueil">
          <span class="marque">SONDOO</span>
          <span class="baseline">Sondages clients</span>
        </a>
        @for (s of menu(); track s.titre) {
          <div class="grp">{{ s.titre }}</div>
          @for (l of s.liens; track l.lien) {
            <a [routerLink]="l.lien" routerLinkActive="on">{{ l.libelle }}</a>
          }
          @if (s.titre === 'Pilotage') {
            @for (c of campagnes(); track c.id) {
              <a [routerLink]="['/campagnes', c.id]" routerLinkActive="on" class="sub-l">{{ c.nom }}</a>
            }
          }
        }
        <div class="spacer"></div>
        <div class="moi">
          <div class="avatar" aria-hidden="true">{{ initiales() }}</div>
          <div>
            <div class="nom">{{ auth.utilisateur()?.nom }}</div>
            <div class="role">{{ libelleRole() }}</div>
            <button class="ghost" (click)="auth.deconnecter()">Se déconnecter</button>
          </div>
        </div>
      </nav>
      <main>
        @if (alertes().length) {
          <div class="bandeau" [class.grave]="graves() > 0">
            <button class="resume" (click)="alertesOuvertes.set(!alertesOuvertes())" [attr.aria-expanded]="alertesOuvertes()">
              <span class="compte">{{ alertes().length }}</span>
              <span class="titre">{{ alertes().length > 1 ? 'alertes' : 'alerte' }}</span>
              <span class="msg">{{ alertes()[0].message }}</span>
              <span class="fleche">{{ alertesOuvertes() ? 'Masquer' : 'Tout voir' }}</span>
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
    nav { width: 232px; flex-shrink: 0; background: #000; color: #fff; display: flex; flex-direction: column;
      padding: 0 0 16px; position: sticky; top: 0; height: 100vh; overflow-y: auto; }
    .logo { display: block; text-decoration: none; padding: 22px 20px 20px; border-bottom: 1px solid #262626; margin-bottom: 8px; }
    .marque { display: block; color: #fff; font-weight: 700; font-size: 22px; letter-spacing: .06em; }
    .marque::after { content: ''; display: block; width: 32px; height: 4px; background: var(--orange); margin-top: 6px; }
    .baseline { display: block; color: #999; font-size: 12px; margin-top: 8px; }
    .grp { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .08em; color: #999; padding: 16px 20px 6px; }
    nav a:not(.logo) { color: #fff; text-decoration: none; padding: 9px 20px 9px 16px; display: block; border-left: 4px solid transparent; font-size: 14px; }
    nav a.sub-l { font-size: 13px; color: #ccc; padding-left: 28px; }
    nav a:not(.logo):hover { background: #1a1a1a; color: var(--orange); }
    nav a.on { border-left-color: var(--orange); color: var(--orange); font-weight: 700; background: #141414; }
    nav a:focus-visible { outline: 2px solid var(--orange); outline-offset: -2px; box-shadow: none; }
    .spacer { flex: 1; }
    .moi { border-top: 1px solid #262626; padding: 16px 20px 0; display: flex; gap: 12px; align-items: flex-start; }
    .avatar { width: 36px; height: 36px; flex-shrink: 0; background: var(--orange); color: #000; font-weight: 700; display: grid; place-items: center; font-size: 14px; }
    .nom { color: #fff; font-weight: 700; }
    .role { font-size: 12px; color: #999; margin: 2px 0 6px; }
    .moi button.ghost { padding: 0; color: #fff; font-size: 13px; }
    .moi button.ghost:hover { color: var(--orange); }
    main { flex: 1; min-width: 0; }
    .bandeau { background: var(--warn-soft); border-bottom: 1px solid #f3dc85; border-left: 6px solid var(--warn-fill); padding: 0 24px; }
    .bandeau.grave { background: var(--danger-soft); border-left-color: var(--danger); border-bottom-color: #f2c7bb; }
    .bandeau .resume { display: flex; gap: 10px; align-items: center; width: 100%; border: none; background: none; padding: 10px 0;
      text-align: left; font-weight: 400; color: #000; white-space: normal; }
    .bandeau .resume:hover { background: none; color: #000; }
    .compte { background: #000; color: #fff; font-weight: 700; min-width: 24px; height: 24px; display: grid; place-items: center; font-size: 12px; padding: 0 6px; }
    .titre { font-weight: 700; }
    .msg { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .fleche { font-weight: 700; text-decoration: underline; white-space: nowrap; }
    .bandeau ul { margin: 0 0 12px; padding-left: 18px; font-size: 13px; }
    .bandeau li { margin: 6px 0; }
    .bandeau li.grave { color: var(--danger-texte); }
    .bandeau .type { font-weight: 700; margin-right: 4px; }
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
  initiales = computed(() => (this.auth.utilisateur()?.nom ?? '').split(/\s+/).filter(Boolean).slice(0, 2).map((m) => m[0]).join('').toUpperCase());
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
