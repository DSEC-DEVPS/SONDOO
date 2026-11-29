import { DatePipe, JsonPipe, PercentPipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, computed, effect, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';
import { Auth, messageErreur } from '../../core/auth';
import { ListeCampagnes } from '../../core/campagnes';
import { Reglages } from '../../shared/reglages';
import { Questionnaires } from './questionnaires';

const JOURS = ['Lun', 'Mar', 'Mer', 'Jeu', 'Ven', 'Sam', 'Dim'];

@Component({
  selector: 'app-campagne',
  imports: [FormsModule, PercentPipe, DatePipe, JsonPipe, Questionnaires, Reglages, RouterLink],
  template: `
    <div class="page">
      @if (fiche(); as f) {
        <div class="page-head">
          <div><h1>Campagne {{ f.nom }}</h1><p class="sub">Configurée une fois, réutilisée par tous les lancements.
            @if (f.modele) { Modèle : <a [routerLink]="['/modeles', f.modele.id]">{{ f.modele.nom }}</a>@if (f.capacites) { · {{ f.capacites.strategie_libelle }}}. }</p></div>
        </div>
        @if (!f.capacites) { <div class="alert danger">Cette campagne n'a pas de modèle publié : ses lancements ne peuvent pas être calculés.</div> }
        <div class="tabs">
          @for (o of ongletsDe(f); track o[0]) { <button [class.active]="onglet() === o[0]" (click)="onglet.set(o[0])">{{ o[1] }}</button> }
        </div>
        @if (message()) { <div class="alert ok">{{ message() }}</div> }
        @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }

        @switch (onglet()) {
          @case ('fiche') {
            @if (!f.geree) { <div class="alert info">Campagne gérée par un autre site : votre site traite certains de ses lancements et la consulte en lecture.</div> }
            <div class="card">
              <h2>Sites</h2>
              <div class="row">
                <label class="field">Site qui gère la campagne
                  <select [(ngModel)]="f.site_id" [disabled]="!f.vision_globale">@for (s of sites(); track s.id) { <option [ngValue]="s.id">{{ s.nom }}</option> }</select></label>
                <label class="field">Site qui traite ses lancements
                  <select [(ngModel)]="f.site_executant_id" [disabled]="!f.geree || !auth.peut('campagnes.parametrer')">
                    <option [ngValue]="null">Le site exécutant par défaut ({{ siteDefaut() }})</option>
                    @for (s of sites(); track s.id) { <option [ngValue]="s.id" [disabled]="!s.actif">{{ s.nom }}</option> }</select></label>
              </div>
              <p class="sub">Exception propre à cette campagne : ses lancements iront à ce site à la validation. L'assignation reste modifiable lancement par lancement.</p>
            </div>
            <div class="card">
              <h2>Exclusion</h2>
              <div class="row">
                <label class="field">Délai d'exclusion DEJA SONDE (jours)
                  <input type="number" class="num" [(ngModel)]="f.delai_exclusion_jours" [disabled]="!auth.peut('campagnes.delai_exclusion')" /></label>
                @if (!auth.peut('campagnes.delai_exclusion')) { <span class="sub">Modifiable par le responsable des campagnes.</span> }
              </div>
            </div>
            <div class="card">
              <h2>Paramètres d'appel</h2>
              <div class="row">
                <label class="field">Tentatives maximales <input type="number" class="num" min="1" [(ngModel)]="f.max_tentatives" /></label>
                <label class="field">Délais après chaque tentative sans contact (minutes, séparés par des virgules)
                  <input [ngModel]="f.delais_tentatives_min.join(', ')" (ngModelChange)="majDelais(f, $event)" /></label>
                <label class="field">Délai de traitement (heures) <input type="number" class="num" [(ngModel)]="f.delai_traitement_h" /></label>
                <label class="field">Réservation sans activité (min) <input type="number" class="num" [(ngModel)]="f.reservation_min" /></label>
              </div>
              <div class="row" style="margin-top:12px">
                <label class="field">Heures d'appel, de <input type="number" class="num" min="0" max="23" [(ngModel)]="f.heure_debut" /></label>
                <label class="field">à <input type="number" class="num" min="1" max="24" [(ngModel)]="f.heure_fin" /></label>
                <div class="field"><span>Jours d'appel</span>
                  <div class="row">@for (j of jours; track $index) {
                    <label class="chk"><input type="checkbox" [checked]="f.jours_appel.includes($index)" (change)="basculerJour(f, $index)" /> {{ j }}</label>
                  }</div>
                </div>
              </div>
            </div>
            @if (f.capacites?.parametres?.length) {
              <div class="card">
                <h2>Réglages du modèle</h2>
                <p class="sub">Valeurs propres à cette campagne, utilisées par les filtres et les règles de son modèle.</p>
                <app-reglages [parametres]="f.capacites.parametres" [(valeurs)]="reglages" [lectureSeule]="!auth.peut('campagnes.parametrer') || !f.geree" />
              </div>
            }
            @if (f.capacites?.preparation_auto) {
              <div class="card">
                <label class="chk"><input type="checkbox" [ngModel]="!!f.filtres?.preparation_auto" (ngModelChange)="majFiltre(f, 'preparation_auto', $event)" />
                  Préparer automatiquement le lancement de la veille dès que ses données sont chargées</label>
                <p class="sub">Le calcul est fait par le planificateur ; la validation reste toujours humaine.</p>
              </div>
            }
            @if (f.geree && auth.peut('campagnes.parametrer')) { <button class="primary" (click)="enregistrerFiche(f)">Enregistrer la fiche</button> }

            @if (f.capacites?.capacite || f.capacites?.volume || f.capacites?.planchers?.length) {
              <div class="card" style="margin-top:16px">
                <h2>Paramètres de calcul des quotas</h2>
                <p class="sub">Séparés de la calculette. Ils peuvent aussi être changés pour un seul lancement, à sa création.</p>
                <div class="row">
                  @if (f.capacites.capacite) {
                    <label class="field">Capacité journalière de l'équipe <input type="number" class="num" min="1" [(ngModel)]="pq.capacite" /></label>
                  }
                  @for (l of f.capacites.planchers; track l) {
                    <label class="field">Plancher {{ l }} <input type="number" class="num" min="0" [ngModel]="pq.planchers?.[l]" (ngModelChange)="majPlancher(l, $event)" /></label>
                  }
                  @if (f.capacites.volume) {
                    <label class="field">Volume proposé par défaut <input type="number" class="num" min="1" [(ngModel)]="pq.volume_oe" /></label>
                  }
                  <button style="align-self:flex-end" (click)="enregistrerParametresQuota()">Enregistrer les paramètres</button>
                </div>
              </div>
            }
          }

          @case ('calculette') {
            <div class="card">
              <div class="row" style="margin-bottom:12px">
                <h2 style="margin:0">Calculette COPC</h2><span class="spacer"></span>
                <button (click)="collerVisible.set(!collerVisible())">Coller depuis Excel</button>
                <button (click)="ajouterLigne()">Ajouter une ligne</button>
                <button class="primary" (click)="enregistrerCalculette()">Enregistrer</button>
              </div>
              @if (collerVisible()) {
                <div class="alert info">Collez un bloc copié depuis Excel : nom de la ligne, puis les 5 colonnes (volume à sonder, volume réel, journalier, mensuel majoré, journalier majoré).</div>
                <textarea rows="5" style="width:100%" [(ngModel)]="collage" placeholder="BACK OFFICE_CM&#9;1313&#9;1313&#9;59,7&#9;1804&#9;164"></textarea>
                <div class="row" style="margin:8px 0 12px"><button (click)="coller()">Appliquer le collage</button></div>
              }
              <div class="table-wrap"><table>
                <tr><th>Ligne</th><th class="n">Volume à sonder</th><th class="n">Volume réel</th><th class="n">Journalier</th><th class="n">Mensuel majoré</th>
                  <th class="n">Journalier majoré</th><th class="n">Échantillon</th><th class="n">Taux prévu</th><th class="n">Taux observé (30 j)</th><th class="n">Majoré conseillé</th><th></th></tr>
                @for (l of calculette(); track $index) {
                  <tr [class.err]="l.signale">
                    <td><input [(ngModel)]="l.ligne" /></td>
                    <td class="n"><input class="num" type="number" [(ngModel)]="l.volume_a_sonder" /></td>
                    <td class="n"><input class="num" type="number" [(ngModel)]="l.volume_reel" /></td>
                    <td class="n"><input class="num" type="number" step="0.1" [(ngModel)]="l.volume_journalier" /></td>
                    <td class="n"><input class="num" type="number" [(ngModel)]="l.volume_mensuel_majore" /></td>
                    <td class="n"><input class="num" type="number" step="0.1" [(ngModel)]="l.volume_journalier_majore" /></td>
                    <td class="n"><strong>{{ arrondi(l.volume_journalier_majore) }}</strong></td>
                    <td class="n">{{ l.taux_prevu != null ? (l.taux_prevu | percent) : '—' }}</td>
                    <td class="n">{{ l.taux_observe != null ? (l.taux_observe | percent) : '—' }}</td>
                    <td class="n">{{ l.vmm_conseille ?? '—' }}</td>
                    <td><button class="ghost danger" (click)="supprimerLigne($index)">Retirer</button></td>
                  </tr>
                }
                <tr class="total"><td>Total</td><td colspan="5"></td><td class="n">{{ totalEchantillons() }}</td><td colspan="4"></td></tr>
              </table></div>
              <p class="sub" style="margin-top:8px">L'échantillon d'une ligne est son volume journalier majoré arrondi. Une ligne est signalée quand le taux observé s'écarte de plus de 10 points du taux prévu : la décision de suivre le conseil vous appartient.</p>
            </div>
          }

          @case ('correspondances') {
            @if (correspondances(); as c) {
              @if (c.groupes_sans_correspondance.length) {
                <div class="alert warn">Valeurs de la veille sans correspondance (elles bloquent le lancement) :
                  @for (g of c.groupes_sans_correspondance; track g) { <button class="ghost" (click)="ajouterCorrespondance(g)">+ {{ g }}</button> }
                </div>
              }
              <div class="card">
                <div class="row" style="margin-bottom:12px"><h2 style="margin:0">Valeurs des sources → lignes de la calculette</h2><span class="spacer"></span>
                  <button (click)="ajouterCorrespondance('')">Ajouter</button><button class="primary" (click)="enregistrerCorrespondances()">Enregistrer</button></div>
                <table>
                  <tr><th>Valeur</th><th>Pris dans</th><th>Traitement</th><th>Ligne de la calculette</th><th></th></tr>
                  @for (x of c.correspondances; track $index) {
                    <tr>
                      <td><input [(ngModel)]="x.valeur_source" /></td>
                      <td><select [(ngModel)]="x.origine">@for (o of fiche()?.capacites?.origines_correspondance ?? []; track o) { <option [value]="o">{{ nomSource(o) }}</option> }</select></td>
                      <td><select [(ngModel)]="x.action"><option value="ligne">Rattacher à une ligne</option><option value="tout_prendre">Tout prendre (sans quota)</option><option value="ecarter">Écarter</option></select></td>
                      <td>@if (x.action === 'ligne') { <select [(ngModel)]="x.ligne">@for (l of calculette(); track l.ligne) { <option [value]="l.ligne">{{ l.ligne }}</option> }</select> }</td>
                      <td><button class="ghost danger" (click)="c.correspondances.splice($index, 1)">Retirer</button></td>
                    </tr>
                  }
                </table>
              </div>
            }
          }

          @case ('questionnaire') { <app-questionnaires [campagne]="f" /> }

          @case ('historique') {
            <div class="card"><table>
              <tr><th>Date</th><th>Auteur</th><th>Objet</th><th>Avant</th><th>Après</th></tr>
              @for (h of historique(); track $index) {
                <tr><td>{{ h.date | date: 'dd/MM/yyyy HH:mm' }}</td><td>{{ h.auteur }}</td><td>{{ h.objet }}</td>
                  <td class="mono petit">{{ h.avant | json }}</td><td class="mono petit">{{ h.apres | json }}</td></tr>
              } @empty { <tr><td colspan="5" class="empty">Aucune modification.</td></tr> }
            </table></div>
          }
        }
      }
    </div>
  `,
  styles: `
    .chk { display: flex; gap: 4px; align-items: center; color: var(--text); font-size: 13px; }
    .petit { font-size: 11px; max-width: 360px; word-break: break-word; }
    td input:not(.num) { width: 100%; min-width: 160px; }
  `,
})
export class CampagnePage {
  auth = inject(Auth);
  private http = inject(HttpClient);
  id = input.required<string>();
  onglets = [['fiche', 'Fiche'], ['calculette', 'Calculette COPC'], ['correspondances', 'Correspondances'], ['questionnaire', 'Questionnaire'], ['historique', 'Historique']];
  pq: any = {};
  reglages: Record<string, any> = {};
  private liste = inject(ListeCampagnes);
  sites = signal<any[]>([]);
  siteDefaut = computed(() => this.sites().find((s) => s.executant_defaut)?.nom ?? 'aucun');
  private nomsSources = signal<Record<string, string>>({});

  /** Les onglets suivent le modèle : la calculette seulement s'il en a une, la table de correspondance s'il l'utilise. */
  ongletsDe(f: any) {
    const c = f?.capacites;
    return this.onglets.filter(([o]) => (o !== 'calculette' || c?.calculette) && (o !== 'correspondances' || c?.correspondances));
  }
  nomSource(code: string) {
    return this.nomsSources()[code] ?? code;
  }
  jours = JOURS;
  onglet = signal('fiche');
  fiche = signal<any>(null);
  calculette = signal<any[]>([]);
  correspondances = signal<any>(null);
  historique = signal<any[]>([]);
  message = signal('');
  erreur = signal('');
  collerVisible = signal(false);
  collage = '';

  totalEchantillons = computed(() => this.calculette().reduce((s, l) => s + this.arrondi(l.volume_journalier_majore), 0));

  constructor() {
    this.http.get<any[]>('/api/admin/sites').subscribe((s) => this.sites.set(s));
    this.http.get<any>('/api/modeles/catalogue').subscribe((c) =>
      this.nomsSources.set(Object.fromEntries(c.sources.map((x: any) => [x.code, x.nom]))));
    effect(() => {
      const id = this.id();
      this.http.get<any>(`/api/campagnes/${id}`).subscribe((f) => {
        this.fiche.set(f);
        this.pq = { ...(f.parametres_quota ?? {}), planchers: { ...(f.parametres_quota?.planchers ?? {}) } };
        this.reglages = JSON.parse(JSON.stringify(f.reglages ?? {}));
        if (!this.ongletsDe(f).some(([o]) => o === this.onglet())) this.onglet.set('fiche');
        if (f.capacites?.correspondances) this.http.get(`/api/campagnes/${id}/correspondances`).subscribe((c) => this.correspondances.set(c));
      });
      this.chargerCalculette();
      this.http.get<any[]>(`/api/campagnes/${id}/historique`).subscribe((h) => this.historique.set(h));
    });
  }

  arrondi(v: number | null) {
    return Math.floor((Number(v) || 0) + 0.5);
  }

  private notifier(m: string) {
    this.erreur.set('');
    this.message.set(m);
    setTimeout(() => this.message.set(''), 4000);
  }
  private echec(e: unknown) {
    this.message.set('');
    this.erreur.set(messageErreur(e));
  }

  chargerCalculette() {
    this.http.get<any[]>(`/api/campagnes/${this.id()}/calculette`).subscribe((c) => this.calculette.set(c));
  }

  majDelais(f: any, v: string) {
    f.delais_tentatives_min = v.split(/[,;\s]+/).filter(Boolean).map(Number).filter((n) => !isNaN(n));
  }
  basculerJour(f: any, j: number) {
    f.jours_appel = f.jours_appel.includes(j) ? f.jours_appel.filter((x: number) => x !== j) : [...f.jours_appel, j].sort();
  }
  majFiltre(f: any, cle: string, v: unknown) {
    f.filtres = { ...(f.filtres ?? {}), [cle]: v };
  }
  majPlancher(ligne: string, v: any) {
    this.pq.planchers = { ...(this.pq.planchers ?? {}), [ligne]: v === '' || v === null ? null : Number(v) };
  }

  async enregistrerParametresQuota() {
    try {
      const { capacite, volume_oe, planchers } = this.pq;
      const pq = await firstValueFrom(this.http.put<any>(`/api/campagnes/${this.id()}/parametres-quota`, { capacite, volume_oe, planchers }));
      this.pq = { ...pq, planchers: { ...(pq.planchers ?? {}) } };
      this.fiche.update((f) => ({ ...f, parametres_quota: pq }));
      this.notifier('Paramètres de quota enregistrés. Ils valent pour les lancements suivants.');
    } catch (e) { this.echec(e); }
  }

  async enregistrerFiche(f: any) {
    const { id, type, parametres_quota, modele_id, modele, capacites, reglages, geree, vision_globale, ...corps } = f;
    // Les réglages du modèle sont rangés avec les autres réglages de la campagne
    corps.filtres = { ...(corps.filtres ?? {}), ...this.reglages };
    try {
      const r = await firstValueFrom(this.http.put<any>(`/api/campagnes/${id}`, corps));
      this.fiche.set({ ...r, parametres_quota, geree, vision_globale });
      this.reglages = JSON.parse(JSON.stringify(r.reglages ?? {}));
      this.liste.recharger();
      this.notifier('Fiche enregistrée. Les nouveaux paramètres valent pour les lancements suivants.');
    } catch (e) { this.echec(e); }
  }

  ajouterLigne() {
    this.calculette.update((c) => [...c, { ligne: '', volume_journalier_majore: 0 }]);
  }
  supprimerLigne(i: number) {
    this.calculette.update((c) => c.filter((_, j) => j !== i));
  }
  coller() {
    const nombre = (s: string) => (s?.trim() ? Number(s.replace(/\s/g, '').replace(',', '.')) : null);
    const lignes = this.collage.split(/\r?\n/).map((l) => l.split('\t')).filter((c) => c[0]?.trim());
    const actuelles = [...this.calculette()];
    for (const c of lignes) {
      const v = { ligne: c[0].trim(), volume_a_sonder: nombre(c[1]), volume_reel: nombre(c[2]), volume_journalier: nombre(c[3]),
        volume_mensuel_majore: nombre(c[4]), volume_journalier_majore: nombre(c[5]) ?? 0 };
      const i = actuelles.findIndex((x) => x.ligne === v.ligne);
      if (i >= 0) actuelles[i] = { ...actuelles[i], ...v };
      else actuelles.push(v);
    }
    this.calculette.set(actuelles);
    this.collage = '';
    this.collerVisible.set(false);
  }
  async enregistrerCalculette() {
    const corps = this.calculette().map(({ ligne, volume_a_sonder, volume_reel, volume_journalier, volume_mensuel_majore, volume_journalier_majore }) =>
      ({ ligne, volume_a_sonder, volume_reel, volume_journalier, volume_mensuel_majore, volume_journalier_majore: volume_journalier_majore ?? 0 }));
    try {
      this.calculette.set(await firstValueFrom(this.http.put<any[]>(`/api/campagnes/${this.id()}/calculette`, corps)));
      this.notifier('Calculette enregistrée. Chaque modification est tracée.');
    } catch (e) { this.echec(e); }
  }

  ajouterCorrespondance(g: string) {
    const origines = this.fiche()?.capacites?.origines_correspondance ?? [];
    this.correspondances.update((c) => ({ ...c, correspondances: [...c.correspondances, { valeur_source: g, origine: origines[0], action: 'ligne', ligne: null }] }));
  }
  async enregistrerCorrespondances() {
    const corps = this.correspondances().correspondances.map(({ origine, valeur_source, action, ligne }: any) => ({ origine, valeur_source, action, ligne }));
    try {
      this.correspondances.set(await firstValueFrom(this.http.put(`/api/campagnes/${this.id()}/correspondances`, corps)));
      this.notifier('Correspondances enregistrées.');
    } catch (e) { this.echec(e); }
  }

}
