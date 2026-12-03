import { DatePipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';
import { Auth, messageErreur } from '../../core/auth';
import { ListeCampagnes, Parametre } from '../../core/campagnes';
import { Reglages } from '../../shared/reglages';

interface ModeleResume {
  id: number; code: string; nom: string; description: string | null; systeme: boolean; actif: boolean;
  publiee: { id: number; numero: number } | null; brouillon: { id: number; numero: number } | null;
  campagnes: { id: number; nom: string; actif: boolean }[];
  capacites: { strategie_libelle: string; sources: string[]; calculette: boolean; parametres: Parametre[] } | null;
}

/** Modèles de campagne : le déroulé d'un lancement, défini une fois et réutilisé par autant de campagnes que voulu. */
@Component({
  selector: 'app-modeles',
  imports: [FormsModule, RouterLink, Reglages],
  template: `
    <div class="page">
      <div class="page-head">
        <div>
          <h1>Modèles de campagne</h1>
          <p class="sub">Un modèle décrit le déroulé d'un lancement : sources, filtres, découpage en lignes, dimensionnement.
            Une campagne utilise un modèle et lui donne ses réglages. Ajouter une campagne ne demande aucun développement.</p>
        </div>
        <div class="row">
          @if (auth.peut('modeles.gerer')) { <button (click)="ouvrirModele()">Nouveau modèle</button> }
          @if (auth.peut('campagnes.creer')) { <button class="primary" (click)="ouvrirCampagne(null)">Nouvelle campagne</button> }
        </div>
      </div>
      @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }

      @if (formModele()) {
        <div class="card form">
          <h2>Nouveau modèle</h2>
          <div class="row">
            <label class="field">Nom <input [(ngModel)]="nouveau.nom" placeholder="ex. Souscriptions Max It" /></label>
            <label class="field">Partir de
              <select [(ngModel)]="nouveau.copie_de"><option [ngValue]="null">Un modèle vide</option>
                @for (m of modeles(); track m.id) { <option [ngValue]="m.id">Copie de « {{ m.nom }} »</option> }</select></label>
          </div>
          <label class="field" style="margin-top:12px">Description <input [(ngModel)]="nouveau.description" style="width:100%" /></label>
          <div class="row" style="margin-top:12px">
            <button class="primary" [disabled]="!nouveau.nom.trim()" (click)="creerModele()">Créer le brouillon</button>
            <button (click)="formModele.set(false)">Annuler</button>
          </div>
        </div>
      }

      @if (formCampagne()) {
        <div class="card form">
          <h2>Nouvelle campagne</h2>
          <p class="sub">La campagne reprend le déroulé du modèle. Sa calculette, ses questionnaires et ses paramètres d'appel se règlent ensuite dans sa fiche.</p>
          <div class="row">
            <label class="field">Modèle
              <select [ngModel]="choix()" (ngModelChange)="choisir($event)">
                <option [ngValue]="null" disabled>Choisissez un modèle</option>
                @for (m of publies(); track m.id) { <option [ngValue]="m.id">{{ m.nom }}</option> }</select></label>
            <label class="field">Nom de la campagne <input [(ngModel)]="nomCampagne" placeholder="ex. Max It" /></label>
          </div>
          @if (modeleChoisi(); as m) {
            <p class="sub" style="margin-top:8px">{{ m.description }}</p>
            @if (m.capacites?.parametres?.length) {
              <h3 style="margin-top:12px">Réglages de la campagne</h3>
              <app-reglages [parametres]="m.capacites!.parametres" [(valeurs)]="reglages" />
            }
          }
          <div class="row" style="margin-top:14px">
            <button class="primary" [disabled]="!choix() || !nomCampagne.trim()" (click)="creerCampagne()">Créer la campagne</button>
            <button (click)="formCampagne.set(false)">Annuler</button>
          </div>
        </div>
      }

      <div class="liste">
        @for (m of modeles(); track m.id) {
          <div class="card modele" [class.inactif]="!m.actif">
            <div class="row">
              <h2 style="margin:0"><a [routerLink]="['/modeles', m.id]">{{ m.nom }}</a></h2>
              <span class="badge" [class.info]="m.systeme">{{ m.systeme ? 'Livré avec SONDOO' : 'Créé par paramétrage' }}</span>
              @if (!m.actif) { <span class="badge warn">désactivé</span> }
              <span class="spacer"></span>
              @if (m.publiee) { <span class="badge ok">version {{ m.publiee.numero }} publiée</span> } @else { <span class="badge warn">jamais publié</span> }
              @if (m.brouillon) { <span class="badge warn">brouillon v{{ m.brouillon.numero }} en cours</span> }
            </div>
            @if (m.description) { <p class="sub" style="margin-top:6px">{{ m.description }}</p> }
            @if (m.capacites; as c) {
              <dl>
                <dt>Sources</dt><dd>{{ nomsSources(c.sources) }}</dd>
                <dt>Dimensionnement</dt><dd>{{ c.strategie_libelle }}</dd>
                <dt>Réglages</dt><dd>@for (p of c.parametres; track p.cle) { <span class="tag">{{ p.libelle }}</span> } @empty { aucun }</dd>
              </dl>
            }
            <div class="row bas">
              <span class="sub">Campagnes :</span>
              @for (c of m.campagnes; track c.id) { <a [routerLink]="['/campagnes', c.id]">{{ c.nom }}</a> } @empty { <span class="sub">aucune</span> }
              <span class="spacer"></span>
              <a [routerLink]="['/modeles', m.id]">Ouvrir le modèle</a>
              @if (auth.peut('campagnes.creer') && m.publiee && m.actif) { <button (click)="ouvrirCampagne(m.id)">Créer une campagne</button> }
            </div>
          </div>
        }
      </div>
    </div>
  `,
  styles: `
    .form { border-top: 4px solid var(--orange); }
    .modele.inactif { opacity: .65; }
    dl { display: grid; grid-template-columns: 140px 1fr; gap: 4px 12px; margin: 12px 0; font-size: 13px; }
    dt { color: var(--muted); font-weight: 700; }
    dd { margin: 0; }
    .tag { display: inline-block; background: var(--surface-2); border: 1px solid var(--border); padding: 0 6px; margin: 0 4px 2px 0; font-size: 12px; }
    .bas { border-top: 1px solid var(--border); padding-top: 10px; }
    .bas a { margin-right: 6px; }
  `,
})
export class Modeles {
  auth = inject(Auth);
  private http = inject(HttpClient);
  private router = inject(Router);
  private liste = inject(ListeCampagnes);
  modeles = signal<ModeleResume[]>([]);
  sources = signal<Record<string, string>>({});
  erreur = signal('');
  formModele = signal(false);
  formCampagne = signal(false);
  nouveau = { nom: '', description: '', copie_de: null as number | null };
  choix = signal<number | null>(null);
  nomCampagne = '';
  reglages: Record<string, any> = {};
  publies = computed(() => this.modeles().filter((m) => m.publiee && m.actif));
  modeleChoisi = computed(() => this.modeles().find((m) => m.id === this.choix()) ?? null);

  constructor() {
    this.charger();
    this.http.get<any>('/api/modeles/catalogue').subscribe((c) =>
      this.sources.set(Object.fromEntries(c.sources.map((s: any) => [s.code, s.nom]))));
    const q = inject(ActivatedRoute).snapshot.queryParamMap;
    if (q.get('nouvelle') && this.auth.peut('campagnes.creer')) this.formCampagne.set(true);
  }

  charger() {
    this.http.get<ModeleResume[]>('/api/modeles').subscribe((m) => this.modeles.set(m));
  }
  nomsSources(codes: string[]) {
    return codes.map((c) => this.sources()[c] ?? c).join(', ');
  }
  ouvrirModele() {
    this.nouveau = { nom: '', description: '', copie_de: null };
    this.formModele.set(true);
    this.formCampagne.set(false);
  }
  ouvrirCampagne(id: number | null) {
    this.formModele.set(false);
    this.formCampagne.set(true);
    this.nomCampagne = '';
    this.choisir(id);
    window.scrollTo({ top: 0 });
  }
  choisir(id: number | null) {
    this.choix.set(id);
    const m = this.modeles().find((x) => x.id === id);
    this.reglages = Object.fromEntries((m?.capacites?.parametres ?? []).map((p) => [p.cle, JSON.parse(JSON.stringify(p.defaut ?? null))]));
  }
  async creerModele() {
    try {
      const m = await firstValueFrom(this.http.post<any>('/api/modeles', this.nouveau));
      this.router.navigate(['/modeles', m.id]);
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
  async creerCampagne() {
    try {
      const c = await firstValueFrom(this.http.post<any>('/api/campagnes', { nom: this.nomCampagne, modele_id: this.choix(), reglages: this.reglages }));
      this.liste.recharger();
      this.router.navigate(['/campagnes', c.id]);
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
}
