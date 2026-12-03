import { DatePipe, DecimalPipe, KeyValuePipe, PercentPipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, DestroyRef, computed, effect, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';
import { Auth, messageErreur } from '../../core/auth';
import { Assignation } from '../../shared/assignation';
import { FicheEntree } from '../../shared/fiche-entree';
import { Pagination } from '../../shared/pagination';
import { telecharger } from '../../shared/telechargement';
import { STATUTS_LANCEMENT } from './lancements';

export const STATUTS_ENTREE: Record<string, string> = {
  disponible: 'Disponible', en_cours: 'En cours', a_rappeler: 'À rappeler', non_joint: 'Non joint', sondee: 'Sondée',
  refus: 'Refus', faux_numero: 'Faux numéro', hors_cible: 'Hors cible', injoignable: 'Injoignable', expiree: 'Expirée', annulee: 'Annulée',
};

@Component({
  selector: 'app-lancement',
  imports: [DatePipe, DecimalPipe, PercentPipe, KeyValuePipe, FormsModule, FicheEntree, Assignation, RouterLink, Pagination],
  template: `
    <div class="page">
      @if (l(); as l) {
        <div class="page-head">
          <div>
            <h1>Lancement #{{ l.id }} · {{ l.campagne }} du {{ l.date_reference | date: 'dd/MM/yyyy' }}</h1>
            <p class="sub"><span class="badge {{ statutL(l.statut)[1] }}">{{ statutL(l.statut)[0] }}</span>
              Graine {{ l.graine }} · délai d'exclusion {{ l.instantane?.delai_exclusion_jours }} jours
              @if (l.date_limite) { · date limite {{ l.date_limite | date: 'dd/MM/yyyy HH:mm' }} }</p>
          </div>
          <div class="row">
            @if (l.statut === 'valide' && auth.peut('lancements.piloter')) {
              <label class="field">Priorité <input type="number" class="num" [ngModel]="l.priorite" (change)="piloter({ priorite: +$any($event.target).value })" /></label>
              <button (click)="piloter({ en_pause: !l.en_pause })">{{ l.en_pause ? 'Reprendre' : 'Mettre en pause' }}</button>
            }
            @if (l.statut !== 'calcule' && l.valide_le && auth.peut('lancements.rejouer') && l.gere) {
              <button (click)="rejouer()">Rejouer le tirage</button>
            }
            @if (l.statut !== 'calcule' && auth.peut('reporting.sondages_complets')) {
              <span class="export-sondages">
                <button (click)="exporterSondages(l)" title="Excel : une ligne par client sondé, avec réponses, commentaires, corrections et contrôles">Exporter les sondages complets</button>
                <label class="chk" title="Sans les sondages dont une relecture, une anomalie ou un contre-appel est encore en cours"><input type="checkbox" [(ngModel)]="controlesTermines" /> contrôles terminés seulement</label>
              </span>
            }
            @if ((l.statut === 'calcule' || l.statut === 'valide') && auth.peut('lancements.annuler') && l.gere) {
              <button class="danger" (click)="annuler()">Annuler le lancement</button>
            }
          </div>
        </div>
        @if (message()) { <div class="alert ok">{{ message() }}</div> }
        @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }
        @if (rejeu(); as r) {
          <div class="alert" [class.ok]="r.identique" [class.danger]="!r.identique">
            Rejeu avec la graine {{ r.graine }} : {{ r.identique ? 'tirage identique' : 'le tirage diffère' }} — {{ r.tires }} clients tirés, {{ r.entrees }} entrées créées
            @if (r.ecartes_a_la_validation) { ({{ r.ecartes_a_la_validation }} écartés à la validation, déjà sondés ou PERMANENT entre le calcul et la validation) }.
          </div>
        }
        @for (a of l.alertes; track a) { <div class="alert warn">{{ a }}</div> }
        @for (b of l.blocages; track b) { <div class="alert danger">{{ b }} <a [href]="'/campagnes/' + l.campagne_id">Paramétrer les correspondances</a></div> }
        <app-assignation [lancement]="l" (modifie)="rafraichir()" />
        @if (resume(); as r) {
          <div class="card controles-resume">
            <div class="row"><h2 style="margin:0">Contrôles</h2>
              @if (l.statut === 'cloture') { <span class="sub">Lancement clôturé : les contrôles se poursuivent jusqu'à la purge des données.</span> }
              <span class="spacer"></span>
              <a class="bouton" [routerLink]="['/equipe']" [queryParams]="{ onglet: 'controles', lancement: l.id }">Ouvrir dans la Supervision</a></div>
            <div class="chiffres">
              @for (st of ['a_controler', 'a_verifier', 'conforme', 'corrige', 'anomalie_close']; track st) {
                @if (r.controles.relecture[st]) { <span class="chip {{ st }}">Relecture · {{ r.libelles.relecture[st] }} <strong>{{ r.controles.relecture[st] }}</strong></span> }
              }
              @for (st of ['a_controler', 'confirme', 'non_confirme', 'injoignable']; track st) {
                @if (r.controles.contre_appel[st]) { <span class="chip {{ st }}">Contre-appel · {{ r.libelles.contre_appel[st] }} <strong>{{ r.controles.contre_appel[st] }}</strong></span> }
              }
              @if (r.signalements_ouverts) {
                <a class="chip a_verifier" [routerLink]="['/equipe']" [queryParams]="{ onglet: 'signalements', lancement: l.id }">Signalements à traiter <strong>{{ r.signalements_ouverts }}</strong></a>
              }
              @if (r.alertes_a_voir) {
                <a class="chip a_controler" [routerLink]="['/equipe']" [queryParams]="{ onglet: 'alertes', lancement: l.id }">Alertes à voir <strong>{{ r.alertes_a_voir }}</strong></a>
              }
              @if (!totalResume()) { <span class="sub">Aucun contrôle sur ce lancement pour l'instant.</span> }
            </div>
          </div>
        }

        @if (l.statut === 'calcule') {
          <div class="grid-2">
            <div class="card">
              <h2>Entonnoir</h2>
              <table class="entonnoir">
                @for (e of l.entonnoir; track e.etape) {
                  <tr><td>{{ e.etape }}</td><td class="n"><strong>{{ e.lignes | number }}</strong></td>
                    <td class="sub">@for (r of (e.rejets ?? {}) | keyvalue; track r.key) { @if (r.value) { <span class="rej">{{ r.key }} : {{ $any(r.value) | number }}</span> } }
                      @for (r of (e.detail ?? {}) | keyvalue; track r.key) { <span class="rej det">{{ r.key }} : {{ $any(r.value) | number }}</span> }</td></tr>
                }
              </table>
            </div>
            <div class="card">
              <h2>Valider la base</h2>
              <p>En une seule opération, les clients tirés deviennent des entrées « Disponible », leurs numéros sont inscrits au DEJA SONDE de la campagne et la file d'appel s'ouvre.</p>
              <div class="kpis"><div class="kpi"><div class="v">{{ totalQuotas() | number }}</div><div class="l">clients à tirer</div></div>
                @if (detail()?.capacite) { <div class="kpi"><div class="v">{{ detail().capacite }}</div><div class="l">capacité</div></div> }</div>
              @for (e of erreursGrille(); track e) { <div class="alert danger">{{ e }}</div> }
              <button class="primary big" [disabled]="!auth.peut('lancements.valider') || !l.gere || erreursGrille().length || l.blocages.length || enCours()" (click)="valider()">Valider le lancement</button>
            </div>
          </div>
          <div class="card">
            <h2>Grille de quotas</h2>
            <div class="table-wrap"><table>
              <tr><th>Ligne</th><th class="n">Échantillon</th><th class="n">Disponible</th><th class="n">Quota calculé</th><th class="n">Quota final</th><th>Avancement du mois</th></tr>
              @for (g of grille(); track g.id) {
                <tr [class.err]="ligneEnErreur(g)">
                  <td>{{ g.ligne }} @if (g.tout_prendre) { <span class="badge info">tout prendre</span> }</td>
                  <td class="n">{{ g.echantillon }}</td><td class="n">{{ g.disponible }}</td><td class="n">{{ g.quota_calcule }}</td>
                  <td class="n">@if (g.tout_prendre) { {{ g.disponible }} } @else {
                    <input type="number" class="num" min="0" [max]="g.disponible" [ngModel]="g.quota_final" (change)="ajuster(g, +$any($event.target).value)" [disabled]="!auth.peut('lancements.calculer') || !l.gere" /> }</td>
                  <td>@if (g.objectif_mensuel) {
                    <div class="row"><div class="bar" [class.ok]="g.sondes_mois >= g.objectif_mensuel"><i [style.width.%]="min(100, 100 * g.sondes_mois / g.objectif_mensuel)"></i></div>
                      <span class="sub">{{ g.sondes_mois }} / {{ g.objectif_mensuel }} ({{ g.sondes_mois / g.objectif_mensuel | percent }})</span></div> }</td>
                </tr>
              }
              <tr class="total"><td>Total</td><td class="n">{{ somme('echantillon') }}</td><td class="n">{{ somme('disponible') }}</td><td class="n">{{ somme('quota_calcule') }}</td>
                <td class="n" [class.ecart]="detail()?.capacite && totalQuotas() !== detail().capacite">{{ totalQuotas() }}@if (detail()?.capacite) { / {{ detail().capacite }} }</td><td></td></tr>
            </table></div>
            <p class="sub" style="margin-top:8px">Le quota final ne peut pas descendre sous l'échantillon ni dépasser le disponible@if (detail()?.capacite) {, et le total doit égaler la capacité ({{ detail().capacite }})}. Chaque modification est enregistrée.
              L'avancement du mois aide à décider où mettre plus de volume.</p>
            @if (l.instantane?.parametres_quota_campagne) {
              <p class="sub">Paramètres changés pour ce lancement : capacité {{ l.instantane.parametres_quota.capacite ?? '—' }} (campagne : {{ l.instantane.parametres_quota_campagne.capacite ?? '—' }})@if (l.capacites?.volume) {, volume {{ l.instantane.parametres_quota.volume_oe }}}.</p>
            }
          </div>
        } @else if (av(); as av) {
          <div class="kpis">
            <div class="kpi"><div class="v">{{ l.sondees }} / {{ totalQuota() }}</div><div class="l">sondés / quota</div></div>
            <div class="kpi"><div class="v">{{ l.entrees }}</div><div class="l">entrées</div></div>
            <div class="kpi"><div class="v">{{ av.joignabilite != null ? (av.joignabilite | percent) : '—' }}</div><div class="l">joignabilité · moyenne 30 j : {{ av.joignabilite_30j != null ? (av.joignabilite_30j | percent) : '—' }}</div></div>
            <div class="kpi"><div class="v">{{ av.taux_refus != null ? (av.taux_refus | percent) : '—' }}</div><div class="l">taux de refus · moyenne 30 j : {{ av.taux_refus_30j != null ? (av.taux_refus_30j | percent) : '—' }}</div></div>
            <div class="kpi"><div class="v">{{ restant() }}</div><div class="l">avant la date limite</div></div>
          </div>
          <div class="card">
            <div class="row"><h2 style="margin:0">Avancement par ligne de quota</h2><span class="spacer"></span><span class="sub">Actualisé {{ maj() | date: 'HH:mm:ss' }}</span><button (click)="rafraichir()">Rafraîchir</button></div>
            <div class="table-wrap"><table>
              <tr><th>Ligne</th><th class="n">Quota</th><th class="n">Sondés</th><th>Progression</th><th class="n">En cours</th><th class="n">Dans la file</th><th class="n">Projection</th></tr>
              @for (x of av.lignes; track x.ligne) {
                <tr [class.err]="x.en_retard"><td>{{ x.ligne }} @if (x.en_retard) { <span class="badge danger">en retard</span> }</td><td class="n">{{ x.quota }}</td><td class="n">{{ x.sondes }}</td>
                  <td><div class="bar" [class.ok]="x.sondes >= x.quota"><i [style.width.%]="x.quota ? min(100, 100 * x.sondes / x.quota) : 0"></i></div></td>
                  <td class="n">{{ x.en_cours }}</td><td class="n">{{ x.dans_la_file }}</td><td class="n">{{ x.projection }}</td></tr>
              }
            </table></div>
          </div>
          @if (entree(); as id) { <app-fiche-entree [entreeId]="id" (fermer)="entree.set(null)" (modifiee)="rafraichir()" /> }
          <div class="card">
            <h2>Entrées par statut</h2>
            <div class="row">@for (s of l.statuts | keyvalue; track s.key) {
              <button [class.primary]="filtre() === s.key" (click)="filtrer($any(s.key))">{{ libStatut($any(s.key)) }} · {{ s.value }}</button> }</div>
            @if (entrees().length) {
              <div class="table-wrap" style="margin-top:12px"><table>
                <tr><th>N°</th><th>Ligne</th><th>Numéro</th><th>Statut</th><th class="n">Tentatives</th><th>Prochaine tentative</th><th>Réservée par</th><th>Motif</th></tr>
                @for (e of entrees(); track e.id) {
                  <tr class="clic" [class.choisie]="entree() === e.id" [attr.aria-selected]="entree() === e.id" (click)="entree.set(e.id)"><td>{{ e.id }}</td><td>{{ e.ligne }}</td><td class="mono">{{ e.numero }}</td><td>{{ libStatut(e.statut) }}</td><td class="n">{{ e.nb_tentatives }}</td>
                    <td>{{ (e.rappel_a ?? e.prochaine_tentative_a) | date: 'dd/MM HH:mm' }}</td><td>{{ e.reservee_par }}</td><td class="sub">{{ e.donnees?.motif }}</td></tr>
                }
              </table></div>
              <app-pagination [page]="pageEntrees().page" [pages]="pageEntrees().pages" [total]="pageEntrees().total" [taille]="pageEntrees().taille" (changer)="filtrer(filtre()!, false, $event)" />
            }
          </div>
        }
      }
    </div>
  `,
  styles: `
    .export-sondages { display: inline-grid; gap: 2px; }
    .export-sondages .chk { display: inline-flex; gap: 6px; align-items: center; font-size: 12px; white-space: nowrap; }
    .controles-resume .chiffres { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; }
    .chip { display: inline-flex; gap: 6px; align-items: center; padding: 4px 10px; border: 1px solid var(--border-fort); font-size: 13px; color: inherit; text-decoration: none; }
    .chip.a_controler { border-left: 4px solid var(--orange); }
    .chip.a_verifier, .chip.non_confirme { border-left: 4px solid var(--danger); }
    .chip.conforme, .chip.corrige, .chip.confirme { border-left: 4px solid var(--success, #2e7d32); }
    a.bouton { border: 1px solid #000; padding: 6px 12px; font-weight: 600; color: #000; text-decoration: none; font-size: 13px; }.entonnoir td:first-child { min-width: 200px; } .rej { margin-right: 10px; white-space: nowrap; } .rej.det { color: var(--info); } td.ecart { color: var(--danger); } tr.clic { cursor: pointer; } tr.clic:hover td { background: var(--accent-soft); }`,
})
export class LancementPage {
  auth = inject(Auth);
  private http = inject(HttpClient);
  id = input.required<string>();
  detail = signal<any>(null);
  /** Compteurs de contrôle (relectures, contre-appels, signalements, alertes), même après la clôture. */
  resume = signal<any>(null);
  totalResume = computed(() => {
    const r = this.resume();
    if (!r) return 0;
    const somme = (o: Record<string, number>) => Object.values(o).reduce((a, b) => a + b, 0);
    return somme(r.controles.relecture) + somme(r.controles.contre_appel) + r.signalements_ouverts + r.alertes_a_voir;
  });
  av = signal<any>(null);
  entrees = signal<any[]>([]);
  filtre = signal<string | null>(null);
  message = signal('');
  erreur = signal('');
  enCours = signal(false);
  maj = signal(new Date());
  rejeu = signal<any>(null);
  entree = signal<number | null>(null);
  pageEntrees = signal({ page: 1, pages: 1, total: 0, taille: 10 });

  l = computed(() => this.detail());
  grille = computed<any[]>(() => this.detail()?.grille ?? []);
  erreursGrille = computed<string[]>(() => this.detail()?.erreurs_grille ?? []);
  totalQuotas = computed(() => this.grille().reduce((s, g) => s + (g.tout_prendre ? g.disponible : g.quota_final), 0));
  totalQuota = computed(() => this.grille().reduce((s, g) => s + g.quota_final, 0));

  constructor() {
    effect(() => {
      this.id();
      this.rafraichir();
    });
    // Rafraîchissement périodique (pas de WebSocket, 14.3)
    const t = setInterval(() => this.detail()?.statut === 'valide' && this.rafraichir(), 30_000);
    inject(DestroyRef).onDestroy(() => clearInterval(t));
  }

  min(a: number, b: number) {
    return Math.min(a, b);
  }
  statutL(s: string) {
    return STATUTS_LANCEMENT[s] ?? [s, ''];
  }
  libStatut(s: string) {
    return STATUTS_ENTREE[s] ?? s;
  }
  somme(k: string) {
    return this.grille().reduce((s, g) => s + (g[k] ?? 0), 0);
  }
  ligneEnErreur(g: any) {
    return !g.tout_prendre && (g.quota_final > g.disponible || g.quota_final < Math.min(g.echantillon, g.disponible));
  }
  restant() {
    const d = this.detail()?.date_limite;
    if (!d) return '—';
    const ms = new Date(d).getTime() - Date.now();
    if (ms <= 0) return 'échue';
    const h = Math.floor(ms / 3600000);
    return h >= 24 ? `${Math.floor(h / 24)} j ${h % 24} h` : `${h} h ${Math.floor((ms % 3600000) / 60000)} min`;
  }

  async rafraichir() {
    try {
      const d = await firstValueFrom(this.http.get<any>(`/api/lancements/${this.id()}`));
      this.detail.set(d);
      if (this.auth.peut('supervision.suivre') && d.statut !== 'calcule' && d.statut !== 'annule') {
        this.http.get<any>(`/api/supervision/lancements/${d.id}/resume`).subscribe({ next: (r) => this.resume.set(r), error: () => this.resume.set(null) });
      }
      if (d.statut !== 'calcule') {
        this.av.set(await firstValueFrom(this.http.get(`/api/lancements/${this.id()}/avancement`)));
        if (this.filtre()) this.filtrer(this.filtre()!, false, this.pageEntrees().page); // reste sur la même page
      }
      this.maj.set(new Date());
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }

  filtrer(s: string, basculer = true, page = 1) {
    if (basculer && this.filtre() === s) {
      this.filtre.set(null);
      this.entrees.set([]);
      return;
    }
    this.filtre.set(s);
    this.http.get<any>(`/api/lancements/${this.id()}/entrees/page`, { params: { statut: s, page, taille: 10 } }).subscribe((r) => {
      this.entrees.set(r.lignes);
      this.pageEntrees.set(r);
    });
  }

  async ajuster(g: any, valeur: number) {
    const commentaire = prompt(`Quota de « ${g.ligne} » : ${g.quota_final} → ${valeur}. Commentaire (facultatif) :`) ?? undefined;
    try {
      const r = await firstValueFrom(this.http.put<any>(`/api/lancements/${this.id()}/quotas/${g.id}`, { quota_final: valeur, commentaire }));
      this.detail.update((d) => ({ ...d, grille: r.grille, erreurs_grille: r.erreurs_grille }));
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }

  async valider() {
    this.enCours.set(true);
    this.erreur.set('');
    try {
      const r = await firstValueFrom(this.http.post<any>(`/api/lancements/${this.id()}/valider`, {}));
      this.message.set(`Lancement validé : ${r.entrees} entrées dans la file d'appel.`);
      await this.rafraichir();
    } catch (e) {
      this.erreur.set(messageErreur(e));
    } finally {
      this.enCours.set(false);
    }
  }

  controlesTermines = false;
  async exporterSondages(l: any) {
    try {
      const d = new Date();
      const fin = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
      await telecharger(this.http, '/api/reporting/export', { vue: 'sondages_complets', lancement_id: l.id, debut: '2000-01-01', fin,
        controles_termines: this.controlesTermines });
    } catch (e) {
      this.erreur.set('Export impossible : ' + messageErreur(e));
    }
  }

  async rejouer() {
    try {
      this.rejeu.set(await firstValueFrom(this.http.post(`/api/lancements/${this.id()}/rejouer`, {})));
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }

  async annuler() {
    const motif = prompt("Motif de l'annulation (les entrées non traitées seront fermées et leurs numéros retirés du DEJA SONDE) :");
    if (motif === null) return;
    try {
      const r = await firstValueFrom(this.http.post<any>(`/api/lancements/${this.id()}/annuler`, { motif }));
      this.message.set(`Lancement annulé : ${r.entrees_fermees} entrées fermées.`);
      await this.rafraichir();
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }

  async piloter(corps: { en_pause?: boolean; priorite?: number }) {
    try {
      await firstValueFrom(this.http.patch(`/api/lancements/${this.id()}`, corps));
      await this.rafraichir();
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }
}
