import { Component, ElementRef, afterNextRender, computed, inject, input, signal } from '@angular/core';

/** x : libellé court sous l'axe ; titre : libellé de l'infobulle ; n : nombre de réponses derrière la valeur. */
export interface Point { x: string; y: number | null; etiquette: string; titre?: string; n?: number }

/**
 * Courbe d'un indicateur dans le temps.
 * Dessinée à la taille réelle du cadre (texte net), points reliés sans trou : une période sans donnée est sautée,
 * une valeur réellement nulle est tracée à 0. En arrière-plan, le nombre de réponses de chaque point.
 */
@Component({
  selector: 'app-courbe',
  template: `
    <div class="courbe">
      @if (!aDesDonnees()) {
        <div class="vide">{{ messageVide() }}</div>
      } @else {
        <svg [attr.width]="largeur()" [attr.height]="H" [attr.viewBox]="'0 0 ' + largeur() + ' ' + H" (mouseleave)="survol.set(null)"
          role="img" [attr.aria-label]="titre()">
          <defs>
            <linearGradient id="fond-courbe" x1="0" x2="0" y1="0" y2="1">
              <stop offset="0%" stop-color="var(--orange)" stop-opacity="0.22" />
              <stop offset="100%" stop-color="var(--orange)" stop-opacity="0" />
            </linearGradient>
          </defs>
          @for (g of graduations(); track g.v) {
            <line class="grille" [class.zero]="g.v === 0" [attr.x1]="M.g" [attr.x2]="largeur() - M.d" [attr.y1]="g.y" [attr.y2]="g.y" />
            <text class="axe" [attr.x]="M.g - 8" [attr.y]="g.y + 4" text-anchor="end">{{ g.libelle }}</text>
          }
          <!-- Nombre de réponses : petites barres grises en bas du graphique -->
          @for (b of barres(); track b.i) {
            <rect class="volume" [class.survole]="survol() === b.i" [attr.x]="b.x" [attr.y]="b.y" [attr.width]="b.l" [attr.height]="b.h" rx="1" />
          }
          @if (aire()) { <path class="aire" [attr.d]="aire()" /> }
          @if (trait()) { <path class="trait" [attr.d]="trait()" /> }
          @for (p of valides(); track p.i) {
            <circle class="point" [class.survole]="survol() === p.i" [attr.cx]="px(p.i)" [attr.cy]="py(p.y)" [attr.r]="survol() === p.i ? 5.5 : 3.5" />
          }
          @for (t of reperes(); track t.i) {
            <text class="axe" [attr.x]="px(t.i)" [attr.y]="H - 8" text-anchor="middle">{{ t.libelle }}</text>
          }
          @if (survol() !== null) {
            <line class="viseur" [attr.x1]="px(survol()!)" [attr.x2]="px(survol()!)" [attr.y1]="M.h" [attr.y2]="H - M.b" />
          }
          @for (p of points(); track $index) {
            <rect class="zone" [attr.x]="px($index) - pas() / 2" [attr.y]="M.h" [attr.width]="pas()" [attr.height]="H - M.h - M.b"
              (mouseenter)="survol.set($index)" />
          }
        </svg>
        @if (survol() !== null) {
          <div class="bulle" [class.gauche]="px(survol()!) > largeur() * 0.7" [style.left.px]="px(survol()!)">
            <strong>{{ points()[survol()!].titre || points()[survol()!].x }}</strong>
            <div>{{ points()[survol()!].etiquette }}</div>
          </div>
        }
      }
    </div>
  `,
  styles: `
    :host { display: block; }
    .courbe { position: relative; min-height: 120px; }
    svg { display: block; overflow: visible; }
    .grille { stroke: var(--border); stroke-width: 1; }
    .grille.zero { stroke: var(--border-fort); }
    .axe { fill: var(--muted); font-size: 11px; font-family: inherit; }
    .volume { fill: var(--border); }
    .volume.survole { fill: var(--border-fort); }
    .aire { fill: url(#fond-courbe); }
    .trait { fill: none; stroke: var(--orange-trait, var(--orange)); stroke-width: 2.5; stroke-linejoin: round; stroke-linecap: round; }
    .point { fill: #fff; stroke: var(--orange-trait, var(--orange)); stroke-width: 2; }
    .point.survole { fill: var(--orange); }
    .viseur { stroke: var(--muted); stroke-width: 1; stroke-dasharray: 3 3; }
    .zone { fill: transparent; cursor: crosshair; }
    .bulle { position: absolute; top: 4px; transform: translateX(12px); background: var(--text); color: #fff; padding: 6px 10px;
      font-size: 12px; pointer-events: none; white-space: nowrap; line-height: 1.5; z-index: 2; }
    .bulle.gauche { transform: translateX(calc(-100% - 12px)); }
    .vide { display: flex; align-items: center; justify-content: center; height: 160px; color: var(--muted);
      border: 1px dashed var(--border); font-size: 14px; text-align: center; padding: 0 16px; }
  `,
})
export class Courbe {
  points = input.required<Point[]>();
  titre = input('');
  pourcentage = input(false);
  /** Message quand aucun point n'a de valeur. */
  messageVide = input('Aucune donnée sur la période.');

  readonly H = 240;
  readonly M = { g: 48, d: 16, h: 14, b: 28 };
  largeur = signal(800);
  survol = signal<number | null>(null);
  private hote = inject(ElementRef<HTMLElement>);

  constructor() {
    afterNextRender(() => {
      const el = this.hote.nativeElement as HTMLElement;
      const mesurer = () => this.largeur.set(Math.max(320, Math.round(el.getBoundingClientRect().width)));
      mesurer();
      const ro = new ResizeObserver(mesurer);
      ro.observe(el);
    });
  }

  valides = computed(() => this.points().map((p, i) => ({ i, y: p.y })).filter((p): p is { i: number; y: number } => p.y !== null));
  aDesDonnees = computed(() => this.valides().length > 0);

  /** Échelle verticale : 0 à 100 % pour un taux ; sinon des graduations rondes qui englobent les valeurs (et 0). */
  private echelle = computed(() => {
    if (this.pourcentage()) return { min: 0, max: 1, pas: 0.25 };
    const ys = this.valides().map((p) => p.y);
    let min = Math.min(0, ...ys), max = Math.max(0, ...ys);
    if (min === max) max = min + 1;
    const brut = (max - min) / 4;
    const p10 = 10 ** Math.floor(Math.log10(brut));
    const pas = [1, 2, 2.5, 5, 10].map((k) => k * p10).find((k) => k >= brut)!;
    return { min: Math.floor(min / pas) * pas, max: Math.ceil(max / pas) * pas, pas };
  });
  graduations = computed(() => {
    const { min, max, pas } = this.echelle();
    const res = [];
    for (let v = min; v <= max + pas / 1000; v += pas) {
      const r = Math.round(v * 1000) / 1000;
      res.push({ v: r, y: this.py(r), libelle: this.pourcentage() ? `${Math.round(r * 100)} %` : String(r).replace('.', ',') });
    }
    return res;
  });

  pas = computed(() => (this.largeur() - this.M.g - this.M.d) / Math.max(this.points().length, 1));
  px(i: number) {
    return this.M.g + this.pas() * (i + 0.5);
  }
  py(v: number) {
    const { min, max } = this.echelle();
    return this.M.h + (1 - (v - min) / (max - min)) * (this.H - this.M.h - this.M.b);
  }

  /** Les points avec une valeur, reliés dans l'ordre : pas de trou, pas de fausse chute à 0. */
  trait = computed(() => this.valides().map((p, k) => `${k ? 'L' : 'M'}${this.px(p.i).toFixed(1)},${this.py(p.y).toFixed(1)}`).join(''));
  aire = computed(() => {
    const v = this.valides();
    // Fond dégradé seulement quand l'axe part de 0 (taux, volumes) ; pas pour un NPS qui passe sous zéro
    if (v.length < 2 || this.echelle().min < 0) return '';
    const bas = this.py(this.echelle().min);
    return `${this.trait()}L${this.px(v[v.length - 1].i).toFixed(1)},${bas}L${this.px(v[0].i).toFixed(1)},${bas}Z`;
  });

  /** Barres de volume : un quart de la hauteur, proportionnelles au plus grand nombre de réponses. */
  barres = computed(() => {
    const ns = this.points().map((p) => p.n ?? 0);
    const maxi = Math.max(...ns, 0);
    if (!maxi) return [];
    const hMax = (this.H - this.M.h - this.M.b) * 0.25;
    const l = Math.max(2, Math.min(this.pas() * 0.6, 28));
    return ns.map((n, i) => ({ i, x: this.px(i) - l / 2, l, h: (n / maxi) * hMax, y: this.H - this.M.b - (n / maxi) * hMax }))
      .filter((b) => b.h > 0);
  });

  /** Libellés sous l'axe : au plus un tous les ~70 px, toujours le premier et le dernier. */
  reperes = computed(() => {
    const n = this.points().length;
    const tous = Math.max(1, Math.ceil(70 / this.pas()));
    const liste = this.points().map((p, i) => ({ i, libelle: p.x })).filter((t) => t.i % tous === 0 || t.i === n - 1);
    // Le dernier libellé est toujours montré : celui d'avant s'efface s'il le chevauche
    if (liste.length > 2 && (liste[liste.length - 1].i - liste[liste.length - 2].i) * this.pas() < 50) liste.splice(liste.length - 2, 1);
    return liste;
  });
}
