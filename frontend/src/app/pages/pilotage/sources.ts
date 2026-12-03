import { DatePipe, DecimalPipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { Auth, messageErreur } from '../../core/auth';
import { CatalogueSources } from './catalogue-sources';

interface Lot {
  id: number; nom_fichier: string; type_source: string | null; origine: string; statut: string; charge_le: string;
  lignes_lues: number; nouvelles: number; deja_presentes: number; rejetees: number; erreurs: string | null;
}

const NOMS_COLONNES: Record<string, string> = {
  numero: 'Numéro du client', numero_case: 'Numéro du case', cree_le: 'Date de création', modifie_le: 'Date de modification (clôture)',
  groupe_traitement: 'Groupe de traitement', service: 'Service', site: 'Site', motif: 'Motif', cree_par: 'Conseiller (créé par)',
  id_conversation: 'Identifiant de conversation', canal_social: 'Canal', source: 'Source', ident: 'Identifiant Dimelo',
  content_thread_id: 'Fil de conversation (jointure)', source_type: 'Type de source Dimelo', source_name: 'Nom de la source Dimelo',
  created_at: "Date de l'intervention", interaction_id: "Identifiant d'interaction", numero_col: 'Numéro appelé', dim_attribute_1: 'Attribut 1 (identification)',
  dim_attribute_2: 'Attribut 2 (identification)', date_debut: "Début de l'appel",
};

export const TYPES_SOURCE: Record<string, string> = {
  creation: 'Créations', cloture: 'Clôtures', digital: 'Tickets digitaux', email: 'Tickets e-mail',
  dimelo: 'Interventions Dimelo', svi: 'Export SVI',
};

@Component({
  selector: 'app-sources',
  imports: [DatePipe, DecimalPipe, FormsModule, CatalogueSources],
  template: `
    <div class="page">
      <div class="page-head">
        <div>
          <h1>Données sources</h1>
          <p class="sub">Les exports du dossier partagé sont lus toutes les 5 minutes. Un fichier déjà chargé n'ajoute aucune ligne.</p>
        </div>
        <button (click)="scruter()">Lire le dossier partagé maintenant</button>
      </div>

      <div class="card">
        <div class="dropzone" [class.over]="survol()" (dragover)="$event.preventDefault(); survol.set(true)"
             (dragleave)="survol.set(false)" (drop)="deposer($event)">
          <p><strong>Glissez un export ici</strong> (Excel ou CSV), ou
            <label class="ghost lien">choisissez un fichier<input type="file" hidden accept=".xlsx,.xls,.csv,.txt" (change)="choisir($event)" /></label></p>
          <div class="row" style="justify-content:center">
            <span>Type :</span>
            <select [(ngModel)]="type">
              <option value="">Reconnu d'après les colonnes</option>
              @for (t of typesActifs(); track t.code) { <option [value]="t.code">{{ t.nom }}</option> }
            </select>
          </div>
          <p class="sub" style="margin-top:8px">Créations et clôtures ont les mêmes en-têtes : choisissez le type, ou mettez « creation » / « cloture » dans le nom du fichier. Une nouvelle source se déclare dans le catalogue ci-dessous.</p>
        </div>
        @if (enCours()) { <div class="alert info" style="margin-top:12px">Chargement en cours…</div> }
        @if (erreur()) { <div class="alert danger" style="margin-top:12px">{{ erreur() }}</div> }
      </div>

      <div class="card">
        <h2>Volumes chargés par jour</h2>
        <div class="table-wrap"><table>
          <tr><th>Source</th><th class="n">Total</th><th>Derniers jours</th></tr>
          @for (v of volumes(); track v.type) {
            <tr><td>{{ libelle(v.type) }}</td><td class="n">{{ v.total | number }}</td>
              <td class="sub">@for (j of v.par_jour.slice(0, 7); track j.jour) { <span class="jour">{{ j.jour | date: 'dd/MM' }} : {{ j.lignes | number }}</span> } @empty { aucune donnée }</td></tr>
          }
        </table></div>
      </div>

      <app-catalogue-sources (change)="chargerTypes()" />

      <div class="card">
        <h2>Historique des chargements</h2>
        <div class="table-wrap"><table>
          <tr><th>Fichier</th><th>Type</th><th>Origine</th><th>Date</th><th>Statut</th><th class="n">Lues</th><th class="n">Nouvelles</th><th class="n">Déjà présentes</th><th class="n">Rejetées</th></tr>
          @for (l of lots(); track l.id) {
            <tr>
              <td>{{ l.nom_fichier }}</td><td>{{ libelle(l.type_source) }}</td><td>{{ l.origine === 'dossier' ? 'Dossier partagé' : 'Glisser-déposer' }}</td>
              <td>{{ l.charge_le | date: 'dd/MM/yyyy HH:mm' }}</td>
              <td><span class="badge" [class.ok]="l.statut === 'charge'" [class.danger]="l.statut === 'rejete'">{{ l.statut === 'charge' ? 'Chargé' : 'Rejeté' }}</span></td>
              <td class="n">{{ l.lignes_lues | number }}</td><td class="n">{{ l.nouvelles | number }}</td><td class="n">{{ l.deja_presentes | number }}</td><td class="n">{{ l.rejetees | number }}</td>
            </tr>
            @if (l.erreurs) { <tr><td colspan="9" class="sub erreurs">{{ l.erreurs }}</td></tr> }
          } @empty { <tr><td colspan="9" class="empty">Aucun fichier chargé.</td></tr> }
        </table></div>
      </div>

      <div class="card">
        <div class="row">
          <h2 style="margin:0">Correspondance des colonnes</h2>
          <select [ngModel]="typeCorr()" (ngModelChange)="chargerCorrespondances($event)">
            @for (t of typesSysteme; track t[0]) { <option [value]="t[0]">{{ t[1] }}</option> }
          </select>
        </div>
        <p class="sub" style="margin-top:8px">Libellé de chaque colonne dans l'export. Si un export CRM, Dimelo ou Bigdata change ses en-têtes, il suffit de mettre à jour ce libellé : aucun développement n'est nécessaire.
          Les suffixes « (Connecté à) (Case) » peuvent être omis. Les autres colonnes de l'export sont conservées telles quelles.</p>
        @if (messageCorr()) { <div class="alert ok">{{ messageCorr() }}</div> }
        @if (erreurCorr()) { <div class="alert danger">{{ erreurCorr() }}</div> }
        <table>
          <tr><th>Donnée utilisée par SONDOO</th><th>Libellé dans l'export</th><th>Libellé d'origine</th></tr>
          @for (c of correspondances(); track c.colonne) {
            <tr [class.modifie]="c.libelle_export !== c.defaut">
              <td><strong>{{ nomColonne(c.colonne) }}</strong></td>
              <td><input [(ngModel)]="c.libelle_export" [disabled]="!auth.peut('sources.parametrer')" style="width:100%" /></td>
              <td class="sub">{{ c.defaut }} @if (c.libelle_export !== c.defaut && auth.peut('sources.parametrer')) { <button class="ghost" (click)="c.libelle_export = c.defaut">rétablir</button> }</td>
            </tr>
          }
        </table>
        @if (auth.peut('sources.parametrer')) {
          <div class="row" style="margin-top:12px"><button class="primary" (click)="enregistrerCorrespondances()">Enregistrer</button>
            <span class="sub">S'applique aux prochains fichiers chargés.</span></div>
        } @else { <p class="sub" style="margin-top:8px">Modifiable par le responsable des campagnes ou l'administrateur.</p> }
      </div>
    </div>
  `,
  styles: `
    .lien { color: #000; font-weight: 700; cursor: pointer; text-decoration: underline; }
    .jour { margin-right: 14px; white-space: nowrap; }
    .erreurs { white-space: pre-line; background: var(--warn-soft); color: var(--warn); }
    tr.modifie td { background: var(--orange-pale); }
  `,
})
export class Sources {
  private http = inject(HttpClient);
  lots = signal<Lot[]>([]);
  volumes = signal<{ type: string; total: number; par_jour: { jour: string; lignes: number }[] }[]>([]);
  survol = signal(false);
  enCours = signal(false);
  erreur = signal('');
  type = '';
  typesSysteme = Object.entries(TYPES_SOURCE);
  /** Toutes les sources du catalogue, y compris celles déclarées sans code. */
  catalogue = signal<{ code: string; nom: string; actif: boolean }[]>([]);
  typesActifs() {
    return this.catalogue().filter((t) => t.actif);
  }

  auth = inject(Auth);
  typeCorr = signal('cloture');
  correspondances = signal<{ colonne: string; libelle_export: string; defaut: string }[]>([]);
  messageCorr = signal('');
  erreurCorr = signal('');

  constructor() {
    this.charger();
    this.chargerTypes();
    this.chargerCorrespondances('cloture');
  }

  chargerTypes() {
    this.http.get<any[]>('/api/sources/types').subscribe((t) => this.catalogue.set(t));
    this.charger();
  }

  nomColonne(c: string) {
    return NOMS_COLONNES[c] ?? c;
  }

  chargerCorrespondances(type: string) {
    this.typeCorr.set(type);
    this.erreurCorr.set('');
    this.http.get<any[]>(`/api/sources/correspondances/${type}`).subscribe((c) => this.correspondances.set(c));
  }

  async enregistrerCorrespondances() {
    const corps = this.correspondances().map(({ colonne, libelle_export }) => ({ colonne, libelle_export: libelle_export.trim() }));
    if (corps.some((c) => !c.libelle_export)) {
      this.erreurCorr.set('Chaque donnée doit avoir un libellé.');
      return;
    }
    try {
      this.correspondances.set(await firstValueFrom(this.http.put<any[]>(`/api/sources/correspondances/${this.typeCorr()}`, corps)));
      this.erreurCorr.set('');
      this.messageCorr.set(`Correspondance « ${this.libelle(this.typeCorr())} » enregistrée.`);
      setTimeout(() => this.messageCorr.set(''), 4000);
    } catch (e) {
      this.erreurCorr.set(messageErreur(e));
    }
  }

  libelle(t: string | null) {
    return t ? TYPES_SOURCE[t] ?? this.catalogue().find((x) => x.code === t)?.nom ?? t : '—';
  }

  charger() {
    this.http.get<Lot[]>('/api/sources/lots').subscribe((l) => this.lots.set(l));
    this.http.get<Record<string, any>>('/api/sources/volumes').subscribe((v) =>
      this.volumes.set(Object.entries(v).map(([type, x]) => ({ type, ...x }))),
    );
  }

  deposer(ev: DragEvent) {
    ev.preventDefault();
    this.survol.set(false);
    this.envoyer(Array.from(ev.dataTransfer?.files ?? []));
  }

  choisir(ev: Event) {
    const input = ev.target as HTMLInputElement;
    this.envoyer(Array.from(input.files ?? []));
    input.value = '';
  }

  async envoyer(fichiers: File[]) {
    this.erreur.set('');
    this.enCours.set(true);
    for (const f of fichiers) {
      const fd = new FormData();
      fd.append('fichier', f);
      if (this.type) fd.append('type_source', this.type);
      try {
        await firstValueFrom(this.http.post('/api/sources/televerser', fd));
      } catch (e) {
        this.erreur.set(`${f.name} : ${messageErreur(e)}`);
      }
    }
    this.enCours.set(false);
    this.charger();
  }

  scruter() {
    this.http.post<Lot[]>('/api/sources/scruter', {}).subscribe({ next: () => this.charger(), error: (e) => this.erreur.set(messageErreur(e)) });
  }
}
