import { Routes } from '@angular/router';
import { connecte, permis } from './core/auth';
import { Shell } from './shell';


export const routes: Routes = [
  { path: 'connexion', loadComponent: () => import('./pages/connexion').then((m) => m.Connexion) },
  { path: 'mot-de-passe', loadComponent: () => import('./pages/mot-de-passe').then((m) => m.MotDePasse) },
  {
    path: '',
    component: Shell,
    canActivate: [connecte],
    children: [
      { path: '', pathMatch: 'full', loadComponent: () => import('./pages/accueil').then((m) => m.Accueil) },
      { path: 'sources', canActivate: [permis('sources.consulter')], loadComponent: () => import('./pages/pilotage/sources').then((m) => m.Sources) },
      { path: 'campagnes/:id', canActivate: [permis('campagnes.consulter')], loadComponent: () => import('./pages/pilotage/campagne').then((m) => m.CampagnePage) },
      { path: 'modeles', canActivate: [permis('modeles.consulter')], loadComponent: () => import('./pages/pilotage/modeles').then((m) => m.Modeles) },
      { path: 'modeles/:id', canActivate: [permis('modeles.consulter')], loadComponent: () => import('./pages/pilotage/modele').then((m) => m.ModelePage) },
      { path: 'referentiels', canActivate: [permis('referentiels.consulter')], loadComponent: () => import('./pages/pilotage/referentiels').then((m) => m.Referentiels) },
      { path: 'lancements', canActivate: [permis('lancements.consulter')], loadComponent: () => import('./pages/pilotage/lancements').then((m) => m.Lancements) },
      { path: 'lancements/:id', canActivate: [permis('lancements.consulter')], loadComponent: () => import('./pages/pilotage/lancement').then((m) => m.LancementPage) },
      { path: 'poste', canActivate: [permis('poste.sonder')], loadComponent: () => import('./pages/agent/poste').then((m) => m.Poste) },
      { path: 'equipe', canActivate: [permis('supervision.suivre')], loadComponent: () => import('./pages/supervision/equipe').then((m) => m.EquipePage) },
      { path: 'admin/utilisateurs', canActivate: [permis('admin.utilisateurs', 'admin.utilisateurs_consulter')], loadComponent: () => import('./pages/admin/utilisateurs').then((m) => m.Utilisateurs) },
      { path: 'admin/utilisateurs/:id', canActivate: [permis('admin.utilisateurs')], loadComponent: () => import('./pages/admin/compte').then((m) => m.Compte) },
      { path: 'admin/equipes', canActivate: [permis('admin.equipes')], loadComponent: () => import('./pages/admin/equipes').then((m) => m.Equipes) },
      { path: 'distribution', canActivate: [permis('lancements.distribuer')], loadComponent: () => import('./pages/pilotage/distribution').then((m) => m.Distribution) },
      { path: 'admin/exclusions', canActivate: [permis('admin.exclusions')], loadComponent: () => import('./pages/admin/exclusions').then((m) => m.Exclusions) },
      { path: 'reporting', loadComponent: () => import('./pages/reporting/reporting').then((m) => m.Reporting) },
      { path: 'causes', canActivate: [permis('causes.consulter', 'causes.analyser', 'causes.arborescence')], loadComponent: () => import('./pages/causes/causes').then((m) => m.Causes) },
      { path: 'causes/clients/:id', canActivate: [permis('causes.consulter', 'causes.analyser')], loadComponent: () => import('./pages/causes/analyse-client').then((m) => m.AnalyseClient) },
      { path: 'conservation', canActivate: [permis('conservation.exporter')], loadComponent: () => import('./pages/admin/conservation').then((m) => m.Conservation) },
      { path: 'admin/sites', canActivate: [permis('admin.sites')], loadComponent: () => import('./pages/admin/sites').then((m) => m.Sites) },
      { path: 'admin/droits', canActivate: [permis('admin.droits')], loadComponent: () => import('./pages/admin/droits').then((m) => m.MatriceDroits) },
      { path: 'admin/droits/:id', canActivate: [permis('admin.droits')], loadComponent: () => import('./pages/admin/droits-utilisateur').then((m) => m.DroitsUtilisateur) },
      { path: 'admin/parametres', canActivate: [permis('admin.parametres')], loadComponent: () => import('./pages/admin/parametres').then((m) => m.Parametres) },
      { path: 'admin/journal', canActivate: [permis('admin.journal')], loadComponent: () => import('./pages/admin/journal').then((m) => m.Journal) },
    ],
  },
  { path: '**', redirectTo: '' },
];
