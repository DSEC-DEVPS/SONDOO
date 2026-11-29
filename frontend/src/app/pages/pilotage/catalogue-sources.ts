import { HttpClient } from '@angular/common/http';
import { Component, inject, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { Auth, messageErreur } from '../../core/auth';

interface Colonne { cle: string; libelle: string; type: string; exemples?: string[] }
interface TypeSource {
  code: string; nom: string; description: string | null; systeme: boolean; actif: boolean; colonnes: Colonne[];
  colonne_numero: string | null; colonnes_date: string[]; signature: string[]; mots_nom_fichier: string[]; utilisee_par: string[];
}

const TYPES: [string, string][] = [['texte', 'Texte'], ['numero', 'Numéro de téléphone'], ['date', 'Date'], ['nombre', 'Nombre']];

/** Catalogue des sources : les 6 sources du système et celles déclarées sans code, à partir d'un fichier exemple. */
@Component({
  selector: 'app-catalogue-sources',
  imports: [FormsModule],
  template: `
    @if (message()) { <div class="alert ok">{{ message() }}</div> }
    @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }

    @if (edition(); as e) {
      <div class="card form">
        <h2>{{ e.code && !nouvelle() ? 'Modifier « ' + e.nom + ' »' : 'Déclarer une source' }}</h2>
        @if (nouvelle()) {
          <div class="dropzone petite" (dragover)="$event.preventDefault()" (drop)="deposerExemple($event)">
            <strong>Partir d'un fichier exemple</strong> : glissez un export ici ou
            <label class="lien">choisissez-le<input type="file" hidden accept=".xlsx,.xls,.csv,.txt" (change)="choisirExemple($event)" /></label>.
            Les colonnes et leur type sont proposés ; rien n'est chargé.
            @if (analyse(); as a) { <div class="sub" style="margin-top:6px">{{ a.lignes }} lignes lues.
              @if (a.deja_reconnue) { <strong class="attention">Ce fichier est déjà reconnu comme « {{ nomType(a.deja_reconnue) }} » : ajoutez un en-tête propre à la nouvelle source dans sa reconnaissance.</strong> }</div> }
          </div>
        }
        <div class="row" style="margin-top:12px">
          <label class="field">Nom <input [(ngModel)]="e.nom" style="min-width:300px" placeholder="ex. Souscriptions Max It" /></label>
          @if (nouvelle()) { <label class="field">Code (facultatif) <input [(ngModel)]="e.code" placeholder="déduit du nom" /></label> }
        </div>
        <label class="field" style="margin-top:8px">Description <input [(ngModel)]="e.description" style="width:100%" /></label>

        <h3 style="margin-top:16px">Colonnes</h3>
        <table>
          <tr><th>Libellé dans le fichier</th><th>Nom interne</th><th>Type</th><th>Exemples</th><th class="c">Numéro client</th><th class="c">Date de référence</th><th class="c">Reconnaissance</th><th></th></tr>
          @for (c of e.colonnes; track $index; let i = $index) {
            <tr>
              <td><input [(ngModel)]="c.libelle" /></td>
              <td><input [(ngModel)]="c.cle" class="mono" /></td>
              <td><select [(ngModel)]="c.type">@for (t of types; track t[0]) { <option [value]="t[0]">{{ t[1] }}</option> }</select></td>
              <td class="sub ex">{{ (c.exemples ?? []).join(' · ') }}</td>
              <td class="c"><input type="radio" name="num" [checked]="e.colonne_numero === c.cle" [disabled]="c.type !== 'numero'" (change)="e.colonne_numero = c.cle" /></td>
              <td class="c"><input type="checkbox" [checked]="e.colonnes_date.includes(c.cle)" [disabled]="c.type !== 'date'" (change)="basculer(e.colonnes_date, c.cle)" /></td>
              <td class="c"><input type="checkbox" [checked]="e.signature.includes(c.libelle)" (change)="basculer(e.signature, c.libelle)" /></td>
              <td><button class="ghost danger" (click)="e.colonnes.splice(i, 1)">retirer</button></td>
            </tr>
          }
        </table>
        <button class="ghost" (click)="e.colonnes.push({ cle: '', libelle: '', type: 'texte' })">+ ajouter une colonne</button>
        <p class="sub" style="margin-top:8px">
          <strong>Numéro client</strong> : la colonne normalisée comme les autres sources (DEJA SONDE, PERMANENT).
          <strong>Date de référence</strong> : celle qui place une ligne dans la fenêtre d'un lancement (la première renseignée).
          <strong>Reconnaissance</strong> : les en-têtes qui identifient le fichier dans le dossier partagé ; si une autre source a les mêmes, la plus précise l'emporte.
          Les colonnes non déclarées sont conservées telles quelles et restent utilisables.</p>
        <label class="field" style="margin-top:8px">Mots du nom de fichier qui départagent deux sources aux mêmes en-têtes (facultatif, séparés par des virgules)
          <input [ngModel]="e.mots_nom_fichier.join(', ')" (ngModelChange)="e.mots_nom_fichier = liste($event)" /></label>
        <div class="row" style="margin-top:14px">
          <button class="primary" (click)="enregistrer(e)">{{ nouvelle() ? 'Déclarer la source' : 'Enregistrer' }}</button>
          <button (click)="edition.set(null)">Annuler</button>
        </div>
      </div>
    }

    <div class="card">
      <div class="row" style="margin-bottom:8px"><h2 style="margin:0">Catalogue des sources</h2><span class="spacer"></span>
        @if (gere() && !edition()) { <button class="primary" (click)="declarer()">Déclarer une source</button> }</div>
      <p class="sub">Une nouvelle source se déclare ici, sans développement : ses fichiers sont ensuite reconnus et chargés comme les autres, et les modèles de campagne peuvent l'utiliser.</p>
      <table>
        <tr><th>Source</th><th>Colonnes</th><th>Reconnue par</th><th>Utilisée par</th><th></th></tr>
        @for (t of types_(); track t.code) {
          <tr [class.inactif]="!t.actif">
            <td><strong>{{ t.nom }}</strong> <span class="badge" [class.info]="t.systeme">{{ t.systeme ? 'système' : 'déclarée' }}</span>
              @if (!t.actif) { <span class="badge warn">désactivée</span> }
              @if (t.description) { <div class="sub">{{ t.description }}</div> }</td>
            <td class="sub">{{ t.colonnes.length }} colonnes · numéro : {{ libelleColonne(t, t.colonne_numero) }} · date : {{ datesDe(t) }}</td>
            <td class="sub">{{ t.signature.join(' + ') }}@if (t.mots_nom_fichier.length) { <br />nom contenant « {{ t.mots_nom_fichier[0] }} » }</td>
            <td class="sub">{{ t.utilisee_par.join(', ') || '—' }}</td>
            <td>@if (gere() && !t.systeme) {
              <button class="ghost" (click)="modifier(t)">modifier</button>
              <button class="ghost" [class.danger]="t.actif" (click)="activer(t, !t.actif)">{{ t.actif ? 'désactiver' : 'réactiver' }}</button> }</td>
          </tr>
        }
      </table>
      <p class="sub" style="margin-top:8px">Les libellés des colonnes des sources du système se règlent plus bas, dans « Correspondance des colonnes ».</p>
    </div>
  `,
  styles: `
    .form { border-top: 4px solid var(--orange); }
    .dropzone.petite { border: 2px dashed var(--border-fort); padding: 12px; font-size: 13px; background: var(--surface-2); }
    .lien { text-decoration: underline; cursor: pointer; font-weight: 700; }
    .attention { color: var(--danger-texte); display: block; margin-top: 4px; }
    td input:not([type]) { width: 100%; min-width: 120px; }
    .c { text-align: center; }
    .ex { max-width: 220px; font-size: 12px; }
    .mono { font-family: ui-monospace, Consolas, monospace; font-size: 12px; }
    tr.inactif td { opacity: .6; }
  `,
})
export class CatalogueSources {
  auth = inject(Auth);
  private http = inject(HttpClient);
  change = output<void>();
  types_ = signal<TypeSource[]>([]);
  edition = signal<TypeSource | null>(null);
  nouvelle = signal(false);
  analyse = signal<any>(null);
  message = signal('');
  erreur = signal('');
  types = TYPES;

  constructor() {
    this.charger();
  }
  gere() {
    return this.auth.peut('sources.parametrer');
  }
  charger() {
    this.http.get<TypeSource[]>('/api/sources/types').subscribe((t) => this.types_.set(t));
  }
  nomType(code: string) {
    return this.types_().find((t) => t.code === code)?.nom ?? code;
  }
  libelleColonne(t: TypeSource, cle: string | null) {
    return t.colonnes.find((c) => c.cle === cle)?.libelle ?? '—';
  }
  datesDe(t: TypeSource) {
    return t.colonnes_date.map((c) => this.libelleColonne(t, c)).join(' ou ') || '—';
  }
  liste(v: string) {
    return v.split(',').map((x) => x.trim()).filter(Boolean);
  }
  basculer(l: string[], v: string) {
    const i = l.indexOf(v);
    if (i >= 0) l.splice(i, 1);
    else l.push(v);
  }
  declarer() {
    this.nouvelle.set(true);
    this.analyse.set(null);
    this.edition.set({ code: '', nom: '', description: '', systeme: false, actif: true, colonnes: [], colonne_numero: null,
      colonnes_date: [], signature: [], mots_nom_fichier: [], utilisee_par: [] });
  }
  modifier(t: TypeSource) {
    this.nouvelle.set(false);
    this.edition.set(JSON.parse(JSON.stringify(t)));
  }
  deposerExemple(ev: DragEvent) {
    ev.preventDefault();
    const f = ev.dataTransfer?.files?.[0];
    if (f) this.analyser(f);
  }
  choisirExemple(ev: Event) {
    const input = ev.target as HTMLInputElement;
    if (input.files?.[0]) this.analyser(input.files[0]);
    input.value = '';
  }
  async analyser(f: File) {
    const fd = new FormData();
    fd.append('fichier', f);
    try {
      const a = await firstValueFrom(this.http.post<any>('/api/sources/types/analyser', fd));
      this.analyse.set(a);
      const e = this.edition()!;
      e.colonnes = a.colonnes;
      e.colonne_numero = a.colonne_numero;
      e.colonnes_date = a.colonnes_date;
      e.signature = a.signature;
      if (!e.nom) e.nom = f.name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' ');
      this.edition.set({ ...e });
    } catch (err) { this.erreur.set(messageErreur(err)); }
  }
  async enregistrer(e: TypeSource) {
    const corps = { code: this.nouvelle() ? e.code || null : e.code, nom: e.nom, description: e.description || null,
      colonnes: e.colonnes.map(({ cle, libelle, type }) => ({ cle, libelle, type })), colonne_numero: e.colonne_numero,
      colonnes_date: e.colonnes_date, signature: e.signature, mots_nom_fichier: e.mots_nom_fichier };
    try {
      const t = this.nouvelle()
        ? await firstValueFrom(this.http.post<TypeSource>('/api/sources/types', corps))
        : await firstValueFrom(this.http.put<TypeSource>(`/api/sources/types/${e.code}`, corps));
      this.edition.set(null);
      this.ok(this.nouvelle() ? `Source « ${t.nom} » déclarée : ses fichiers sont maintenant reconnus.` : `Source « ${t.nom} » enregistrée.`);
      this.charger();
      this.change.emit();
    } catch (err) { this.erreur.set(messageErreur(err)); }
  }
  async activer(t: TypeSource, actif: boolean) {
    try {
      await firstValueFrom(this.http.post(`/api/sources/types/${t.code}/activation`, { actif }));
      this.charger();
      this.change.emit();
    } catch (err) { this.erreur.set(messageErreur(err)); }
  }
  private ok(m: string) {
    this.erreur.set('');
    this.message.set(m);
    setTimeout(() => this.message.set(''), 5000);
  }
}
