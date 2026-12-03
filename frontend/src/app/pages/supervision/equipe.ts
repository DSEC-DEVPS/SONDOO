import { DatePipe, DecimalPipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';
import { Auth, messageErreur } from '../../core/auth';
import { nettoyer } from '../../shared/telechargement';
import { CLASSES_STATUT, FicheEntree, LIBELLES_ISSUES } from '../../shared/fiche-entree';
import { ChoixLancement } from '../../shared/choix-lancement';

const STATUTS: Record<string, [string, string]> = {
  disponible: ['Disponible', 'ok'], en_appel: ['En appel', 'info'], pause: ['En pause', 'warn'],
  formation: ['En formation', ''], hors_ligne: ['Hors ligne', ''],
};
type Onglet = 'equipe' | 'controles' | 'signalements' | 'alertes' | 'portefeuilles';

@Component({
  selector: 'app-equipe',
  imports: [DatePipe, DecimalPipe, FormsModule, RouterLink, FicheEntree, ChoixLancement],
  template: `
    <div class="page">
      <div class="page-head">
        <div><h1>Supervision</h1><p class="sub">Actualisé automatiquement toutes les {{ periode() }} secondes · dernière mise à jour {{ maj() | date: 'HH:mm:ss' }}</p></div>
        <button (click)="charger()">Rafraîchir</button>
      </div>
      @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }
      @if (message()) { <div class="alert ok">{{ message() }}</div> }
      <div class="tabs">
        <button [class.active]="onglet() === 'equipe'" (click)="choisir('equipe')">Équipe</button>
        <button [class.active]="onglet() === 'controles'" (click)="choisir('controles')" title="Relectures de questionnaires et contre-appels">Contrôles @if (compteurs().a_controler) { <span class="badge warn">{{ compteurs().a_controler }}</span> }</button>
        <button [class.active]="onglet() === 'signalements'" (click)="choisir('signalements')" title="Entrées que les agents ont eux-mêmes signalées">Signalements des agents @if (compteurs().signalements) { <span class="badge danger">{{ compteurs().signalements }}</span> }</button>
        <button [class.active]="onglet() === 'alertes'" (click)="choisir('alertes')" title="Tentatives repérées automatiquement par SONDOO">Alertes sur les appels @if (compteurs().tentatives_a_voir) { <span class="badge warn">{{ compteurs().tentatives_a_voir }}</span> }</button>
        <button [class.active]="onglet() === 'portefeuilles'" (click)="choisir('portefeuilles')">Portefeuilles</button>
      </div>

      @if (entree(); as id) { <app-fiche-entree [entreeId]="id" [ancre]="ancre()" (fermer)="entree.set(null)" (modifiee)="charger()" /> }

      @switch (onglet()) {
        @case ('equipe') {
          <div class="card">
            <h2>Lancements ouverts</h2>
            <table>
              <tr><th>Lancement</th><th>Date de référence</th><th>Lot</th><th class="n">Priorité</th><th>État</th><th>Date limite</th></tr>
              @for (l of lancements(); track l.id) {
                <tr><td><a [routerLink]="['/lancements', l.id]">#{{ l.id }} {{ l.campagne }}</a></td><td>{{ l.date_reference | date: 'dd/MM/yyyy' }}</td>
                  <td>@for (x of l.lots; track x.equipe_id) { <div class="sub"><strong>{{ x.equipe }}</strong> {{ x.restantes }} restantes / {{ x.lot }}</div> }
                    @empty { <span class="sub">File commune du site</span> }</td>
                  <td class="n">{{ l.priorite }}</td><td>@if (l.en_pause) { <span class="badge warn">En pause</span> } @else { <span class="badge ok">Actif</span> }</td>
                  <td>{{ l.date_limite | date: 'dd/MM HH:mm' }}</td></tr>
              } @empty { <tr><td colspan="6" class="empty">Aucun lancement ouvert.</td></tr> }
            </table>
          </div>
          <div class="card">
            <h2>Agents</h2>
            <div class="table-wrap"><table>
              <tr><th>Agent</th><th>Statut</th><th>Depuis</th><th>Entrée en cours</th><th class="n">Sondés</th><th>Objectif</th><th class="n">Tentatives</th>
                <th class="n">Non joints</th><th class="n">Durée moy. d'un sondage</th><th>Temps du jour</th><th class="n">Signalées</th>@if (auth.peut('supervision.affecter')) { <th></th> }</tr>
              @for (a of agents(); track a.id) {
                <tr>
                  <td>{{ a.nom }}</td><td><span class="badge {{ statut(a.statut)[1] }}">{{ statut(a.statut)[0] }}</span></td>
                  <td>{{ a.depuis | date: 'HH:mm' }}</td>
                  <td>@if (a.entree_id) { <a href="" (click)="$event.preventDefault(); entree.set(a.entree_id)">#{{ a.entree_id }}</a> }</td>
                  <td class="n">{{ a.sondes }}</td>
                  <td>@if (a.objectif) { <div class="bar" [class.ok]="a.sondes >= a.objectif"><i [style.width.%]="min(100, 100 * a.sondes / a.objectif)"></i></div> }</td>
                  <td class="n">{{ a.tentatives }}</td><td class="n">{{ a.sans_contact }}</td>
                  <td class="n">{{ a.duree_sonde ? (a.duree_sonde / 60 | number: '1.1-1') + ' min' : '—' }}</td>
                  <td class="sub temps">{{ temps(a.temps) }}</td>
                  <td class="n">@if (a.signalees) { <span class="badge danger">{{ a.signalees }}</span> } @else { 0 }</td>
                  @if (auth.peut('supervision.affecter')) { <td><button class="ghost" (click)="reaffecter(a)">Réaffecter</button></td> }
                </tr>
              } @empty { <tr><td colspan="12" class="empty">Aucun agent dans l'équipe.</td></tr> }
            </table></div>
          </div>
          <div class="card">
            <h2>Rappels de l'équipe (dans l'heure et en retard)</h2>
            <table>
              <tr><th>Heure</th><th>Agent</th><th>Ligne</th><th></th></tr>
              @for (r of rappels(); track r.id) {
                <tr [class.err]="r.echu"><td><a href="" (click)="$event.preventDefault(); entree.set(r.id)">{{ r.rappel_a | date: 'dd/MM HH:mm' }}</a></td>
                  <td>{{ r.agent ?? "Toute l'équipe" }}</td><td>{{ r.ligne }}</td>
                  <td>@if (r.echu) { <span class="badge danger">échu depuis plus de 30 min</span> }</td></tr>
              } @empty { <tr><td colspan="4" class="empty">Aucun rappel à venir dans l'heure.</td></tr> }
            </table>
          </div>
        }

        @case ('controles') {
          <div class="card">
            <div class="row"><h2 style="margin:0">Contrôles</h2><span class="spacer"></span>
              <span class="sub">Cliquez sur une ligne pour relire, corriger ou noter le contrôle.</span></div>
            <p class="sub">Relectures : 5 % des questionnaires de chaque agent tirés au hasard, les questionnaires anormalement courts,
              ceux dont l'agent a justifié une incohérence, et ceux que vous mettez en relecture. Contre-appels : clients rappelés pour confirmer.</p>
            @if (compteursControles(); as cc) {
              <div class="compteurs">
                @for (t of typesControle; track t[0]) {
                  <div class="groupe">
                    <div class="lbl">{{ t[1] }}</div>
                    <div class="chips">
                      @for (st of ordreStatuts[t[0]]; track st) {
                        <button class="chip {{ classe(st) }}" [class.choisi]="filtre.type === t[0] && filtre.statut === st"
                          (click)="filtrerStatut(t[0], st)">{{ cc.libelles[t[0]][st] }} <strong>{{ cc.compteurs[t[0]][st] ?? 0 }}</strong></button>
                      }
                    </div>
                  </div>
                }
              </div>
            }
            <div class="row filtres-c">
              <label class="field">Type <select [(ngModel)]="filtre.type" (ngModelChange)="chargerOnglet()">
                <option value="tous">Relectures et contre-appels</option><option value="relecture">Relectures</option><option value="contre_appel">Contre-appels</option></select></label>
              <label class="field">État <select [(ngModel)]="filtre.statut" (ngModelChange)="chargerOnglet()">
                <option value="a_traiter">À traiter (non relu, anomalie, à contre-appeler)</option><option value="tous">Tous</option>
                @for (st of statutsDuType(); track st[0]) { <option [value]="st[0]">{{ st[1] }}</option> }</select></label>
              <label class="field">Agent <select [(ngModel)]="filtre.agent_id" (ngModelChange)="chargerOnglet()"><option [ngValue]="null">Tous</option>
                @for (a of agents(); track a.id) { <option [ngValue]="a.id">{{ a.nom }}</option> }</select></label>
              <label class="field">Raison <select [(ngModel)]="filtre.raison" (ngModelChange)="chargerOnglet()"><option [ngValue]="null">Toutes</option>
                @for (r of raisons(); track r[0]) { <option [ngValue]="r[0]">{{ r[1] }}</option> }</select></label>
              <div class="field"><span>Lancement</span><app-choix-lancement [valeur]="filtre.lancement_id" [libelle]="libelleLancement(filtre.lancement_id)" tous="Tous les lancements"
                (changer)="choisirLancement($event)" /></div>
            </div>
            <table>
              <tr><th>Type</th><th>Entrée</th><th>Agent</th><th>Ligne</th><th>Raison</th><th>Issue déclarée</th><th class="n">Durée</th><th>État</th><th>Anomalie / commentaire</th><th>Date</th></tr>
              @for (c of controles(); track c.id) {
                <tr class="clic" (click)="ouvrir(c.entree_id)"><td class="nw">{{ c.type_libelle }}</td><td>#{{ c.entree_id }}</td><td>{{ c.agent }}</td><td>{{ c.ligne }}</td>
                  <td>@if (c.raison === 'questionnaire_court' || c.raison === 'incoherence') { <span class="badge danger">{{ c.raison_libelle }}</span> } @else { {{ c.raison_libelle }} }</td>
                  <td>{{ issue(c.issue) }}@if (c.numero) { <div class="mono sub">{{ c.numero }}</div> }</td>
                  <td class="n">{{ c.duree_s != null ? duree(c.duree_s) : '—' }}</td>
                  <td><span class="badge {{ classe(c.statut) }}">{{ c.statut_libelle }}</span></td>
                  <td class="sub">{{ c.commentaire }}@if (c.suivi) { <div>Suite : {{ c.suivi }}</div> }
                    @if (c.type === 'contre_appel' && (c.essais || c.statut === 'a_controler')) {
                      <div>Essai {{ c.essais }}/{{ c.essais_max }}@if (c.rappel_a) { · rappeler le {{ c.rappel_a | date: 'dd/MM à HH:mm' }} }@if (c.relecture_id) { · pour une anomalie }</div>
                    }</td>
                  <td>{{ c.cree_le | date: 'dd/MM HH:mm' }}</td></tr>
              } @empty { <tr><td colspan="10" class="empty">Aucun contrôle avec ces filtres.</td></tr> }
            </table>
          </div>
          @if (auth.peut('supervision.controler')) {
            <div class="card">
              <h2>Tirer des contre-appels</h2>
              <p class="sub">Rappelez un petit échantillon de clients déclarés « Sondé » ou « Injoignable » et notez ce que le client confirme.</p>
              <div class="row">
                <app-choix-lancement [valeur]="lancementContre" [libelle]="libelleLancement(lancementContre)"
                  (changer)="lancementContre = $event.id; memoriser($event)" />
                <input type="number" class="num" min="1" max="200" [(ngModel)]="nombreContre" />
                <button class="primary" [disabled]="!lancementContre" (click)="tirerContreAppels()">Tirer au hasard</button>
              </div>
            </div>
          }
        }

        @case ('signalements') {
          <div class="card">
            <div class="row"><h2 style="margin:0">Signalements des agents</h2><span class="spacer"></span>
              <app-choix-lancement [valeur]="filtre.lancement_id" [libelle]="libelleLancement(filtre.lancement_id)" tous="Tous les lancements"
                (changer)="choisirLancement($event)" />
              <select [(ngModel)]="filtreSignalement" (ngModelChange)="chargerOnglet()"><option value="ouvert">À traiter</option><option value="traite">Traités</option><option value="tous">Tous</option></select></div>
            <p class="sub">Entrées qu'un agent a lui-même signalées pendant l'appel. Les alertes calculées automatiquement sur les appels sont dans l'onglet suivant.</p>
            <table>
              <tr><th>Date</th><th>Agent</th><th>Motif</th><th>Commentaire de l'agent</th><th>Entrée</th><th>Suite donnée</th><th></th></tr>
              @for (s of signalements(); track s.id) {
                <tr><td>{{ s.cree_le | date: 'dd/MM HH:mm' }}</td><td>{{ s.agent }}</td><td><span class="badge warn">{{ s.motif_libelle }}</span></td>
                  <td>{{ s.commentaire }}</td><td><a href="" (click)="$event.preventDefault(); ouvrir(s.entree_id)">#{{ s.entree_id }}</a><span class="sub" style="margin-left:6px">{{ s.motif_ticket }}</span></td>
                  <td>@if (s.statut === 'traite') { <strong>{{ s.action_libelle }}</strong><div class="sub">{{ s.reponse }} — {{ s.traite_par }}</div> }</td>
                  <td>@if (s.statut === 'ouvert' && auth.peut('supervision.signalements')) { <button (click)="ouvrir(s.entree_id, 'signalement-' + s.id)">Traiter</button> }</td></tr>
              } @empty { <tr><td colspan="7" class="empty">Aucun signalement.</td></tr> }
            </table>
          </div>
        }

        @case ('alertes') {
          <div class="card">
            <div class="row"><h2 style="margin:0">Alertes sur les appels</h2><span class="spacer"></span>
              <app-choix-lancement [valeur]="filtre.lancement_id" [libelle]="libelleLancement(filtre.lancement_id)" tous="Tous les lancements"
                (changer)="choisirLancement($event)" />
              <select [(ngModel)]="filtreAlertes" (ngModelChange)="chargerOnglet()"><option value="non">À voir</option><option value="oui">Déjà vues</option><option value="toutes">Toutes</option></select>
              @if (auth.peut('supervision.noter') && filtreAlertes === 'non' && alertesTentatives().length) {
                <button (click)="marquerVues(alertesTentatives())">Tout marquer comme vu</button>
              }</div>
            <p class="sub">Repérées automatiquement par SONDOO : issue saisie trop vite, appel abandonné sans issue, entrée reprise par une autre équipe.
              Ouvrez l'entrée pour la mettre en relecture si besoin, puis marquez l'alerte comme vue.</p>
            <table>
              <tr><th>Date</th><th>Agent</th><th>Alerte</th><th>Issue</th><th>Entrée</th><th>Vue</th><th></th></tr>
              @for (t of alertesTentatives(); track t.id) {
                <tr><td>{{ t.debut | date: 'dd/MM HH:mm' }}</td><td>{{ t.agent }}</td><td><span class="badge warn">{{ t.motif }}</span></td>
                  <td>{{ t.issue_libelle }}</td><td><a href="" (click)="$event.preventDefault(); ouvrir(t.entree_id)">#{{ t.entree_id }}</a><span class="sub" style="margin-left:6px">{{ t.ligne }}</span></td>
                  <td class="sub">@if (t.vue_le) { {{ t.vue_par }}, {{ t.vue_le | date: 'dd/MM HH:mm' }} }</td>
                  <td>@if (!t.vue_le && auth.peut('supervision.noter')) { <button class="ghost" (click)="marquerVues([t])">Marquer comme vue</button> }</td></tr>
              } @empty { <tr><td colspan="7" class="empty">Aucune alerte {{ filtreAlertes === 'non' ? 'à voir' : '' }}.</td></tr> }
            </table>
          </div>
        }

        @case ('portefeuilles') {
          <div class="card">
            <h2>Attribuer un portefeuille</h2>
            <p class="sub">Un lot d'entrées réservé à un agent, qui les traite dans l'ordre de son choix (clients B2B dédiés, par exemple).</p>
            @if (auth.peut('supervision.affecter')) {
              <div class="row">
                <label class="field">Agent <select [(ngModel)]="pf.agent_id">@for (a of agents(); track a.id) { <option [ngValue]="a.id">{{ a.nom }}</option> }</select></label>
                <div class="field"><span>Lancement</span><app-choix-lancement [valeur]="pf.lancement_id" [libelle]="libelleLancement(pf.lancement_id)" [enCoursSeulement]="true"
                  (changer)="pf.lancement_id = $event.id; memoriser($event); chargerLignes()" /></div>
                <label class="field">Ligne <select [(ngModel)]="pf.ligne"><option [ngValue]="null">Toutes</option>@for (x of lignes(); track x) { <option [ngValue]="x">{{ x }}</option> }</select></label>
                <label class="field">Nombre <input type="number" class="num" min="1" max="500" [(ngModel)]="pf.nombre" /></label>
                <button class="primary" style="align-self:flex-end" [disabled]="!pf.agent_id || !pf.lancement_id" (click)="attribuer()">Attribuer</button>
                <button style="align-self:flex-end" [disabled]="!pf.lancement_id" (click)="repartir()"
                  title="Toutes les entrées encore libres du lot de votre équipe, à parts égales entre ses agents actifs (ligne choisie, ou toutes)">Répartir à parts égales</button>
              </div>
            }
          </div>
          <div class="card">
            <h2>Portefeuilles en cours</h2>
            <table>
              <tr><th>Agent</th><th>Lancement</th><th class="n">Entrées non terminées</th><th></th></tr>
              @for (p of portefeuilles(); track p.agent_id + '-' + p.lancement_id) {
                <tr><td>{{ p.agent }}</td><td><a [routerLink]="['/lancements', p.lancement_id]">#{{ p.lancement_id }}</a></td><td class="n">{{ p.entrees }}</td>
                  <td>@if (auth.peut('supervision.affecter')) { <button class="ghost danger" (click)="retirer(p)">Rendre à la file</button> }</td></tr>
              } @empty { <tr><td colspan="4" class="empty">Aucun portefeuille.</td></tr> }
            </table>
          </div>
        }
      }
    </div>
  `,
  styles: `
    tr.clic { cursor: pointer; }
    .compteurs { display: flex; gap: 24px; flex-wrap: wrap; margin: 8px 0 12px; }
    .groupe .lbl { font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); margin-bottom: 4px; }
    .chips { display: flex; gap: 6px; flex-wrap: wrap; }
    .chip { padding: 5px 10px; font-weight: 400; border: 1px solid var(--border-fort); background: var(--surface); }
    .chip strong { margin-left: 4px; }
    .chip.warn { border-left: 4px solid var(--orange); }
    .chip.danger { border-left: 4px solid var(--danger); }
    .chip.ok { border-left: 4px solid var(--success, #2e7d32); }
    .chip.choisi { background: #000; color: #fff; border-color: #000; }
    .filtres-c { margin-bottom: 10px; flex-wrap: wrap; }
    .mono, .nw { white-space: nowrap; }
    tr.clic:hover td { background: var(--accent-soft); }
    .temps { font-size: 12px; white-space: nowrap; }
  `,
})
export class EquipePage {
  auth = inject(Auth);
  private http = inject(HttpClient);
  onglet = signal<Onglet>('equipe');
  agents = signal<any[]>([]);
  rappels = signal<any[]>([]);
  lancements = signal<any[]>([]);
  /** Lancements des filtres de contrôle : en cours et clôturés non purgés. */
  lancementsSuivis = signal<any[]>([]);
  lancementsEnCours = computed(() => this.lancementsSuivis().filter((l) => l.statut === 'valide'));
  lancementsClotures = computed(() => this.lancementsSuivis().filter((l) => l.statut === 'cloture'));
  controles = signal<any[]>([]);
  signalements = signal<any[]>([]);
  portefeuilles = signal<any[]>([]);
  lignes = signal<string[]>([]);
  compteurs = signal<{ a_controler: number; signalements: number; tentatives_a_voir: number }>({ a_controler: 0, signalements: 0, tentatives_a_voir: 0 });
  entree = signal<number | null>(null);
  periode = signal(30);
  maj = signal(new Date());
  erreur = signal('');
  message = signal('');
  filtreSignalement = 'ouvert';
  filtreAlertes = 'non';
  filtre: any = { type: 'tous', statut: 'a_traiter', agent_id: null, raison: null, lancement_id: null };
  typesControle: [string, string][] = [['relecture', 'Relectures'], ['contre_appel', 'Contre-appels']];
  ordreStatuts: Record<string, string[]> = {
    relecture: ['a_controler', 'a_verifier', 'conforme', 'corrige', 'anomalie_close'],
    contre_appel: ['a_controler', 'confirme', 'non_confirme', 'injoignable'],
  };
  compteursControles = signal<any>(null);
  alertesTentatives = signal<any[]>([]);
  ancre = signal<string | null>(null);
  raisons = computed(() => Object.entries(this.compteursControles()?.raisons ?? {}) as [string, string][]);
  lancementContre: number | null = null;
  nombreContre = 10;
  pf: any = { agent_id: null, lancement_id: null, ligne: null, nombre: 20 };
  private minuteur?: ReturnType<typeof setInterval>;

  constructor() {
    // Lien depuis la page d'un lancement : /equipe?onglet=controles&lancement=12
    const q = inject(ActivatedRoute).snapshot.queryParamMap;
    const lid = Number(q.get('lancement'));
    if (lid) this.filtre = { ...this.filtre, lancement_id: lid, statut: 'tous' };
    const o = q.get('onglet') as Onglet | null;
    if (o && ['equipe', 'controles', 'signalements', 'alertes', 'portefeuilles'].includes(o)) this.onglet.set(o);
    this.charger();
    inject(DestroyRef).onDestroy(() => clearInterval(this.minuteur));
  }

  min(a: number, b: number) {
    return Math.min(a, b);
  }
  statut(s: string) {
    return STATUTS[s] ?? [s, ''];
  }
  issue(i: string) {
    return LIBELLES_ISSUES[i] ?? i ?? '—';
  }
  classe(st: string) {
    return CLASSES_STATUT[st] ?? '';
  }
  statutsDuType(): [string, string][] {
    const cc = this.compteursControles();
    if (!cc || this.filtre.type === 'tous') return [];
    return this.ordreStatuts[this.filtre.type].map((st) => [st, cc.libelles[this.filtre.type][st]]);
  }
  filtrerStatut(type: string, statut: string) {
    this.filtre = { ...this.filtre, type, statut };
    this.chargerOnglet();
  }
  ouvrir(id: number, ancre: string | null = null) {
    this.ancre.set(ancre);
    this.entree.set(null);
    setTimeout(() => this.entree.set(id));
  }
  async marquerVues(ts: any[]) {
    try {
      const r = await firstValueFrom(this.http.post<any>('/api/supervision/tentatives-signalees/vues', { ids: ts.map((t) => t.id) }));
      this.ok(`${r.vues} alerte${r.vues > 1 ? 's' : ''} marquée${r.vues > 1 ? 's' : ''} comme vue${r.vues > 1 ? 's' : ''}.`);
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
  duree(s: number) {
    return s < 60 ? `${Math.round(s)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
  }
  temps(t: Record<string, number> | undefined) {
    if (!t) return '';
    const noms: Record<string, string> = { en_appel: 'appel', disponible: 'dispo', pause: 'pause', formation: 'formation' };
    return Object.entries(t).filter(([k, v]) => v > 0 && noms[k]).map(([k, v]) => `${noms[k]} ${v >= 60 ? Math.floor(v / 60) + ' h ' : ''}${v % 60} min`).join(' · ');
  }

  choisir(o: Onglet) {
    this.onglet.set(o);
    this.entree.set(null);
    this.chargerOnglet();
  }

  async charger() {
    try {
      const r = await firstValueFrom(this.http.get<any>('/api/supervision/equipe'));
      this.agents.set(r.agents);
      this.rappels.set(r.rappels);
      this.compteurs.set({ a_controler: r.a_controler, signalements: r.signalements, tentatives_a_voir: r.tentatives_a_voir });
      const [ouverts, suivis] = await Promise.all([
        firstValueFrom(this.http.get<any[]>('/api/supervision/lancements-ouverts')),
        firstValueFrom(this.http.get<any[]>('/api/supervision/lancements')),
      ]);
      this.lancements.set(ouverts);
      this.lancementsSuivis.set(suivis);
      this.lancementContre ??= this.filtre.lancement_id ?? suivis[0]?.id ?? null;
      if (!this.pf.lancement_id && this.lancements()[0]) {
        this.pf.lancement_id = this.lancements()[0].id;
        this.chargerLignes();
      }
      this.pf.agent_id ??= this.agents()[0]?.id ?? null;
      if (this.onglet() !== 'equipe') await this.chargerOnglet();
      this.maj.set(new Date());
      if (r.rafraichissement_s !== this.periode() || !this.minuteur) {
        this.periode.set(r.rafraichissement_s);
        clearInterval(this.minuteur);
        this.minuteur = setInterval(() => this.charger(), r.rafraichissement_s * 1000);
      }
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }

  async chargerOnglet() {
    const o = this.onglet();
    if (o === 'controles') {
      const { statut, type, ...autres } = this.filtre;
      const communs = nettoyer(autres);
      // Un état propre à un type n'a de sens qu'avec ce type
      const params = nettoyer({ ...communs, type, statut: type === 'tous' && !['a_traiter', 'tous'].includes(statut) ? 'a_traiter' : statut });
      const [liste, cc] = await Promise.all([
        firstValueFrom(this.http.get<any[]>('/api/supervision/controles', { params })),
        firstValueFrom(this.http.get<any>('/api/supervision/controles/compteurs', { params: communs })),
      ]);
      this.controles.set(liste);
      this.compteursControles.set(cc);
    } else if (o === 'alertes') {
      this.alertesTentatives.set(await firstValueFrom(this.http.get<any[]>('/api/supervision/tentatives-signalees', { params: nettoyer({ vues: this.filtreAlertes, lancement_id: this.filtre.lancement_id }) })));
    } else if (o === 'signalements') {
      this.signalements.set(await firstValueFrom(this.http.get<any[]>('/api/supervision/signalements', { params: nettoyer({ statut: this.filtreSignalement, lancement_id: this.filtre.lancement_id }) })));
    } else if (o === 'portefeuilles') {
      this.portefeuilles.set(await firstValueFrom(this.http.get<any[]>('/api/supervision/portefeuilles')));
    }
  }

  chargerLignes() {
    if (!this.pf.lancement_id) return;
    this.http.get<any>(`/api/lancements/${this.pf.lancement_id}`).subscribe((l) => this.lignes.set(l.grille.map((g: any) => g.ligne)));
  }

  private ok(m: string) {
    this.erreur.set('');
    this.message.set(m);
    setTimeout(() => this.message.set(''), 4000);
    this.charger();
  }

  async tirerContreAppels() {
    try {
      const r = await firstValueFrom(this.http.post<any>('/api/supervision/contre-appels', { lancement_id: this.lancementContre, nombre: this.nombreContre }));
      this.ok(r.tires ? `${r.tires} clients à rappeler.` : 'Aucune entrée sondée ou injoignable à contrôler sur ce lancement.');
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
  private libelles = new Map<number, string>();
  /** Libellé d'un lancement choisi : celui du sélecteur, sinon celui de la liste des lancements suivis. */
  libelleLancement(id: number | null) {
    if (id === null || id === undefined) return '';
    return this.libelles.get(id) ?? this.lancementsSuivis().find((l) => l.id === id)?.libelle
      ?? (this.lancements().find((l) => l.id === id) ? `#${id} ${this.lancements().find((l) => l.id === id).campagne}` : `#${id}`);
  }
  memoriser(c: { id: number | null; libelle: string }) {
    if (c.id !== null) this.libelles.set(c.id, c.libelle);
  }
  choisirLancement(c: { id: number | null; libelle: string }) {
    this.memoriser(c);
    this.filtre = { ...this.filtre, lancement_id: c.id };
    this.chargerOnglet();
  }
  async repartir() {
    try {
      const r = await firstValueFrom(this.http.post<any>('/api/supervision/portefeuille/repartir', { lancement_id: this.pf.lancement_id, ligne: this.pf.ligne }));
      this.ok(r.entrees ? `${r.entrees} entrées réparties entre ${r.agents} agent(s) : ` + r.par_agent.map((x: any) => `${x.agent} ${x.entrees}`).join(', ') + '.'
        : 'Aucune entrée libre à répartir dans le lot de votre équipe.');
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
  async attribuer() {
    try {
      const r = await firstValueFrom(this.http.post<any>('/api/supervision/portefeuille', this.pf));
      this.ok(`${r.attribuees} entrées attribuées.`);
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
  async retirer(p: any) {
    const r = await firstValueFrom(this.http.post<any>('/api/supervision/portefeuille/retirer', { agent_id: p.agent_id, lancement_id: p.lancement_id }));
    this.ok(`${r.rendues} entrées rendues à la file partagée.`);
  }
  async reaffecter(a: any) {
    const autres = this.agents().filter((x) => x.id !== a.id);
    const choix = prompt(`Réaffecter les entrées et rappels de ${a.nom} à :\n` + autres.map((x, i) => `${i + 1}. ${x.nom}`).join('\n') +
      "\n0. Toute l'équipe (file partagée)\n\nNuméro :", '0');
    if (choix === null) return;
    const cible = autres[Number(choix) - 1];
    try {
      const r = await firstValueFrom(this.http.post<any>(`/api/supervision/agents/${a.id}/reaffecter`, { vers_agent_id: cible?.id ?? null }));
      this.ok(`${r.entrees} entrées réaffectées.`);
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
}
