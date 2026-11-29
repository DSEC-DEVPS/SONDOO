import { Routes } from '@angular/router';
import { connecte, roles } from './core/auth';
import { Shell } from './shell';

const PILOTAGE = ['gestionnaire', 'responsable'] as const;
const SUIVI = ['admin', 'gestionnaire', 'responsable', 'superviseur'] as const;

export const routes: Routes = [
  { path: 'connexion', loadComponent: () => import('./pages/connexion').then((m) => m.Connexion) },
  { path: 'mot-de-passe', loadComponent: () => import('./pages/mot-de-passe').then((m) => m.MotDePasse) },
  {
    path: '',
    component: Shell,
    canActivate: [connecte],
    children: [
      { path: '', pathMatch: 'full', loadComponent: () => import('./pages/accueil').then((m) => m.Accueil) },
      { path: 'sources', canActivate: [roles('admin', ...PILOTAGE)], loadComponent: () => import('./pages/pilotage/sources').then((m) => m.Sources) },
      { path: 'campagnes/:id', canActivate: [roles(...SUIVI)], loadComponent: () => import('./pages/pilotage/campagne').then((m) => m.CampagnePage) },
      { path: 'modeles', canActivate: [roles(...SUIVI)], loadComponent: () => import('./pages/pilotage/modeles').then((m) => m.Modeles) },
      { path: 'modeles/:id', canActivate: [roles(...SUIVI)], loadComponent: () => import('./pages/pilotage/modele').then((m) => m.ModelePage) },
      { path: 'referentiels', canActivate: [roles(...SUIVI)], loadComponent: () => import('./pages/pilotage/referentiels').then((m) => m.Referentiels) },
      { path: 'lancements', canActivate: [roles(...SUIVI)], loadComponent: () => import('./pages/pilotage/lancements').then((m) => m.Lancements) },
      { path: 'lancements/:id', canActivate: [roles(...SUIVI)], loadComponent: () => import('./pages/pilotage/lancement').then((m) => m.LancementPage) },
      { path: 'poste', canActivate: [roles('agent', 'superviseur')], loadComponent: () => import('./pages/agent/poste').then((m) => m.Poste) },
      { path: 'equipe', canActivate: [roles('superviseur', ...PILOTAGE, 'admin')], loadComponent: () => import('./pages/supervision/equipe').then((m) => m.EquipePage) },
      { path: 'admin/utilisateurs', canActivate: [roles('admin')], loadComponent: () => import('./pages/admin/utilisateurs').then((m) => m.Utilisateurs) },
      { path: 'admin/exclusions', canActivate: [roles('admin')], loadComponent: () => import('./pages/admin/exclusions').then((m) => m.Exclusions) },
      { path: 'reporting', loadComponent: () => import('./pages/reporting/reporting').then((m) => m.Reporting) },
      { path: 'conservation', canActivate: [roles('admin', 'responsable')], loadComponent: () => import('./pages/admin/conservation').then((m) => m.Conservation) },
      { path: 'admin/parametres', canActivate: [roles('admin')], loadComponent: () => import('./pages/admin/parametres').then((m) => m.Parametres) },
      { path: 'admin/journal', canActivate: [roles('admin', 'responsable')], loadComponent: () => import('./pages/admin/journal').then((m) => m.Journal) },
    ],
  },
  { path: '**', redirectTo: '' },
];
