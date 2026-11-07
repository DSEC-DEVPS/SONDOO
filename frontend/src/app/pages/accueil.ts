import { Component, inject } from '@angular/core';
import { Router } from '@angular/router';
import { Auth } from '../core/auth';

/** Redirige chaque rôle vers son espace de travail. */
@Component({
  selector: 'app-accueil',
  template: `
    <div class="page">
      <h1>Bienvenue, {{ auth.utilisateur()?.nom }}</h1>
      
    </div>
  `,
})
export class Accueil {
  auth = inject(Auth);
  constructor() {
    const cible: Record<string, string> = {
      agent: '/poste', superviseur: '/equipe', gestionnaire: '/lancements', responsable: '/lancements', admin: '/admin/utilisateurs', lecteur: '/reporting',
    };
    const r = this.auth.role();
    if (r && cible[r]) inject(Router).navigateByUrl(cible[r]);
  }
}
