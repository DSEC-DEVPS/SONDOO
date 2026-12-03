import { DatePipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { Auth, messageErreur } from '../../core/auth';
import { ActivatedRoute, Router } from '@angular/router';
import { ArbreCauses } from '../../shared/arbre-causes';
import { Pagination } from '../../shared/pagination';

type Onglet = 'a_analyser' | 'analysees' | 'arborescence';

const INDICATEURS = ['DSAT', 'NPS', 'FCR'];
const LIBELLES_IND: Record<string, string> = { DSAT: 'DSAT', NPS: 'NPS détracteur', FCR: 'FCR non résolu' };

/** Causes d'insatisfaction : clients à analyser (badges par indicateur), analyses faites, arborescence des causes. */
@Component({
  selector: 'app-causes',
  imports: [DatePipe, FormsModule, ArbreCauses, Pagination],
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
            <tr class="clic" [class.choisie]="ouverte() === x.entree_id" (click)="ouvrir(x.entree_id, $event)" (auxclick)="ouvrir(x.entree_id, $event)"
              title="Ouvrir l'analyse du client n° {{ x.entree_id }}">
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
    }

    @if (onglet() === 'arborescence') {
      <div class="card filtres">
        <label class="field">Campagne
          <select [ngModel]="arbreCampagne()" (ngModelChange)="arbreCampagne.set($event); chargerSources()">
            <option [ngValue]="null">— Choisir —</option>
            @for (c of options().campagnes; track c.id) { <option [ngValue]="c.id">{{ c.nom }}</option> }
          </select></label>
        <label class="field">Indicateur
          <select [ngModel]="arbreIndicateur()" (ngModelChange)="arbreIndicateur.set($event); chargerSources()">
            @for (i of indicateurs; track i) { <option [value]="i">{{ libellesInd[i] }}</option> }
          </select></label>
        @if (peutParametrer() && sourcesCopie().length) {
          <span class="spacer"></span>
          <label class="field">Copier depuis (arborescence vide seulement)
            <select [(ngModel)]="sourceCopie">
              <option [ngValue]="null">— Choisir —</option>
              @for (s of sourcesCopie(); track $index) { <option [ngValue]="s">{{ s.campagne }} · {{ libellesInd[s.indicateur] }} ({{ s.options }} options)</option> }
            </select></label>
          <button [disabled]="!sourceCopie" (click)="copier()">Copier</button>
        }
      </div>
      @if (arbreCampagne()) {
        <div class="card">
          <h2>{{ nomCampagne(arbreCampagne()!) }} · {{ libellesInd[arbreIndicateur()] }}</h2>
          <p class="sub">Jusqu'à 5 niveaux de listes liées. Les analyses déjà faites gardent leurs libellés si vous renommez, déplacez ou supprimez une option.
            @if (!peutParametrer()) { Lecture seule@if (auth.peut('causes.parametrer')) { : la campagne est gérée par un autre site } . }</p>
          <app-arbre-causes [campagneId]="arbreCampagne()!" [indicateur]="arbreIndicateur()" [editable]="peutParametrer()" [version]="versionArbre()" />
        </div>
      }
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
  ouverte = signal<number | null>(null); // client dont on revient : sa ligne reste surlignée
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  // Arborescence
  arbreCampagne = signal<number | null>(null);
  arbreIndicateur = signal('DSAT');
  versionArbre = signal(0);
  sourcesCopie = signal<any[]>([]);
  sourceCopie: any = null;

  peutAnalyser = computed(() => this.auth.peut('causes.analyser'));
  onglets = computed(() => {
    const o: [Onglet, string][] = [];
    if (this.auth.peut('causes.analyser')) o.push(['a_analyser', 'À analyser']);
    if (this.auth.peut('causes.consulter', 'causes.analyser')) o.push(['analysees', 'Analysées']);
    if (this.auth.peut('causes.arborescence')) o.push(['arborescence', 'Arborescence des causes']);
    return o;
  });
  lancementsFiltres = computed(() => this.options().lancements.filter((l) => !this.f().campagne || '' + l.campagne_id === this.f().campagne));
  badges = computed(() => {
    const c = this.compteurs();
    if (this.onglet() === 'a_analyser') return Object.entries(this.options().categories).map(([cle, libelle]) => ({ cle, libelle, n: c[cle] ?? 0 }));
    return INDICATEURS.map((cle) => ({ cle, libelle: 'Analyses ' + LIBELLES_IND[cle], n: c[cle] ?? 0 }));
  });
  campagneGeree = computed(() => !!this.options().campagnes.find((c) => c.id === this.arbreCampagne())?.gere);
  peutParametrer = computed(() => this.auth.peut('causes.parametrer') && this.campagneGeree());

  constructor() {
    this.http.get<any>('/api/causes/filtres').subscribe({
      next: (o) => {
        this.options.set(o);
        if (!this.onglets().length) return;
        // La liste revient telle qu'on l'avait laissée (filtres, badge, page, client ouvert) : tout est dans l'adresse
        const q = this.route.snapshot.queryParamMap;
        const voulu = q.get('onglet') as Onglet | null;
        this.onglet.set(this.onglets().some((x) => x[0] === voulu) ? voulu! : this.onglets()[0][0]);
        this.f.set({ campagne: q.get('campagne') ?? '', lancement: q.get('lancement') ?? '', du: q.get('du') ?? '', au: q.get('au') ?? '' });
        this.choix.set(q.get('choix'));
        this.ouverte.set(q.get('ouverte') ? Number(q.get('ouverte')) : null);
        if (this.onglet() === 'arborescence') this.preparerArbre();
        else this.charger(Number(q.get('page') ?? 1));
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
    this.ouverte.set(null);
    this.message.set('');
    if (o === 'arborescence') {
      this.preparerArbre();
      this.memoriser(1);
    } else this.charger();
  }

  private preparerArbre() {
    if (!this.arbreCampagne() && this.options().campagnes.length) this.arbreCampagne.set(this.options().campagnes[0].id);
    this.chargerSources();
  }

  /** Contexte de la liste dans l'adresse, sans recharger la page. */
  private contexte(page: number): Record<string, string | number> {
    const f = this.f();
    const c: Record<string, string | number> = { onglet: this.onglet() };
    for (const [k, v] of Object.entries(f)) if (v) c[k] = v;
    if (this.choix()) c['choix'] = this.choix()!;
    if (page > 1) c['page'] = page;
    return c;
  }

  private memoriser(page: number) {
    const q: Record<string, string | number> = { ...this.contexte(page) };
    if (this.ouverte()) q['ouverte'] = this.ouverte()!;
    this.router.navigate([], { queryParams: q, replaceUrl: true });
  }

  /** Un clic ouvre la page d'analyse du client ; Ctrl/Cmd ou clic molette, dans un nouvel onglet. */
  ouvrir(eid: number, ev: MouseEvent) {
    if (ev.type === 'auxclick' && ev.button !== 1) return;
    if (window.getSelection()?.toString()) return;
    const arbre = this.router.createUrlTree(['/causes/clients', eid], { queryParams: this.contexte(this.pagination().page) });
    if (ev.ctrlKey || ev.metaKey || ev.button === 1) window.open(this.router.serializeUrl(arbre), '_blank');
    else this.router.navigateByUrl(arbre);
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
        this.memoriser(r.page);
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

  // --- Arborescence ----------------------------------------------------------------------

  chargerSources() {
    this.versionArbre.update((v) => v + 1);
    if (!this.peutParametrer()) return;
    const cid = this.arbreCampagne();
    this.http.get<any[]>('/api/causes/arborescences').subscribe((s) =>
      this.sourcesCopie.set(s.filter((x) => !(x.campagne_id === cid && x.indicateur === this.arbreIndicateur()))));
  }

  async copier() {
    const s = this.sourceCopie;
    if (!s) return;
    this.erreur.set('');
    try {
      await firstValueFrom(this.http.post('/api/causes/arborescence/copier', {
        source_campagne_id: s.campagne_id, source_indicateur: s.indicateur, campagne_id: this.arbreCampagne(), indicateur: this.arbreIndicateur(),
      }));
      this.message.set(`Arborescence copiée depuis ${s.campagne} · ${s.indicateur}.`);
      this.sourceCopie = null;
      this.chargerSources();
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }
}
