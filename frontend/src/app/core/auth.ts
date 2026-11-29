import { HttpClient, HttpErrorResponse, HttpInterceptorFn, HttpRequest } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { Observable, catchError, firstValueFrom, from, switchMap, throwError } from 'rxjs';

export type Role = 'admin' | 'gestionnaire' | 'responsable' | 'superviseur' | 'agent' | 'lecteur';

export interface Utilisateur {
  id: number;
  login: string;
  nom: string;
  role: Role;
  matricule: string | null;
  equipe_id: number | null;
  doit_changer_mdp: boolean;
  profil?: string;
  profil_libelle?: string;
  /** Droits effectifs (matrice des droits, dérogations comprises) */
  permissions?: string[];
  site?: { id: number; nom: string; vision_globale: boolean } | null;
  vision_globale?: boolean;
}

interface ReponseJetons {
  jeton: string;
  inactivite_minutes?: number;
  expire_dans: number;
  utilisateur: Utilisateur;
}

export const LIBELLES_ROLES: Record<Role, string> = {
  admin: 'Administrateur',
  gestionnaire: 'Gestionnaire de campagnes',
  responsable: 'Responsable des campagnes',
  superviseur: 'Superviseur sondage',
  agent: 'Agent sondeur',
  lecteur: 'Lecteur',
};

/** Déconnexion après inactivité : 30 minutes, ou la valeur de l'écran Paramètres reçue à la connexion. */
let INACTIVITE_MS = 30 * 60 * 1000;

@Injectable({ providedIn: 'root' })
export class Auth {
  private http = inject(HttpClient);
  private router = inject(Router);
  private jeton: string | null = null;
  private timerRenouvellement?: ReturnType<typeof setTimeout>;
  private derniereActivite = Date.now();
  private dernierSignal = 0;
  private renouvellementEnCours: Promise<boolean> | null = null;

  readonly utilisateur = signal<Utilisateur | null>(null);
  readonly role = computed(() => this.utilisateur()?.role ?? null);

  constructor() {
    for (const ev of ['mousedown', 'keydown', 'touchstart']) {
      window.addEventListener(ev, () => this.activite(), { passive: true });
    }
    setInterval(() => {
      if (this.utilisateur() && Date.now() - this.derniereActivite > INACTIVITE_MS) {
        this.deconnecter(`Déconnecté après ${INACTIVITE_MS / 60000} minutes sans activité.`);
      }
    }, 30_000);
  }

  get token() {
    return this.jeton;
  }

  /** Permission de la matrice des droits (dérogations comprises) : l'écran ne montre que ce qui est permis. */
  peut(...codes: string[]) {
    const p = this.utilisateur()?.permissions ?? [];
    return codes.some((c) => p.includes(c));
  }

  /** Famille du profil : l'un des 6 rôles d'origine. L'administrateur peut tout faire. */
  a(...roles: Role[]) {
    const r = this.role();
    return !!r && (r === 'admin' || roles.includes(r));
  }

  /** Rôle exact, pour adapter l'affichage (périmètre de l'agent, du superviseur, anonymisation du lecteur). */
  est(...roles: Role[]) {
    const r = this.role();
    return !!r && roles.includes(r);
  }

  async connecter(login: string, motDePasse: string) {
    const r = await firstValueFrom(
      this.http.post<ReponseJetons>('/api/auth/connexion', { login, mot_de_passe: motDePasse }, { withCredentials: true }),
    );
    this.appliquer(r);
  }

  /** Tente de reprendre la session grâce au cookie de rafraîchissement (HttpOnly). */
  restaurer(): Promise<boolean> {
    return this.renouveler();
  }

  renouveler(): Promise<boolean> {
    if (!this.renouvellementEnCours) {
      this.renouvellementEnCours = firstValueFrom(
        this.http.post<ReponseJetons>('/api/auth/rafraichir', {}, { withCredentials: true }),
      )
        .then((r) => {
          this.appliquer(r);
          return true;
        })
        .catch(() => {
          this.effacer();
          return false;
        })
        .finally(() => (this.renouvellementEnCours = null));
    }
    return this.renouvellementEnCours;
  }

  async deconnecter(message?: string) {
    try {
      await firstValueFrom(this.http.post('/api/auth/deconnexion', {}, { withCredentials: true }));
    } catch {
      /* la session est de toute façon effacée */
    }
    this.effacer();
    this.router.navigate(['/connexion'], { queryParams: message ? { message } : {} });
  }

  private appliquer(r: ReponseJetons) {
    this.jeton = r.jeton;
    if (r.inactivite_minutes) INACTIVITE_MS = r.inactivite_minutes * 60 * 1000;
    this.utilisateur.set(r.utilisateur);
    this.derniereActivite = Date.now();
    clearTimeout(this.timerRenouvellement);
    // Le jeton d'accès dure 15 minutes : on le renouvelle une minute avant, tant que l'utilisateur est actif.
    this.timerRenouvellement = setTimeout(() => {
      if (Date.now() - this.derniereActivite < INACTIVITE_MS) this.renouveler();
    }, Math.max((r.expire_dans - 60) * 1000, 10_000));
  }

  private effacer() {
    this.jeton = null;
    this.utilisateur.set(null);
    clearTimeout(this.timerRenouvellement);
  }

  private activite() {
    this.derniereActivite = Date.now();
    if (this.jeton && Date.now() - this.dernierSignal > 5 * 60 * 1000) {
      this.dernierSignal = Date.now();
      this.http.post('/api/auth/activite', {}, { withCredentials: true }).subscribe({ error: () => {} });
    }
  }
}

export const authInterceptor: HttpInterceptorFn = (req, next) => {
  const auth = inject(Auth);
  const avecJeton = (r: HttpRequest<unknown>) =>
    auth.token && !r.url.startsWith('/api/auth/connexion') && !r.url.startsWith('/api/auth/rafraichir')
      ? r.clone({ setHeaders: { Authorization: `Bearer ${auth.token}` }, withCredentials: true })
      : r;
  return next(avecJeton(req)).pipe(
    catchError((err: HttpErrorResponse) => {
      if (err.status !== 401 || req.url.startsWith('/api/auth/')) return throwError(() => err);
      return from(auth.renouveler()).pipe(
        switchMap((ok): Observable<any> => (ok ? next(avecJeton(req)) : throwError(() => err))),
      );
    }),
  );
};

export const connecte: CanActivateFn = async () => {
  const auth = inject(Auth);
  const router = inject(Router);
  if (auth.utilisateur() || (await auth.restaurer())) {
    if (auth.utilisateur()?.doit_changer_mdp) return router.parseUrl('/mot-de-passe');
    return true;
  }
  return router.parseUrl('/connexion');
};

export const roles =
  (...autorises: Role[]): CanActivateFn =>
  () => {
    const auth = inject(Auth);
    return auth.a(...autorises) || inject(Router).parseUrl('/');
  };

/** Garde de route : l'une de ces permissions suffit. */
export const permis =
  (...codes: string[]): CanActivateFn =>
  () => {
    const auth = inject(Auth);
    return auth.peut(...codes) || inject(Router).parseUrl('/');
  };

/** Message d'erreur lisible depuis une réponse de l'API. */
export function messageErreur(e: unknown): string {
  const err = e as HttpErrorResponse;
  const d = err?.error?.detail;
  if (typeof d === 'string') return d;
  if (Array.isArray(d)) return d.map((x) => x.msg).join(' ; ');
  if (err?.status === 0) return 'Serveur injoignable. Vérifiez votre connexion.';
  return err?.message ?? 'Erreur inattendue.';
}
