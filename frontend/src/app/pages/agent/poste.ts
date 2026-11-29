import { DatePipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, DestroyRef, HostListener, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { messageErreur } from '../../core/auth';
import { Reponses, manquantes, violations } from '../../shared/moteur';
import { Changement, QuestionnaireView } from '../../shared/questionnaire-view';

interface Issue { code: string; libelle: string; touche: string; classe?: string }

const ISSUES: Issue[] = [
  { code: 'sonde', libelle: 'Sondé', touche: '1', classe: 'primary' },
  { code: 'a_rappeler', libelle: 'À rappeler', touche: '2' },
  { code: 'pas_de_reponse', libelle: 'Pas de réponse', touche: '3' },
  { code: 'occupe', libelle: 'Occupé', touche: '4' },
  { code: 'messagerie', libelle: 'Messagerie', touche: '5' },
  { code: 'refus', libelle: 'Refus', touche: '6', classe: 'danger' },
  { code: 'faux_numero', libelle: 'Faux numéro', touche: '7', classe: 'danger' },
  { code: 'hors_cible', libelle: 'Hors cible', touche: '8' },
];

const STATUTS = [['disponible', 'Disponible'], ['pause', 'En pause'], ['formation', 'En formation']];
const CLE_LOCALE = 'sondoo.reponses.';

@Component({
  selector: 'app-poste',
  imports: [DatePipe, FormsModule, QuestionnaireView],
  template: `
    <div class="poste">
      <header class="barre">
        <strong>Poste agent</strong>
        <select [ngModel]="statut()" (ngModelChange)="changerStatut($event)" [disabled]="statut() === 'en_appel'">
          @if (statut() === 'en_appel') { <option value="en_appel">En appel</option> }
          @if (statut() === 'hors_ligne') { <option value="hors_ligne">Hors ligne</option> }
          @for (s of statuts; track s[0]) { <option [value]="s[0]">{{ s[1] }}</option> }
        </select>
        <span class="sub">depuis {{ depuis() | date: 'HH:mm' }}</span>
        <span class="spacer"></span>
        <span class="compteur">Sondés aujourd'hui : <strong>{{ compteur()?.sondes ?? 0 }}</strong>@if (compteur()?.objectif) { / {{ compteur()?.objectif }} }</span>
        <span class="compteur">Tentatives : {{ compteur()?.tentatives ?? 0 }}</span>
        <button (click)="ouvrirPortefeuille()">Mon portefeuille ({{ portefeuille().length }})</button>
        <button (click)="rappelsOuverts.set(!rappelsOuverts())">Mes rappels ({{ rappels().length }})
          @if (rappelImminent()) { <span class="badge warn">bientôt</span> }</button>
      </header>

      @if (rappelImminent(); as r) {
        <div class="alert warn bandeau">Rappel à {{ r.rappel_a | date: 'HH:mm' }} : {{ r.motif ?? r.ligne }} @if (r.note) { — {{ r.note }} }. Il vous sera servi en priorité par « Suivant ».</div>
      }
      @if (rappelsOuverts()) {
        <div class="card rappels">
          <h3>Mes rappels</h3>
          @for (r of rappels(); track r.id) {
            <div class="row"><strong>{{ r.rappel_a | date: 'dd/MM HH:mm' }}</strong><span>{{ r.ligne }}</span><span class="sub">{{ r.note }}</span></div>
          } @empty { <p class="sub">Aucun rappel programmé.</p> }
        </div>
      }
      @if (portefeuilleOuvert()) {
        <div class="card rappels">
          <h3>Mon portefeuille</h3>
          <p class="sub">Entrées que votre superviseur vous a attribuées : traitez-les dans l'ordre de votre choix.</p>
          <table>
            @for (p of portefeuille(); track p.id) {
              <tr><td>{{ p.ligne }}</td><td>{{ p.service }}</td><td>{{ p.motif }}</td><td>{{ p.date_ticket }}</td><td class="n">{{ p.nb_tentatives }} tent.</td>
                <td>@if (p.appelable) { <button [disabled]="!!entree()" (click)="prendre(p.id)">Traiter</button> } @else { <span class="sub">à partir de {{ p.prochaine_tentative_a | date: 'dd/MM HH:mm' }}</span> }</td></tr>
            } @empty { <tr><td class="empty">Aucune entrée attribuée.</td></tr> }
          </table>
        </div>
      }
      @if (erreur()) { <div class="alert danger bandeau">{{ erreur() }}</div> }
      @if (info()) { <div class="alert ok bandeau">{{ info() }}</div> }

      @if (!entree()) {
        <div class="vide">
          <button class="primary suivant" (click)="suivant()" [disabled]="chargement()">Suivant <kbd>Alt+N</kbd></button>
          @if (fileVide()) { <p class="sub">Aucune entrée à appeler pour le moment (heures d'appel, délais entre tentatives ou lancements en pause).</p> }
        </div>
      } @else {
        @let e = entree()!;
        <div class="zones">
          <aside class="card fiche">
            <div class="sub">{{ e.campagne }} · {{ e.ligne }}</div>
            <div class="numero mono">{{ e.numero_affiche }}</div>
            <div class="row">
              <button (click)="copier(e.numero)">{{ copie() ? 'Copié' : 'Copier' }}</button>
              <button class="primary" [disabled]="!!e.tentative_ouverte" (click)="jAppelle()">J'appelle <kbd>Alt+A</kbd></button>
            </div>
            @if (e.tentative_ouverte) { <div class="alert info" style="margin-top:10px">Appel en cours depuis {{ e.tentative_ouverte.debut | date: 'HH:mm:ss' }}</div> }
            <dl>
              <dt>Service</dt><dd>{{ e.donnees.service ?? '—' }}</dd>
              <dt>Site</dt><dd>{{ e.donnees.site ?? '—' }}</dd>
              <dt>Groupe</dt><dd>{{ e.donnees.groupe ?? '—' }}</dd>
              <dt>Motif</dt><dd>{{ e.donnees.motif ?? '—' }}</dd>
              <dt>Date du ticket</dt><dd>{{ e.donnees.date_ticket ?? '—' }}</dd>
              <dt>N° du case</dt><dd>{{ e.donnees.numero_case ?? '—' }}</dd>
              <dt>Tentatives</dt><dd>{{ e.nb_tentatives }} / {{ e.max_tentatives }}</dd>
            </dl>
            @if (e.rappel_note) { <div class="alert warn">Note de rappel : {{ e.rappel_note }}</div> }
            @if (e.historique.length) {
              <h3>Tentatives précédentes</h3>
              @for (t of e.historique; track $index) { <div class="sub">{{ t.debut | date: 'dd/MM HH:mm' }} · {{ libelleIssue(t.issue) }} @if (t.note) { — {{ t.note }} }</div> }
            }
            <div class="contexte">
              <label class="field">Région du client
                <select [ngModel]="e.contexte.region" (ngModelChange)="majContexte('region', $event)"><option value=""></option>@for (r of regions(); track r) { <option>{{ r }}</option> }</select></label>
              <label class="field">Langue parlée
                <select [ngModel]="e.contexte.langue" (ngModelChange)="majContexte('langue', $event)"><option value=""></option>@for (l of langues(); track l) { <option>{{ l }}</option> }</select></label>
            </div>
            <div class="row">
              @if (!e.tentative_ouverte) { <button class="ghost" (click)="liberer()">Rendre à la file</button> }
              <button class="ghost" (click)="formSignalement.set(!formSignalement())">Signaler au superviseur</button>
            </div>
            @if (formSignalement()) {
              <div class="signal">
                <select [(ngModel)]="motifSignalement">
                  <option value="client_mecontent">Client mécontent</option><option value="donnees_erronees">Données du ticket erronées</option><option value="autre">Autre</option>
                </select>
                <textarea rows="2" placeholder="Précisions" [(ngModel)]="commentaireSignalement"></textarea>
                <button class="primary" (click)="signaler()">Envoyer</button>
              </div>
            }
          </aside>

          <section class="card questionnaire">
            @if (e.questionnaire) {
              <app-questionnaire [definition]="e.questionnaire" [donnees]="donneesQuestionnaire()" [reponses]="reponses()"
                [manque]="manqueAffiche()" [lectureSeule]="!e.tentative_ouverte" [consentement]="consentement()"
                [incoherences]="incoherences()" [justifications]="justifications()"
                (justifier)="justifier($event)" (changement)="repondre($event)" (consentir)="consentir($event)" />
            }
            <div class="sauvegarde sub">{{ etatSauvegarde() }}</div>
          </section>
        </div>

        <footer class="issues card">
          @if (formRappel()) {
            <div class="row">
              <strong>Rappel</strong>
              <input type="datetime-local" [(ngModel)]="rappelA" />
              <input placeholder="Note (créneau donné par le client…)" [(ngModel)]="rappelNote" style="flex:1" />
              <label class="row"><input type="checkbox" [(ngModel)]="rappelParMoi" /> rappel par moi</label>
              <button class="primary" [disabled]="!rappelA" (click)="envoyerIssue('a_rappeler')">Programmer</button>
              <button (click)="formRappel.set(false)">Annuler</button>
            </div>
          } @else {
            <div class="row">
              @for (i of issues; track i.code) {
                <button [class]="i.classe ?? ''" [disabled]="!e.tentative_ouverte || envoi() || (i.code === 'sonde' && sondeBloque())"
                        (click)="cliquerIssue(i.code)">{{ i.libelle }} <kbd>Alt+{{ i.touche }}</kbd></button>
              }
            </div>
            @if (!e.tentative_ouverte) { <div class="sub">Cliquez sur « J'appelle » au moment de composer le numéro : cela active les issues.</div> }
            @else if (manquantesActuelles().length) { <div class="sub">« Sondé » sera possible quand les questions obligatoires auront une réponse ({{ manquantesActuelles().join(', ') }}).</div> }
            @else if (bloquantes().length) { <div class="sub alerte">« Sondé » est impossible tant que des règles de cohérence ne sont pas respectées ({{ bloquantes().join(', ') }}) : corrigez ou complétez les réponses concernées.</div> }
            @else if (aJustifier().length) { <div class="sub alerte">Justifiez les réponses à vérifier ({{ aJustifier().join(', ') }}) : le sondage partira en relecture.</div> }
          }
        </footer>
      }
    </div>
  `,
  styles: `
    .poste { padding: 12px 16px; display: flex; flex-direction: column; gap: 10px; min-height: 100vh; }
    .barre { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; background: #000; color: #fff; padding: 10px 16px; }
    .barre button { border-color: #fff; background: #000; color: #fff; }
    .barre button:hover:not(:disabled) { background: var(--orange); border-color: var(--orange); color: #000; }
    .barre .sub { color: #ccc; }
    .barre strong { color: var(--orange); }
    .compteur { font-size: 13px; }
    .bandeau { margin: 0; }
    .rappels { margin: 0; }
    .vide { display: grid; place-items: center; padding: 80px 0; gap: 12px; text-align: center; }
    .suivant { font-size: 20px; padding: 18px 48px; }
    .zones { display: grid; grid-template-columns: 330px 1fr; gap: 12px; flex: 1; min-height: 0; }
    .zones .card { margin: 0; }
    .fiche dl { display: grid; grid-template-columns: 110px 1fr; gap: 4px 8px; margin: 14px 0; font-size: 13px; }
    .fiche dt { color: var(--muted); }
    .fiche dd { margin: 0; }
    .numero { font-size: 38px; font-weight: 700; letter-spacing: .04em; margin: 8px 0 12px; padding-left: 12px; border-left: 6px solid var(--orange); }
    .contexte { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin: 12px 0; }
    .questionnaire { overflow-y: auto; max-height: calc(100vh - 220px); }
    .sauvegarde { text-align: right; margin-top: 8px; }
    .alerte { color: var(--danger); }
    .issues { margin: 0; position: sticky; bottom: 0; }
    .signal { display: flex; flex-direction: column; gap: 6px; margin-top: 8px; }
    @media (max-width: 1100px) { .zones { grid-template-columns: 1fr; } }
  `,
})
export class Poste {
  private http = inject(HttpClient);
  issues = ISSUES;
  statuts = STATUTS;
  entree = signal<any>(null);
  reponses = signal<Reponses>({});
  consentement = signal<boolean | null>(null);
  rappels = signal<any[]>([]);
  compteur = signal<any>(null);
  statut = signal('hors_ligne');
  depuis = signal<string | null>(null);
  regions = signal<string[]>([]);
  langues = signal<string[]>([]);
  erreur = signal('');
  info = signal('');
  chargement = signal(false);
  envoi = signal(false);
  fileVide = signal(false);
  copie = signal(false);
  formRappel = signal(false);
  rappelsOuverts = signal(false);
  portefeuille = signal<any[]>([]);
  portefeuilleOuvert = signal(false);
  formSignalement = signal(false);
  motifSignalement = 'client_mecontent';
  commentaireSignalement = '';
  etatSauvegarde = signal('');
  tentativeSondeEchouee = signal(false);
  maintenant = signal(Date.now());
  rappelA = '';
  rappelNote = '';
  rappelParMoi = true;
  private minuteurSauvegarde?: ReturnType<typeof setTimeout>;
  private enAttente = false;

  manquantesActuelles = computed(() => {
    const e = this.entree();
    return e?.questionnaire && this.consentement() !== false ? manquantes(e.questionnaire, this.reponses()) : [];
  });
  justifications = signal<Record<string, string>>({});
  /** Pendant la saisie : règles dont toutes les questions ont une réponse. */
  private incoherencesSaisie = computed(() => {
    const e = this.entree();
    return e?.questionnaire && this.consentement() !== false ? violations(e.questionnaire, this.reponses()) : [];
  });
  /** Pour « Sondé » (comme le serveur) : une question de « alors » laissée vide ne contourne pas la règle. */
  incoherencesFinales = computed(() => {
    const e = this.entree();
    return e?.questionnaire && this.consentement() !== false ? violations(e.questionnaire, this.reponses(), true) : [];
  });
  incoherences = computed(() => (this.tentativeSondeEchouee() ? this.incoherencesFinales() : this.incoherencesSaisie()));
  bloquantes = computed(() => this.incoherencesFinales().filter((v) => v.niveau === 'bloquante').map((v) => v.code));
  /** Le serveur exige au moins 5 caractères de justification. */
  aJustifier = computed(() => this.incoherencesFinales()
    .filter((v) => v.niveau === 'avertissement' && (this.justifications()[v.code] ?? '').trim().length < 5).map((v) => v.code));
  sondeBloque = computed(() => this.manquantesActuelles().length > 0 || this.bloquantes().length > 0 || this.aJustifier().length > 0);
  manqueAffiche = computed(() => (this.tentativeSondeEchouee() ? this.manquantesActuelles() : []));
  donneesQuestionnaire = computed(() => ({ ...(this.entree()?.donnees ?? {}), agent: this.entree()?.agent?.nom }));
  /** D-07 : rappel visuel 5 minutes avant l'échéance, calculé dans le navigateur. */
  rappelImminent = computed(() => {
    const now = this.maintenant();
    return this.rappels().find((r) => {
      const t = new Date(r.rappel_a).getTime();
      return t - now <= 5 * 60_000 && t - now > -30 * 60_000;
    });
  });

  constructor() {
    this.http.get<any>('/api/agent/contexte').subscribe((c) => {
      this.regions.set(c.regions);
      this.langues.set(c.langues);
      this.statut.set(c.statut);
      this.depuis.set(c.statut_depuis);
    });
    this.http.get<any>('/api/agent/courante').subscribe((e) => e && this.afficher(e));
    this.rafraichirCompteurs();
    const t1 = setInterval(() => this.maintenant.set(Date.now()), 15_000);
    const t2 = setInterval(() => this.rafraichirCompteurs(), 60_000);
    const t3 = setInterval(() => this.enAttente && this.sauvegarder(), 10_000);
    window.addEventListener('online', this.surReconnexion);
    inject(DestroyRef).onDestroy(() => {
      clearInterval(t1);
      clearInterval(t2);
      clearInterval(t3);
      window.removeEventListener('online', this.surReconnexion);
    });
  }

  private surReconnexion = () => this.enAttente && this.sauvegarder();

  libelleIssue(c: string) {
    return ISSUES.find((i) => i.code === c)?.libelle ?? c ?? 'sans issue';
  }

  rafraichirCompteurs() {
    this.http.get<any>('/api/agent/compteur').subscribe((c) => {
      this.compteur.set(c);
      this.statut.set(c.statut);
      this.depuis.set(c.statut_depuis);
    });
    this.http.get<any[]>('/api/agent/rappels').subscribe((r) => this.rappels.set(r));
    this.http.get<any[]>('/api/agent/portefeuille').subscribe((p) => this.portefeuille.set(p));
  }

  ouvrirPortefeuille() {
    this.portefeuilleOuvert.set(!this.portefeuilleOuvert());
    this.http.get<any[]>('/api/agent/portefeuille').subscribe((p) => this.portefeuille.set(p));
  }

  async prendre(id: number) {
    try {
      this.afficher(await firstValueFrom(this.http.post<any>(`/api/agent/entrees/${id}/prendre`, {})));
      this.portefeuilleOuvert.set(false);
    } catch (err) {
      this.erreur.set(messageErreur(err));
    }
  }

  async signaler() {
    try {
      await firstValueFrom(this.http.post(`/api/agent/entrees/${this.entree().id}/signaler`,
        { motif: this.motifSignalement, commentaire: this.commentaireSignalement || null }));
      this.formSignalement.set(false);
      this.commentaireSignalement = '';
      this.info.set('Signalement envoyé au superviseur.');
      setTimeout(() => this.info.set(''), 3000);
    } catch (err) {
      this.erreur.set(messageErreur(err));
    }
  }

  private afficher(e: any) {
    // ENF-05 : des réponses gardées localement (coupure réseau) priment sur celles du serveur
    let locales: Reponses = {};
    try {
      locales = JSON.parse(localStorage.getItem(CLE_LOCALE + e.id) ?? '{}');
    } catch { /* stockage indisponible */ }
    this.reponses.set({ ...(e.reponses ?? {}), ...locales });
    this.enAttente = Object.keys(locales).length > 0;
    this.consentement.set(Object.keys(e.reponses ?? {}).length ? true : null);
    this.tentativeSondeEchouee.set(false);
    this.justifications.set({});
    this.formRappel.set(false);
    this.formSignalement.set(false);
    this.entree.set(e);
    this.etatSauvegarde.set(e.derniere_question ? `Reprise à la question ${e.derniere_question}` : '');
    if (e.derniere_question) setTimeout(() => document.getElementById('q-' + e.derniere_question)?.scrollIntoView({ block: 'center' }), 50);
  }

  async suivant() {
    this.erreur.set('');
    this.info.set('');
    this.chargement.set(true);
    try {
      const e = await firstValueFrom(this.http.post<any>('/api/agent/suivant', {}));
      this.fileVide.set(!e);
      if (e) this.afficher(e);
      this.rafraichirCompteurs();
    } catch (err) {
      this.erreur.set(messageErreur(err));
    } finally {
      this.chargement.set(false);
    }
  }

  async jAppelle() {
    try {
      const e = await firstValueFrom(this.http.post<any>(`/api/agent/entrees/${this.entree().id}/j-appelle`, {}));
      this.entree.set({ ...e, contexte: this.entree().contexte });
      this.statut.set('en_appel');
    } catch (err) {
      this.erreur.set(messageErreur(err));
    }
  }

  async copier(n: string) {
    try {
      await navigator.clipboard.writeText(n);
      this.copie.set(true);
      setTimeout(() => this.copie.set(false), 1500);
    } catch {
      this.erreur.set('Copie impossible : sélectionnez le numéro à la main.');
    }
  }

  repondre(ev: Changement) {
    this.reponses.update((r) => ({ ...r, [ev.code]: { valeur: ev.valeur, commentaire: ev.commentaire, precision: ev.precision,
      commentaires_choix: ev.commentaires_choix ?? {} } }));
    this.derniere = ev.code;
    this.planifierSauvegarde();
  }

  justifier(ev: { regle: string; texte: string }) {
    this.justifications.update((j) => ({ ...j, [ev.regle]: ev.texte }));
  }

  majContexte(cle: string, valeur: string) {
    this.entree.update((e) => ({ ...e, contexte: { ...e.contexte, [cle]: valeur } }));
    this.planifierSauvegarde();
  }

  private derniere: string | null = null;

  private planifierSauvegarde() {
    const id = this.entree().id;
    try {
      localStorage.setItem(CLE_LOCALE + id, JSON.stringify(this.reponses()));
    } catch { /* navigation privée */ }
    this.enAttente = true;
    this.etatSauvegarde.set('Modifications non enregistrées…');
    clearTimeout(this.minuteurSauvegarde);
    this.minuteurSauvegarde = setTimeout(() => this.sauvegarder(), 800);
  }

  async sauvegarder(): Promise<boolean> {
    const e = this.entree();
    if (!e) return true;
    clearTimeout(this.minuteurSauvegarde);
    try {
      await firstValueFrom(this.http.put(`/api/agent/entrees/${e.id}/reponses`,
        { reponses: this.reponses(), derniere_question: this.derniere, contexte: e.contexte }));
      this.enAttente = false;
      try { localStorage.removeItem(CLE_LOCALE + e.id); } catch { /* */ }
      this.etatSauvegarde.set(`Enregistré à ${new Date().toLocaleTimeString('fr-FR')}`);
      return true;
    } catch (err: any) {
      if (err?.status === 409) {
        this.erreur.set(messageErreur(err));
        return false;
      }
      this.etatSauvegarde.set('Hors connexion : réponses gardées sur ce poste, renvoi automatique.');
      return false;
    }
  }

  consentir(oui: boolean) {
    if (oui) {
      this.consentement.set(true);
      return;
    }
    this.cliquerIssue('refus');
  }

  cliquerIssue(code: string) {
    const e = this.entree();
    if (!e?.tentative_ouverte || this.envoi()) return;
    if (code === 'sonde' && this.sondeBloque()) {
      this.tentativeSondeEchouee.set(true);
      return;
    }
    if (code === 'a_rappeler') {
      const d = new Date(Date.now() + 3600_000);
      d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
      this.rappelA = d.toISOString().slice(0, 16);
      this.rappelNote = '';
      this.formRappel.set(true);
      return;
    }
    if (code === 'faux_numero' && !confirm(`Confirmez-vous avoir composé le ${e.numero_affiche} ?\nLe numéro sera proposé pour la liste PERMANENT.`)) return;
    if (code === 'refus' && !confirm('Le client refuse d\'être sondé ?\nSon numéro passera en PERMANENT : il ne sera plus jamais appelé, quelle que soit la campagne.')) return;
    this.envoyerIssue(code);
  }

  async envoyerIssue(code: string) {
    const e = this.entree();
    this.envoi.set(true);
    this.erreur.set('');
    try {
      if (this.enAttente && !(await this.sauvegarder())) throw new Error('Les réponses ne sont pas encore enregistrées : réessayez dans un instant.');
      const corps: any = { issue: code };
      if (code === 'sonde') {
        const actives = new Set(this.incoherencesFinales().map((v) => v.code));
        corps.justifications = Object.fromEntries(Object.entries(this.justifications()).filter(([k]) => actives.has(k)));
      }
      if (code === 'a_rappeler') {
        corps.rappel_a = this.rappelA;
        corps.note = this.rappelNote || null;
        corps.rappel_par_moi = this.rappelParMoi;
      }
      await firstValueFrom(this.http.post(`/api/agent/entrees/${e.id}/issue`, corps));
      try { localStorage.removeItem(CLE_LOCALE + e.id); } catch { /* */ }
      this.info.set(`Issue enregistrée : ${this.libelleIssue(code)}.`);
      setTimeout(() => this.info.set(''), 3000);
      this.entree.set(null);
      this.statut.set('disponible');
      this.rafraichirCompteurs();
    } catch (err: any) {
      this.erreur.set(err instanceof Error ? err.message : messageErreur(err));
    } finally {
      this.envoi.set(false);
    }
  }

  async liberer() {
    await firstValueFrom(this.http.post(`/api/agent/entrees/${this.entree().id}/liberer`, {}));
    this.entree.set(null);
  }

  async changerStatut(s: string) {
    try {
      const r = await firstValueFrom(this.http.post<any>('/api/agent/statut', { statut: s }));
      this.statut.set(r.statut);
      this.depuis.set(r.statut_depuis);
    } catch (err) {
      this.erreur.set(messageErreur(err));
    }
  }

  /** D-08 : raccourcis clavier (Alt pour ne pas gêner la saisie). */
  @HostListener('window:keydown', ['$event'])
  raccourci(ev: KeyboardEvent) {
    if (!ev.altKey) return;
    const k = ev.key.toLowerCase();
    if (k === 'n' && !this.entree()) this.suivant();
    else if (k === 'a' && this.entree() && !this.entree().tentative_ouverte) this.jAppelle();
    else {
      const i = ISSUES.find((x) => x.touche === k);
      if (i) this.cliquerIssue(i.code);
      else return;
    }
    ev.preventDefault();
  }
}
