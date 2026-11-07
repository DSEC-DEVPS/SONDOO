import { Component, computed, input, signal } from '@angular/core';

export interface Point { x: string; y: number | null; etiquette: string }

/** Courbe d'une série dans le temps : un seul trait, grille discrète, infobulle au survol. */
@Component({
  selector: 'app-courbe',
  template: `
    <div class="courbe">
      <svg [attr.viewBox]="'0 0 ' + L + ' ' + H" preserveAspectRatio="none" (mouseleave)="survol.set(null)" role="img" [attr.aria-label]="titre()">
        @for (g of graduations(); track g.v) {
          <line class="grille" [attr.x1]="M.g" [attr.x2]="L - M.d" [attr.y1]="g.y" [attr.y2]="g.y" />
          <text class="axe" [attr.x]="M.g - 6" [attr.y]="g.y + 4" text-anchor="end">{{ g.libelle }}</text>
        }
        @for (t of reperes(); track t.i) { <text class="axe" [attr.x]="t.x" [attr.y]="H - 6" text-anchor="middle">{{ t.libelle }}</text> }
        @for (s of segments(); track $index) { <path class="trait" [attr.d]="s" /> }
        @for (i of isoles(); track i) { <path class="point" [attr.d]="'M' + px(i) + ',' + py(points()[i].y!) + 'l0,0'" /> }
        @if (survol() !== null) {
          <line class="viseur" [attr.x1]="px(survol()!)" [attr.x2]="px(survol()!)" [attr.y1]="M.h" [attr.y2]="H - M.b" />
          @if (points()[survol()!].y !== null) { <path class="point survole" [attr.d]="'M' + px(survol()!) + ',' + py(points()[survol()!].y!) + 'l0,0'" /> }
        }
        @for (p of points(); track $index) {
          <rect class="zone" [attr.x]="px($index) - pas() / 2" [attr.y]="M.h" [attr.width]="pas()" [attr.height]="H - M.h - M.b" (mouseenter)="survol.set($index)" />
        }
      </svg>
      @if (survol() !== null) {
        <div class="bulle" [style.left.%]="100 * px(survol()!) / L"><strong>{{ points()[survol()!].x }}</strong><br />{{ points()[survol()!].etiquette }}</div>
      }
    </div>
  `,
  styles: `
    .courbe { position: relative; }
    svg { width: 100%; height: 220px; display: block; overflow: visible; }
    .grille { stroke: var(--border); stroke-width: 1; }
    .axe { fill: var(--muted); font-size: 11px; }
    .trait { fill: none; stroke: var(--accent); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; vector-effect: non-scaling-stroke; }
    .viseur { stroke: var(--muted); stroke-width: 1; stroke-dasharray: 3 3; vector-effect: non-scaling-stroke; }
    /* Un point est un trait de longueur nulle : il reste rond quand le graphique s'étire */
    .point { stroke: var(--accent); stroke-width: 8; stroke-linecap: round; vector-effect: non-scaling-stroke; }
    .point.survole { stroke-width: 10; }
    .zone { fill: transparent; }
    .bulle { position: absolute; top: 0; transform: translateX(-50%); background: var(--text); color: #fff; padding: 5px 8px;
      border-radius: 6px; font-size: 12px; pointer-events: none; white-space: nowrap; }
  `,
})
export class Courbe {
  points = input.required<Point[]>();
  titre = input('');
  pourcentage = input(false);
  readonly L = 800;
  readonly H = 220;
  readonly M = { g: 44, d: 12, h: 16, b: 24 };
  survol = signal<number | null>(null);

  private bornes = computed(() => {
    const ys = this.points().map((p) => p.y).filter((y): y is number => y !== null);
    if (!ys.length) return { min: 0, max: 1 };
    let min = Math.min(...ys), max = Math.max(...ys);
    if (this.pourcentage()) { min = Math.max(0, Math.floor(min * 10) / 10 - 0.1); max = Math.min(1, Math.ceil(max * 10) / 10 + 0.05); }
    if (min === max) { min -= 1; max += 1; }
    return { min, max };
  });
  pas = computed(() => (this.L - this.M.g - this.M.d) / Math.max(this.points().length - 1, 1));
  px(i: number) {
    return this.M.g + i * this.pas();
  }
  py(y: number) {
    const { min, max } = this.bornes();
    return this.H - this.M.b - ((y - min) / (max - min)) * (this.H - this.M.h - this.M.b);
  }
  /** Un jour sans donnée coupe le trait plutôt que d'inventer une valeur. */
  segments = computed(() => {
    const res: string[] = [];
    let d = '';
    this.points().forEach((p, i) => {
      if (p.y === null) { if (d) res.push(d); d = ''; return; }
      d += `${d ? 'L' : 'M'}${this.px(i).toFixed(1)},${this.py(p.y).toFixed(1)}`;
    });
    if (d) res.push(d);
    return res;
  });
  /** Un jour entouré de jours sans donnée n'a pas de trait : on le marque d'un point. */
  isoles = computed(() => {
    const p = this.points();
    return p.map((x, i) => i).filter((i) => p[i].y !== null && (p[i - 1]?.y ?? null) === null && (p[i + 1]?.y ?? null) === null);
  });
  graduations = computed(() => {
    const { min, max } = this.bornes();
    return [0, 0.5, 1].map((k) => {
      const v = min + k * (max - min);
      return { v, y: this.py(v), libelle: this.pourcentage() ? `${Math.round(v * 100)} %` : String(Math.round(v * 10) / 10) };
    });
  });
  reperes = computed(() => {
    const n = this.points().length;
    const tous = Math.max(1, Math.ceil(n / 8));
    // Le dernier jour est toujours repéré ; le repère régulier qui le précède cède la place s'il est trop proche
    return this.points().map((p, i) => ({ i, x: this.px(i), libelle: p.x }))
      .filter((_, i) => i === n - 1 || (i % tous === 0 && n - 1 - i >= Math.ceil(tous / 2)));
  });
}
