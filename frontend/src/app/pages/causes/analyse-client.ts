import { DatePipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';
import { Auth, messageErreur } from '../../core/auth';
import { FicheEntree } from '../../shared/fiche-entree';

interface Noeud { id: number; libelle: string; niveau: number; enfants: Noeud[] }
interface Formulaire { choix: (number | null)[]; commentaire: string; action: string }

/** Paramètres de la liste d'où l'on vient, gardés dans l'adresse pour y revenir telle quelle. */
const CONTEXTE = ['onglet', 'campagne', 'lancement', 'du', 'au', 'choix', 'page'];

/** Page d'analyse d'un client : ses indicateurs alarmants, une analyse par indicateur, et sa fiche. */
@Component({
  selector: 'app-analyse-client',
  imports: [DatePipe, FormsModule, RouterLink, FicheEntree],
  template: `
    <div class="page">
      <a class="retour" [routerLink]="['/causes']" [queryParams]="retour()">‹ Retour à la liste</a>
      <div class="page-head"><div><h1>Analyse du client #{{ id() }}</h1>
        @if (d(); as d) { <p class="sub">{{ d.campagne }} · lancement #{{ d.lancement_id }} · {{ d.ligne }} · {{ d.numero }} · sondé le {{ d.date | date: 'dd/MM/yyyy HH:mm' }}@if (d.agent) { · par {{ d.agent }} }</p> }
      </div></div>
      @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }
      @if (message()) {
        <div class="alert ok suite">{{ message() }}
          @if (peutAnalyser() && depuisAAnalyser()) {
            @if (suivant() === undefined) { <span class="sub">Recherche du client suivant…</span> }
            @else if (suivant()) { <button class="primary" (click)="allerSuivant()">Client suivant à analyser ›</button> <span class="sub">{{ restants() }} restant(s) dans la liste</span> }
            @else { <span class="sub">Plus aucun client à analyser dans cette liste.</span> <a [routerLink]="['/causes']" [queryParams]="retour()">Revenir à la liste</a> }
          }
        </div>
      }

      @if (d(); as d) {
        <div class="zone">
          <div class="card analyse">
            @if (d.verbatim) { <h2>Ce que le client a dit</h2><blockquote>{{ d.verbatim }}</blockquote> }
            @for (i of d.indicateurs; track i.indicateur) {
              <section class="indicateur">
                <h3><span class="badge danger">{{ i.indicateur }}</span> {{ i.libelle }} <span class="sub">· réponse : {{ i.valeur }}</span>
                  @if (i.analyse && edition() !== i.indicateur) { <span class="badge ok">Analysé</span> }</h3>
                @if (i.analyse && edition() !== i.indicateur) {
                  <dl>
                    <dt>Cause</dt><dd>{{ i.analyse.causes.join(' › ') || 'Sans arborescence' }}</dd>
                    <dt>Commentaire</dt><dd>{{ i.analyse.commentaire }}</dd>
                    @if (i.analyse.action) { <dt>Action menée</dt><dd>{{ i.analyse.action }}</dd> }
                    <dt>Par</dt><dd>{{ i.analyse.auteur ?? '—' }} le {{ i.analyse.cree_le | date: 'dd/MM/yyyy HH:mm' }}
                      @if (i.analyse.modifie_le) { · modifiée par {{ i.analyse.modifie_par }} le {{ i.analyse.modifie_le | date: 'dd/MM/yyyy HH:mm' }} }</dd>
                  </dl>
                  @if (peutAnalyser()) { <div><button (click)="modifier(i)">Modifier l'analyse</button></div> }
                } @else if (peutAnalyser()) {
                  @if (formulaires[i.indicateur]; as fo) {
                    @if (!i.arbre.length) {
                      <div class="alert info">Pas d'arborescence des causes pour {{ i.indicateur }} dans cette campagne : décrivez la cause dans le commentaire.</div>
                    } @else {
                      <div class="niveaux">
                        @for (n of niveaux(i.arbre, fo); track $index; let k = $index) {
                          <label class="field">Niveau {{ k + 1 }}
                            <select [ngModel]="fo.choix[k]" (ngModelChange)="choisirNiveau(fo, k, $event)">
                              <option [ngValue]="null">— Choisir —</option>
                              @for (o of n; track o.id) { <option [ngValue]="o.id">{{ o.libelle }}</option> }
                            </select></label>
                        }
                      </div>
                    }
                    <label class="field">Commentaire (obligatoire)
                      <textarea rows="3" [(ngModel)]="fo.commentaire" placeholder="Ce qui explique l'insatisfaction de ce client"></textarea></label>
                    <label class="field">Action menée auprès du client (facultatif)
                      <input [(ngModel)]="fo.action" placeholder="Ex. rappelé, transmis au service facturation" /></label>
                    <div class="actions">
                      <button class="primary" [disabled]="!pret(i, fo)" (click)="enregistrer(i, fo)">{{ i.analyse ? 'Enregistrer la modification' : "Enregistrer l'analyse" }}</button>
                      @if (i.analyse) { <button class="ghost" (click)="edition.set(null)">Annuler</button> }
                      @if (!pret(i, fo)) { <span class="sub">{{ manque(i, fo) }}</span> }
                    </div>
                  }
                } @else { <p class="sub">Pas encore analysé.</p> }
              </section>
            }
          </div>
          @if (auth.peut('lancements.consulter')) { <app-fiche-entree [entreeId]="id()" (fermer)="revenir()" /> }
        </div>
      }
    </div>
  `,
  styles: `
    .retour { display: inline-block; margin-bottom: 8px; }
    .zone { display: grid; gap: 16px; grid-template-columns: minmax(0, 1fr); }
    @media (min-width: 1200px) { .zone { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); align-items: start; } }
    .analyse { border-top: 4px solid var(--orange); }
    .analyse h2 { margin-top: 0; font-size: 15px; }
    blockquote { margin: 0 0 12px; padding: 8px 12px; border-left: 4px solid var(--border-fort); background: var(--surface-2); font-size: 13px; }
    .indicateur { border-top: 1px solid var(--border); padding-top: 12px; margin-top: 12px; display: grid; gap: 10px; }
    .indicateur:first-of-type { border-top: none; margin-top: 0; }
    .indicateur h3 { margin: 0; font-size: 15px; }
    .niveaux { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 8px; }
    textarea { width: 100%; }
    .actions, .suite { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
    dl { display: grid; grid-template-columns: max-content 1fr; gap: 4px 12px; margin: 0; font-size: 13px; }
    dt { color: var(--muted); }
  `,
})
export class AnalyseClient {
  auth = inject(Auth);
  private http = inject(HttpClient);
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  id = signal(0);
  d = signal<any>(null);
  erreur = signal('');
  message = signal('');
  edition = signal<string | null>(null);
  suivant = signal<number | null | undefined>(undefined);
  restants = signal(0);
  formulaires: Record<string, Formulaire> = {};
  peutAnalyser = computed(() => this.auth.peut('causes.analyser'));
  private contexte = signal<Record<string, string>>({});
  depuisAAnalyser = computed(() => (this.contexte()['onglet'] ?? 'a_analyser') === 'a_analyser');
  /** Adresse de retour : la liste telle qu'on l'avait, avec ce client surligné. */
  retour = computed(() => ({ ...this.contexte(), ouverte: this.id() }));

  constructor() {
    this.route.paramMap.pipe(takeUntilDestroyed()).subscribe((p) => {
      this.id.set(Number(p.get('id')));
      const q = this.route.snapshot.queryParamMap;
      const ctx: Record<string, string> = {};
      for (const k of CONTEXTE) if (q.get(k)) ctx[k] = q.get(k)!;
      this.contexte.set(ctx);
      this.message.set('');
      this.erreur.set('');
      this.edition.set(null);
      this.suivant.set(undefined);
      this.charger();
    });
  }

  private charger() {
    this.http.get<any>(`/api/causes/entrees/${this.id()}`).subscribe({
      next: (d) => {
        this.formulaires = {};
        for (const i of d.indicateurs) if (!i.analyse) this.formulaires[i.indicateur] = { choix: [], commentaire: '', action: '' };
        this.d.set(d);
      },
      error: (e) => this.erreur.set(messageErreur(e)),
    });
  }

  revenir() {
    this.router.navigate(['/causes'], { queryParams: this.retour() });
  }

  /** Listes à afficher : le niveau 1, puis le niveau suivant tant que l'option choisie a une suite. */
  niveaux(arbre: Noeud[], fo: Formulaire): Noeud[][] {
    const res: Noeud[][] = [arbre];
    let courant = arbre;
    for (const id of fo.choix) {
      const o = courant.find((x) => x.id === id);
      if (!o || !o.enfants.length) break;
      res.push(o.enfants);
      courant = o.enfants;
    }
    return res;
  }

  choisirNiveau(fo: Formulaire, k: number, id: number | null) {
    fo.choix = [...fo.choix.slice(0, k), id];
  }

  private cheminComplet(arbre: Noeud[], choix: (number | null)[]) {
    let courant = arbre;
    for (const id of choix) {
      const o = courant.find((x) => x.id === id);
      if (!o) return false;
      if (!o.enfants.length) return true;
      courant = o.enfants;
    }
    return false;
  }

  pret(i: any, fo: Formulaire) {
    return !!fo.commentaire.trim() && (!i.arbre.length || this.cheminComplet(i.arbre, fo.choix));
  }

  manque(i: any, fo: Formulaire) {
    if (i.arbre.length && !this.cheminComplet(i.arbre, fo.choix)) return "Choisissez la cause jusqu'au dernier niveau.";
    return 'Le commentaire est obligatoire.';
  }

  /** Reprend l'analyse existante : les choix sont retrouvés par libellé dans l'arborescence actuelle. */
  modifier(i: any) {
    const choix: number[] = [];
    let courant: Noeud[] = i.arbre;
    for (const lib of i.analyse.causes) {
      const o = courant.find((x) => x.libelle === lib);
      if (!o) break;
      choix.push(o.id);
      courant = o.enfants;
    }
    this.formulaires[i.indicateur] = { choix, commentaire: i.analyse.commentaire, action: i.analyse.action ?? '' };
    this.edition.set(i.indicateur);
  }

  async enregistrer(i: any, fo: Formulaire) {
    this.erreur.set('');
    const corps = { indicateur: i.indicateur, options: fo.choix.filter((x) => x !== null), commentaire: fo.commentaire, action: fo.action || null };
    try {
      if (i.analyse) await firstValueFrom(this.http.put(`/api/causes/analyses/${i.analyse.id}`, corps));
      else await firstValueFrom(this.http.post(`/api/causes/entrees/${this.id()}/analyses`, corps));
      this.edition.set(null);
      this.charger();
      const reste = this.d()?.indicateurs.filter((x: any) => !x.analyse && x.indicateur !== i.indicateur).length ?? 0;
      this.message.set(`Analyse ${i.indicateur} enregistrée.` + (reste ? ` Il reste ${reste} indicateur(s) à analyser pour ce client.` : ''));
      if (!reste) this.chercherSuivant();
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }

  private chercherSuivant() {
    if (!this.peutAnalyser() || !this.depuisAAnalyser()) return;
    const c = this.contexte();
    const p: Record<string, string | number> = { apres: this.id() };
    if (c['campagne']) p['campagne_id'] = c['campagne'];
    if (c['lancement']) p['lancement_id'] = c['lancement'];
    if (c['du']) p['du'] = c['du'];
    if (c['au']) p['au'] = c['au'];
    if (c['choix']) p['categorie'] = c['choix'];
    this.suivant.set(undefined);
    this.http.get<any>('/api/causes/a-analyser/suivant', { params: p }).subscribe({
      next: (r) => {
        this.suivant.set(r.entree_id);
        this.restants.set(r.restants);
      },
      error: () => this.suivant.set(null),
    });
  }

  allerSuivant() {
    if (this.suivant()) this.router.navigate(['/causes/clients', this.suivant()], { queryParams: this.contexte() });
  }
}
