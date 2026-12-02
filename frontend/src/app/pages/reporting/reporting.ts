import { DatePipe, DecimalPipe, PercentPipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { Auth, messageErreur } from '../../core/auth';
import { Courbe, Point } from '../../shared/courbe';
import { nettoyer, telecharger } from '../../shared/telechargement';

type Onglet = 'tableau' | 'axes' | 'copc' | 'verbatims' | 'agents' | 'clients' | 'rapports';

interface Indicateur { cle: string; libelle: string; type: 'pct' | 'nombre' | 'nps'; sens: 1 | -1; aide: string }

const INDICATEURS: Indicateur[] = [
  { cle: 'csat', libelle: 'CSAT', type: 'pct', sens: 1, aide: 'Part des notes 4 et 5' },
  { cle: 'dsat', libelle: 'DSAT', type: 'pct', sens: -1, aide: 'Part des notes 1 et 2 : insatisfaits' },
  { cle: 'nps', libelle: 'NPS', type: 'nps', sens: 1, aide: '% de 9-10 moins % de 0-6' },
  { cle: 'fcr', libelle: 'FCR', type: 'pct', sens: 1, aide: 'Résolu au premier contact' },
  { cle: 'joignabilite', libelle: 'Joignabilité', type: 'pct', sens: 1, aide: 'Avec contact ÷ terminées' },
  { cle: 'completion', libelle: 'Complétion', type: 'pct', sens: 1, aide: 'Sondées ÷ avec contact' },
  { cle: 'reussite', libelle: 'Réussite', type: 'pct', sens: 1, aide: 'Sondées ÷ terminées' },
  { cle: 'taux_refus', libelle: 'Refus', type: 'pct', sens: -1, aide: 'Refus ÷ avec contact' },
  { cle: 'tentatives_par_sonde', libelle: 'Tentatives par sondé', type: 'nombre', sens: -1, aide: 'Réglage des tentatives' },
  { cle: 'delai_median_jours', libelle: 'Délai ticket → sondage', type: 'nombre', sens: -1, aide: 'Médiane, en jours' },
  { cle: 'sondees', libelle: 'Sondés', type: 'nombre', sens: 1, aide: 'Entrées sondées' },
];
/** Base de chaque indicateur : ce que comptent les barres grises de la courbe. */
const VOLUMES: Record<string, [string, string]> = {
  csat: ['csat_reponses', 'réponses'], dsat: ['csat_reponses', 'réponses'], nps: ['nps_reponses', 'réponses'],
  fcr: ['fcr_reponses', 'réponses'], joignabilite: ['finales', 'entrées terminées'], reussite: ['finales', 'entrées terminées'],
  completion: ['contact', 'contacts'], taux_refus: ['contact', 'contacts'], tentatives_par_sonde: ['sondees', 'sondés'],
  delai_median_jours: ['sondees', 'sondés'], sondees: ['sondees', 'sondés'],
};
const AXES: [string, string][] = [['campagne', 'Campagne'], ['lancement', 'Lancement'], ['ligne', 'Ligne'], ['service', 'Service'],
  ['site', 'Site'], ['groupe', 'Groupe de traitement'], ['conseiller', 'Conseiller du ticket'], ['motif', 'Motif'], ['canal', 'Canal'], ['agent', 'Agent sondeur']];
const FILTRES_TEXTE: [string, string][] = [['ligne', 'Ligne'], ['service', 'Service'], ['site', 'Site'], ['groupe', 'Groupe'],
  ['conseiller', 'Conseiller'], ['motif', 'Motif'], ['canal', 'Canal']];

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

@Component({
  selector: 'app-reporting',
  imports: [FormsModule, DatePipe, DecimalPipe, PercentPipe, Courbe],
  template: `
    <div class="page">
      <div class="page-head"><div><h1>Reporting</h1>
        <p class="sub">Calculé directement à partir des appels et des réponses.
          @if (auth.est('agent')) { Vos chiffres uniquement. } @if (auth.est('superviseur')) { Chiffres de votre équipe. }</p></div></div>

      <div class="card filtres">
        <div class="row">
          <label class="field">Du <input type="date" [(ngModel)]="f.debut" (change)="chargerAxes()" /></label>
          <label class="field">au <input type="date" [(ngModel)]="f.fin" (change)="chargerAxes()" /></label>
          <label class="field">Campagne <select [(ngModel)]="f.campagne_id" (ngModelChange)="chargerAxes()"><option [ngValue]="null">Toutes</option>
            @for (c of axes()?.campagnes ?? []; track c.id) { <option [ngValue]="c.id">{{ c.nom }}{{ compte('campagne_id', c.id) }}</option> }</select></label>
          <label class="field">Lancement <select [(ngModel)]="f.lancement_id" (ngModelChange)="chargerAxes()"><option [ngValue]="null">Tous</option>
            @for (l of axes()?.lancements ?? []; track l.id) { <option [ngValue]="l.id">{{ l.libelle }}{{ compte('lancement_id', l.id) }}</option> }</select></label>
          @if (axes()?.agents) {
            <label class="field">Agent sondeur <select [(ngModel)]="f.agent_id" (ngModelChange)="chargerAxes()"><option [ngValue]="null">Tous</option>
              @for (a of axes()!.agents; track a.id) { <option [ngValue]="a.id">{{ a.nom }}{{ compte('agent_id', a.id) }}</option> }</select></label>
          }
          @for (x of filtresTexte; track x[0]) {
            <label class="field">{{ x[1] }} <select [(ngModel)]="f[x[0]]" (ngModelChange)="chargerAxes()"><option [ngValue]="null">Tous</option>
              @for (v of axes()?.[x[0]] ?? []; track v) { <option [ngValue]="v">{{ v }}{{ compte(x[0], v) }}</option> }</select></label>
          }
          <button class="primary" style="align-self:flex-end" (click)="appliquer()">Appliquer</button>
          @if (nbFiltres()) { <button class="ghost" style="align-self:flex-end" (click)="effacer()">Effacer les filtres</button> }
          <span class="spacer"></span>
          <button style="align-self:flex-end" (click)="exporter('tout')"
            title="Excel : filtres, synthèse avec comparaison, jour par jour, mois par mois, chaque axe, COPC, agents et verbatims, selon les filtres ci-contre.">Tout exporter</button>
          @if (auth.peut('reporting.sondages_complets')) {
            <span class="export-sondages">
              <button (click)="exporter('sondages_complets', { controles_termines: controlesTermines })"
                title="Excel : une ligne par client sondé, une feuille par questionnaire, avec réponses, commentaires, corrections et contrôles. Suit les filtres ci-contre.">Exporter les sondages complets</button>
              <label class="chk" title="Sans les sondages dont une relecture, une anomalie ou un contre-appel est encore en cours"><input type="checkbox" [(ngModel)]="controlesTermines" /> contrôles terminés seulement</label>
            </span>
          }
        </div>
      </div>

      <div class="tabs">
        @for (o of onglets(); track o[0]) { <button [class.active]="onglet() === o[0]" (click)="choisir(o[0])">{{ o[1] }}</button> }
      </div>
      @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }
      @if (message()) { <div class="alert ok">{{ message() }}</div> }

      @switch (onglet()) {
        @case ('tableau') {
          @if (synthese(); as s) {
            <p class="sub">Du {{ s.periode.debut | date: 'dd/MM/yyyy' }} au {{ s.periode.fin | date: 'dd/MM/yyyy' }}, comparé au
              {{ s.precedente.debut | date: 'dd/MM' }} – {{ s.precedente.fin | date: 'dd/MM/yyyy' }} · {{ s.indicateurs.finales | number }} entrées terminées.</p>
            <div class="kpis">
              @for (i of indicateurs; track i.cle) {
                <button class="kpi" [class.choisi]="courbeSur() === i.cle" (click)="courbeSur.set(i.cle)" [title]="i.aide">
                  <div class="v">{{ valeur(i, s.indicateurs[i.cle]) }}</div>
                  <div class="l">{{ i.libelle }}</div>
                  @if (ecart(i, s); as e) { <div class="delta" [class.mieux]="e.mieux" [class.moins]="!e.mieux">{{ e.texte }}</div> }
                </button>
              }
            </div>
            <div class="card">
              <div class="row"><h2 style="margin:0">{{ indicateurCourbe().libelle }}, {{ libellesPas[pasCourbe()] }}</h2><span class="spacer"></span>
                <span class="sub">Cliquez sur un indicateur pour changer de courbe</span>
                <div class="bascule-pas" role="group">
                  @for (p of ['jour', 'semaine', 'mois']; track p) {
                    <button [class.actif]="pasCourbe() === p" [disabled]="p === 'mois' && nbFiltresHorsCampagne()"
                      [title]="p === 'mois' && nbFiltresHorsCampagne() ? 'Le mois par mois ne se filtre que par campagne' : ''"
                      (click)="choisirPas($any(p))">{{ p === 'jour' ? 'Jour' : p === 'semaine' ? 'Semaine' : 'Mois' }}</button>
                  }
                </div>
                <button (click)="exporter('serie', { pas: pasCourbe() })">Excel</button></div>
              <app-courbe [points]="points()" [pourcentage]="indicateurCourbe().type === 'pct'" [titre]="indicateurCourbe().libelle"
                [messageVide]="'Aucune valeur de ' + indicateurCourbe().libelle + ' du ' + dateCourte(f.debut) + ' au ' + dateCourte(f.fin) + '.'" />
              @if (courbeRemplie()) { <p class="sub legende">Barres grises : nombre de {{ uniteVolume() }} derrière chaque point. Les périodes sans valeur sont sautées.</p> }
            </div>
            <div class="card">
              <div class="row"><h2 style="margin:0">Mois par mois</h2><span class="spacer"></span>
                <span class="sub">Conservé même après la libération de l'outil</span><button (click)="exporter('serie', { pas: 'mois' })">Excel</button></div>
              @if (nbFiltresHorsCampagne()) { <p class="sub">Les séries mensuelles ne se filtrent que par campagne.</p> }
              @else {
                <div class="table-wrap"><table>
                  <tr><th>Mois</th>@for (i of indicateurs; track i.cle) { <th class="n">{{ i.libelle }}</th> }</tr>
                  @for (m of mois(); track m.mois) {
                    <tr><td>{{ m.mois }}</td>@for (i of indicateurs; track i.cle) { <td class="n">{{ valeur(i, m[i.cle]) }}</td> }</tr>
                  }
                </table></div> }
            </div>
          }
        }

        @case ('axes') {
          <div class="card">
            <div class="row"><h2 style="margin:0">Indicateurs par</h2>
              <select [(ngModel)]="dim" (ngModelChange)="chargerDimension()">@for (a of axesListe; track a[0]) { <option [value]="a[0]">{{ a[1] }}</option> }</select>
              <span class="spacer"></span><button (click)="exporter('dimension', { dim })">Excel</button><button (click)="exporter('dimension', { dim }, 'csv')">CSV</button></div>
            <div class="table-wrap" style="margin-top:12px"><table>
              <tr><th>{{ libelleAxe() }}</th><th class="n">Terminées</th>@for (i of indicateurs; track i.cle) { <th class="n">{{ i.libelle }}</th> }</tr>
              @for (l of dimension(); track l.valeur) {
                <tr><td>{{ l.valeur }}</td><td class="n">{{ l.finales | number }}</td>@for (i of indicateurs; track i.cle) { <td class="n">{{ valeur(i, l[i.cle]) }}</td> }</tr>
              } @empty { <tr><td colspan="12" class="empty">Aucune entrée terminée sur la période.</td></tr> }
            </table></div>
          </div>
        }

        @case ('copc') {
          <div class="card">
            <div class="row"><h2 style="margin:0">Suivi COPC</h2>
              <input type="month" [(ngModel)]="moisCopc" (ngModelChange)="chargerCopc()" />
              <span class="spacer"></span><button (click)="exporter('copc', { mois: moisCopc })">Excel</button></div>
            <p class="sub">Sondés du mois rapportés au volume réel à sonder de la calculette ; projection au rythme des jours d'appel écoulés.</p>
            <div class="table-wrap"><table>
              <tr><th>Campagne</th><th>Ligne</th><th class="n">Objectif</th><th class="n">Sondés</th><th>Atteinte</th><th class="n">Projection fin de mois</th><th class="n">Atteinte projetée</th></tr>
              @for (x of copc(); track x.campagne + x.ligne) {
                <tr [class.err]="x.atteinte_projetee !== null && x.atteinte_projetee < 0.9">
                  <td>{{ x.campagne }}</td><td>{{ x.ligne }}</td><td class="n">{{ x.objectif ?? '—' }}</td><td class="n">{{ x.sondes }}</td>
                  <td>@if (x.objectif) { <div class="row"><div class="bar" [class.ok]="x.atteinte >= 1"><i [style.width.%]="min(100, 100 * x.atteinte)"></i></div><span class="sub">{{ x.atteinte | percent }}</span></div> }</td>
                  <td class="n">{{ x.projection ?? '—' }}</td><td class="n">{{ x.atteinte_projetee !== null ? (x.atteinte_projetee | percent) : '—' }}</td></tr>
              } @empty { <tr><td colspan="7" class="empty">Aucune donnée.</td></tr> }
            </table></div>
          </div>
        }

        @case ('verbatims') {
          <div class="card">
            <div class="row">
              <input placeholder="Rechercher un mot-clé" [(ngModel)]="recherche" (keyup.enter)="chargerVerbatims()" style="flex:1; max-width:360px" />
              <select [(ngModel)]="note" (ngModelChange)="chargerVerbatims()"><option [ngValue]="null">Toutes les réponses</option>
                <optgroup label="CSAT"><option value="csat_insatisfaits">Insatisfaits, notes 1 et 2 (DSAT)</option><option value="csat_satisfaits">Satisfaits, notes 4 et 5</option></optgroup>
                <optgroup label="NPS"><option value="nps_detracteurs">Détracteurs, 0 à 6</option><option value="nps_promoteurs">Promoteurs, 9 et 10</option></optgroup>
                <optgroup label="FCR"><option value="fcr_non">Non résolus au 1er contact</option><option value="fcr_oui">Résolus au 1er contact</option></optgroup></select>
              <button (click)="chargerVerbatims()">Rechercher</button><span class="spacer"></span>
              <button (click)="exporter('verbatims', { recherche, note })">Excel</button>
            </div>
            <p class="sub">{{ verbatims().length }} verbatims@if (auth.est('lecteur')) { , anonymisés }.</p>
            @for (v of verbatims(); track $index) {
              <div class="verbatim" [class.neg]="v.sens < 0" [class.pos]="v.sens > 0">
                <div class="txt">« {{ v.texte }} »</div>
                <div class="sub">{{ v.date | date: 'dd/MM/yyyy' }} · {{ v.campagne }} · {{ v.ligne }} · {{ v.question }}</div>
                <div class="notes-ind">
                  <span [class.vide]="!v.csat"><b>CSAT</b> {{ v.csat ?? '—' }}</span>
                  <span [class.vide]="!v.nps"><b>NPS</b> {{ v.nps ?? '—' }}</span>
                  <span [class.vide]="!v.fcr"><b>FCR</b> {{ v.fcr ?? '—' }}</span>
                </div>
              </div>
            } @empty { <p class="empty">Aucun verbatim.</p> }
          </div>
        }

        @case ('agents') {
          <div class="card">
            <div class="row"><h2 style="margin:0">Productivité des agents</h2><span class="spacer"></span><button (click)="exporter('productivite')">Excel</button></div>
            <div class="table-wrap" style="margin-top:12px"><table>
              <tr><th>Agent</th><th class="n">Tentatives</th><th class="n">Sondés</th><th class="n">Heures de présence</th><th class="n">Sondés par heure</th>
                <th class="n">Durée moyenne déclarée</th><th class="n">Issues signalées</th></tr>
              @for (p of productivite(); track p.agent_id) {
                <tr><td>{{ p.agent }}</td><td class="n">{{ p.tentatives }}</td><td class="n">{{ p.sondes }}</td><td class="n">{{ p.heures_presence | number: '1.1-1' }}</td>
                  <td class="n">{{ p.sondes_par_heure ?? '—' }}</td><td class="n">{{ p.duree_moyenne_s ? duree(p.duree_moyenne_s) : '—' }}</td>
                  <td class="n">@if (p.signalees) { <span class="badge danger">{{ p.signalees }}</span> } @else { 0 }</td></tr>
              } @empty { <tr><td colspan="7" class="empty">Aucune activité.</td></tr> }
            </table></div>
            <p class="sub" style="margin-top:8px">La durée est déclarative : de « J'appelle » à l'issue, et non la durée réelle de la communication.</p>
          </div>
        }

        @case ('clients') {
          <div class="card">
            <div class="row"><h2 style="margin:0">Clients très insatisfaits</h2><span class="spacer"></span>
              <select [(ngModel)]="statutClients" (ngModelChange)="chargerClients()"><option value="ouvert">À traiter</option><option value="tous">Tous</option></select></div>
            <p class="sub">Note de satisfaction la plus basse, ou NPS de 0 à 3 : à confier au service concerné.</p>
            <table>
              <tr><th>Date</th><th>Campagne</th><th>Numéro</th><th>Ticket</th><th>Réponse</th><th>Action</th></tr>
              @for (c of clients(); track c.id) {
                <tr><td>{{ c.date | date: 'dd/MM HH:mm' }}</td><td>{{ c.campagne }} · {{ c.ligne }}</td><td class="mono">{{ c.numero }}</td>
                  <td class="sub">{{ c.donnees?.motif }} · {{ c.donnees?.numero_case }}</td><td><span class="badge danger">{{ c.motif }}</span></td>
                  <td>@if (c.statut === 'ouvert') { <button (click)="traiterClient(c)">Noter l'action</button> } @else { <span class="sub">{{ c.action }}</span> }</td></tr>
              } @empty { <tr><td colspan="6" class="empty">Aucun client à traiter.</td></tr> }
            </table>
          </div>
        }

        @case ('rapports') {
          <div class="card">
            <div class="row"><h2 style="margin:0">Rapports mensuels</h2><span class="spacer"></span>
              @if (auth.peut('reporting.rapports_generer')) { <input type="month" [(ngModel)]="moisRapport" /><button (click)="genererRapport()">Produire maintenant</button> }</div>
            <p class="sub">Produits automatiquement le 1er de chaque mois pour le mois écoulé : synthèse, suivi COPC, lignes, agents, verbatims.</p>
            <table>
              <tr><th>Mois</th><th>Fichier</th><th>Produit le</th><th></th></tr>
              @for (r of rapports(); track r.id) {
                <tr><td>{{ r.details?.mois }}</td><td>{{ r.nom }}</td><td>{{ r.cree_le | date: 'dd/MM/yyyy HH:mm' }}</td>
                  <td><button (click)="fichier(r.id)">Télécharger</button></td></tr>
              } @empty { <tr><td colspan="4" class="empty">Aucun rapport.</td></tr> }
            </table>
          </div>
        }
      }
    </div>
  `,
  styles: `
    .bascule-pas { display: inline-flex; }
    .bascule-pas button { padding: 4px 12px; font-size: 12px; font-weight: 400; border: 1px solid var(--border-fort); background: var(--surface); }
    .bascule-pas button + button { border-left: none; }
    .bascule-pas button.actif { background: #000; color: #fff; border-color: #000; }
    .legende { margin: 6px 0 0; font-size: 12px; }
    .export-sondages { display: inline-grid; gap: 2px; align-self: flex-end; }
    .export-sondages .chk { display: inline-flex; gap: 6px; align-items: center; font-size: 12px; white-space: nowrap; }
    .filtres .row { align-items: flex-end; }
    .filtres select { max-width: 170px; }
    .kpis { grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); }
    button.kpi { text-align: left; cursor: pointer; padding: 14px 16px; border: 1px solid var(--border); border-top: 4px solid #000; font-weight: 400; background: #fff; color: #000; white-space: normal; }
    button.kpi:hover:not(:disabled) { background: #fff; color: #000; border-top-color: var(--orange); }
    button.kpi.choisi, button.kpi.choisi:hover:not(:disabled) { border-top-color: var(--orange); background: var(--orange-pale); }
    .delta { font-size: 12px; margin-top: 2px; color: var(--muted); }
    .delta.mieux::before { content: '▲ '; color: var(--ok); }
    .delta.mieux { color: var(--ok); }
    .delta.moins::before { content: '▼ '; color: var(--danger); }
    .delta.moins { color: var(--danger-texte); }
    .verbatim { border-left: 3px solid var(--border); padding: 6px 10px; margin: 8px 0; }
    .verbatim.neg { border-left-color: var(--danger); }
    .verbatim.pos { border-left-color: var(--ok); }
    .verbatim .txt { margin-bottom: 2px; }
    .notes-ind { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 4px; font-size: 12px; }
    .notes-ind span { border: 1px solid var(--border); padding: 1px 8px; }
    .notes-ind span b { margin-right: 4px; }
    .notes-ind span.vide { color: var(--muted); border-style: dashed; }
  `,
})
export class Reporting {
  auth = inject(Auth);
  private http = inject(HttpClient);
  indicateurs = INDICATEURS;
  axesListe = AXES;
  filtresTexte = FILTRES_TEXTE;
  onglet = signal<Onglet>('tableau');
  axes = signal<any>(null);
  synthese = signal<any>(null);
  serie = signal<any[]>([]);
  mois = signal<any[]>([]);
  dimension = signal<any[]>([]);
  copc = signal<any[]>([]);
  verbatims = signal<any[]>([]);
  productivite = signal<any[]>([]);
  clients = signal<any[]>([]);
  rapports = signal<any[]>([]);
  courbeSur = signal('csat');
  erreur = signal('');
  message = signal('');
  f: any = { debut: iso(new Date(Date.now() - 29 * 86400000)), fin: iso(new Date()), campagne_id: null, lancement_id: null, agent_id: null };
  dim = 'campagne';
  moisCopc = iso(new Date()).slice(0, 7);
  moisRapport = iso(new Date(new Date().getFullYear(), new Date().getMonth() - 1, 1)).slice(0, 7);
  recherche = '';
  note: string | null = null;
  statutClients = 'ouvert';

  onglets = computed<[Onglet, string][]>(() => {
    const o: [Onglet, string][] = [['tableau', 'Tableau de bord'], ['axes', 'Par axe'], ['copc', 'Suivi COPC'], ['verbatims', 'Verbatims']];
    if (!this.auth.est('agent')) o.push(['agents', 'Agents']);
    if (this.auth.peut('reporting.clients')) o.push(['clients', 'Clients très insatisfaits']);
    if (this.auth.peut('reporting.rapports')) o.push(['rapports', 'Rapports mensuels']);
    return o;
  });
  indicateurCourbe = computed(() => INDICATEURS.find((i) => i.cle === this.courbeSur())!);
  /** Pas de la courbe : jour sur une courte période, semaine au-delà de 45 jours ; l'utilisateur peut changer. */
  pasCourbe = signal<'jour' | 'semaine' | 'mois'>('jour');
  private pasChoisi = false;
  libellesPas = { jour: 'jour par jour', semaine: 'semaine par semaine', mois: 'mois par mois (12 derniers mois)' };
  serieCourbe = computed(() => (this.pasCourbe() === 'mois' ? this.mois() : this.serie()));
  uniteVolume = computed(() => VOLUMES[this.courbeSur()]?.[1] ?? 'sondés');
  points = computed<Point[]>(() => {
    const i = this.indicateurCourbe();
    const [champ, unite] = VOLUMES[i.cle] ?? ['sondees', 'sondés'];
    return this.serieCourbe().map((j) => {
      const n = j[champ] ?? 0;
      const titre = this.pasCourbe() === 'mois' ? this.nomMois(j.mois)
        : this.pasCourbe() === 'semaine' ? `Semaine du ${this.dateCourte(j.debut)} au ${this.dateCourte(j.fin)}` : this.dateLongue(j.jour);
      const x = this.pasCourbe() === 'mois' ? this.nomMois(j.mois, true) : this.dateCourte(j.debut ?? j.jour);
      return { x, y: j[i.cle] ?? null, n, titre,
        etiquette: j[i.cle] === null || j[i.cle] === undefined ? `Pas de ${i.libelle} (${n} ${unite})` : `${i.libelle} : ${this.valeur(i, j[i.cle])} · ${n} ${unite}` };
    });
  });
  courbeRemplie = computed(() => this.points().some((p) => p.y !== null));
  async choisirPas(p: 'jour' | 'semaine' | 'mois') {
    this.pasChoisi = true;
    this.pasCourbe.set(p);
    if (p !== 'mois') this.serie.set((await this.lire<any[]>('/api/reporting/serie', { pas: p })) ?? []);
  }
  dateCourte(iso: string) {
    return iso ? iso.slice(8, 10) + '/' + iso.slice(5, 7) : '';
  }
  dateLongue(iso: string) {
    return new Date(iso + 'T12:00:00').toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long' });
  }
  nomMois(m: string, court = false) {
    const d = new Date(m + '-15T12:00:00');
    return d.toLocaleDateString('fr-FR', court ? { month: 'short', year: '2-digit' } : { month: 'long', year: 'numeric' });
  }

  constructor() {
    this.chargerAxes();
    this.appliquer();
  }

  min(a: number, b: number) {
    return Math.min(a, b);
  }
  nbFiltres() {
    return ['lancement_id', 'agent_id', ...FILTRES_TEXTE.map((x) => x[0])].filter((k) => this.f[k]).length;
  }
  nbFiltresHorsCampagne() {
    return this.nbFiltres() || (this.auth.est('agent', 'superviseur') ? 1 : 0);
  }
  libelleAxe() {
    return AXES.find((a) => a[0] === this.dim)?.[1];
  }
  duree(s: number) {
    return `${Math.floor(s / 60)} min ${s % 60} s`;
  }
  valeur(i: Indicateur, v: number | null | undefined): string {
    if (v === null || v === undefined) return '—';
    if (i.type === 'pct') return `${(100 * v).toFixed(0)} %`;
    if (i.type === 'nps') return `${v > 0 ? '+' : ''}${v}`;
    return String(Math.round(v * 100) / 100).replace('.', ',');
  }
  ecart(i: Indicateur, s: any): { texte: string; mieux: boolean } | null {
    const a = s.indicateurs[i.cle], b = s.indicateurs_precedents[i.cle];
    if (a === null || b === null || a === undefined || b === undefined || a === b) return null;
    const d = a - b;
    const texte = i.type === 'pct' ? `${d > 0 ? '+' : ''}${(100 * d).toFixed(0)} pts` : `${d > 0 ? '+' : ''}${Math.round(d * 10) / 10}`;
    return { texte: `${texte} vs période précédente`, mieux: d * i.sens > 0 };
  }

  private params(extra: Record<string, any> = {}) {
    return nettoyer({ ...this.f, ...extra });
  }
  private async lire<T>(url: string, extra: Record<string, any> = {}): Promise<T | null> {
    try {
      this.erreur.set('');
      return await firstValueFrom(this.http.get<T>(url, { params: this.params(extra) }));
    } catch (e) {
      this.erreur.set(messageErreur(e));
      return null;
    }
  }

  chargerAxes() {
    // Listes en cascade : chaque liste ne propose que ce qui existe avec les autres filtres choisis
    this.http.get<any>('/api/reporting/axes', { params: this.params() }).subscribe((a) => this.axes.set(a));
  }
  /** Nombre d'entrées terminées pour cette valeur, compte tenu des autres filtres. */
  compte(axe: string, v: unknown) {
    const n = this.axes()?.comptes?.[axe]?.[String(v)];
    return n === undefined ? '' : ` (${n})`;
  }
  effacer() {
    for (const k of ['lancement_id', 'agent_id', ...FILTRES_TEXTE.map((x) => x[0])]) this.f[k] = null;
    this.appliquer();
  }
  appliquer() {
    this.chargerAxes();
    this.chargerOnglet();
  }
  choisir(o: Onglet) {
    this.onglet.set(o);
    this.chargerOnglet();
  }

  async chargerOnglet() {
    switch (this.onglet()) {
      case 'tableau': {
        this.synthese.set(await this.lire('/api/reporting/synthese'));
        if (!this.pasChoisi || (this.pasCourbe() === 'mois' && this.nbFiltresHorsCampagne())) {
          const jours = (new Date(this.f.fin).getTime() - new Date(this.f.debut).getTime()) / 86400000;
          this.pasCourbe.set(jours > 45 ? 'semaine' : 'jour');
        }
        if (this.pasCourbe() !== 'mois') {
          this.serie.set((await this.lire<any[]>('/api/reporting/serie', { pas: this.pasCourbe() })) ?? []);
        }
        this.mois.set(this.nbFiltresHorsCampagne() ? [] : (await this.lire<any[]>('/api/reporting/serie', {
          pas: 'mois', debut: `${Number(this.f.fin.slice(0, 4)) - 1}${this.f.fin.slice(4, 8)}01`, fin: this.f.fin })) ?? []);
        break;
      }
      case 'axes': return this.chargerDimension();
      case 'copc': return this.chargerCopc();
      case 'verbatims': return this.chargerVerbatims();
      case 'agents': this.productivite.set((await this.lire<any[]>('/api/reporting/productivite')) ?? []); break;
      case 'clients': return this.chargerClients();
      case 'rapports': this.rapports.set((await firstValueFrom(this.http.get<any[]>('/api/reporting/rapports')))); break;
    }
  }
  async chargerDimension() {
    this.dimension.set((await this.lire<any[]>('/api/reporting/dimension', { dim: this.dim })) ?? []);
  }
  async chargerCopc() {
    this.copc.set((await firstValueFrom(this.http.get<any[]>('/api/reporting/copc', { params: nettoyer({ mois: this.moisCopc, campagne_id: this.f.campagne_id }) }))));
  }
  async chargerVerbatims() {
    this.verbatims.set((await this.lire<any[]>('/api/reporting/verbatims', { recherche: this.recherche, note: this.note })) ?? []);
  }
  async chargerClients() {
    this.clients.set(await firstValueFrom(this.http.get<any[]>('/api/reporting/clients', { params: { statut: this.statutClients } })));
  }

  controlesTermines = false;
  async exporter(vue: string, extra: Record<string, any> = {}, format = 'xlsx') {
    try {
      await telecharger(this.http, '/api/reporting/export', this.params({ vue, format, ...extra }));
    } catch (e) {
      this.erreur.set('Export impossible : ' + messageErreur(e));
    }
  }
  async fichier(id: number) {
    try {
      await telecharger(this.http, `/api/reporting/fichiers/${id}`);
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }
  async genererRapport() {
    try {
      await firstValueFrom(this.http.post('/api/reporting/rapports', { mois: this.moisRapport }));
      this.message.set(`Rapport de ${this.moisRapport} produit.`);
      this.chargerOnglet();
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }
  async traiterClient(c: any) {
    const action = prompt('Action menée auprès du client (transmis au service, rappel, geste commercial…) :');
    if (!action) return;
    await firstValueFrom(this.http.post(`/api/reporting/clients/${c.id}/traiter`, { action }));
    this.chargerClients();
  }
}
