import { HttpClient } from '@angular/common/http';
import { Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { Auth, LIBELLES_ROLES, Role } from './core/auth';
import { ListeCampagnes } from './core/campagnes';
import { Icone } from './shared/icone';

interface Lien {
  lien: string;
  libelle: string | Partial<Record<Role | 'defaut', string>>;
  icone: string;
  /** Permission de la matrice des droits qui donne accès à l'écran */
  perm: string | string[];
  compteur?: 'supervision' | 'rappels';
}
interface Section { titre: string; liens: Lien[]; campagnes?: boolean }


/** Menu organisé par usage : le travail du jour, les campagnes, le paramétrage, l'analyse, l'administration. */
const MENU: Section[] = [
  {
    titre: 'Au quotidien',
    liens: [
      { lien: '/poste', libelle: 'Poste agent', icone: 'poste', perm: 'poste.sonder', compteur: 'rappels' },
      { lien: '/equipe', libelle: 'Supervision', icone: 'supervision', perm: 'supervision.suivre', compteur: 'supervision' },
      { lien: '/lancements', libelle: 'Lancements', icone: 'lancements', perm: 'lancements.consulter' },
      { lien: '/distribution', libelle: 'Distribution', icone: 'distribution', perm: 'lancements.distribuer' },
    ],
  },
  { titre: 'Campagnes', liens: [], campagnes: true },
  {
    titre: 'Paramétrage',
    liens: [
      { lien: '/sources', libelle: 'Données sources', icone: 'sources', perm: 'sources.consulter' },
      { lien: '/modeles', libelle: 'Modèles de campagne', icone: 'modeles', perm: 'modeles.consulter' },
      { lien: '/referentiels', libelle: 'Référentiels questionnaires', icone: 'referentiels', perm: 'referentiels.consulter' },
    ],
  },
  {
    titre: 'Analyse',
    liens: [{ lien: '/reporting', libelle: { agent: 'Mes chiffres', superviseur: "Chiffres de l'équipe", defaut: 'Tableaux de bord' },
      icone: 'reporting', perm: 'reporting.consulter' },
      { lien: '/causes', libelle: "Causes d'insatisfaction", icone: 'causes', perm: ['causes.consulter', 'causes.analyser', 'causes.arborescence'] }],
  },
  {
    titre: 'Administration',
    liens: [
      { lien: '/admin/utilisateurs', libelle: 'Comptes', icone: 'comptes', perm: ['admin.utilisateurs', 'admin.utilisateurs_consulter'] },
      { lien: '/admin/equipes', libelle: 'Équipes', icone: 'equipes', perm: 'admin.equipes' },
      { lien: '/admin/sites', libelle: 'Sites', icone: 'sites', perm: 'admin.sites' },
      { lien: '/admin/droits', libelle: 'Matrice des droits', icone: 'droits', perm: 'admin.droits' },
      { lien: '/admin/exclusions', libelle: "Listes d'exclusion", icone: 'exclusions', perm: 'admin.exclusions' },
      { lien: '/conservation', libelle: 'Conservation des données', icone: 'conservation', perm: 'conservation.exporter' },
      { lien: '/admin/parametres', libelle: 'Paramètres', icone: 'parametres', perm: 'admin.parametres' },
      { lien: '/admin/journal', libelle: "Journal d'audit", icone: 'journal', perm: 'admin.journal' },
    ],
  },
];

const CLE_REPLIE = 'sondoo.menu.replie';
const CLE_CAMPAGNES = 'sondoo.menu.campagnes';

function lirePreference(cle: string, defaut: boolean): boolean {
  try {
    const v = localStorage.getItem(cle);
    return v === null ? defaut : v === '1';
  } catch {
    return defaut;
  }
}
function ecrirePreference(cle: string, v: boolean) {
  try {
    localStorage.setItem(cle, v ? '1' : '0');
  } catch { /* stockage indisponible : le choix vaut pour la session */ }
}

@Component({
  selector: 'app-shell',
  imports: [RouterOutlet, RouterLink, RouterLinkActive, Icone],
  template: `
    <div class="layout" [class.replie]="replie()">
      <nav aria-label="Navigation principale">
        <a class="logo" routerLink="/" aria-label="SONDOO, Orange Mali, accueil">
          <img src="logo-orange-mali.svg" alt="" width="40" height="40" />
          @if (!replie()) {
            <span class="ident-logo">
              <span class="marque">SONDOO</span>
              <span class="baseline">Orange Mali · Sondages clients</span>
            </span>
          }
        </a>

        <div class="liens">
          @for (s of menu(); track s.titre) {
            @if (s.campagnes) {
              <div class="grp">
                <button class="grp-titre" (click)="basculerCampagnes()" [attr.aria-expanded]="campagnesOuvertes()" [title]="replie() ? 'Campagnes' : ''">
                  @if (replie()) { <app-icone nom="campagne" /> } @else {
                    <span>Campagnes</span><span class="nb">{{ campagnes().length }}</span>
                    <app-icone nom="chevron" [taille]="16" [class.tourne]="!campagnesOuvertes()" />
                  }
                </button>
                @if (campagnesOuvertes() && !replie()) {
                  @for (c of campagnes(); track c.id) {
                    <a [routerLink]="['/campagnes', c.id]" routerLinkActive="on" class="campagne" [title]="'Configurer la campagne ' + c.nom">
                      <span class="puce" aria-hidden="true"></span><span class="txt">{{ c.nom }}</span>
                      @if (!c.actif) { <span class="etat">inactive</span> }
                    </a>
                  }
                  @if (auth.peut('campagnes.creer')) {
                    <a routerLink="/modeles" [queryParams]="{ nouvelle: 1 }" class="campagne nouvelle"><span class="txt">+ Nouvelle campagne</span></a>
                  }
                }
              </div>
            } @else {
              <div class="grp">
                @if (!replie()) { <div class="grp-titre statique">{{ s.titre }}</div> } @else { <div class="separateur"></div> }
                @for (l of s.liens; track l.lien) {
                  <a [routerLink]="l.lien" routerLinkActive="on" [title]="replie() ? libelle(l) : ''">
                    <app-icone [nom]="l.icone" />
                    <span class="txt">{{ libelle(l) }}</span>
                    @if (l.compteur && compteurs()[l.compteur]) {
                      <span class="pastille" [attr.aria-label]="compteurs()[l.compteur] + ' à traiter'">{{ compteurs()[l.compteur] }}</span>
                    }
                  </a>
                }
              </div>
            }
          }
        </div>

        <div class="pied">
          <div class="moi" [title]="replie() ? (auth.utilisateur()?.nom + ' · ' + libelleRole()) : ''">
            <div class="avatar" aria-hidden="true">{{ initiales() }}</div>
            @if (!replie()) {
              <div class="ident">
                <div class="nom">{{ auth.utilisateur()?.nom }}</div>
                <div class="role">{{ libelleRole() }}</div>
              </div>
            }
          </div>
          <div class="actions">
            <button class="action" (click)="auth.deconnecter()" title="Se déconnecter"><app-icone nom="sortie" [taille]="18" />
              @if (!replie()) { <span>Se déconnecter</span> }</button>
            <button class="action" (click)="basculerMenu()" [title]="replie() ? 'Déplier le menu' : 'Réduire le menu'" [attr.aria-label]="replie() ? 'Déplier le menu' : 'Réduire le menu'">
              <app-icone [nom]="replie() ? 'deplier' : 'replier'" [taille]="18" /></button>
          </div>
        </div>
      </nav>
      <main>
        @if (voitAlertes) {
          <div class="barre">
            <div class="cloche-zone">
              <button class="cloche" [class.active]="alertesOuvertes()" (click)="basculerAlertes($event)"
                [attr.aria-expanded]="alertesOuvertes()" aria-haspopup="true"
                [attr.aria-label]="alertes().length ? alertes().length + (alertes().length > 1 ? ' alertes' : ' alerte') : 'Aucune alerte'"
                [title]="alertes().length ? alertes().length + (alertes().length > 1 ? ' alertes' : ' alerte') : 'Aucune alerte'">
                <app-icone nom="cloche" [taille]="22" />
                @if (alertes().length) {
                  <span class="badge" [class.grave]="graves() > 0">{{ alertes().length > 99 ? '99+' : alertes().length }}</span>
                }
              </button>
              @if (alertesOuvertes()) {
                <div class="panneau" role="dialog" aria-label="Alertes" (click)="$event.stopPropagation()">
                  <div class="panneau-tete">
                    <strong>Alertes</strong>
                    @if (alertes().length) {
                      <span class="sub">{{ alertes().length }} en cours{{ graves() ? ' · ' + graves() + (graves() > 1 ? ' graves' : ' grave') : '' }}</span>
                    }
                    <button class="fermer" (click)="alertesOuvertes.set(false)" aria-label="Fermer"><app-icone nom="fermer" [taille]="16" /></button>
                  </div>
                  @if (alertes().length) {
                    <ul>
                      @for (a of alertes(); track a.id) {
                        <li [class.grave]="a.niveau === 'danger'">
                          <span class="type">{{ types[a.type] ?? a.type }}</span>
                          <span class="message">{{ a.message }}</span>
                          @if (a.lancement_id) {
                            <a [routerLink]="['/lancements', a.lancement_id]" (click)="alertesOuvertes.set(false)">Voir le lancement</a>
                          }
                        </li>
                      }
                    </ul>
                  } @else {
                    <p class="vide">Aucune alerte en cours.</p>
                  }
                </div>
              }
            </div>
          </div>
        }
        <router-outlet />
      </main>
    </div>
  `,
  styles: `
    .layout { display: flex; min-height: 100vh; }
    nav { width: 248px; flex-shrink: 0; background: #000; color: #fff; display: flex; flex-direction: column;
      position: sticky; top: 0; height: 100vh; transition: width .15s; }
    .replie nav { width: 64px; }
    .logo { display: flex; align-items: center; gap: 12px; text-decoration: none; padding: 20px 16px 18px 20px; border-bottom: 1px solid #262626; }
    .logo img { display: block; width: 40px; height: 40px; flex-shrink: 0; }
    .replie .logo { justify-content: center; padding: 20px 0 18px; }
    .replie .logo img { width: 36px; height: 36px; }
    .ident-logo { min-width: 0; }
    .marque { display: block; color: #fff; font-weight: 700; font-size: 20px; letter-spacing: .06em; line-height: 1.1; }
    .baseline { display: block; color: #999; font-size: 11px; margin-top: 4px; white-space: nowrap; }

    .liens { flex: 1; overflow-y: auto; padding: 8px 0 12px; scrollbar-width: thin; scrollbar-color: #333 #000; }
    .grp { margin-top: 10px; }
    .grp-titre { display: flex; align-items: center; gap: 6px; width: 100%; padding: 8px 20px 6px; background: none; border: none;
      font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .08em; color: #999; cursor: pointer; }
    .grp-titre.statique { cursor: default; }
    button.grp-titre:hover:not(:disabled) { background: none; color: #fff; }
    .grp-titre .nb { background: #262626; color: #ccc; padding: 0 6px; font-size: 11px; letter-spacing: 0; }
    .grp-titre app-icone { margin-left: auto; transition: transform .15s; }
    .grp-titre app-icone.tourne { transform: rotate(-90deg); }
    .replie .grp-titre { justify-content: center; padding: 10px 0; color: #fff; }
    .replie .grp-titre app-icone { margin: 0; }
    .separateur { height: 1px; background: #262626; margin: 4px 14px 6px; }

    nav a:not(.logo) { display: flex; align-items: center; gap: 12px; color: #fff; text-decoration: none; padding: 9px 16px;
      border-left: 4px solid transparent; font-size: 14px; position: relative; }
    nav a:not(.logo):hover { background: #1a1a1a; color: var(--orange); }
    nav a.on { border-left-color: var(--orange); color: var(--orange); font-weight: 700; background: #141414; }
    nav a:focus-visible, nav button:focus-visible { outline: 2px solid var(--orange); outline-offset: -2px; box-shadow: none; }
    .txt { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .replie nav a:not(.logo) { justify-content: center; padding: 11px 0; }
    .replie .txt { display: none; }
    a.campagne { padding: 7px 16px 7px 24px; font-size: 13px; color: #ccc; }
    .puce { width: 8px; height: 8px; border: 2px solid #666; flex-shrink: 0; }
    a.campagne.on .puce, a.campagne:hover .puce { border-color: var(--orange); background: var(--orange); }
    a.campagne.nouvelle { color: #999; font-style: italic; }
    .etat { font-size: 11px; color: #888; }
    .pastille { background: var(--orange); color: #000; font-size: 11px; font-weight: 700; min-width: 20px; height: 20px; padding: 0 6px;
      display: grid; place-items: center; }
    .replie .pastille { position: absolute; top: 4px; right: 8px; min-width: 16px; height: 16px; font-size: 10px; padding: 0 3px; }

    .pied { border-top: 1px solid #262626; padding: 14px 16px 12px; }
    .replie .pied { padding: 14px 0 12px; }
    .moi { display: flex; gap: 12px; align-items: center; }
    .replie .moi { justify-content: center; }
    .avatar { width: 36px; height: 36px; flex-shrink: 0; background: var(--orange); color: #000; font-weight: 700; display: grid; place-items: center; font-size: 14px; }
    .ident { min-width: 0; }
    .nom { color: #fff; font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .role { font-size: 12px; color: #999; }
    .actions { display: flex; gap: 4px; margin-top: 12px; }
    .replie .actions { flex-direction: column; align-items: center; }
    button.action { display: flex; align-items: center; gap: 8px; border: 1px solid #333; background: #000; color: #fff; padding: 6px 10px;
      font-weight: 400; font-size: 13px; }
    button.action:first-child { flex: 1; }
    .replie button.action:first-child { flex: none; }
    button.action:hover:not(:disabled) { background: #1a1a1a; border-color: var(--orange); color: var(--orange); }

    main { flex: 1; min-width: 0; }
    .barre { position: sticky; top: 0; z-index: 20; height: 52px; display: flex; justify-content: flex-end; align-items: center;
      padding: 0 24px; background: var(--surface); border-bottom: 1px solid var(--border); }
    .cloche-zone { position: relative; }
    button.cloche { position: relative; display: grid; place-items: center; width: 40px; height: 40px; padding: 0;
      background: none; border: 1px solid transparent; color: #000; }
    button.cloche:hover:not(:disabled), button.cloche.active { background: var(--surface-2); border-color: var(--border); color: #000; }
    .badge { position: absolute; top: 2px; right: 0; min-width: 18px; height: 18px; padding: 0 4px; display: grid; place-items: center;
      background: var(--orange); color: #000; font-size: 11px; font-weight: 700; line-height: 1; }
    .badge.grave { background: var(--danger); color: #fff; }
    .panneau { position: absolute; top: calc(100% + 8px); right: 0; width: min(420px, calc(100vw - 32px)); max-height: 70vh;
      display: flex; flex-direction: column; background: var(--surface); border: 1px solid var(--border-fort);
      border-top: 4px solid var(--orange); box-shadow: 0 8px 24px rgba(0, 0, 0, .15); }
    .panneau-tete { display: flex; align-items: center; gap: 10px; padding: 12px 12px 12px 16px; border-bottom: 1px solid var(--border); }
    .panneau-tete strong { font-size: 15px; }
    .panneau-tete .sub { flex: 1; }
    button.fermer { margin-left: auto; display: grid; place-items: center; width: 28px; height: 28px; padding: 0; background: none; border: none; color: var(--muted); }
    button.fermer:hover:not(:disabled) { background: var(--surface-2); color: #000; }
    .panneau ul { list-style: none; margin: 0; padding: 0; overflow-y: auto; }
    .panneau li { display: flex; flex-direction: column; gap: 3px; padding: 12px 16px; border-bottom: 1px solid var(--border);
      border-left: 4px solid var(--warn-fill); font-size: 13px; }
    .panneau li:last-child { border-bottom: none; }
    .panneau li.grave { border-left-color: var(--danger); background: var(--danger-soft); }
    .panneau .type { font-weight: 700; font-size: 12px; text-transform: uppercase; letter-spacing: .04em; }
    .panneau li.grave .type { color: var(--danger-texte); }
    .panneau li a { align-self: flex-start; font-weight: 700; font-size: 13px; }
    .vide { padding: 20px 16px; margin: 0; color: var(--muted); }
  `,
})
export class Shell {
  auth = inject(Auth);
  private http = inject(HttpClient);
  private liste = inject(ListeCampagnes);
  campagnes = this.liste.campagnes;
  alertes = signal<any[]>([]);
  alertesOuvertes = signal(false);
  compteurs = signal<Record<string, number>>({});
  replie = signal(lirePreference(CLE_REPLIE, false));
  campagnesOuvertes = signal(lirePreference(CLE_CAMPAGNES, true));
  graves = computed(() => this.alertes().filter((a) => a.niveau === 'danger').length);
  types: Partial<Record<string, string>> = {
    ligne_en_retard: 'Ligne en retard', file_bientot_vide: 'File bientôt vide', rappel_en_souffrance: 'Rappel en souffrance',
    joignabilite_anormale: 'Joignabilité anormale', issues_suspectes: 'Issues suspectes', donnees_manquantes: 'Données manquantes',
  };

  menu = computed(() => {
    const r = this.auth.role();
    if (!r) return [];
    return MENU.map((s) => ({ ...s, liens: s.liens.filter((l) => this.auth.peut(...([] as string[]).concat(l.perm))) }))
      .filter((s) => (s.campagnes ? this.auth.peut('campagnes.consulter') && this.campagnes().length > 0 : s.liens.length > 0));
  });
  initiales = computed(() => (this.auth.utilisateur()?.nom ?? '').split(/\s+/).filter(Boolean).slice(0, 2).map((m) => m[0]).join('').toUpperCase());
  /** Profil de la matrice des droits et site de rattachement */
  libelleRole = computed(() => {
    const u = this.auth.utilisateur();
    if (!u) return '';
    const profil = u.profil_libelle ?? LIBELLES_ROLES[u.role];
    return u.site ? `${profil} · ${u.site.nom}` : profil;
  });

  voitAlertes = this.auth.peut('supervision.suivre');

  constructor() {
    const minuteurs: ReturnType<typeof setInterval>[] = [];
    // Le panneau des alertes se ferme au clic ailleurs ou avec Échap
    const fermer = (e: Event) => {
      if (e instanceof KeyboardEvent && e.key !== 'Escape') return;
      this.alertesOuvertes.set(false);
    };
    document.addEventListener('click', fermer);
    document.addEventListener('keydown', fermer);
    inject(DestroyRef).onDestroy(() => {
      document.removeEventListener('click', fermer);
      document.removeEventListener('keydown', fermer);
    });
    if (this.voitAlertes) {
      this.liste.recharger();
      // Les alertes sont calculées par le serveur ; l'écran les relit au rythme des autres écrans de suivi
      const lireAlertes = () => this.http.get<any[]>('/api/supervision/alertes').subscribe({ next: (a) => this.alertes.set(a), error: () => {} });
      lireAlertes();
      minuteurs.push(setInterval(lireAlertes, 30_000));
    }
    const lireCompteurs = () => {
      if (this.auth.peut('supervision.suivre')) {
        this.http.get<any>('/api/supervision/equipe').subscribe({
          next: (e) => this.compteurs.update((c) => ({ ...c, supervision: (e.a_controler ?? 0) + (e.signalements ?? 0) })), error: () => {} });
      }
      if (this.auth.peut('poste.sonder')) {
        this.http.get<any[]>('/api/agent/rappels').subscribe({ next: (r) => this.compteurs.update((c) => ({ ...c, rappels: r.length })), error: () => {} });
      }
    };
    lireCompteurs();
    minuteurs.push(setInterval(lireCompteurs, 60_000));
    inject(DestroyRef).onDestroy(() => minuteurs.forEach(clearInterval));
  }

  libelle(l: Lien): string {
    if (typeof l.libelle === 'string') return l.libelle;
    const r = this.auth.role();
    return (r && l.libelle[r]) || l.libelle.defaut || '';
  }
  basculerAlertes(e: Event) {
    e.stopPropagation();
    this.alertesOuvertes.set(!this.alertesOuvertes());
  }
  basculerMenu() {
    this.replie.set(!this.replie());
    ecrirePreference(CLE_REPLIE, this.replie());
  }
  basculerCampagnes() {
    if (this.replie()) {
      // Menu réduit : l'icône des campagnes déplie le menu sur la liste
      this.basculerMenu();
      this.campagnesOuvertes.set(true);
    } else {
      this.campagnesOuvertes.set(!this.campagnesOuvertes());
    }
    ecrirePreference(CLE_CAMPAGNES, this.campagnesOuvertes());
  }
}
