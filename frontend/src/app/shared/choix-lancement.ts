import { DatePipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, ElementRef, HostListener, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Pagination } from './pagination';

/** Sélecteur de lancement pour la Supervision : recherche, date de référence, en cours ou clôturé, page par page.
 *  Ne propose que les lancements du périmètre (ceux de son équipe, pour un superviseur). */
@Component({
  selector: 'app-choix-lancement',
  imports: [DatePipe, FormsModule, Pagination],
  template: `
    <div class="choix">
      <button type="button" class="declencheur" (click)="basculer()" [attr.aria-expanded]="ouvert()" [title]="libelle() || tous()">
        <span class="texte">{{ libelle() || tous() || 'Choisir un lancement' }}</span><span aria-hidden="true">▾</span></button>
      @if (ouvert()) {
        <div class="panneau" role="dialog" aria-label="Choisir un lancement">
          <div class="filtres">
            <input type="search" [(ngModel)]="recherche" (ngModelChange)="chercher()" placeholder="N° ou campagne" aria-label="Rechercher un lancement" />
            <label>du <input type="date" [(ngModel)]="du" (ngModelChange)="charger(1)" /></label>
            <label>au <input type="date" [(ngModel)]="au" (ngModelChange)="charger(1)" /></label>
            <select [(ngModel)]="statut" (ngModelChange)="charger(1)" aria-label="Statut">
              <option value="">En cours et clôturés</option><option value="valide">En cours</option><option value="cloture">Clôturés</option></select>
          </div>
          <ul>
            @if (tous()) { <li [class.actif]="valeur() === null" (click)="choisir(null, '')" tabindex="0" (keyup.enter)="choisir(null, '')">{{ tous() }}</li> }
            @for (l of lignes(); track l.id) {
              <li [class.actif]="valeur() === l.id" (click)="choisir(l.id, l.libelle)" tabindex="0" (keyup.enter)="choisir(l.id, l.libelle)">
                <span><strong>#{{ l.id }}</strong> {{ l.campagne }} <span class="sub">du {{ l.date_reference | date: 'dd/MM/yyyy' }}</span></span>
                <span class="sub">@if (l.statut === 'cloture') { clôturé } @else { en cours }@for (e of l.equipes; track e.equipe_id) { · {{ e.equipe }} }</span>
              </li>
            } @empty { <li class="vide">Aucun lancement ne correspond.</li> }
          </ul>
          <app-pagination [page]="pagination().page" [pages]="pagination().pages" [total]="pagination().total" [taille]="pagination().taille" (changer)="charger($event)" />
        </div>
      }
    </div>
  `,
  styles: `
    .choix { position: relative; display: inline-block; }
    .declencheur { display: flex; gap: 8px; align-items: center; justify-content: space-between; min-width: 260px; max-width: 420px; font-weight: 400; font-size: 14px;
      background: var(--surface); color: var(--text); border: 1px solid var(--border-fort); }
    .declencheur:hover:not(:disabled), .declencheur[aria-expanded=true] { background: var(--surface); color: var(--text); border-color: var(--noir); }
    .declencheur .texte { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .panneau { position: absolute; z-index: 20; top: calc(100% + 4px); left: 0; width: 560px; max-width: 90vw; background: var(--surface);
      border: 1px solid var(--border-fort); box-shadow: 0 8px 24px rgba(0,0,0,.12); padding: 12px; font-weight: 400; font-size: 14px; }
    .filtres { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 8px; font-size: 13px; }
    .filtres input[type=search] { flex: 1; min-width: 140px; }
    ul { list-style: none; margin: 0; padding: 0; max-height: 320px; overflow: auto; }
    li { display: flex; justify-content: space-between; gap: 8px; padding: 6px 8px; cursor: pointer; border-bottom: 1px solid var(--border); }
    li:hover, li:focus { background: var(--accent-soft); outline: none; }
    li.actif { box-shadow: inset 4px 0 0 var(--orange); font-weight: 600; }
    li.vide { color: var(--muted); cursor: default; }
  `,
})
export class ChoixLancement {
  private http = inject(HttpClient);
  private hote = inject(ElementRef);
  valeur = input<number | null>(null);
  libelle = input<string>('');
  /** Libellé de l'option « tous » ; vide : pas d'option « tous ». */
  tous = input<string>('');
  /** Ne proposer que les lancements en cours (ex. portefeuilles). */
  enCoursSeulement = input(false);
  changer = output<{ id: number | null; libelle: string }>();
  ouvert = signal(false);
  lignes = signal<any[]>([]);
  pagination = signal({ page: 1, pages: 1, total: 0, taille: 10 });
  recherche = '';
  du = '';
  au = '';
  statut = '';
  private minuteur: ReturnType<typeof setTimeout> | null = null;

  @HostListener('document:click', ['$event'])
  fermerDehors(ev: MouseEvent) {
    if (this.ouvert() && !this.hote.nativeElement.contains(ev.target)) this.ouvert.set(false);
  }

  @HostListener('document:keyup.escape')
  echap() {
    this.ouvert.set(false);
  }

  basculer() {
    this.ouvert.set(!this.ouvert());
    if (this.ouvert()) {
      if (this.enCoursSeulement()) this.statut = 'valide';
      this.charger(1);
    }
  }

  chercher() {
    if (this.minuteur) clearTimeout(this.minuteur);
    this.minuteur = setTimeout(() => this.charger(1), 250);
  }

  charger(page: number) {
    const p: Record<string, string | number> = { page };
    if (this.recherche.trim()) p['recherche'] = this.recherche.trim();
    if (this.du) p['du'] = this.du;
    if (this.au) p['au'] = this.au;
    if (this.statut) p['statut'] = this.statut;
    this.http.get<any>('/api/supervision/lancements/choix', { params: p }).subscribe((r) => {
      this.lignes.set(r.lignes);
      this.pagination.set(r);
    });
  }

  choisir(id: number | null, libelle: string) {
    this.changer.emit({ id, libelle });
    this.ouvert.set(false);
  }
}
