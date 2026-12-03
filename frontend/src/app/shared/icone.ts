import { Component, computed, input } from '@angular/core';

/** Icônes au trait (24 × 24), dessinées pour SONDOO. */
const TRACES: Record<string, string> = {
  lancements: 'M12 3 3 7.5l9 4.5 9-4.5L12 3Z M3 12l9 4.5 9-4.5 M3 16.5 12 21l9-4.5',
  supervision: 'M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Z M2.5 20a6.5 6.5 0 0 1 13 0 M16 4.2a3.5 3.5 0 0 1 0 6.6 M18.5 14.5A6.5 6.5 0 0 1 21.5 20',
  poste: 'M4 14v-2a8 8 0 0 1 16 0v2 M4 14h3v6H5a1 1 0 0 1-1-1v-5Z M20 14h-3v6h2a1 1 0 0 0 1-1v-5Z',
  campagne: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z M12 12h.01',
  sources: 'M12 8c4.4 0 8-1.3 8-3s-3.6-3-8-3-8 1.3-8 3 3.6 3 8 3Z M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5 M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3',
  // Un modèle : trois étapes reliées (sources → découpage → dimensionnement)
  modeles: 'M4 4h6v6H4z M14 4h6v6h-6z M9 14h6v6H9z M7 10v2h10v-2 M12 12v2',
  sites: 'M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21Z M12 12a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z',
  droits: 'M12 3 4 6v5c0 5 3.4 8.8 8 10 4.6-1.2 8-5 8-10V6l-8-3Z M9 12l2 2 4-4',
  referentiels: 'M9 6h11 M9 12h11 M9 18h11 M4.5 6h.01 M4.5 12h.01 M4.5 18h.01',
  reporting: 'M4 20V11 M10 20V4 M16 20v-6 M21 20H3',
  // Loupe et point d'exclamation : chercher la cause d'une insatisfaction
  causes: 'M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13Z M15.5 15.5 21 21 M10.5 7.5v4 M10.5 14h.01',
  comptes: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Z M4 21a8 8 0 0 1 16 0',
  // Trois personnes : une équipe
  equipes: 'M12 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z M6.5 12a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z M17.5 12a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z M7 20a5 5 0 0 1 10 0 M2 19a4.5 4.5 0 0 1 4.5-4.2 M22 19a4.5 4.5 0 0 0-4.5-4.2',
  // Un lot qui se partage en trois branches
  distribution: 'M12 4v6 M12 10l-7 5 M12 10l7 5 M12 10v5 M3 15h4v5H3z M10 15h4v5h-4z M17 15h4v5h-4z M9 3h6v3H9z',
  exclusions: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z M5.6 5.6l12.8 12.8',
  conservation: 'M3 4h18v4H3z M5 8v12h14V8 M10 12h4',
  journal: 'M14 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8l-5-5Z M14 3v5h5 M8.5 13h7 M8.5 17h7',
  parametres: 'M4 6h9 M17 6h3 M15 4v4 M4 12h3 M11 12h9 M9 10v4 M4 18h11 M19 18h1 M17 16v4',
  cloche: 'M6 9a6 6 0 0 1 12 0c0 6 2.5 7.5 2.5 7.5h-17S6 15 6 9Z M10 20a2.2 2.2 0 0 0 4 0',
  fermer: 'M6 6l12 12 M18 6 6 18',
  replier:'M15 6l-6 6 6 6',
  deplier: 'M9 6l6 6-6 6',
  chevron: 'M6 9l6 6 6-6',
  sortie: 'M15 4h4a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1h-4 M10 16l-4-4 4-4 M6 12h10',
};

@Component({
  selector: 'app-icone',
  template: `<svg viewBox="0 0 24 24" [attr.width]="taille()" [attr.height]="taille()" aria-hidden="true" focusable="false"><path [attr.d]="trace()" /></svg>`,
  styles: `
    :host { display: inline-flex; flex-shrink: 0; }
    svg { fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
  `,
})
export class Icone {
  nom = input.required<string>();
  taille = input(20);
  trace = computed(() => TRACES[this.nom()] ?? '');
}
