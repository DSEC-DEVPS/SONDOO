import { DatePipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, computed, effect, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { Auth, messageErreur } from '../core/auth';
import { AUTRE, OPTIONS_NPS, OPTIONS_OUI_NON, Option, Question, toutesQuestions } from './moteur';

export const LIBELLES_ISSUES: Record<string, string> = {
  sonde: 'Sondé', a_rappeler: 'À rappeler', pas_de_reponse: 'Pas de réponse', occupe: 'Occupé', messagerie: 'Messagerie',
  refus: 'Refus', faux_numero: 'Faux numéro', hors_cible: 'Hors cible',
};
/** Vocabulaire unique de la supervision (même libellés que le serveur et les exports). */
export const STATUTS_RELECTURE: Record<string, string> = {
  a_controler: 'Non relu', conforme: 'Conforme', a_verifier: 'Anomalie à traiter', corrige: 'Corrigé', anomalie_close: 'Anomalie close',
};
export const STATUTS_CONTRE_APPEL: Record<string, string> = {
  a_controler: 'À contre-appeler', confirme: 'Confirmé', non_confirme: 'Non confirmé', injoignable: 'Client injoignable',
};
export const CLASSES_STATUT: Record<string, string> = {
  a_controler: 'warn', a_verifier: 'danger', conforme: 'ok', corrige: 'ok', anomalie_close: '', confirme: 'ok',
  non_confirme: 'danger', injoignable: '',
};
/** Ce qu'on peut noter selon l'état : [statut visé, libellé du bouton, commentaire obligatoire]. */
const ACTIONS_CONTROLE: Record<string, Record<string, [string, string, boolean][]>> = {
  relecture: {
    a_controler: [['conforme', 'Conforme', false], ['a_verifier', 'Anomalie à traiter', true]],
    a_verifier: [['anomalie_close', "Clore l'anomalie sans correction", true]],
  },
  contre_appel: {
    a_controler: [['confirme', 'Confirmé par le client', false], ['non_confirme', 'Non confirmé', true],
      ['rappeler', 'À rappeler (pas de réponse ou plus tard)', false]],
  },
};

/** Vue d'une entrée pour la supervision (10.1, 10.4) : ticket, tentatives, réponses, contrôle, affectation. */
@Component({
  selector: 'app-fiche-entree',
  imports: [DatePipe, FormsModule],
  template: `
    @if (fiche(); as f) {
      <div class="fiche">
        <div class="row tete">
          <h2 style="margin:0">Entrée {{ f.id }} · {{ f.ligne }}</h2>
          <span class="badge info">{{ f.statut }}</span>
          <span class="mono">{{ f.numero }}</span>
          <span class="spacer"></span>
          <button class="ghost" (click)="fermer.emit()">Fermer ✕</button>
        </div>
        @if (message()) { <div class="alert ok">{{ message() }}</div> }
        @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }
        <div class="grid-2">
          <div>
            <h3>Ticket</h3>
            <dl>
              @for (d of donnees(f); track d[0]) { <dt>{{ d[0] }}</dt><dd>{{ d[1] }}</dd> }
              @if (f.contexte?.region) { <dt>Région</dt><dd>{{ f.contexte.region }}</dd> }
              @if (f.contexte?.langue) { <dt>Langue</dt><dd>{{ f.contexte.langue }}</dd> }
            </dl>
            <h3>Tentatives</h3>
            @for (t of f.tentatives; track $index) {
              <div class="tent" [class.sig]="t.signalee">{{ t.debut | date: 'dd/MM HH:mm' }} · {{ t.agent }} ·
                <strong>{{ issue(t.issue) }}</strong> @if (t.fin) { ({{ duree(t.debut, t.fin) }}) }
                @if (t.signalee) { <span class="badge danger">{{ t.motif_signalement }}</span> } @if (t.note) { <div class="sub">{{ t.note }}</div> }</div>
            } @empty { <p class="sub">Aucune tentative.</p> }
            @if (auth.peut('supervision.affecter') && !final(f.statut)) {
              <h3 style="margin-top:12px">Affectation</h3>
              <div class="row">
                <select [(ngModel)]="agentChoisi"><option [ngValue]="null">Toute l'équipe (file partagée)</option>
                  @for (a of agents(); track a.id) { <option [ngValue]="a.id">{{ a.nom }}</option> }</select>
                <button (click)="affecter()">Affecter</button>
              </div>
            }
          </div>
          <div>
            @if (f.signalements?.length) {
              <h3>Signalement de l'agent</h3>
              @for (s of f.signalements ?? []; track s.id) {
                <div class="signalement" [id]="'signalement-' + s.id" [class.ouvert]="s.statut === 'ouvert'">
                  <div class="row"><strong>Signalement de {{ s.agent }}</strong>
                    <span class="badge {{ s.statut === 'ouvert' ? 'danger' : 'ok' }}">{{ s.statut === 'ouvert' ? 'À traiter' : 'Traité' }}</span>
                    <span class="sub">{{ s.cree_le | date: 'dd/MM HH:mm' }}</span></div>
                  <div>{{ s.motif_libelle }}@if (s.commentaire) { : « {{ s.commentaire }} » }</div>
                  @if (s.statut === 'ouvert') {
                    @if (auth.peut('supervision.signalements')) {
                      <div class="form-sig">
                        <label class="field">Suite donnée
                          <select [(ngModel)]="traitement.action"><option [ngValue]="null">Choisir…</option>
                            @for (a of actionsSignalement(); track a[0]) { <option [ngValue]="a[0]">{{ a[1] }}</option> }</select></label>
                        <label class="field">Ce qui a été fait <textarea rows="2" [(ngModel)]="traitement.reponse"
                          placeholder="Visible par l'équipe de supervision et gardé dans le journal"></textarea></label>
                        <button class="primary" [disabled]="!traitement.action || (traitement.reponse || '').trim().length < 3" (click)="traiterSignalement(s)">Marquer comme traité</button>
                      </div>
                    }
                  } @else {
                    <div class="sub">{{ s.action_libelle }} : {{ s.reponse }} — {{ s.traite_par }}, {{ s.traite_le | date: 'dd/MM HH:mm' }}</div>
                  }
                </div>
              }
              <h3 style="margin-top:14px">Réponses</h3>
            } @else { <h3>Réponses</h3> }
            @for (q of questions(); track q.code) {
              @if (reponse(q.code); as r) {
                <div class="rep">
                  <div class="sub">{{ q.code }} · {{ q.texte.fr }}</div>
                  <div><strong>{{ libelle(q, r.valeur) }}</strong>@if (r.precision) { — {{ r.precision }} } @if (r.commentaire) { <span class="sub">« {{ r.commentaire }} »</span> }</div>
                  @for (c of commentairesChoix(r); track c[0]) { <div class="com-choix">Commentaire sur « {{ libelle(q, c[0]) }} » : {{ c[1] }}</div> }
                  @if (r.ancienne_valeur) { <div class="sub corr">Saisi par l'agent : {{ libelle(q, r.ancienne_valeur.valeur) }} · corrigé : {{ r.motif_correction }}</div> }
                  @if (peutCorriger()) {
                    @if (edition() === q.code) {
                      <div class="row correction">
                        @if (optionsDe(q).length) {
                          <select [(ngModel)]="nouvelleValeur">@for (o of optionsDe(q); track o.valeur) { <option [ngValue]="o.valeur">{{ o.libelle }}</option> }</select>
                        } @else { <input [(ngModel)]="nouvelleValeur" /> }
                        @if (optionCommentee(q); as o) {
                          <input [placeholder]="(o.invite?.fr || 'Commentaire de la réponse') + (o.commentaire === 'obligatoire' ? ' (obligatoire)' : '')" [(ngModel)]="commentaireChoix" style="flex:1" />
                        }
                        <input placeholder="Motif de la correction (obligatoire)" [(ngModel)]="motif" style="flex:1" />
                        <button class="primary" [disabled]="!motif.trim()" (click)="corriger(q)">Corriger</button>
                        <button (click)="edition.set(null)">Annuler</button>
                      </div>
                    } @else { <button class="ghost petit" (click)="ouvrirCorrection(q, r)">Corriger</button> }
                  }
                </div>
              }
            } @empty { <p class="sub">Aucune réponse saisie.</p> }
            @if (f.justifications?.length) {
              <h3 style="margin-top:12px">Incohérences justifiées par l'agent</h3>
              @for (j of f.justifications; track $index) {
                <div class="justif">
                  <div><strong>{{ j.regle }}</strong> · {{ j.libelle || j.message }} <span class="sub">({{ j.questions.join(', ') }})</span></div>
                  @if (j.libelle && j.message) { <div class="sub">{{ j.message }}</div> }
                  <div>« {{ j.justification }} » <span class="sub">— {{ j.le | date: 'dd/MM HH:mm' }}</span></div>
                </div>
              }
            }

            @for (c of f.controles; track c.id) {
              <div class="controle" [class]="c.statut">
                <div class="row">
                  <strong>{{ c.type === 'relecture' ? 'Relecture' : 'Contre-appel' }}</strong>
                  <span class="badge {{ classe(c.statut) }}">{{ c.statut_libelle }}</span>
                  <span class="sub">{{ c.raison_libelle }}</span>
                </div>
                @if (c.commentaire) {
                  <div class="sub">{{ c.statut === 'a_verifier' || c.suivi ? 'Anomalie relevée' : 'Commentaire' }} : {{ c.commentaire }}
                    @if (c.controle_par) { — {{ c.controle_par }}, {{ c.controle_le | date: 'dd/MM HH:mm' }} }</div>
                }
                @if (c.suivi) { <div class="sub">Suite : {{ c.suivi }} — {{ c.suivi_par }}, {{ c.suivi_le | date: 'dd/MM HH:mm' }}</div> }
                @if (c.type === 'contre_appel' && (c.essais || c.statut === 'a_controler')) {
                  <div class="sub">Essai {{ c.essais }} sur {{ f.contre_appel_essais_max }}@if (c.rappel_a) { · rappel demandé le {{ c.rappel_a | date: 'dd/MM à HH:mm' }} }
                    @if (c.relecture_id) { · demandé pour trancher l'anomalie }</div>
                }
                @if (c.type === 'relecture' && c.statut === 'a_verifier') {
                  @if (contreAppelDe(f); as ca) {
                    @if (ca.statut === 'a_controler') { <div class="aide">Contre-appel en cours pour cette anomalie : son résultat la tranchera (confirmé : anomalie close ; non confirmé : à corriger ou clore).</div> }
                  } @else if (auth.peut('supervision.controler')) {
                    <button class="ghost" style="justify-self:start" (click)="demanderContreAppel(c)" title="Appeler le client pour trancher l'anomalie">Demander un contre-appel</button>
                  }
                }
                @if (c.type === 'relecture' && c.statut === 'a_verifier' && peutCorriger()) {
                  <div class="aide">Pour traiter l'anomalie : corrigez la réponse concernée ci-dessus (motif obligatoire), ou closez-la sans correction.</div>
                }
                @if (auth.peut('supervision.noter') && actionsControle(c).length) {
                  <div class="row" style="margin-top:6px">
                    <input [placeholder]="c.statut === 'a_verifier' ? 'Pourquoi clore sans correction (obligatoire)' : c.type === 'contre_appel' ? 'Ce que le client a dit' : 'Commentaire'" [(ngModel)]="commentaires[c.id]" style="flex:1" />
                    @if (c.type === 'contre_appel') {
                      <input type="datetime-local" [(ngModel)]="rappels[c.id]" title="Heure de rappel demandée par le client (facultatif)" />
                    }
                    @for (a of actionsControle(c); track a[0]) {
                      <button [class.danger]="a[0] === 'a_verifier' || a[0] === 'non_confirme'" [disabled]="a[2] && !(commentaires[c.id] || '').trim()"
                        [title]="a[2] ? 'Commentaire obligatoire' : ''" (click)="noter(c, a[0])">{{ a[1] }}</button>
                    }
                  </div>
                }
              </div>
            }
            @if (auth.peut('supervision.controler') && f.statut === 'sondee' && !aRelecture(f)) {
              <button style="margin-top:8px" (click)="relire()">Mettre en relecture</button>
            }
          </div>
        </div>
      </div>
    }
  `,
  styles: `
    .controle, .signalement { border: 1px solid var(--border); padding: 8px 10px; margin-top: 8px; display: grid; gap: 4px; font-size: 13px; }
    .controle.a_verifier, .signalement.ouvert { border-left: 3px solid var(--danger); }
    .controle.a_controler { border-left: 3px solid var(--orange); }
    .aide { font-size: 12px; background: var(--surface-2); padding: 4px 8px; }
    .form-sig { display: grid; gap: 6px; margin-top: 4px; }
    .form-sig textarea { width: 100%; }
    .com-choix { font-size: 13px; margin-top: 2px; padding-left: 8px; border-left: 2px solid var(--orange); }
    .justif { border-left: 3px solid var(--orange); background: var(--orange-pale); padding: 6px 10px; margin-bottom: 6px; font-size: 13px; display: grid; gap: 2px; }
    .fiche { border: 1px solid var(--border-fort); border-top: 4px solid var(--orange); padding: 18px; background: var(--surface); margin-bottom: 16px; }
    .tete { margin-bottom: 12px; }
    dl { display: grid; grid-template-columns: 120px 1fr; gap: 3px 8px; font-size: 13px; margin: 0 0 12px; }
    dt { color: var(--muted); }
    dd { margin: 0; }
    .tent { font-size: 13px; padding: 4px 0; border-bottom: 1px solid var(--border); }
    .tent.sig { background: var(--danger-soft); }
    .rep { padding: 6px 0; border-bottom: 1px solid var(--border); }
    .corr { color: var(--warn); }
    .correction { margin-top: 6px; }
    .petit { padding: 2px 0; font-size: 12px; }
    .controle { margin-top: 12px; padding: 8px; border-radius: 6px; background: var(--surface-2); }
  `,
})
export class FicheEntree {
  auth = inject(Auth);
  private http = inject(HttpClient);
  entreeId = input.required<number>();
  /** Élément à montrer à l'ouverture (ex. « signalement-12 » depuis la liste des signalements). */
  ancre = input<string | null>(null);
  fermer = output<void>();
  modifiee = output<void>();
  fiche = signal<any>(null);
  agents = signal<any[]>([]);
  edition = signal<string | null>(null);
  message = signal('');
  erreur = signal('');
  nouvelleValeur: unknown = null;
  motif = '';
  commentaire = '';
  commentairesChoix(r: any): [string, string][] {
    return Object.entries(r.commentaires_choix ?? {}) as [string, string][];
  }
  agentChoisi: number | null = null;

  questions = computed<Question[]>(() => (this.fiche()?.questionnaire ? toutesQuestions(this.fiche().questionnaire) : []));
  peutCorriger = computed(() => this.auth.peut('supervision.corriger') && this.fiche()?.statut === 'sondee');

  constructor() {
    effect(() => this.charger(this.entreeId()));
    if (this.auth.peut('supervision.signalements')) {
      this.http.get<Record<string, string>>('/api/supervision/signalements/actions').subscribe((a) => this.actionsSignalement.set(Object.entries(a)));
    }
    if (this.auth.peut('supervision.affecter')) {
      this.http.get<any>('/api/supervision/equipe').subscribe((e) => this.agents.set(e.agents));
    }
  }

  charger(id = this.entreeId()) {
    this.http.get<any>(`/api/lancements/entrees/${id}`).subscribe({
      next: (f) => {
        this.fiche.set(f);
        this.agentChoisi = f.attribuee_a;
        const ancre = this.ancre();
        if (ancre) setTimeout(() => document.getElementById(ancre)?.scrollIntoView({ behavior: 'smooth', block: 'center' }), 80);
      },
      error: (e) => this.erreur.set(messageErreur(e)),
    });
  }

  donnees(f: any): [string, string][] {
    const d = f.donnees ?? {};
    const champs: [string, string][] = [['Service', 'service'], ['Site', 'site'], ['Groupe', 'groupe'], ['Motif', 'motif'],
      ['Canal', 'canal'], ['Date du ticket', 'date_ticket'], ['N° du case', 'numero_case'], ['Conseiller', 'conseiller'], ['Base', 'base']];
    return champs.filter(([, k]) => d[k]).map(([l, k]) => [l, d[k]]);
  }
  final(s: string) {
    return ['sondee', 'refus', 'faux_numero', 'hors_cible', 'injoignable', 'expiree', 'annulee'].includes(s);
  }
  issue(i: string | null) {
    return i ? LIBELLES_ISSUES[i] ?? i : 'sans issue';
  }
  duree(d: string, f: string) {
    const s = Math.round((new Date(f).getTime() - new Date(d).getTime()) / 1000);
    return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`;
  }
  raison(r: string) {
    return ({ echantillon: 'tirage au hasard', questionnaire_court: 'questionnaire anormalement court', demande: 'à la demande' } as any)[r] ?? r;
  }
  actionsControle(c: any) {
    return ACTIONS_CONTROLE[c.type]?.[c.statut] ?? [];
  }
  classe(statut: string) {
    return CLASSES_STATUT[statut] ?? '';
  }
  actionsSignalement = signal<[string, string][]>([]);
  traitement: { action: string | null; reponse: string } = { action: null, reponse: '' };
  commentaires: Record<number, string> = {};
  async traiterSignalement(s: any) {
    try {
      await firstValueFrom(this.http.post(`/api/supervision/signalements/${s.id}/traiter`, this.traitement));
      this.traitement = { action: null, reponse: '' };
      this.ok('Signalement traité.');
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
  aRelecture(f: any) {
    return f.controles.some((c: any) => c.type === 'relecture');
  }
  reponse(code: string) {
    return this.fiche()?.reponses.find((r: any) => r.question === code);
  }
  optionsDe(q: Question): Option[] {
    if (q.type === 'nps') return OPTIONS_NPS;
    if (q.type === 'oui_non' && !q.options?.length) return OPTIONS_OUI_NON;
    return q.options ?? [];
  }
  libelle(q: Question, v: unknown): string {
    if (v === null || v === undefined || v === '') return '—';
    if (v === AUTRE) return 'Autre';
    if (Array.isArray(v)) return v.map((x) => this.libelle(q, x)).join(', ');
    return this.optionsDe(q).find((o) => o.valeur === v)?.libelle ?? String(v);
  }

  private ok(m: string) {
    this.erreur.set('');
    this.message.set(m);
    this.charger();
    this.modifiee.emit();
  }

  commentaireChoix = '';
  /** Réponse choisie dans la correction qui appelle un commentaire. */
  optionCommentee(q: Question): Option | null {
    return (q.options ?? []).find((o) => o.valeur === this.nouvelleValeur && o.commentaire) ?? null;
  }
  ouvrirCorrection(q: Question, r: any) {
    this.edition.set(q.code);
    this.commentaireChoix = r.commentaires_choix?.[r.valeur] ?? '';
    this.nouvelleValeur = r.valeur;
    this.motif = '';
  }
  async corriger(q: Question) {
    const r = this.reponse(q.code);
    try {
      await firstValueFrom(this.http.put(`/api/supervision/entrees/${this.entreeId()}/reponses/${q.code}`,
        { valeur: this.nouvelleValeur, precision: r?.precision ?? null, commentaire: r?.commentaire ?? null, motif: this.motif,
          commentaires_choix: this.commentaireChoix.trim() ? { [String(this.nouvelleValeur)]: this.commentaireChoix.trim() } : {} }));
      this.edition.set(null);
      this.ok(`${q.code} corrigée. La valeur saisie par l'agent reste visible.`);
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
  rappels: Record<number, string> = {};
  contreAppelDe(f: any) {
    return (f.controles ?? []).find((x: any) => x.type === 'contre_appel') ?? null;
  }
  async noter(c: any, statut: string) {
    try {
      const r: any = await firstValueFrom(this.http.post(`/api/supervision/controles/${c.id}`, {
        statut, commentaire: this.commentaires[c.id] || null, rappel_a: statut === 'rappeler' ? this.rappels[c.id] || null : null }));
      this.commentaires[c.id] = '';
      this.rappels[c.id] = '';
      const effets: Record<string, string> = {
        anomalie_close: ' Anomalie liée close : confirmé par le client.',
        anomalie_ouverte: ' La relecture passe en anomalie à traiter.',
      };
      const message = statut === 'rappeler'
        ? (r.statut === 'injoignable' ? `Dernier essai (${r.essais}/${r.essais_max}) : client injoignable.` : `Essai ${r.essais}/${r.essais_max} noté, à rappeler.`)
        : 'Contrôle enregistré.' + (r.effets ?? []).map((x: string) => effets[x] ?? '').join('');
      this.ok(message);
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
  async demanderContreAppel(c: any) {
    try {
      await firstValueFrom(this.http.post(`/api/supervision/controles/${c.id}/contre-appel`, {}));
      this.ok('Contre-appel demandé : il apparaît dans l\'onglet Contrôles, « À contre-appeler ».');
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
  async relire() {
    await firstValueFrom(this.http.post(`/api/supervision/entrees/${this.entreeId()}/relire`, {}));
    this.ok('Entrée ajoutée aux relectures.');
  }
  async affecter() {
    try {
      await firstValueFrom(this.http.post(`/api/supervision/entrees/${this.entreeId()}/affecter`, { agent_id: this.agentChoisi }));
      this.ok(this.agentChoisi ? 'Entrée affectée : elle ne sera servie qu\'à cet agent.' : 'Entrée rendue à la file partagée.');
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
}
