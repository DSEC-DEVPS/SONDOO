import { HttpClient } from '@angular/common/http';
import { Injectable, inject, signal } from '@angular/core';

/** Ce que le modèle de la campagne permet (calculette, capacité, volume…) : l'écran s'y adapte. */
export interface Capacites {
  strategie: string;
  strategie_libelle: string;
  calculette: boolean;
  capacite: boolean;
  planchers: string[];
  volume: boolean;
  correspondances: boolean;
  origines_correspondance: string[];
  bases: string[] | null;
  preparation_auto: boolean;
  date_par_defaut: 'veille' | 'semaine_precedente';
  jours_fenetre: number;
  parametres: Parametre[];
  variables: string[];
  sources: string[];
}

export interface Parametre {
  cle: string;
  libelle: string;
  type: 'texte' | 'liste' | 'nombre' | 'booleen' | 'renommages';
  defaut: any;
}

export interface Campagne {
  id: number;
  nom: string;
  type: string;
  actif: boolean;
  modele_id: number | null;
  modele: { id: number; nom: string; code: string } | null;
  capacites: Capacites | null;
  reglages: Record<string, any>;
  [cle: string]: any;
}

/** Liste des campagnes partagée par le menu et les écrans : relue après une création ou une modification. */
@Injectable({ providedIn: 'root' })
export class ListeCampagnes {
  private http = inject(HttpClient);
  readonly campagnes = signal<Campagne[]>([]);

  recharger() {
    this.http.get<Campagne[]>('/api/campagnes').subscribe({ next: (c) => this.campagnes.set(c), error: () => {} });
  }
}

/** Date de référence proposée : la veille, ou le lundi de la semaine précédente (A-05). */
export function dateParDefaut(c: Capacites | null | undefined): string {
  const d = new Date();
  d.setDate(d.getDate() - (c?.date_par_defaut === 'semaine_precedente' ? ((d.getDay() + 6) % 7) + 7 : 1));
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}
