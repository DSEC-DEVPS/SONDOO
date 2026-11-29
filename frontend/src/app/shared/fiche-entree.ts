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
const RESULTATS: Record<string, [string, string][]> = {
  relecture: [['conforme', 'Conforme'], ['a_verifier', 'À vérifier']],
  contre_appel: [['confirme', 'Sondage confirmé par le client'], ['non_confirme', 'Non confirmé'], ['injoignable', 'Client injoignable']],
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
            <h3>Réponses</h3>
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
              <div class="controle">
                <strong>{{ c.type === 'relecture' ? 'Relecture' : 'Contre-appel' }}</strong> · {{ raison(c.raison) }} ·
                <span class="badge" [class.warn]="c.statut === 'a_controler'">{{ c.statut }}</span>
                @if (c.commentaire) { <div class="sub">{{ c.commentaire }}</div> }
                @if (auth.peut('supervision.noter') && c.statut === 'a_controler') {
                  <div class="row" style="margin-top:6px">
                    <input placeholder="Commentaire" [(ngModel)]="commentaire" style="flex:1" />
                    @for (r of resultats(c.type); track r[0]) { <button (click)="noter(c, r[0])">{{ r[1] }}</button> }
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
    if (this.auth.peut('supervision.affecter')) {
      this.http.get<any>('/api/supervision/equipe').subscribe((e) => this.agents.set(e.agents));
    }
  }

  charger(id = this.entreeId()) {
    this.http.get<any>(`/api/lancements/entrees/${id}`).subscribe({
      next: (f) => {
        this.fiche.set(f);
        this.agentChoisi = f.attribuee_a;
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
  resultats(type: string) {
    return RESULTATS[type] ?? [];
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

  ouvrirCorrection(q: Question, r: any) {
    this.edition.set(q.code);
    this.nouvelleValeur = r.valeur;
    this.motif = '';
  }
  async corriger(q: Question) {
    const r = this.reponse(q.code);
    try {
      await firstValueFrom(this.http.put(`/api/supervision/entrees/${this.entreeId()}/reponses/${q.code}`,
        { valeur: this.nouvelleValeur, precision: r?.precision ?? null, commentaire: r?.commentaire ?? null, motif: this.motif }));
      this.edition.set(null);
      this.ok(`${q.code} corrigée. La valeur saisie par l'agent reste visible.`);
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
  async noter(c: any, statut: string) {
    try {
      await firstValueFrom(this.http.post(`/api/supervision/controles/${c.id}`, { statut, commentaire: this.commentaire || null }));
      this.commentaire = '';
      this.ok('Contrôle enregistré.');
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
