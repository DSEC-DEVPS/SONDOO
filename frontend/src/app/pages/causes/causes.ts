import { DatePipe, NgTemplateOutlet } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { Auth, messageErreur } from '../../core/auth';
import { FicheEntree } from '../../shared/fiche-entree';
import { Pagination } from '../../shared/pagination';

type Onglet = 'a_analyser' | 'analysees' | 'arborescence';
interface Noeud { id: number; libelle: string; niveau: number; enfants: Noeud[] }
interface Formulaire { choix: (number | null)[]; commentaire: string; action: string }

const INDICATEURS = ['DSAT', 'NPS', 'FCR'];
const LIBELLES_IND: Record<string, string> = { DSAT: 'DSAT', NPS: 'NPS détracteur', FCR: 'FCR non résolu' };

/** Causes d'insatisfaction : clients à analyser (badges par indicateur), analyses faites, arborescence des causes. */
@Component({
  selector: 'app-causes',
  imports: [DatePipe, NgTemplateOutlet, FormsModule, FicheEntree, Pagination],
  template: `
    <div class="page">
    <div class="page-head"><div><h1>Causes d'insatisfaction</h1>
      <p class="sub">Clients sondés dont un indicateur est alarmant : CSAT 1 ou 2, NPS de 0 à 6, FCR « Non ». Chaque indicateur s'analyse à part.</p></div></div>

    <div class="tabs">
      @for (o of onglets(); track o[0]) { <button [class.active]="onglet() === o[0]" (click)="choisir(o[0])">{{ o[1] }}</button> }
    </div>
    @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }
    @if (message()) { <div class="alert ok">{{ message() }}</div> }

    @if (onglet() !== 'arborescence') {
      <div class="card filtres">
        <label class="field">Campagne
          <select [ngModel]="f().campagne" (ngModelChange)="filtrer({ campagne: $event, lancement: '' })">
            <option value="">Toutes</option>@for (c of options().campagnes; track c.id) { <option [value]="'' + c.id">{{ c.nom }}</option> }
          </select></label>
        <label class="field">Lancement
          <select [ngModel]="f().lancement" (ngModelChange)="filtrer({ lancement: $event })">
            <option value="">Tous</option>
            @for (l of lancementsFiltres(); track l.id) { <option [value]="'' + l.id">#{{ l.id }} · {{ nomCampagne(l.campagne_id) }} · {{ l.date_reference | date: 'dd/MM/yyyy' }}{{ l.statut === 'cloture' ? ' · clôturé' : '' }}</option> }
          </select></label>
        <label class="field">Sondé du <input type="date" [ngModel]="f().du" (ngModelChange)="filtrer({ du: $event })" /></label>
        <label class="field">au <input type="date" [ngModel]="f().au" (ngModelChange)="filtrer({ au: $event })" /></label>
        @if (f().campagne || f().lancement || f().du || f().au) { <button class="ghost" (click)="effacer()">Effacer les filtres</button> }
        <span class="spacer"></span>
        @if (onglet() === 'analysees') { <button (click)="exporter()" title="Toutes les analyses selon les filtres, une ligne par analyse">Exporter en Excel</button> }
      </div>

      <div class="badges" role="group" aria-label="Filtrer par indicateur">
        @for (b of badges(); track b.cle) {
          <button class="badge-ind" [class.actif]="choix() === b.cle" [class.vide]="!b.n" [attr.aria-pressed]="choix() === b.cle" (click)="basculer(b.cle)"
            [title]="choix() === b.cle ? 'Retirer ce filtre' : 'Ne montrer que : ' + b.libelle">
            <span class="n">{{ b.n }}</span><span class="l">{{ b.libelle }}</span>
          </button>
        }
      </div>

      <div class="card">
        <div class="table-wrap"><table>
          <tr><th>Sondé le</th><th>Campagne</th><th>Ligne</th><th>Numéro</th><th>CSAT</th><th>NPS</th><th>FCR</th>
            @if (onglet() === 'a_analyser') { <th>Verbatim</th><th>À analyser</th> } @else { <th>Indicateur</th><th>Causes</th><th>Commentaire</th><th>Analysé</th> }</tr>
          @for (x of lignes(); track $index) {
            <tr class="clic" [class.choisie]="ouverte() === x.entree_id" (click)="ouvrir(x.entree_id)">
              <td>{{ x.date | date: 'dd/MM/yyyy HH:mm' }}</td>
              <td>{{ x.campagne }}<div class="sub">#{{ x.lancement_id }}@if (x.agent) { · {{ x.agent }} }</div></td>
              <td>{{ x.ligne }}</td><td class="num">{{ x.numero }}</td>
              <td><span [class.alarme]="x.alarmes.DSAT">{{ x.csat ?? '—' }}</span></td>
              <td><span [class.alarme]="x.alarmes.NPS">{{ x.nps ?? '—' }}</span></td>
              <td><span [class.alarme]="x.alarmes.FCR">{{ x.fcr ?? '—' }}</span></td>
              @if (onglet() === 'a_analyser') {
                <td class="verbatim">{{ x.verbatim || '—' }}</td>
                <td>@for (i of x.restants; track i) { <span class="badge danger">{{ i }}</span> }</td>
              } @else if (x.analyse) {
                <td><strong>{{ x.analyse.indicateur }}</strong><div class="sub">{{ x.analyse.valeur }}</div></td>
                <td>{{ x.analyse.causes.join(' › ') || '—' }}</td>
                <td class="verbatim">{{ x.analyse.commentaire }}@if (x.analyse.action) { <div class="sub">Action : {{ x.analyse.action }}</div> }</td>
                <td>{{ x.analyse.auteur }}<div class="sub">{{ (x.analyse.modifie_le || x.analyse.cree_le) | date: 'dd/MM/yyyy' }}@if (x.analyse.modifie_le) { · modifiée }</div></td>
              }
            </tr>
          } @empty {
            <tr><td colspan="11" class="empty">{{ charge() ? (onglet() === 'a_analyser' ? 'Aucun client à analyser avec ces filtres.' : 'Aucune analyse avec ces filtres.') : 'Chargement…' }}</td></tr>
          }
        </table></div>
        <app-pagination [page]="pagination().page" [pages]="pagination().pages" [total]="pagination().total" [taille]="pagination().taille" (changer)="charger($event)" />
      </div>

      @if (ouverte() && detail(); as d) {
        <div class="analyse-zone" id="analyse">
          <div class="card analyse">
            <div class="entete"><h2>Analyse · client #{{ d.entree_id }}</h2><span class="spacer"></span>
              <button class="ghost" (click)="fermer()">Fermer</button></div>
            <p class="sub">{{ d.campagne }} · lancement #{{ d.lancement_id }} · {{ d.ligne }} · {{ d.numero }} · sondé le {{ d.date | date: 'dd/MM/yyyy HH:mm' }}</p>
            @if (d.verbatim) { <blockquote>{{ d.verbatim }}</blockquote> }
            @for (i of d.indicateurs; track i.indicateur) {
              <section class="indicateur">
                <h3><span class="badge danger">{{ i.indicateur }}</span> {{ i.libelle }} <span class="sub">· réponse : {{ i.valeur }}</span></h3>
                @if (i.analyse && edition() !== i.indicateur) {
                  <dl>
                    <dt>Cause</dt><dd>{{ i.analyse.causes.join(' › ') || 'Sans arborescence' }}</dd>
                    <dt>Commentaire</dt><dd>{{ i.analyse.commentaire }}</dd>
                    @if (i.analyse.action) { <dt>Action menée</dt><dd>{{ i.analyse.action }}</dd> }
                    <dt>Par</dt><dd>{{ i.analyse.auteur ?? '—' }} le {{ i.analyse.cree_le | date: 'dd/MM/yyyy HH:mm' }}
                      @if (i.analyse.modifie_le) { · modifiée par {{ i.analyse.modifie_par }} le {{ i.analyse.modifie_le | date: 'dd/MM/yyyy HH:mm' }} }</dd>
                  </dl>
                  @if (peutAnalyser()) { <button (click)="modifier(i)">Modifier l'analyse</button> }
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
                      <button class="primary" [disabled]="!pret(i, fo)" (click)="enregistrer(i, fo)">{{ i.analyse ? 'Enregistrer la modification' : 'Enregistrer l\\'analyse' }}</button>
                      @if (i.analyse) { <button class="ghost" (click)="edition.set(null)">Annuler</button> }
                      @if (!pret(i, fo)) { <span class="sub">{{ manque(i, fo) }}</span> }
                    </div>
                  }
                } @else { <p class="sub">Pas encore analysé.</p> }
              </section>
            }
          </div>
          @if (auth.peut('lancements.consulter')) {
            <app-fiche-entree [entreeId]="ouverte()!" (fermer)="fermer()" />
          }
        </div>
      }
    }

    @if (onglet() === 'arborescence') {
      <div class="card filtres">
        <label class="field">Campagne
          <select [ngModel]="arbreCampagne()" (ngModelChange)="arbreCampagne.set($event); chargerArbre()">
            <option [ngValue]="null">— Choisir —</option>
            @for (c of options().campagnes; track c.id) { <option [ngValue]="c.id">{{ c.nom }}</option> }
          </select></label>
        <label class="field">Indicateur
          <select [ngModel]="arbreIndicateur()" (ngModelChange)="arbreIndicateur.set($event); chargerArbre()">
            @for (i of indicateurs; track i) { <option [value]="i">{{ libellesInd[i] }}</option> }
          </select></label>
      </div>
      @if (arbreCampagne()) {
        <div class="card">
          <h2>{{ nomCampagne(arbreCampagne()!) }} · {{ libellesInd[arbreIndicateur()] }}</h2>
          <p class="sub">4 niveaux de listes liées. Les analyses déjà faites gardent leurs libellés si vous renommez ou supprimez une option.</p>
          @if (!arbre().length) {
            <p class="empty">Aucune cause définie.</p>
            @if (peutParametrer() && sourcesCopie().length) {
              <div class="copie">
                <label class="field">Copier depuis
                  <select [(ngModel)]="sourceCopie">
                    <option [ngValue]="null">— Choisir —</option>
                    @for (s of sourcesCopie(); track $index) { <option [ngValue]="s">{{ s.campagne }} · {{ libellesInd[s.indicateur] }} ({{ s.options }} options)</option> }
                  </select></label>
                <button [disabled]="!sourceCopie" (click)="copier()">Copier</button>
              </div>
            }
          }
          <ul class="arbre">
            @for (n of arbre(); track n.id) { <ng-container *ngTemplateOutlet="noeud; context: { $implicit: n }" /> }
          </ul>
          @if (peutParametrer()) {
            <div class="ajout"><input [(ngModel)]="nouveaux['racine']" placeholder="Nouvelle cause de niveau 1" (keyup.enter)="ajouter(null)" />
              <button (click)="ajouter(null)" [disabled]="!nouveaux['racine']?.trim()">Ajouter</button></div>
          } @else if (!campagneGeree()) { <p class="sub">Lecture seule : cette arborescence se modifie depuis le site qui gère la campagne, avec le droit de paramétrage.</p> }
        </div>
      }
      <ng-template #noeud let-n>
        <li>
          <div class="ligne-arbre">
            <span class="niv">N{{ n.niveau }}</span>
            @if (renomme() === n.id) {
              <input [(ngModel)]="libelleRenomme" (keyup.enter)="renommer(n)" />
              <button (click)="renommer(n)">OK</button><button class="ghost" (click)="renomme.set(null)">Annuler</button>
            } @else {
              <span class="lib">{{ n.libelle }}</span>
              @if (peutParametrer()) {
                <button class="ghost" (click)="renomme.set(n.id); libelleRenomme = n.libelle">Renommer</button>
                @if (n.niveau < 4) { <button class="ghost" (click)="ajoutSous.set(n.id)">Ajouter dessous</button> }
                <button class="ghost danger" (click)="supprimer(n)">Supprimer</button>
              }
            }
          </div>
          @if (ajoutSous() === n.id) {
            <div class="ajout"><input [(ngModel)]="nouveaux[n.id]" [placeholder]="'Cause de niveau ' + (n.niveau + 1) + ' sous « ' + n.libelle + ' »'" (keyup.enter)="ajouter(n)" />
              <button (click)="ajouter(n)" [disabled]="!nouveaux[n.id]?.trim()">Ajouter</button><button class="ghost" (click)="ajoutSous.set(null)">Annuler</button></div>
          }
          @if (n.enfants.length) {
            <ul>@for (e of n.enfants; track e.id) { <ng-container *ngTemplateOutlet="noeud; context: { $implicit: e }" /> }</ul>
          }
        </li>
      </ng-template>
    }
    </div>
  `,
  styles: `
    .filtres { display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-end; }
    .filtres .spacer, .entete .spacer { flex: 1; }
    .badges { display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 16px; }
    .badge-ind { display: flex; align-items: baseline; gap: 8px; background: var(--surface); border: 1px solid var(--border-fort); padding: 10px 14px; font-weight: 400; color: var(--text); }
    .badge-ind .n { font-size: 22px; font-weight: 700; color: var(--danger-texte); }
    .badge-ind.vide .n { color: var(--muted); }
    .badge-ind.actif { border-color: var(--orange); box-shadow: inset 0 -4px 0 var(--orange); background: var(--accent-soft); }
    tr.clic { cursor: pointer; }
    tr.clic:hover td { background: var(--accent-soft); }
    .alarme { background: var(--danger-soft); color: var(--danger-texte); font-weight: 700; padding: 1px 6px; white-space: nowrap; }
    td.verbatim { max-width: 320px; font-size: 13px; }
    td.num { white-space: nowrap; }
    td .badge { margin-right: 4px; }
    .analyse-zone { display: grid; gap: 16px; grid-template-columns: minmax(0, 1fr); }
    @media (min-width: 1300px) { .analyse-zone { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); align-items: start; } }
    .analyse { border-top: 4px solid var(--orange); }
    .entete { display: flex; align-items: center; }
    blockquote { margin: 12px 0; padding: 8px 12px; border-left: 4px solid var(--border-fort); background: var(--surface-2); font-size: 13px; }
    .indicateur { border-top: 1px solid var(--border); padding-top: 12px; margin-top: 12px; display: grid; gap: 10px; }
    .indicateur h3 { margin: 0; font-size: 15px; }
    .niveaux { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 8px; }
    textarea { width: 100%; }
    .actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    dl { display: grid; grid-template-columns: max-content 1fr; gap: 4px 12px; margin: 0; font-size: 13px; }
    dt { color: var(--muted); }
    .arbre, .arbre ul { list-style: none; margin: 0; padding-left: 0; }
    .arbre ul { padding-left: 24px; border-left: 1px solid var(--border); margin-left: 12px; }
    .ligne-arbre { display: flex; align-items: center; gap: 6px; padding: 4px 0; }
    .ligne-arbre .lib { font-weight: 600; }
    .niv { font-size: 11px; color: var(--muted); border: 1px solid var(--border); padding: 0 4px; }
    .ajout, .copie { display: flex; gap: 8px; align-items: flex-end; margin: 8px 0; }
    .ajout input { min-width: 280px; }
  `,
})
export class Causes {
  auth = inject(Auth);
  private http = inject(HttpClient);
  indicateurs = INDICATEURS;
  libellesInd = LIBELLES_IND;
  onglet = signal<Onglet>('a_analyser');
  erreur = signal('');
  message = signal('');
  options = signal<{ campagnes: any[]; lancements: any[]; categories: Record<string, string> }>({ campagnes: [], lancements: [], categories: {} });
  f = signal({ campagne: '', lancement: '', du: '', au: '' });
  choix = signal<string | null>(null); // badge actif : catégorie (à analyser) ou indicateur (analysées)
  lignes = signal<any[]>([]);
  compteurs = signal<Record<string, number>>({});
  pagination = signal({ page: 1, pages: 1, total: 0, taille: 10 });
  charge = signal(false);
  ouverte = signal<number | null>(null);
  detail = signal<any>(null);
  edition = signal<string | null>(null);
  formulaires: Record<string, Formulaire> = {};
  // Arborescence
  arbreCampagne = signal<number | null>(null);
  arbreIndicateur = signal('DSAT');
  arbre = signal<Noeud[]>([]);
  sourcesCopie = signal<any[]>([]);
  sourceCopie: any = null;
  renomme = signal<number | null>(null);
  libelleRenomme = '';
  ajoutSous = signal<number | null>(null);
  nouveaux: Record<string | number, string> = {};

  peutAnalyser = computed(() => this.auth.peut('causes.analyser'));
  onglets = computed(() => {
    const o: [Onglet, string][] = [];
    if (this.auth.peut('causes.analyser')) o.push(['a_analyser', 'À analyser']);
    if (this.auth.peut('causes.consulter', 'causes.analyser')) o.push(['analysees', 'Analysées']);
    o.push(['arborescence', 'Arborescence des causes']);
    return o;
  });
  lancementsFiltres = computed(() => this.options().lancements.filter((l) => !this.f().campagne || '' + l.campagne_id === this.f().campagne));
  badges = computed(() => {
    const c = this.compteurs();
    if (this.onglet() === 'a_analyser') return Object.entries(this.options().categories).map(([cle, libelle]) => ({ cle, libelle, n: c[cle] ?? 0 }));
    return INDICATEURS.map((cle) => ({ cle, libelle: 'Analyses ' + LIBELLES_IND[cle], n: c[cle] ?? 0 }));
  });
  campagneGeree = computed(() => !!this.options().campagnes.find((c) => c.id === this.arbreCampagne())?.gere);
  peutParametrer = computed(() => this.campagneGeree());

  constructor() {
    this.http.get<any>('/api/causes/filtres').subscribe({
      next: (o) => {
        this.options.set(o);
        this.onglet.set(this.onglets()[0][0]);
        if (this.onglet() !== 'arborescence') this.charger();
      },
      error: (e) => this.erreur.set(messageErreur(e)),
    });
  }

  nomCampagne(id: number) {
    return this.options().campagnes.find((c) => c.id === id)?.nom ?? '#' + id;
  }

  choisir(o: Onglet) {
    this.lignes.set([]); // les lignes d'un onglet n'ont pas la forme de l'autre
    this.charge.set(false);
    this.onglet.set(o);
    this.choix.set(null);
    this.fermer();
    this.message.set('');
    if (o === 'arborescence') {
      if (!this.arbreCampagne() && this.options().campagnes.length) this.arbreCampagne.set(this.options().campagnes[0].id);
      this.chargerArbre();
    } else this.charger();
  }

  filtrer(changement: Partial<{ campagne: string; lancement: string; du: string; au: string }>) {
    this.f.update((f) => ({ ...f, ...changement }));
    this.charger();
  }

  effacer() {
    this.f.set({ campagne: '', lancement: '', du: '', au: '' });
    this.charger();
  }

  basculer(cle: string) {
    this.choix.set(this.choix() === cle ? null : cle);
    this.charger();
  }

  private params(page = 1): Record<string, string | number> {
    const f = this.f();
    const p: Record<string, string | number> = { page };
    if (f.campagne) p['campagne_id'] = f.campagne;
    if (f.lancement) p['lancement_id'] = f.lancement;
    if (f.du) p['du'] = f.du;
    if (f.au) p['au'] = f.au;
    if (this.choix()) p[this.onglet() === 'a_analyser' ? 'categorie' : 'indicateur'] = this.choix()!;
    return p;
  }

  charger(page = 1) {
    this.erreur.set('');
    const url = this.onglet() === 'a_analyser' ? '/api/causes/a-analyser' : '/api/causes/analysees';
    this.http.get<any>(url, { params: this.params(page) }).subscribe({
      next: (r) => {
        this.lignes.set(r.lignes);
        this.compteurs.set(r.compteurs);
        this.pagination.set(r);
        this.charge.set(true);
      },
      error: (e) => this.erreur.set(messageErreur(e)),
    });
  }

  async exporter() {
    try {
      const p = { ...this.params() };
      delete p['page'];
      const blob = await firstValueFrom(this.http.get('/api/causes/analysees/export', { params: p, responseType: 'blob' }));
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = `SONDOO_causes_insatisfaction_${new Date().toISOString().slice(0, 10)}.xlsx`;
      a.click();
      URL.revokeObjectURL(a.href);
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }

  // --- Analyse d'une entrée --------------------------------------------------------------

  ouvrir(eid: number) {
    this.ouverte.set(eid);
    this.edition.set(null);
    this.message.set('');
    this.chargerDetail(eid, true);
  }

  fermer() {
    this.ouverte.set(null);
    this.detail.set(null);
  }

  private chargerDetail(eid: number, defiler = false) {
    this.http.get<any>(`/api/causes/entrees/${eid}`).subscribe({
      next: (d) => {
        this.formulaires = {};
        for (const i of d.indicateurs) if (!i.analyse) this.formulaires[i.indicateur] = { choix: [], commentaire: '', action: '' };
        this.detail.set(d);
        if (defiler) setTimeout(() => document.getElementById('analyse')?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
      },
      error: (e) => this.erreur.set(messageErreur(e)),
    });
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

  /** Chemin complet : jusqu'à une option sans suite. */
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
    if (i.arbre.length && !this.cheminComplet(i.arbre, fo.choix)) return 'Choisissez la cause jusqu\'au dernier niveau.';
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
      else await firstValueFrom(this.http.post(`/api/causes/entrees/${this.ouverte()}/analyses`, corps));
      this.message.set(`Analyse ${i.indicateur} enregistrée pour le client #${this.ouverte()}.`);
      this.edition.set(null);
      this.chargerDetail(this.ouverte()!);
      this.charger(this.pagination().page);
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }

  // --- Arborescence ----------------------------------------------------------------------

  chargerArbre() {
    const cid = this.arbreCampagne();
    this.renomme.set(null);
    this.ajoutSous.set(null);
    if (!cid) return;
    this.http.get<Noeud[]>('/api/causes/arborescence', { params: { campagne_id: cid, indicateur: this.arbreIndicateur() } }).subscribe({
      next: (a) => this.arbre.set(a),
      error: (e) => this.erreur.set(messageErreur(e)),
    });
    if (this.peutParametrer()) {
      this.http.get<any[]>('/api/causes/arborescences').subscribe((s) =>
        this.sourcesCopie.set(s.filter((x) => !(x.campagne_id === cid && x.indicateur === this.arbreIndicateur()))));
    }
  }

  private async agir(appel: Promise<unknown>, message: string) {
    this.erreur.set('');
    try {
      await appel;
      this.message.set(message);
      this.chargerArbre();
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }

  ajouter(parent: Noeud | null) {
    const cle = parent ? parent.id : 'racine';
    const libelle = (this.nouveaux[cle] ?? '').trim();
    if (!libelle) return;
    this.nouveaux[cle] = '';
    this.agir(firstValueFrom(this.http.post('/api/causes/options', {
      campagne_id: this.arbreCampagne(), indicateur: this.arbreIndicateur(), parent_id: parent?.id ?? null, libelle,
    })), `« ${libelle} » ajouté.`);
  }

  renommer(n: Noeud) {
    this.agir(firstValueFrom(this.http.patch(`/api/causes/options/${n.id}`, { libelle: this.libelleRenomme })), 'Option renommée.');
  }

  supprimer(n: Noeud) {
    const compter = (x: Noeud): number => 1 + x.enfants.reduce((s, e) => s + compter(e), 0);
    const total = compter(n);
    const texte = total > 1
      ? `Supprimer « ${n.libelle} » et les ${total - 1} options qui en dépendent aux niveaux inférieurs ?`
      : `Supprimer « ${n.libelle} » ?`;
    if (!confirm(texte + '\nLes analyses déjà faites gardent leurs libellés.')) return;
    this.agir(firstValueFrom(this.http.delete(`/api/causes/options/${n.id}`)), `${total} option(s) supprimée(s).`);
  }

  copier() {
    const s = this.sourceCopie;
    if (!s) return;
    this.agir(firstValueFrom(this.http.post('/api/causes/arborescence/copier', {
      source_campagne_id: s.campagne_id, source_indicateur: s.indicateur, campagne_id: this.arbreCampagne(), indicateur: this.arbreIndicateur(),
    })), `Arborescence copiée depuis ${s.campagne} · ${s.indicateur}.`);
    this.sourceCopie = null;
  }
}
