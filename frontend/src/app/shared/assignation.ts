import { HttpClient } from '@angular/common/http';
import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { Auth, messageErreur } from '../core/auth';

/** Qui traite un lancement : un site, et toutes ses équipes ou seulement certaines. */
@Component({
  selector: 'app-assignation',
  imports: [FormsModule],
  template: `
    @let l = lancement();
    <div class="card assignation">
      <div class="row">
        <h2 style="margin:0">Traitement</h2>
        <span class="sub">Campagne gérée par <strong>{{ l.site_gestionnaire ?? '—' }}</strong> · traité par
          <strong>{{ l.site_executant ?? 'aucun site' }}</strong>,
          {{ (l.equipes ?? []).length ? nomsEquipes(l.equipes) : 'toutes ses équipes' }}</span>
        <span class="spacer"></span>
        @if (modifiable() && !edition()) { <button (click)="ouvrir()">Modifier</button> }
      </div>
      @if (!l.site_executant_id) { <div class="alert danger" style="margin:10px 0 0">Aucun site exécutant : choisissez le site qui traite ce lancement avant de le valider.</div> }
      @if (edition() && options(); as o) {
        <div class="form">
          <label class="field">Site qui traite le lancement
            <select [ngModel]="site" (ngModelChange)="site = $event; equipes = []" [disabled]="!o.peut_changer_site">
              @for (s of o.sites; track s.id) { <option [ngValue]="s.id">{{ s.nom }}@if (s.vision_globale) { (vision globale)}</option> }</select></label>
          @if (!o.peut_changer_site) { <p class="sub">Le site qui gère la campagne choisit le site ; le vôtre répartit le lancement entre ses équipes.</p> }
          @if (siteChoisi(); as s) {
            @if (s.equipes_choisissables) {
              <div class="field"><span>Équipes (aucune cochée : toutes les équipes du site)</span>
                <div class="row">@for (e of s.equipes; track e.id) {
                  <label class="chk"><input type="checkbox" [checked]="equipes.includes(e.id)" (change)="basculer(e.id)" /> {{ e.nom }}</label>
                } @empty { <span class="sub">Ce site n'a pas encore d'équipe.</span> }</div></div>
            } @else {
              <p class="sub">Toutes les équipes de {{ s.nom }} : c'est ce site qui choisira ensuite ses équipes.</p>
            }
          }
          <p class="sub">Les entrées réservées, les portefeuilles et les rappels des agents qui ne traitent plus le lancement retournent dans la file
            (le rappel garde son heure).</p>
          <div class="row"><button class="primary" (click)="enregistrer()">Enregistrer</button><button (click)="edition.set(false)">Annuler</button></div>
        </div>
      }
      @if (message()) { <div class="alert ok" style="margin:10px 0 0">{{ message() }}</div> }
      @for (a of avertissements(); track a) { <div class="alert warn" style="margin:10px 0 0">{{ a }}</div> }
      @if (erreur()) { <div class="alert danger" style="margin:10px 0 0">{{ erreur() }}</div> }
    </div>
  `,
  styles: `
    .assignation { border-left: 4px solid var(--noir); }
    .form { margin-top: 12px; display: flex; flex-direction: column; gap: 10px; }
    .chk { display: inline-flex; gap: 6px; align-items: center; font-size: 13px; margin-right: 12px; }
  `,
})
export class Assignation {
  auth = inject(Auth);
  private http = inject(HttpClient);
  lancement = input.required<any>();
  modifie = output<void>();
  options = signal<any>(null);
  edition = signal(false);
  message = signal('');
  erreur = signal('');
  avertissements = signal<string[]>([]);
  site: number | null = null;
  equipes: number[] = [];

  modifiable = computed(() => {
    const l = this.lancement();
    return this.auth.peut('lancements.assigner') && (l.gere || l.execute) && ['calcule', 'valide'].includes(l.statut);
  });
  siteChoisi = computed(() => (this.options()?.sites ?? []).find((s: any) => s.id === this.siteSig()) ?? null);
  private siteSig = signal<number | null>(null);

  constructor() {
    effect(() => {
      this.lancement().id;
      untracked(() => this.http.get<any>(`/api/lancements/${this.lancement().id}/assignation`)
        .subscribe({ next: (o) => this.options.set(o), error: () => {} }));
    });
  }
  nomsEquipes(ids: number[]) {
    const toutes = (this.options()?.sites ?? []).flatMap((s: any) => s.equipes);
    return 'équipes ' + ids.map((i) => toutes.find((e: any) => e.id === i)?.nom ?? `#${i}`).join(', ');
  }
  ouvrir() {
    const l = this.lancement();
    this.site = l.site_executant_id ?? this.options()?.site_utilisateur ?? null;
    this.siteSig.set(this.site);
    this.equipes = [...(l.equipes ?? [])];
    this.edition.set(true);
  }
  basculer(id: number) {
    this.equipes = this.equipes.includes(id) ? this.equipes.filter((x) => x !== id) : [...this.equipes, id];
  }
  ngDoCheck() {
    if (this.edition() && this.site !== this.siteSig()) this.siteSig.set(this.site);
  }
  async enregistrer() {
    try {
      const r = await firstValueFrom(this.http.put<any>(`/api/lancements/${this.lancement().id}/assignation`,
        { site_id: this.site, equipes: this.equipes }));
      this.edition.set(false);
      this.erreur.set('');
      this.avertissements.set(r.avertissements);
      this.message.set(r.entrees_liberees ? `${r.entrees_liberees} entrée(s) rendue(s) à la file.` : 'Assignation enregistrée.');
      setTimeout(() => this.message.set(''), 5000);
      this.modifie.emit();
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
}
