import { DatePipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, computed, effect, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { Auth, messageErreur } from '../../core/auth';
import { EditeurQuestionnaire } from '../../shared/editeur-questionnaire';
import { EditeurRegles } from '../../shared/editeur-regles';
import { Definition, Reponses, violations } from '../../shared/moteur';
import { Changement, QuestionnaireView } from '../../shared/questionnaire-view';

const STATUTS: Record<string, [string, string]> = { brouillon: ['brouillon', 'warn'], publie: ['publiée', 'ok'], archive: ['archivée', ''] };

@Component({
  selector: 'app-questionnaires',
  imports: [FormsModule, DatePipe, EditeurQuestionnaire, EditeurRegles, QuestionnaireView],
  template: `
    @if (message()) { <div class="alert ok">{{ message() }}</div> }
    @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }
    <div class="card">
      <div class="row">
        @for (q of questionnaires(); track q.id) {
          <button [class.primary]="choisi()?.id === q.id" (click)="choisir(q)">{{ q.nom }} @if (q.base && !q.nom.includes(q.base)) { · {{ q.base }} }</button>
        } @empty { <span class="sub">Aucun questionnaire.</span> }
        <span class="spacer"></span>
        @if (pilote()) { <button (click)="formulaire.set(formulaire() === 'nouveau' ? null : 'nouveau')">Nouveau questionnaire</button> }
        @if (pilote() && choisi()) { <button (click)="formulaire.set(formulaire() === 'copie' ? null : 'copie')">Dupliquer</button> }
      </div>
      @if (formulaire()) {
        <div class="row form">
          <label class="field">Nom <input [(ngModel)]="nom" /></label>
          @if (formulaire() === 'copie') {
            <label class="field">Vers la campagne <select [(ngModel)]="cibleId">@for (c of campagnes(); track c.id) { <option [ngValue]="c.id">{{ c.nom }}</option> }</select></label>
          }
          @if (basesCible().length) {
            <label class="field">Base <select [(ngModel)]="base">@for (b of basesCible(); track b) { <option>{{ b }}</option> }</select></label>
          }
          <button class="primary" [disabled]="!nom.trim()" (click)="formulaire() === 'nouveau' ? creer() : dupliquer()">
            {{ formulaire() === 'nouveau' ? 'Créer le brouillon' : 'Créer la copie' }}</button>
          <span class="sub">{{ formulaire() === 'copie' ? 'La copie est indépendante : modifier l’une ne change pas l’autre.' : '' }}</span>
        </div>
      }
    </div>

    @if (choisi(); as q) {
      <div class="card">
        <div class="row">
          <h2 style="margin:0">{{ q.nom }}</h2>
          @if (q.base) { <span class="badge info">base {{ q.base }}</span> }
          <span class="spacer"></span>
          @for (v of q.versions; track v.id) {
            <button [class.primary]="version()?.id === v.id" (click)="choisirVersion(v)">v{{ v.numero }} · {{ statut(v.statut)[0] }}</button>
          }
          @if (pilote() && !aUnBrouillon(q)) { <button (click)="nouveauBrouillon(q)">Créer une nouvelle version</button> }
        </div>
        @if (version(); as v) {
          <p class="sub" style="margin-top:8px">
            <span class="badge {{ statut(v.statut)[1] }}">Version {{ v.numero }} {{ statut(v.statut)[0] }}</span>
            @if (v.publiee_le) { publiée le {{ v.publiee_le | date: 'dd/MM/yyyy HH:mm' }} · }
            @if (v.statut === 'brouillon') { modifiable jusqu'à sa publication. } @else { non modifiable : créez une nouvelle version pour la changer ; les lancements déjà validés gardent la leur. }
          </p>
          <div class="row barre">
            <div class="tabs mini">
              <button [class.active]="mode() === 'visuel'" (click)="basculerMode('visuel')">Éditeur</button>
              <button [class.active]="mode() === 'regles'" (click)="basculerMode('regles')">Règles de cohérence ({{ brouillonCourant()?.regles?.length ?? 0 }})</button>
              <button [class.active]="mode() === 'json'" (click)="basculerMode('json')">JSON (avancé)</button>
            </div>
            <span class="spacer"></span>
            @if (v.statut === 'brouillon' && pilote()) {
              @if (modifie()) { <span class="badge warn">modifications non enregistrées</span> }
              <button (click)="enregistrer(v)" [disabled]="!modifie()">Enregistrer le brouillon</button>
              <button class="primary" [disabled]="!auth.peut('questionnaires.publier') || !campagne().geree" (click)="publier(v)" [title]="auth.peut('questionnaires.publier') ? '' : 'Réservé au responsable des campagnes'">Publier</button>
            }
            @if (v.statut === 'publie' && auth.peut('questionnaires.publier') && campagne().geree) { <button class="danger" (click)="archiver(v)">Archiver</button> }
          </div>
          <div class="cote">
            <div class="gauche">
              @if (mode() === 'visuel') {
                @if (brouillonCourant(); as d) {
                  <app-editeur-questionnaire [definition]="d" (definitionChange)="majDefinition($event)" [variables]="variables()"
                    [lectureSeule]="v.statut !== 'brouillon' || !pilote()" (erreur)="erreur.set($event)" />
                }
              } @else if (mode() === 'regles') {
                @if (brouillonCourant(); as d) {
                  <app-editeur-regles [definition]="d" (definitionChange)="majDefinition($event)" [campagneId]="campagne().id"
                    [lectureSeule]="v.statut !== 'brouillon' || !pilote()" [droit]="auth.peut('questionnaires.regles_coherence')" />
                }
              } @else {
                <textarea class="mono json" [ngModel]="json" (ngModelChange)="majJson($event)" [readonly]="v.statut !== 'brouillon' || !pilote()"></textarea>
                @if (jsonErreur()) { <div class="alert danger">{{ jsonErreur() }}</div> }
              }
            </div>
            <div class="droite">
              <div class="row"><h3 style="margin:0">Prévisualisation</h3><span class="spacer"></span><button class="ghost" (click)="reponsesApercu.set({})">Réinitialiser</button></div>
              <p class="sub">Telle que l'agent la verra, avec une entrée fictive.</p>
              @if (brouillonCourant(); as d) {
                <div class="apercu"><app-questionnaire [definition]="d" [donnees]="fictive" [reponses]="reponsesApercu()" (changement)="majApercu($event)"
                  [incoherences]="incoherencesApercu()" [justifications]="justificationsApercu()"
                  (justifier)="justifierApercu($event)" /></div>
              }
            </div>
          </div>
        }
      </div>
    }
  `,
  styles: `
    .form { margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--border); }
    .barre { margin: 8px 0 12px; }
    .tabs.mini { margin: 0; border: none; }
    .cote { display: grid; grid-template-columns: minmax(0, 3fr) minmax(320px, 2fr); gap: 16px; align-items: start; }
    .droite { position: sticky; top: 12px; }
    .apercu { border: 1px solid var(--border); border-radius: 6px; padding: 12px; max-height: calc(100vh - 140px); overflow: auto; }
    .json { width: 100%; min-height: 600px; font-size: 12px; }
    @media (max-width: 1200px) { .cote { grid-template-columns: 1fr; } .droite { position: static; } }
  `,
})
export class Questionnaires {
  auth = inject(Auth);
  private http = inject(HttpClient);
  campagne = input.required<any>();
  questionnaires = signal<any[]>([]);
  campagnes = signal<any[]>([]);
  choisi = signal<any>(null);
  version = signal<any>(null);
  brouillonCourant = signal<Definition | null>(null);
  reponsesApercu = signal<Reponses>({});
  mode = signal<'visuel' | 'regles' | 'json'>('visuel');
  justificationsApercu = signal<Record<string, string>>({});
  /** L'aperçu applique les règles comme le poste agent, pour les essayer avant publication. */
  incoherencesApercu = computed(() => {
    const d = this.brouillonCourant();
    return d ? violations(d, this.reponsesApercu()) : [];
  });
  modifie = signal(false);
  formulaire = signal<'nouveau' | 'copie' | null>(null);
  message = signal('');
  erreur = signal('');
  jsonErreur = signal('');
  json = '';
  nom = '';
  base = '';
  cibleId: number | null = null;
  fictive = { service: '7400', site: 'CM', motif: 'Réclamation facture', date_ticket: '24/10/2026', canal: 'WhatsApp',
    groupe: 'BACKOFFICE_CM', agent: 'Aminata' };

  pilote = computed(() => this.auth.peut('questionnaires.modifier') && this.campagne()?.geree !== false);

  constructor() {
    this.http.get<any[]>('/api/campagnes').subscribe((c) => this.campagnes.set(c));
    effect(() => {
      this.campagne();
      this.charger();
    });
  }

  /** Bases de la campagne cible, d'après son modèle (le SVI en a trois ; la plupart des modèles aucune). */
  basesCible(): string[] {
    const c = this.formulaire() === 'copie' ? this.campagnes().find((x) => x.id === this.cibleId) : this.campagne();
    const bases = c?.capacites?.bases ?? [];
    if (bases.length && !bases.includes(this.base)) this.base = bases[bases.length - 1];
    return bases;
  }
  variables = computed(() => [...(this.campagne()?.capacites?.variables ?? []), 'agent']);
  statut(s: string) {
    return STATUTS[s] ?? [s, ''];
  }
  aUnBrouillon(q: any) {
    return q.versions.some((v: any) => v.statut === 'brouillon');
  }
  private ok(m: string) {
    this.erreur.set('');
    this.message.set(m);
    setTimeout(() => this.message.set(''), 4000);
  }
  private ko(e: unknown) {
    this.message.set('');
    this.erreur.set(messageErreur(e));
  }

  charger(qid?: number, vid?: number) {
    this.http.get<any[]>(`/api/campagnes/${this.campagne().id}/questionnaires`).subscribe((qs) => {
      this.questionnaires.set(qs);
      const q = qs.find((x) => x.id === (qid ?? this.choisi()?.id)) ?? qs[0];
      if (q) this.choisir(q, vid);
      else {
        this.choisi.set(null);
        this.version.set(null);
      }
    });
  }

  choisir(q: any, vid?: number) {
    if (this.modifie() && !confirm('Des modifications ne sont pas enregistrées. Les abandonner ?')) return;
    this.choisi.set(q);
    const v = q.versions.find((x: any) => x.id === vid) ?? q.versions.find((x: any) => x.statut === 'brouillon')
      ?? q.versions.find((x: any) => x.statut === 'publie') ?? q.versions[0];
    this.choisirVersion(v, true);
  }

  choisirVersion(v: any, force = false) {
    if (!force && this.modifie() && !confirm('Des modifications ne sont pas enregistrées. Les abandonner ?')) return;
    this.version.set(v);
    this.brouillonCourant.set(structuredClone(v.definition));
    this.json = JSON.stringify(v.definition, null, 2);
    this.jsonErreur.set('');
    this.modifie.set(false);
    this.reponsesApercu.set({});
    this.justificationsApercu.set({});
  }

  majDefinition(d: Definition) {
    this.brouillonCourant.set(d);
    this.modifie.set(true);
  }
  majJson(t: string) {
    this.json = t;
    try {
      this.brouillonCourant.set(JSON.parse(t));
      this.jsonErreur.set('');
      this.modifie.set(true);
    } catch (e: any) {
      this.jsonErreur.set('JSON invalide : ' + e.message);
    }
  }
  basculerMode(m: 'visuel' | 'regles' | 'json') {
    if (m !== 'json' && this.jsonErreur()) return;
    if (m === 'json') this.json = JSON.stringify(this.brouillonCourant(), null, 2);
    this.mode.set(m);
  }
  justifierApercu(ev: { regle: string; texte: string }) {
    this.justificationsApercu.update((j) => ({ ...j, [ev.regle]: ev.texte }));
  }
  majApercu(ev: Changement) {
    this.reponsesApercu.update((r) => ({ ...r, [ev.code]: { valeur: ev.valeur, commentaire: ev.commentaire, precision: ev.precision,
      commentaires_choix: ev.commentaires_choix ?? {} } }));
  }

  private base_url() {
    return `/api/campagnes/${this.campagne().id}/questionnaires`;
  }

  async enregistrer(v: any): Promise<boolean> {
    try {
      await firstValueFrom(this.http.put(`${this.base_url()}/versions/${v.id}`, { definition: this.brouillonCourant() }));
      this.modifie.set(false);
      this.ok('Brouillon enregistré.');
      this.charger(this.choisi().id, v.id);
      return true;
    } catch (e) {
      this.ko(e);
      return false;
    }
  }
  async publier(v: any) {
    if (!confirm(`Publier la version ${v.numero} ?\nElle ne sera plus modifiable et sera utilisée par les prochains lancements validés.`)) return;
    if (this.modifie() && !(await this.enregistrer(v))) return;
    try {
      await firstValueFrom(this.http.post(`${this.base_url()}/versions/${v.id}/publier`, {}));
      this.ok(`Version ${v.numero} publiée. La version précédente est archivée.`);
      this.charger(this.choisi().id, v.id);
    } catch (e) { this.ko(e); }
  }
  async archiver(v: any) {
    if (!confirm(`Archiver la version ${v.numero} ? La campagne n'aura plus de questionnaire publié${this.choisi().base ? ' pour cette base' : ''} tant qu'une autre version ne l'est pas.`)) return;
    try {
      await firstValueFrom(this.http.post(`${this.base_url()}/versions/${v.id}/archiver`, {}));
      this.charger(this.choisi().id, v.id);
    } catch (e) { this.ko(e); }
  }
  async nouveauBrouillon(q: any) {
    try {
      const v = await firstValueFrom(this.http.post<any>(`${this.base_url()}/${q.id}/brouillon`, {}));
      this.charger(q.id, v.id);
    } catch (e) { this.ko(e); }
  }
  async creer() {
    try {
      const r = await firstValueFrom(this.http.post<any>(this.base_url(), { nom: this.nom, base: this.basesCible().length ? this.base : null }));
      this.formulaire.set(null);
      this.nom = '';
      this.ok('Questionnaire créé en brouillon.');
      this.charger(r.id);
    } catch (e) { this.ko(e); }
  }
  async dupliquer() {
    try {
      const r = await firstValueFrom(this.http.post<any>(`${this.base_url()}/${this.choisi().id}/dupliquer`,
        { campagne_id: this.cibleId, nom: this.nom, base: this.basesCible().length ? this.base : null }));
      this.formulaire.set(null);
      this.ok(`Copie créée en brouillon dans la campagne ${this.campagnes().find((c) => c.id === r.campagne_id)?.nom}.`);
      this.nom = '';
      if (r.campagne_id === this.campagne().id) this.charger(r.id);
    } catch (e) { this.ko(e); }
  }

  ngOnInit() {
    this.cibleId = this.campagne().id;
  }
}
