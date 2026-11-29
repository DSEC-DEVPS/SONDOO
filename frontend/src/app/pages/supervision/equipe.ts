import { DatePipe, DecimalPipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, DestroyRef, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';
import { Auth, messageErreur } from '../../core/auth';
import { FicheEntree, LIBELLES_ISSUES } from '../../shared/fiche-entree';

const STATUTS: Record<string, [string, string]> = {
  disponible: ['Disponible', 'ok'], en_appel: ['En appel', 'info'], pause: ['En pause', 'warn'],
  formation: ['En formation', ''], hors_ligne: ['Hors ligne', ''],
};
const MOTIFS_SIGNALEMENT: Record<string, string> = {
  client_mecontent: 'Client mécontent', donnees_erronees: 'Données du ticket erronées', autre: 'Autre',
};
type Onglet = 'equipe' | 'relectures' | 'contre_appels' | 'signalements' | 'portefeuilles';

@Component({
  selector: 'app-equipe',
  imports: [DatePipe, DecimalPipe, FormsModule, RouterLink, FicheEntree],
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
        <button [class.active]="onglet() === 'relectures'" (click)="choisir('relectures')">Relectures @if (compteurs().a_controler) { <span class="badge warn">{{ compteurs().a_controler }}</span> }</button>
        <button [class.active]="onglet() === 'contre_appels'" (click)="choisir('contre_appels')">Contre-appels</button>
        <button [class.active]="onglet() === 'signalements'" (click)="choisir('signalements')">Signalements @if (compteurs().signalements) { <span class="badge danger">{{ compteurs().signalements }}</span> }</button>
        <button [class.active]="onglet() === 'portefeuilles'" (click)="choisir('portefeuilles')">Portefeuilles</button>
      </div>

      @if (entree(); as id) { <app-fiche-entree [entreeId]="id" (fermer)="entree.set(null)" (modifiee)="chargerOnglet()" /> }

      @switch (onglet()) {
        @case ('equipe') {
          <div class="card">
            <h2>Lancements ouverts</h2>
            <table>
              <tr><th>Lancement</th><th>Date de référence</th><th class="n">Priorité</th><th>État</th><th>Date limite</th></tr>
              @for (l of lancements(); track l.id) {
                <tr><td><a [routerLink]="['/lancements', l.id]">#{{ l.id }} {{ l.campagne }}</a></td><td>{{ l.date_reference | date: 'dd/MM/yyyy' }}</td>
                  <td class="n">{{ l.priorite }}</td><td>@if (l.en_pause) { <span class="badge warn">En pause</span> } @else { <span class="badge ok">Actif</span> }</td>
                  <td>{{ l.date_limite | date: 'dd/MM HH:mm' }}</td></tr>
              } @empty { <tr><td colspan="5" class="empty">Aucun lancement ouvert.</td></tr> }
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

        @case ('relectures') {
          <div class="card">
            <div class="row"><h2 style="margin:0">Questionnaires à relire</h2><span class="spacer"></span>
              <select [(ngModel)]="filtreRelecture" (ngModelChange)="chargerOnglet()">
                <option value="a_controler">À contrôler</option><option value="a_verifier">À vérifier</option>
                <option value="conforme,corrige">Contrôlés</option><option value="tous">Tous</option></select></div>
            <p class="sub">5 % des questionnaires de chaque agent, tirés au hasard, et tous les questionnaires anormalement courts.</p>
            <table>
              <tr><th>Entrée</th><th>Agent</th><th>Ligne</th><th>Raison</th><th class="n">Durée déclarée</th><th>Statut</th><th>Date</th></tr>
              @for (c of controles(); track c.id) {
                <tr class="clic" (click)="entree.set(c.entree_id)"><td>#{{ c.entree_id }}</td><td>{{ c.agent }}</td><td>{{ c.ligne }}</td>
                  <td>@if (c.raison === 'questionnaire_court') { <span class="badge danger">court</span> } @else { {{ raison(c.raison) }} }</td>
                  <td class="n">{{ c.duree_s != null ? duree(c.duree_s) : '—' }}</td><td>{{ c.statut }}</td><td>{{ c.cree_le | date: 'dd/MM HH:mm' }}</td></tr>
              } @empty { <tr><td colspan="7" class="empty">Rien à relire.</td></tr> }
            </table>
          </div>
        }

        @case ('contre_appels') {
          <div class="card">
            <h2>Contre-appels de contrôle</h2>
            <p class="sub">Rappelez un petit échantillon de clients déclarés « Sondé » ou « Injoignable » et notez ce que le client confirme.</p>
            @if (auth.peut('supervision.controler')) {
              <div class="row" style="margin-bottom:12px">
                <select [(ngModel)]="lancementContre">@for (l of lancements(); track l.id) { <option [ngValue]="l.id">#{{ l.id }} {{ l.campagne }}</option> }</select>
                <input type="number" class="num" min="1" max="200" [(ngModel)]="nombreContre" />
                <button class="primary" [disabled]="!lancementContre" (click)="tirerContreAppels()">Tirer au hasard</button>
              </div>
            }
            <table>
              <tr><th>Entrée</th><th>Numéro</th><th>Agent</th><th>Issue déclarée</th><th>Résultat</th><th>Commentaire</th></tr>
              @for (c of controles(); track c.id) {
                <tr class="clic" (click)="entree.set(c.entree_id)"><td>#{{ c.entree_id }}</td><td class="mono">{{ c.numero }}</td><td>{{ c.agent }}</td>
                  <td>{{ issue(c.issue) }}</td><td>{{ c.statut }}</td><td class="sub">{{ c.commentaire }}</td></tr>
              } @empty { <tr><td colspan="6" class="empty">Aucun contre-appel.</td></tr> }
            </table>
          </div>
        }

        @case ('signalements') {
          <div class="card">
            <div class="row"><h2 style="margin:0">Entrées signalées par les agents</h2><span class="spacer"></span>
              <select [(ngModel)]="filtreSignalement" (ngModelChange)="chargerOnglet()"><option value="ouvert">À traiter</option><option value="tous">Tous</option></select></div>
            <table>
              <tr><th>Date</th><th>Agent</th><th>Motif</th><th>Commentaire</th><th>Ticket</th><th></th></tr>
              @for (s of signalements(); track s.id) {
                <tr><td>{{ s.cree_le | date: 'dd/MM HH:mm' }}</td><td>{{ s.agent }}</td><td><span class="badge warn">{{ motifSignalement(s.motif) }}</span></td>
                  <td>{{ s.commentaire }}</td><td><a href="" (click)="$event.preventDefault(); entree.set(s.entree_id)">#{{ s.entree_id }}</a> <span class="sub">{{ s.motif_ticket }}</span></td>
                  <td>@if (s.statut === 'ouvert' && auth.peut('supervision.signalements')) { <button (click)="traiter(s)">Marquer traité</button> } @else { <span class="sub">{{ s.reponse }}</span> }</td></tr>
              } @empty { <tr><td colspan="6" class="empty">Aucun signalement.</td></tr> }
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
                <label class="field">Lancement <select [(ngModel)]="pf.lancement_id" (ngModelChange)="chargerLignes()">@for (l of lancements(); track l.id) { <option [ngValue]="l.id">#{{ l.id }} {{ l.campagne }}</option> }</select></label>
                <label class="field">Ligne <select [(ngModel)]="pf.ligne"><option [ngValue]="null">Toutes</option>@for (x of lignes(); track x) { <option [ngValue]="x">{{ x }}</option> }</select></label>
                <label class="field">Nombre <input type="number" class="num" min="1" max="500" [(ngModel)]="pf.nombre" /></label>
                <button class="primary" style="align-self:flex-end" [disabled]="!pf.agent_id || !pf.lancement_id" (click)="attribuer()">Attribuer</button>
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
  controles = signal<any[]>([]);
  signalements = signal<any[]>([]);
  portefeuilles = signal<any[]>([]);
  lignes = signal<string[]>([]);
  compteurs = signal<{ a_controler: number; signalements: number }>({ a_controler: 0, signalements: 0 });
  entree = signal<number | null>(null);
  periode = signal(30);
  maj = signal(new Date());
  erreur = signal('');
  message = signal('');
  filtreRelecture = 'a_controler';
  filtreSignalement = 'ouvert';
  lancementContre: number | null = null;
  nombreContre = 10;
  pf: any = { agent_id: null, lancement_id: null, ligne: null, nombre: 20 };
  private minuteur?: ReturnType<typeof setInterval>;

  constructor() {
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
  motifSignalement(m: string) {
    return MOTIFS_SIGNALEMENT[m] ?? m;
  }
  raison(r: string) {
    return ({ echantillon: 'tirage', demande: 'à la demande' } as any)[r] ?? r;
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
      this.compteurs.set({ a_controler: r.a_controler, signalements: r.signalements });
      this.lancements.set(await firstValueFrom(this.http.get<any[]>('/api/supervision/lancements-ouverts')));
      this.lancementContre ??= this.lancements()[0]?.id ?? null;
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
    if (o === 'relectures') {
      this.controles.set(await firstValueFrom(this.http.get<any[]>('/api/supervision/controles', { params: { type: 'relecture', statut: this.filtreRelecture } })));
    } else if (o === 'contre_appels') {
      this.controles.set(await firstValueFrom(this.http.get<any[]>('/api/supervision/controles', { params: { type: 'contre_appel', statut: 'tous' } })));
    } else if (o === 'signalements') {
      this.signalements.set(await firstValueFrom(this.http.get<any[]>('/api/supervision/signalements', { params: { statut: this.filtreSignalement } })));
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
  async traiter(s: any) {
    const reponse = prompt('Suite donnée au signalement (facultatif) :');
    if (reponse === null) return;
    await firstValueFrom(this.http.post(`/api/supervision/signalements/${s.id}/traiter`, { reponse }));
    this.ok('Signalement traité.');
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
