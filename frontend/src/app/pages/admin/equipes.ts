import { HttpClient } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { Auth, messageErreur } from '../../core/auth';

/** Équipes d'un site, et assignation des agents en trois étapes (repris de l'écran Assignation de QUALITUS). */
@Component({
  selector: 'app-equipes',
  imports: [FormsModule],
  template: `
    <div class="page">
      <div class="page-head"><div><h1>Équipes</h1>
        <p class="sub">Les équipes d'un site, leur superviseur et leurs agents. Un lancement est ensuite distribué entre ces équipes.</p></div></div>
      @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }
      @if (message()) { <div class="alert ok">{{ message() }}</div> }

      @if (globale()) {
        <div class="card filtres">
          <label class="field">Site <select [ngModel]="site()" (ngModelChange)="choisirSite($event)">
            @for (s of sites(); track s.id) { <option [ngValue]="s.id" [disabled]="!s.actif">{{ s.nom }}</option> }</select></label>
        </div>
      }

      <div class="colonnes" [class.deux]="!!membresDe()">
        <div class="card">
          <h2>Équipes de {{ nomSite() }}</h2>
          <table>
            <tr><th>Équipe</th><th>Superviseur</th><th class="n">Agents</th><th></th></tr>
            @for (e of equipes(); track e.id) {
              <tr [class.choisie]="destination() === e.id">
                @if (edition() === e.id) {
                  <td><input [(ngModel)]="brouillon.nom" /></td>
                  <td><select [(ngModel)]="brouillon.superviseur_id"><option [ngValue]="null">—</option>
                    @for (s of superviseurs(); track s.id) { <option [ngValue]="s.id">{{ s.nom }}</option> }</select></td>
                  <td class="n">{{ e.agents }}</td>
                  <td class="row"><button class="primary" (click)="enregistrer(e)">Enregistrer</button><button class="ghost" (click)="edition.set(null)">Annuler</button></td>
                } @else {
                  <td><strong>{{ e.nom }}</strong></td><td>{{ e.superviseur ?? '—' }}</td>
                  <td class="n"><button class="ghost" (click)="voirMembres(e)" [title]="'Voir les agents de ' + e.nom">{{ e.agents }}</button></td>
                  <td class="row">@if (peutGerer()) {
                    <button class="ghost" (click)="editer(e)">Modifier</button>
                    <button class="ghost" (click)="destination.set(e.id)">Y assigner des agents</button> }</td>
                }
              </tr>
            } @empty { <tr><td colspan="4" class="empty">Aucune équipe dans ce site.</td></tr> }
            @if (peutGerer()) {
              <tr><td><input [(ngModel)]="nouvelle.nom" placeholder="Nouvelle équipe" /></td>
                <td><select [(ngModel)]="nouvelle.superviseur_id"><option [ngValue]="null">—</option>
                  @for (s of superviseurs(); track s.id) { <option [ngValue]="s.id">{{ s.nom }}</option> }</select></td><td></td>
                <td><button [disabled]="!nouvelle.nom.trim()" (click)="creer()">Créer</button></td></tr>
            }
          </table>
          <p class="sub">Le superviseur choisi encadre l'équipe : il y est rattaché, et quitte l'équipe qu'il encadrait.</p>
        </div>

        @if (membresDe(); as m) {
          <div class="card">
            <div class="entete"><h2>Agents de {{ m.nom }}</h2><span class="spacer"></span><button class="ghost" (click)="membresDe.set(null)">Fermer</button></div>
            <table>
              @for (a of membres(); track a.id) {
                <tr><td>{{ a.nom }} <span class="sub">{{ a.login }}</span></td>
                  <td>@if (peutGerer()) { <button class="ghost danger" (click)="retirer([a.id])">Retirer de l'équipe</button> }</td></tr>
              } @empty { <tr><td class="empty">Aucun agent.</td></tr> }
            </table>
          </div>
        }
      </div>

      @if (peutGerer()) {
        <div class="card assignation">
          <h2>Assignation des agents</h2>
          <p class="sub">Rattachez un ou plusieurs agents du site à une équipe. Un agent déjà rattaché change d'équipe ; ce qu'il tenait d'un lancement qu'il ne traite plus retourne dans la file.</p>
          <div class="etapes">
            <section>
              <h3><span class="etape">1</span> Choisir les agents</h3>
              <div class="recherche">
                <input type="search" [ngModel]="recherche()" (ngModelChange)="chercher($event)" placeholder="Rechercher un agent (nom, identifiant, matricule)" />
                @if (suggestions().length) {
                  <ul class="suggestions">
                    @for (a of suggestions(); track a.id) {
                      <li (click)="ajouter(a)" (keyup.enter)="ajouter(a)" tabindex="0">
                        <span><strong>{{ a.nom }}</strong> <span class="sub">{{ a.login }}</span></span>
                        <span class="sub">{{ a.equipe ? 'Équipe : ' + a.equipe : 'Sans équipe' }}</span>
                      </li>
                    }
                  </ul>
                } @else if (recherche().trim() && cherche()) { <p class="sub">Aucun agent ne correspond.</p> }
              </div>
              @if (choisis().length) {
                <div class="puces">
                  @for (a of choisis(); track a.id) {
                    <span class="puce">{{ a.nom }} <span class="sub">{{ a.equipe ?? 'sans équipe' }}</span>
                      <button type="button" (click)="enlever(a)" [attr.aria-label]="'Retirer ' + a.login">×</button></span>
                  }
                  <button class="ghost" (click)="choisis.set([])">Tout retirer</button>
                </div>
              } @else { <p class="sub">Aucun agent choisi.</p> }
            </section>
            <section>
              <h3><span class="etape">2</span> Choisir l'équipe</h3>
              <select [ngModel]="destination()" (ngModelChange)="destination.set($event)">
                <option [ngValue]="null">— Choisir —</option>
                @for (e of equipes(); track e.id) { <option [ngValue]="e.id">{{ e.nom }}{{ e.superviseur ? ' · ' + e.superviseur : '' }} ({{ e.agents }} agents)</option> }
              </select>
            </section>
            <section>
              <h3><span class="etape">3</span> Assigner</h3>
              <button class="primary" [disabled]="!choisis().length || !destination()" (click)="assigner()">
                Assigner {{ choisis().length || '' }} agent{{ choisis().length > 1 ? 's' : '' }}</button>
              @if (changements()) { <p class="sub">{{ changements() }} agent(s) changeront d'équipe.</p> }
            </section>
          </div>
        </div>
      }
    </div>
  `,
  styles: `
    .filtres { display: flex; gap: 12px; align-items: flex-end; }
    .colonnes { display: grid; gap: 16px; grid-template-columns: minmax(0, 1fr); }
    @media (min-width: 1200px) { .colonnes.deux { grid-template-columns: minmax(0, 3fr) minmax(0, 2fr); align-items: start; } }
    td.row { flex-wrap: nowrap; white-space: nowrap; }
    .entete { display: flex; align-items: center; } .entete .spacer { flex: 1; }
    td button.ghost { padding-left: 0; }
    .etapes { display: grid; gap: 16px; grid-template-columns: minmax(0, 2fr) minmax(0, 1fr) minmax(0, 1fr); align-items: start; }
    @media (max-width: 1000px) { .etapes { grid-template-columns: 1fr; } }
    .etapes h3 { font-size: 14px; margin: 0 0 8px; display: flex; gap: 8px; align-items: center; }
    .etape { display: inline-grid; place-items: center; width: 22px; height: 22px; background: var(--orange); color: #000; font-weight: 700; font-size: 12px; }
    .etapes select, .recherche input { width: 100%; }
    .recherche { position: relative; }
    .suggestions { list-style: none; margin: 0; padding: 0; position: absolute; z-index: 5; left: 0; right: 0; background: var(--surface);
      border: 1px solid var(--border-fort); max-height: 280px; overflow: auto; }
    .suggestions li { display: flex; justify-content: space-between; gap: 8px; padding: 6px 10px; cursor: pointer; }
    .suggestions li:hover, .suggestions li:focus { background: var(--accent-soft); outline: none; }
    .puces { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; align-items: center; }
    .puce { display: inline-flex; align-items: center; gap: 6px; border: 1px solid var(--border-fort); padding: 2px 4px 2px 10px; background: var(--surface-2); }
    .puce button { border: none; background: none; padding: 0 6px; font-size: 16px; }
  `,
})
export class Equipes {
  auth = inject(Auth);
  private http = inject(HttpClient);
  erreur = signal('');
  message = signal('');
  sites = signal<any[]>([]);
  site = signal<number | null>(null);
  equipes = signal<any[]>([]);
  comptes = signal<any[]>([]);
  edition = signal<number | null>(null);
  brouillon: any = {};
  nouvelle = { nom: '', superviseur_id: null as number | null };
  membresDe = signal<any>(null);
  membres = signal<any[]>([]);
  recherche = signal('');
  cherche = signal(false);
  suggestions = signal<any[]>([]);
  choisis = signal<any[]>([]);
  destination = signal<number | null>(null);
  private minuteur: ReturnType<typeof setTimeout> | null = null;

  globale = computed(() => !!this.auth.utilisateur()?.vision_globale);
  peutGerer = computed(() => this.auth.peut('admin.equipes'));
  superviseurs = computed(() => this.comptes());
  nomSite = computed(() => this.sites().find((s) => s.id === this.site())?.nom ?? '');
  changements = computed(() => this.choisis().filter((a) => a.equipe_id !== this.destination()).length);

  constructor() {
    this.http.get<any[]>('/api/admin/sites').subscribe((s) => {
      this.sites.set(s);
      const mien = this.auth.utilisateur()?.site?.id;
      this.choisirSite(this.globale() ? (s.find((x) => x.id === mien)?.id ?? s.find((x) => x.actif)?.id ?? null) : mien ?? null);
    });
  }

  choisirSite(id: number | null) {
    this.site.set(id);
    this.choisis.set([]);
    this.destination.set(null);
    this.membresDe.set(null);
    this.charger();
  }

  charger() {
    if (!this.site()) return;
    this.http.get<any[]>('/api/admin/equipes', { params: { site_id: this.site()! } }).subscribe({
      next: (e) => this.equipes.set(e),
      error: (e) => this.erreur.set(messageErreur(e)),
    });
    this.http.get<any[]>('/api/admin/equipes/superviseurs', { params: { site_id: this.site()! } }).subscribe({
      next: (r) => this.comptes.set(r),
      error: () => {},
    });
    if (this.membresDe()) this.voirMembres(this.membresDe());
  }

  editer(e: any) {
    this.brouillon = { nom: e.nom, superviseur_id: e.superviseur_id };
    this.edition.set(e.id);
  }

  private resultat(r: any, texte: string) {
    this.message.set(texte + (r.equipes_sans_superviseur?.length ? ` L'équipe ${r.equipes_sans_superviseur.join(', ')} n'a plus de superviseur.` : ''));
  }

  async enregistrer(e: any) {
    this.erreur.set('');
    try {
      const r = await firstValueFrom(this.http.put(`/api/admin/equipes/${e.id}`, { ...this.brouillon, site_id: this.site() }));
      this.edition.set(null);
      this.resultat(r, `Équipe « ${this.brouillon.nom} » enregistrée.`);
      this.charger();
    } catch (err) {
      this.erreur.set(messageErreur(err));
    }
  }

  async creer() {
    this.erreur.set('');
    try {
      const r = await firstValueFrom(this.http.post('/api/admin/equipes', { ...this.nouvelle, site_id: this.site() }));
      this.resultat(r, `Équipe « ${this.nouvelle.nom} » créée.`);
      this.nouvelle = { nom: '', superviseur_id: null };
      this.charger();
    } catch (err) {
      this.erreur.set(messageErreur(err));
    }
  }

  voirMembres(e: any) {
    this.membresDe.set(e);
    this.http.get<any[]>(`/api/admin/equipes/${e.id}/membres`).subscribe({
      next: (r) => this.membres.set(r),
      error: (err) => this.erreur.set(messageErreur(err)),
    });
  }

  chercher(texte: string) {
    this.recherche.set(texte);
    if (this.minuteur) clearTimeout(this.minuteur);
    if (!texte.trim()) {
      this.suggestions.set([]);
      return;
    }
    this.minuteur = setTimeout(() => {
      this.http.get<any[]>('/api/admin/equipes/agents', { params: { site_id: this.site()!, recherche: texte.trim() } }).subscribe((a) => {
        const deja = new Set(this.choisis().map((x) => x.id));
        this.suggestions.set(a.filter((x) => !deja.has(x.id)).slice(0, 20));
        this.cherche.set(true);
      });
    }, 250);
  }

  ajouter(a: any) {
    this.choisis.update((c) => [...c, a]);
    this.suggestions.set([]);
    this.recherche.set('');
  }

  enlever(a: any) {
    this.choisis.update((c) => c.filter((x) => x.id !== a.id));
  }

  async assigner() {
    this.erreur.set('');
    try {
      const r: any = await firstValueFrom(this.http.post(`/api/admin/equipes/${this.destination()}/assigner`, { agents: this.choisis().map((a) => a.id) }));
      this.message.set(`${r.assignes} agent(s) assigné(s) à ${r.equipe.nom}` + (r.deja ? `, ${r.deja} y étai(en)t déjà` : '') + '.' +
        (r.entrees_liberees ? ` ${r.entrees_liberees} entrée(s) qu'ils tenaient sont retournées dans la file.` : ''));
      this.choisis.set([]);
      this.charger();
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }

  async retirer(ids: number[]) {
    if (!confirm("Retirer cet agent de l'équipe ? Il ne sera plus servi sur les lots de cette équipe.")) return;
    try {
      await firstValueFrom(this.http.post('/api/admin/equipes/retirer', { agents: ids }));
      this.message.set("Agent retiré de l'équipe.");
      this.charger();
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }
}
