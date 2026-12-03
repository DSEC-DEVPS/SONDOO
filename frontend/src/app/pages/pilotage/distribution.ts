import { DatePipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';
import { Auth, messageErreur } from '../../core/auth';
import { Pagination } from '../../shared/pagination';

interface Lot { equipe_id: number; nom: string; superviseur: string | null; agents: number; coche: boolean; nombre: number | null }

/** Distribution des lancements du site exécutant entre ses équipes : un lot d'entrées par équipe. */
@Component({
  selector: 'app-distribution',
  imports: [DatePipe, FormsModule, RouterLink, Pagination],
  template: `
    <div class="page">
      <div class="page-head"><div><h1>Distribution des lancements</h1>
        <p class="sub">Confiez chaque lancement de votre site à une ou plusieurs équipes. Chaque équipe reçoit un lot d'entrées, que son superviseur répartit entre ses agents.</p></div></div>
      @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }
      @if (message()) { <div class="alert ok">{{ message() }}</div> }
      @for (a of avertissements(); track a) { <div class="alert warn">{{ a }}</div> }

      <div class="card filtres">
        <label class="field">Date de référence du <input type="date" [ngModel]="f().du" (ngModelChange)="filtrer({ du: $event })" /></label>
        <label class="field">au <input type="date" [ngModel]="f().au" (ngModelChange)="filtrer({ au: $event })" /></label>
        <label class="field">Campagne <select [ngModel]="f().campagne" (ngModelChange)="filtrer({ campagne: $event })">
          <option value="">Toutes</option>@for (c of options().campagnes; track c.id) { <option [value]="'' + c.id">{{ c.nom }}</option> }</select></label>
        @if (options().vision_globale) {
          <label class="field">Site exécutant <select [ngModel]="f().site" (ngModelChange)="filtrer({ site: $event })">
            <option value="">Tous</option>@for (s of options().sites; track s.id) { <option [value]="'' + s.id">{{ s.nom }}</option> }</select></label>
        }
        <label class="field">Distribution <select [ngModel]="f().etat" (ngModelChange)="filtrer({ etat: $event })">
          <option value="tous">Tous</option><option value="a_distribuer">À distribuer</option><option value="distribues">Distribués</option></select></label>
        @if (f().du || f().au || f().campagne || f().site || f().etat !== 'tous') { <button class="ghost" (click)="effacer()">Effacer les filtres</button> }
        <span class="spacer"></span>
        @if (aDistribuer()) { <button class="badge-ind" [class.actif]="f().etat === 'a_distribuer'" (click)="filtrer({ etat: f().etat === 'a_distribuer' ? 'tous' : 'a_distribuer' })">
          <span class="n">{{ aDistribuer() }}</span> à distribuer</button> }
      </div>

      @if (coches().size) {
        <div class="card lot-groupe">
          <strong>{{ coches().size }} lancement(s) coché(s)</strong> : les confier en entier à
          <select [(ngModel)]="equipeGroupe"><option [ngValue]="null">— Choisir une équipe —</option>
            @for (e of equipesCochees(); track e.id) { <option [ngValue]="e.id">{{ e.nom }}{{ e.superviseur ? ' · ' + e.superviseur : '' }}</option> }</select>
          <button class="primary" [disabled]="!equipeGroupe" (click)="distribuerGroupe()">Confier</button>
          <button class="ghost" (click)="decocher()">Décocher</button>
          @if (sitesCoches() > 1) { <span class="sub">Cochez des lancements d'un même site pour les confier ensemble.</span> }
        </div>
      }

      <div class="card"><div class="table-wrap"><table>
        <tr><th></th><th>Lancement</th><th>Date de référence</th>@if (options().vision_globale) { <th>Site</th> }<th class="n">Restantes</th><th>Équipes et lots</th><th></th></tr>
        @for (l of lignes(); track l.id) {
          <tr [class.choisie]="ouvert() === l.id" [class.non-distribue]="!l.distribue">
            <td><input type="checkbox" [checked]="coches().has(l.id)" (change)="cocher(l)" [attr.aria-label]="'Cocher le lancement ' + l.id" /></td>
            <td><a [routerLink]="['/lancements', l.id]">#{{ l.id }}</a> {{ l.campagne }}</td>
            <td>{{ l.date_reference | date: 'dd/MM/yyyy' }}@if (l.date_limite) { <div class="sub">limite {{ l.date_limite | date: 'dd/MM HH:mm' }}</div> }</td>
            @if (options().vision_globale) { <td>{{ l.site_executant ?? '—' }}</td> }
            <td class="n">{{ l.restantes }}</td>
            <td>@if (l.distribue) {
                @for (x of l.lots; track x.equipe_id) { <div><strong>{{ x.equipe }}</strong> · <span class="sub">{{ x.superviseur ?? 'sans superviseur' }} · {{ x.restantes }} restantes / {{ x.lot }} · {{ x.sondees }} sondées</span></div> }
              } @else { <span class="badge warn">À distribuer</span> <span class="sub">tout le site pioche dans la même file</span> }</td>
            <td><button (click)="ouvrir(l)">{{ l.distribue ? 'Modifier' : 'Distribuer' }}</button></td>
          </tr>
          @if (ouvert() === l.id) {
            <tr class="panneau"><td [attr.colspan]="options().vision_globale ? 7 : 6">
              <div class="formulaire">
                <p><strong>{{ l.restantes }} entrées</strong> encore à traiter. Cochez les équipes ; laissez les nombres vides pour des parts égales.</p>
                <table class="lots">
                  <tr><th></th><th>Équipe</th><th>Superviseur</th><th class="n">Agents actifs</th><th class="n">Entrées du lot</th></tr>
                  @for (x of lots(); track x.equipe_id) {
                    <tr [class.inactive]="!x.coche">
                      <td><input type="checkbox" [(ngModel)]="x.coche" (ngModelChange)="majParts()" /></td>
                      <td>{{ x.nom }}</td><td>{{ x.superviseur ?? '—' }}</td>
                      <td class="n">{{ x.agents }}@if (!x.agents) { <span class="badge warn">aucun</span> }</td>
                      <td class="n"><input type="number" min="0" class="num" [ngModel]="x.nombre" (ngModelChange)="x.nombre = $event; majParts()" [disabled]="!x.coche" [placeholder]="'' + partEgale()" /></td>
                    </tr>
                  } @empty { <tr><td colspan="5" class="empty">Ce site n'a pas d'équipe.</td></tr> }
                </table>
                <div class="actions">
                  <button class="primary" [disabled]="!pret()" (click)="enregistrer(l)">Distribuer</button>
                  <button (click)="egaliser()">Parts égales</button>
                  @if (l.distribue) { <button class="ghost" (click)="retirerDistribution(l)">Ne plus distribuer (file commune du site)</button> }
                  <button class="ghost" (click)="ouvert.set(null)">Fermer</button>
                  <span class="sub" [class.alerte]="sommeIncorrecte()">{{ resume() }}</span>
                </div>
              </div>
            </td></tr>
          }
        } @empty { <tr><td colspan="7" class="empty">{{ charge() ? 'Aucun lancement validé ne correspond.' : 'Chargement…' }}</td></tr> }
      </table></div>
      <app-pagination [page]="pagination().page" [pages]="pagination().pages" [total]="pagination().total" [taille]="pagination().taille" (changer)="charger($event)" />
      </div>
    </div>
  `,
  styles: `
    .filtres { display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-end; } .filtres .spacer { flex: 1; }
    .badge-ind { display: flex; align-items: baseline; gap: 8px; background: var(--surface); color: var(--text); border: 1px solid var(--border-fort); padding: 8px 12px; font-weight: 400; }
    .badge-ind:hover:not(:disabled) { background: var(--accent-soft); color: var(--text); }
    .badge-ind .n { font-size: 20px; font-weight: 700; color: var(--warn); }
    .badge-ind.actif { border-color: var(--orange); box-shadow: inset 0 -4px 0 var(--orange); background: var(--accent-soft); }
    tr.non-distribue td:first-child { box-shadow: inset 4px 0 0 var(--warn-fill); }
    tr.panneau > td { background: var(--surface-2); }
    .formulaire { display: grid; gap: 10px; padding: 8px 0; }
    .lots { max-width: 760px; background: var(--surface); }
    .lots tr.inactive td { color: var(--muted); }
    .actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    .alerte { color: var(--danger-texte); font-weight: 700; }
    .lot-groupe { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; border-left: 4px solid var(--orange); }
  `,
})
export class Distribution {
  auth = inject(Auth);
  private http = inject(HttpClient);
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  erreur = signal('');
  message = signal('');
  avertissements = signal<string[]>([]);
  options = signal<{ vision_globale: boolean; campagnes: any[]; sites: any[] }>({ vision_globale: false, campagnes: [], sites: [] });
  f = signal({ du: '', au: '', campagne: '', site: '', etat: 'tous' });
  lignes = signal<any[]>([]);
  pagination = signal({ page: 1, pages: 1, total: 0, taille: 10 });
  aDistribuer = signal(0);
  charge = signal(false);
  ouvert = signal<number | null>(null);
  lots = signal<Lot[]>([]);
  restantes = signal(0);
  version = signal(0); // recalcul des totaux quand un nombre change
  coches = signal(new Set<number>());
  private cochesLignes = new Map<number, any>();
  equipesCochees = signal<any[]>([]);
  equipeGroupe: number | null = null;

  sitesCoches = computed(() => new Set([...this.coches()].map((id) => this.cochesLignes.get(id)?.site_executant_id)).size);

  constructor() {
    this.http.get<any>('/api/lancements/distribution/options').subscribe({ next: (o) => this.options.set(o), error: (e) => this.erreur.set(messageErreur(e)) });
    const q = this.route.snapshot.queryParamMap;
    this.f.set({ du: q.get('du') ?? '', au: q.get('au') ?? '', campagne: q.get('campagne') ?? '', site: q.get('site') ?? '', etat: q.get('etat') ?? 'tous' });
    this.charger(Number(q.get('page') ?? 1));
  }

  filtrer(c: Partial<{ du: string; au: string; campagne: string; site: string; etat: string }>) {
    this.f.update((f) => ({ ...f, ...c }));
    this.charger(1);
  }

  effacer() {
    this.f.set({ du: '', au: '', campagne: '', site: '', etat: 'tous' });
    this.charger(1);
  }

  charger(page: number) {
    const f = this.f();
    const p: Record<string, string | number> = { page, etat: f.etat };
    if (f.du) p['du'] = f.du;
    if (f.au) p['au'] = f.au;
    if (f.campagne) p['campagne_id'] = f.campagne;
    if (f.site) p['site_id'] = f.site;
    this.http.get<any>('/api/lancements/distribution', { params: p }).subscribe({
      next: (r) => {
        this.lignes.set(r.lignes);
        this.pagination.set(r);
        this.aDistribuer.set(r.a_distribuer);
        this.charge.set(true);
        const q: Record<string, string | number> = {};
        for (const [k, v] of Object.entries(f)) if (v && !(k === 'etat' && v === 'tous')) q[k] = v;
        if (r.page > 1) q['page'] = r.page;
        this.router.navigate([], { queryParams: q, replaceUrl: true });
      },
      error: (e) => this.erreur.set(messageErreur(e)),
    });
  }

  ouvrir(l: any) {
    this.message.set('');
    this.avertissements.set([]);
    if (this.ouvert() === l.id) {
      this.ouvert.set(null);
      return;
    }
    this.http.get<any>(`/api/lancements/${l.id}/distribution`).subscribe({
      next: (d) => {
        const actuels = new Map<number, any>(d.lots.map((x: any) => [x.equipe_id, x]));
        this.restantes.set(d.restantes);
        this.lots.set(d.equipes.map((e: any) => ({ equipe_id: e.id, nom: e.nom, superviseur: e.superviseur, agents: e.agents,
          coche: actuels.has(e.id), nombre: actuels.has(e.id) ? actuels.get(e.id).restantes : null })));
        this.ouvert.set(l.id);
      },
      error: (e) => this.erreur.set(messageErreur(e)),
    });
  }

  private cochees() {
    this.version();
    return this.lots().filter((x) => x.coche);
  }
  partEgale() {
    const n = this.cochees().length;
    return n ? Math.floor(this.restantes() / n) : 0;
  }
  majParts() {
    this.version.update((v) => v + 1);
  }
  egaliser() {
    for (const x of this.lots()) x.nombre = null;
    this.majParts();
  }
  private avecNombres() {
    return this.cochees().some((x) => x.nombre !== null && x.nombre !== undefined && ('' + x.nombre) !== '');
  }
  private somme() {
    return this.cochees().reduce((s, x) => s + (Number(x.nombre) || 0), 0);
  }
  sommeIncorrecte() {
    return this.avecNombres() && this.somme() !== this.restantes();
  }
  pret() {
    return this.cochees().length > 0 && !this.sommeIncorrecte();
  }
  resume() {
    const n = this.cochees().length;
    if (!n) return 'Cochez au moins une équipe.';
    if (!this.avecNombres()) return `Parts égales : environ ${this.partEgale()} entrées par équipe.`;
    return `Lots : ${this.somme()} / ${this.restantes()} entrées` + (this.sommeIncorrecte() ? ' : le total doit être égal aux entrées restantes.' : '.');
  }

  async enregistrer(l: any) {
    this.erreur.set('');
    const lots = this.cochees().map((x) => ({ equipe_id: x.equipe_id, nombre: this.avecNombres() ? Number(x.nombre) || 0 : null }));
    try {
      const r: any = await firstValueFrom(this.http.put(`/api/lancements/${l.id}/distribution`, { lots }));
      const detail = this.cochees().map((x) => `${x.nom} : ${r.lots[x.equipe_id] ?? 0}`).join(', ');
      this.message.set(`Lancement #${l.id} distribué (${detail}).` + (r.entrees_liberees ? ` ${r.entrees_liberees} entrée(s) retournée(s) dans la file.` : ''));
      this.avertissements.set(r.avertissements);
      this.ouvert.set(null);
      this.charger(this.pagination().page);
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }

  async retirerDistribution(l: any) {
    if (!confirm(`Ne plus distribuer le lancement #${l.id} ? Toutes les équipes du site piocheront à nouveau dans la même file.`)) return;
    try {
      await firstValueFrom(this.http.put(`/api/lancements/${l.id}/distribution`, { lots: [] }));
      this.message.set(`Lancement #${l.id} : file commune du site.`);
      this.ouvert.set(null);
      this.charger(this.pagination().page);
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }

  cocher(l: any) {
    const s = new Set(this.coches());
    if (s.has(l.id)) {
      s.delete(l.id);
      this.cochesLignes.delete(l.id);
    } else {
      s.add(l.id);
      this.cochesLignes.set(l.id, l);
    }
    this.coches.set(s);
    const premier = this.cochesLignes.values().next().value;
    if (premier) {
      this.http.get<any>(`/api/lancements/${premier.id}/distribution`).subscribe((d) => this.equipesCochees.set(d.equipes));
    } else this.equipesCochees.set([]);
  }

  decocher() {
    this.coches.set(new Set());
    this.cochesLignes.clear();
    this.equipesCochees.set([]);
  }

  async distribuerGroupe() {
    if (this.sitesCoches() > 1) {
      this.erreur.set('Les lancements cochés sont traités par des sites différents : cochez ceux d\'un même site.');
      return;
    }
    try {
      const r: any = await firstValueFrom(this.http.post('/api/lancements/distribution/en-lot', { lancements: [...this.coches()], equipe_id: this.equipeGroupe }));
      this.message.set(`${r.lancements} lancement(s) confié(s), ${r.entrees} entrées.`);
      this.avertissements.set(r.avertissements);
      this.coches.set(new Set());
      this.cochesLignes.clear();
      this.equipeGroupe = null;
      this.charger(this.pagination().page);
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }
}
