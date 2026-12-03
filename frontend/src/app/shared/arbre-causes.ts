import { NgTemplateOutlet } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { messageErreur } from '../core/auth';

export interface Noeud { id: number; libelle: string; niveau: number; enfants: Noeud[] }
interface Vue { n: Noeud; enfants: Vue[]; correspond: boolean }
const NIVEAUX = 5;

/** Sans majuscules ni accents, caractère par caractère (même longueur que le texte d'origine). */
function plier(t: string): string {
  return [...t].map((c) => c.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()[0] ?? c).join('');
}

function tous(noeuds: Noeud[]): Noeud[] {
  return noeuds.flatMap((n) => [n, ...tous(n.enfants)]);
}

function profondeur(n: Noeud): number {
  return 1 + Math.max(0, ...n.enfants.map(profondeur));
}

/** Arbre des causes d'une campagne et d'un indicateur : dépliable, recherche dans la branche choisie en cascade,
 *  actions sur place et glisser-déposer (repris des arborescences BI de QUALITUS). */
@Component({
  selector: 'app-arbre-causes',
  imports: [FormsModule, NgTemplateOutlet],
  template: `
    @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }
    @if (message()) { <div class="alert ok">{{ message() }}</div> }

    <div class="outils">
      <div class="cascade">
        @for (liste of listesCascade(); track $index; let k = $index) {
          <label class="field">{{ k === 0 ? 'Se concentrer sur' : 'puis' }} (N{{ k + 1 }})
            <select [ngModel]="k < selection().length ? selection()[k] : null" (ngModelChange)="choisir(k, $event)">
              <option [ngValue]="null">{{ k === 0 ? 'Tout l\\'arbre' : '— Toute la branche —' }}</option>
              @for (o of liste; track o.id) { <option [ngValue]="o.id">{{ o.libelle }}</option> }
            </select></label>
        }
        @if (selection().length) { <button class="ghost" (click)="effacerSelection()">Effacer la sélection</button> }
      </div>
      <div class="recherche">
        <input type="search" [ngModel]="recherche()" (ngModelChange)="recherche.set($event)"
          [placeholder]="selection().length ? 'Rechercher dans « ' + chemin().at(-1) + ' »' : 'Rechercher une option…'" aria-label="Rechercher une option" />
        @if (recherche().trim()) { <span class="sub">{{ nbResultats() }} résultat(s)</span> }
        <span class="spacer"></span>
        <button class="ghost" (click)="toutDeplier()">Tout déplier</button>
        <button class="ghost" (click)="toutReplier()">Tout replier</button>
      </div>
    </div>

    @if (selection().length) {
      <p class="chemin">Branche : @for (c of chemin(); track $index; let der = $last) { <strong>{{ c }}</strong>@if (!der) { › } }</p>
    }

    @if (vue().length) {
      <ul class="arbre" role="tree">
        @for (v of vue(); track v.n.id) { <ng-container *ngTemplateOutlet="noeud; context: { $implicit: v }" /> }
      </ul>
    } @else {
      <p class="empty">{{ recherche().trim() ? 'Aucune option ne correspond.' : 'Aucune cause définie.' }}</p>
    }

    @if (editable() && glisse() !== null && !selection().length) {
      <!-- Sous l'arbre : la zone n'apparaît qu'au début du glisser et ne doit pas décaler les lignes au-dessus -->
      <div class="depot-racine" [class.survol]="survol() === 0" (dragover)="survolerRacine($event)" (dragleave)="survol.set(null)" (drop)="deposer($event, null)">
        Déposer ici pour placer l'option au niveau 1</div>
    }
    @if (editable() && !selection().length) {
      @if (ajout() === 0) {
        <div class="ajout"><input [(ngModel)]="texte" placeholder="Nouvelle cause de niveau 1" (keyup.enter)="ajouter(null)" (keyup.escape)="ajout.set(null)" autofocus />
          <button (click)="ajouter(null)" [disabled]="!texte.trim()">Ajouter</button><button class="ghost" (click)="ajout.set(null)">Annuler</button></div>
      } @else { <button (click)="ajout.set(0); texte = ''">＋ Ajouter une option de niveau 1</button> }
    }

    <ng-template #noeud let-v>
      <li role="treeitem" [attr.aria-expanded]="v.n.enfants.length ? ouvert(v) : null">
        <div class="ligne" [class.correspond]="v.correspond && recherche().trim()" [class.survol]="survol() === v.n.id"
          (dragover)="survoler($event, v.n)" (dragleave)="survol.set(null)" (drop)="deposer($event, v.n)">
          @if (editable()) {
            <span class="poignee" draggable="true" (dragstart)="commencer($event, v.n)" (dragend)="glisse.set(null); survol.set(null)" title="Glisser pour déplacer">⠿</span>
          }
          @if (v.n.enfants.length) {
            <button class="bascule" (click)="basculer(v.n.id)" [attr.aria-label]="ouvert(v) ? 'Replier' : 'Déplier'">{{ ouvert(v) ? '▾' : '▸' }}</button>
          } @else { <span class="bascule vide">•</span> }
          <span class="niv">N{{ v.n.niveau }}</span>
          @if (renomme() === v.n.id) {
            <input class="renommer" [(ngModel)]="texte" (keyup.enter)="renommer(v.n)" (keyup.escape)="renomme.set(null)" autofocus />
            <button (click)="renommer(v.n)">OK</button><button class="ghost" (click)="renomme.set(null)">Annuler</button>
          } @else {
            <span class="lib">@for (s of morceaux(v.n.libelle); track $index) { @if (s.m) { <mark>{{ s.t }}</mark> } @else { {{ s.t }} } }</span>
            @if (v.n.enfants.length) { <span class="compte">{{ v.n.enfants.length }} sous-option{{ v.n.enfants.length > 1 ? 's' : '' }}</span> }
            @if (editable()) {
              <span class="actions">
                @if (v.n.niveau < 5) { <button class="ghost" (click)="ajout.set(v.n.id); texte = ''; ouvrir(v.n.id)" title="Ajouter une sous-option">＋</button> }
                <button class="ghost" (click)="renomme.set(v.n.id); texte = v.n.libelle" title="Renommer">✎</button>
                <button class="ghost danger" (click)="supprimer(v.n)" title="Supprimer">🗑</button>
              </span>
            }
          }
        </div>
        @if (ajout() === v.n.id) {
          <div class="ajout sous"><input [(ngModel)]="texte" [placeholder]="'Sous-option de niveau ' + (v.n.niveau + 1) + ' de « ' + v.n.libelle + ' »'"
              (keyup.enter)="ajouter(v.n)" (keyup.escape)="ajout.set(null)" autofocus />
            <button (click)="ajouter(v.n)" [disabled]="!texte.trim()">Ajouter</button><button class="ghost" (click)="ajout.set(null)">Annuler</button></div>
        }
        @if (v.enfants.length && ouvert(v)) {
          <ul role="group">@for (e of v.enfants; track e.n.id) { <ng-container *ngTemplateOutlet="noeud; context: { $implicit: e }" /> }</ul>
        }
      </li>
    </ng-template>
  `,
  styles: `
    .outils { display: grid; gap: 10px; margin-bottom: 12px; }
    .cascade, .recherche { display: flex; flex-wrap: wrap; gap: 8px; align-items: flex-end; }
    .recherche input { min-width: 320px; }
    .recherche .spacer { flex: 1; }
    .chemin { margin: 0 0 8px; font-size: 13px; }
    .arbre, .arbre ul { list-style: none; margin: 0; padding: 0; }
    .arbre ul { padding-left: 22px; border-left: 1px solid var(--border); margin-left: 14px; }
    .ligne { display: flex; align-items: center; gap: 6px; padding: 3px 4px; border: 1px dashed transparent; }
    .ligne:hover { background: var(--surface-2); }
    .ligne.correspond .lib { font-weight: 700; }
    .ligne.survol, .depot-racine.survol { border-color: var(--orange); background: var(--accent-soft); }
    .poignee { cursor: grab; color: var(--muted); user-select: none; padding: 0 2px; }
    .bascule { border: none; background: none; padding: 0 4px; min-width: 22px; font-size: 14px; color: var(--noir); }
    .bascule.vide { color: var(--muted); text-align: center; display: inline-block; }
    .niv { font-size: 11px; color: var(--muted); border: 1px solid var(--border); padding: 0 4px; }
    .lib { font-weight: 600; }
    mark { background: #ffe1c2; color: inherit; padding: 0; }
    .compte { font-size: 12px; color: var(--muted); }
    .actions { display: inline-flex; gap: 2px; opacity: 0.35; }
    .ligne:hover .actions, .ligne:focus-within .actions { opacity: 1; }
    .actions button { text-decoration: none; padding: 0 6px; }
    .renommer { min-width: 240px; }
    .ajout { display: flex; gap: 8px; align-items: center; margin: 6px 0; }
    .ajout.sous { margin-left: 40px; }
    .ajout input { min-width: 300px; }
    .depot-racine { border: 1px dashed var(--border-fort); padding: 8px; margin: 8px 0; font-size: 13px; color: var(--muted); }
  `,
})
export class ArbreCauses {
  private http = inject(HttpClient);
  campagneId = input.required<number>();
  indicateur = input.required<string>();
  editable = input(false);
  /** Change quand l'arborescence a été remplacée de l'extérieur (copie) : on recharge. */
  version = input(0);

  arbre = signal<Noeud[]>([]);
  ouverts = signal(new Set<number>());
  selection = signal<number[]>([]);
  recherche = signal('');
  renomme = signal<number | null>(null);
  ajout = signal<number | null>(null); // 0 : niveau 1
  glisse = signal<Noeud | null>(null);
  survol = signal<number | null>(null);
  erreur = signal('');
  message = signal('');
  texte = '';

  private parId = computed(() => new Map(tous(this.arbre()).map((n) => [n.id, n])));
  /** Listes de la cascade : le niveau 1, puis les sous-options du dernier choix. */
  listesCascade = computed(() => {
    const res: Noeud[][] = [this.arbre()];
    for (const id of this.selection()) {
      const n = this.parId().get(id);
      if (!n?.enfants.length || res.length >= NIVEAUX) break;
      res.push(n.enfants);
    }
    return res.filter((l) => l.length);
  });
  chemin = computed(() => this.selection().map((id) => this.parId().get(id)?.libelle ?? '?'));
  private base = computed<Noeud[]>(() => {
    const der = this.selection().at(-1);
    const n = der !== undefined ? this.parId().get(der) : undefined;
    return n ? [n] : this.arbre();
  });
  vue = computed<Vue[]>(() => {
    const q = plier(this.recherche().trim());
    const filtrer = (noeuds: Noeud[]): Vue[] =>
      noeuds.flatMap((n) => {
        const enfants = filtrer(n.enfants);
        const correspond = !!q && plier(n.libelle).includes(q);
        return !q || correspond || enfants.length ? [{ n, enfants, correspond }] : [];
      });
    return filtrer(this.base());
  });
  nbResultats = computed(() => {
    const compter = (v: Vue[]): number => v.reduce((s, x) => s + (x.correspond ? 1 : 0) + compter(x.enfants), 0);
    return compter(this.vue());
  });

  constructor() {
    effect(() => {
      const cid = this.campagneId(), ind = this.indicateur();
      this.version();
      untracked(() => {
        this.selection.set([]);
        this.recherche.set('');
        this.ouverts.set(new Set());
        this.charger(cid, ind);
      });
    });
  }

  private charger(cid = this.campagneId(), ind = this.indicateur()) {
    this.http.get<Noeud[]>('/api/causes/arborescence', { params: { campagne_id: cid, indicateur: ind } }).subscribe({
      next: (a) => {
        this.arbre.set(a);
        // Une sélection qui n'existe plus (option supprimée) est abandonnée
        const ids = new Set(tous(a).map((n) => n.id));
        if (this.selection().some((id) => !ids.has(id))) this.selection.set([]);
      },
      error: (e) => this.erreur.set(messageErreur(e)),
    });
  }

  /** En recherche, tout ce qui reste affiché est déplié ; sinon, selon les branches ouvertes (repliées au départ).
   *  La branche choisie dans la cascade est dépliée. */
  ouvert(v: Vue) {
    return !!this.recherche().trim() || this.ouverts().has(v.n.id) || this.selection().at(-1) === v.n.id;
  }

  basculer(id: number) {
    const s = new Set(this.ouverts());
    s.has(id) ? s.delete(id) : s.add(id);
    this.ouverts.set(s);
  }

  ouvrir(id: number) {
    this.ouverts.set(new Set([...this.ouverts(), id]));
  }

  toutReplier() {
    this.ouverts.set(new Set());
  }

  toutDeplier() {
    this.ouverts.set(new Set(tous(this.base()).map((n) => n.id)));
  }

  choisir(k: number, id: number | null) {
    this.selection.set(id === null ? this.selection().slice(0, k) : [...this.selection().slice(0, k), id]);
  }

  effacerSelection() {
    this.selection.set([]);
  }

  morceaux(libelle: string): { t: string; m: boolean }[] {
    const q = plier(this.recherche().trim());
    if (!q) return [{ t: libelle, m: false }];
    const p = plier(libelle);
    const res: { t: string; m: boolean }[] = [];
    let i = 0;
    for (let j = p.indexOf(q); j >= 0; j = p.indexOf(q, j + q.length)) {
      if (j > i) res.push({ t: libelle.slice(i, j), m: false });
      res.push({ t: libelle.slice(j, j + q.length), m: true });
      i = j + q.length;
    }
    if (i < libelle.length) res.push({ t: libelle.slice(i), m: false });
    return res;
  }

  private async agir(appel: Promise<unknown>, message: string) {
    this.erreur.set('');
    try {
      await appel;
      this.message.set(message);
      this.charger();
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }

  ajouter(parent: Noeud | null) {
    const libelle = this.texte.trim();
    if (!libelle) return;
    this.ajout.set(null);
    if (parent) this.ouvrir(parent.id);
    this.agir(firstValueFrom(this.http.post('/api/causes/options', {
      campagne_id: this.campagneId(), indicateur: this.indicateur(), parent_id: parent?.id ?? null, libelle,
    })), `« ${libelle} » ajouté.`);
  }

  renommer(n: Noeud) {
    const libelle = this.texte.trim();
    this.renomme.set(null);
    if (!libelle || libelle === n.libelle) return;
    this.agir(firstValueFrom(this.http.patch(`/api/causes/options/${n.id}`, { libelle })), `« ${n.libelle} » renommé en « ${libelle} ».`);
  }

  supprimer(n: Noeud) {
    const sous = tous(n.enfants).length;
    const texte = sous === 1 ? `Supprimer « ${n.libelle} » et sa sous-option ?`
      : sous ? `Supprimer « ${n.libelle} » et ses ${sous} sous-options ?` : `Supprimer « ${n.libelle} » ?`;
    if (!confirm(texte + '\nLes analyses déjà faites gardent leurs libellés.')) return;
    this.agir(firstValueFrom(this.http.delete(`/api/causes/options/${n.id}`)), `${sous + 1} option(s) supprimée(s).`);
  }

  // --- Glisser-déposer ---------------------------------------------------------------------

  commencer(ev: DragEvent, n: Noeud) {
    this.glisse.set(n);
    ev.dataTransfer?.setData('text/plain', String(n.id));
    if (ev.dataTransfer) ev.dataTransfer.effectAllowed = 'move';
  }

  /** Dépôt possible : ni sur elle-même ni sur une de ses sous-options, sans dépasser le niveau 5. */
  private possible(cible: Noeud | null): boolean {
    const g = this.glisse();
    if (!g) return false;
    if (cible === null) return g.niveau !== 1;
    if (cible.id === g.id || tous(g.enfants).some((x) => x.id === cible.id)) return false;
    if (g.niveau === cible.niveau + 1 && cible.enfants.some((x) => x.id === g.id)) return false; // déjà là
    return cible.niveau + profondeur(g) <= NIVEAUX;
  }

  survoler(ev: DragEvent, cible: Noeud) {
    if (!this.possible(cible)) return;
    ev.preventDefault();
    this.survol.set(cible.id);
  }

  survolerRacine(ev: DragEvent) {
    if (!this.possible(null)) return;
    ev.preventDefault();
    this.survol.set(0);
  }

  deposer(ev: DragEvent, cible: Noeud | null) {
    ev.preventDefault();
    const g = this.glisse();
    this.glisse.set(null);
    this.survol.set(null);
    if (!g || !this.possible_apres(g, cible)) return;
    const sous = tous(g.enfants).length;
    const quoi = `« ${g.libelle} »${sous === 1 ? ' (avec sa sous-option)' : sous ? ` (avec ses ${sous} sous-options)` : ''}`;
    if (!confirm(cible ? `Déplacer ${quoi} sous « ${cible.libelle} » ?` : `Placer ${quoi} au niveau 1 ?`)) return;
    if (cible) this.ouvrir(cible.id);
    this.agir(firstValueFrom(this.http.put(`/api/causes/options/${g.id}/deplacer`, { parent_id: cible?.id ?? null })),
      cible ? `« ${g.libelle} » déplacé sous « ${cible.libelle} ».` : `« ${g.libelle} » placé au niveau 1.`);
  }

  private possible_apres(g: Noeud, cible: Noeud | null) {
    this.glisse.set(g);
    const ok = this.possible(cible);
    this.glisse.set(null);
    return ok;
  }
}
