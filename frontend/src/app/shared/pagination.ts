import { Component, computed, input, output } from '@angular/core';

/** Barre de pagination : « 11–20 sur 134 », Précédente / numéros / Suivante. */
@Component({
  selector: 'app-pagination',
  template: `
    @if (total() > 0) {
      <div class="pagination">
        <span class="sub">{{ debut() }}–{{ fin() }} sur {{ total() }}</span>
        @if (pages() > 1) {
          <span class="spacer"></span>
          <button class="ghost" [disabled]="page() <= 1" (click)="changer.emit(page() - 1)">‹ Précédente</button>
          @for (p of numeros(); track $index) {
            @if (p === 0) { <span class="ellipse">…</span> }
            @else { <button [class.primary]="p === page()" [attr.aria-current]="p === page() ? 'page' : null" (click)="changer.emit(p)">{{ p }}</button> }
          }
          <button class="ghost" [disabled]="page() >= pages()" (click)="changer.emit(page() + 1)">Suivante ›</button>
        }
      </div>
    }
  `,
  styles: `
    .pagination { display: flex; align-items: center; gap: 4px; margin-top: 12px; flex-wrap: wrap; }
    .pagination .spacer { flex: 1; }
    .pagination button:not(.ghost) { min-width: 34px; padding: 4px 8px; }
    .ellipse { padding: 0 4px; color: var(--muted); }
  `,
})
export class Pagination {
  page = input.required<number>();
  pages = input.required<number>();
  total = input.required<number>();
  taille = input.required<number>();
  changer = output<number>();
  debut = computed(() => (this.page() - 1) * this.taille() + 1);
  fin = computed(() => Math.min(this.page() * this.taille(), this.total()));
  /** Pages proches de la page courante, plus la première et la dernière ; 0 marque un saut. */
  numeros = computed(() => {
    const n = this.pages(), p = this.page();
    const garde = new Set([1, n, p - 1, p, p + 1].filter((x) => x >= 1 && x <= n));
    const res: number[] = [];
    [...garde].sort((a, b) => a - b).forEach((x, i, t) => { if (i && x - t[i - 1] > 1) res.push(0); res.push(x); });
    return res;
  });
}
