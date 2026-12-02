import { HttpClient } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { messageErreur } from '../../core/auth';

type TypeChamp = 'nombre' | 'pct' | 'texte' | 'liste' | 'chiffres';
interface Champ { k: string | null; libelle: string; type: TypeChamp; unite?: string; aide?: string }
interface Groupe { cle: string; titre: string; ref: string; aide: string; champs: Champ[] }
interface Rubrique { titre: string; groupes: Groupe[] }

/** Tous les paramètres modifiables (le serveur valide chaque valeur ; « k: null » = paramètre à valeur unique). */
const RUBRIQUES: Rubrique[] = [
  {
    titre: 'Paramètres techniques',
    groupes: [
      { cle: 'dossier_partage', titre: 'Dossier partagé des exports', ref: '3.1', aide: 'SONDOO le lit sans jamais y écrire.', champs: [
        { k: 'chemin', libelle: 'Chemin vu par le serveur', type: 'texte', aide: "Vide : chemin défini à l'installation (monté dans le conteneur)." },
        { k: 'intervalle_min', libelle: 'Lecture toutes les', type: 'nombre', unite: 'min' },
      ] },
      { cle: 'securite', titre: 'Sécurité des comptes', ref: 'ENF-06', aide: 'Appliqué dès la prochaine connexion.', champs: [
        { k: 'echecs_avant_verrouillage', libelle: 'Verrouillage après', type: 'nombre', unite: 'échecs' },
        { k: 'inactivite_minutes', libelle: 'Déconnexion après', type: 'nombre', unite: 'min sans activité' },
      ] },
      { cle: 'conservation', titre: 'Conservation des exports', ref: '3.3', aide: 'Durée pendant laquelle un export reste téléchargeable.', champs: [
        { k: 'exports_jours', libelle: 'Téléchargeable pendant', type: 'nombre', unite: 'jours' },
      ] },
      { cle: 'rafraichissement_s', titre: 'Rafraîchissement des écrans de suivi', ref: '14.3', aide: 'Délai maximal entre une issue et son affichage en supervision.', champs: [
        { k: null, libelle: 'Toutes les', type: 'nombre', unite: 's' },
      ] },
    ],
  },
  {
    titre: 'Constitution des bases',
    groupes: [
      { cle: 'regles_numero', titre: 'Normalisation des numéros', ref: '5.1', aide: 'Un numéro qui ne respecte pas ces règles est rejeté au chargement.', champs: [
        { k: 'prefixes_pays', libelle: 'Préfixes pays retirés', type: 'chiffres', aide: 'Séparés par des virgules.' },
        { k: 'longueur', libelle: 'Longueur du numéro national', type: 'nombre', unite: 'chiffres' },
        { k: 'prefixes_exclus', libelle: 'Débuts de numéro exclus (« plage exclue »)', type: 'chiffres', aide: 'Séparés par des virgules.' },
      ] },
      { cle: 'majoration', titre: 'Suivi de la majoration', ref: '5.11', aide: 'Comparaison du taux de réussite prévu par la calculette et du taux observé.', champs: [
        { k: 'ecart_signale', libelle: 'Ligne signalée au-delà de', type: 'pct', unite: 'points d’écart' },
        { k: 'jours_observation', libelle: 'Taux observé sur', type: 'nombre', unite: 'derniers jours' },
      ] },
    ],
  },
  {
    titre: "File d'appel et poste agent",
    groupes: [
      { cle: 'rappel_reserve_min', titre: 'Rappels promis', ref: '7.2', aide: "Un rappel promis par un agent lui est réservé, puis il est ouvert à toute l'équipe.", champs: [
        { k: null, libelle: 'Réservé à l’agent pendant', type: 'nombre', unite: 'min' },
      ] },
      { cle: 'controle_issue_rapide_s', titre: 'Issues trop rapides', ref: '8.1', aide: 'La tentative est signalée au superviseur.', champs: [
        { k: 'pas_de_reponse', libelle: '« Pas de réponse » en moins de', type: 'nombre', unite: 's' },
        { k: 'sonde', libelle: '« Sondé » en moins de', type: 'nombre', unite: 's' },
      ] },
      { cle: 'regions', titre: 'Régions du client', ref: 'B-13', aide: 'Une par ligne.', champs: [{ k: null, libelle: 'Régions', type: 'liste' }] },
      { cle: 'langues', titre: 'Langues parlées', ref: 'B-13', aide: 'Une par ligne.', champs: [{ k: null, libelle: 'Langues', type: 'liste' }] },
    ],
  },
  {
    titre: 'Supervision',
    groupes: [
      { cle: 'alertes', titre: 'Déclencheurs des alertes', ref: '10.3', aide: 'Calculées par le serveur toutes les 5 minutes.', champs: [
        { k: 'projection_min', libelle: 'Ligne en retard : projection sous', type: 'pct', unite: '% du quota' },
        { k: 'delai_avant_projection_min', libelle: 'Pas de projection avant', type: 'nombre', unite: 'min après la validation' },
        { k: 'file_vide_min', libelle: 'File bientôt vide : moins de', type: 'nombre', unite: 'min de travail' },
        { k: 'duree_moyenne_entree_s', libelle: "Durée d'une entrée, à défaut de mesure", type: 'nombre', unite: 's' },
        { k: 'rappel_retard_min', libelle: 'Rappel en souffrance : échu depuis', type: 'nombre', unite: 'min' },
        { k: 'ecart_joignabilite', libelle: 'Joignabilité anormale : sous la moyenne de', type: 'pct', unite: 'points' },
        { k: 'min_entrees_joignabilite', libelle: '… à partir de', type: 'nombre', unite: 'entrées terminées' },
        { k: 'ecart_non_joints_agent', libelle: "Profil atypique : non-joints au-dessus de l'équipe de", type: 'pct', unite: 'points' },
        { k: 'min_tentatives_agent', libelle: '… à partir de', type: 'nombre', unite: 'tentatives' },
        { k: 'heure_donnees_manquantes', libelle: 'Données manquantes : contrôle à', type: 'nombre', unite: 'h' },
      ] },
      { cle: 'controle', titre: 'Relecture et contre-appels', ref: '10.4', aide: 'Part des questionnaires de chaque agent tirés au hasard ; essais de contre-appel (pas de réponse ou « rappelez-moi ») avant « Client injoignable », de 1 à 5.', champs: [
        { k: 'taux_relecture', libelle: 'Relire', type: 'pct', unite: '% des questionnaires' },
        { k: 'contre_appel_essais', libelle: 'Contre-appel : essais', type: 'nombre', unite: 'avant « injoignable »' },
      ] },
    ],
  },
];

@Component({
  selector: 'app-parametres',
  imports: [FormsModule],
  template: `
    <div class="page">
      <div class="page-head"><div><h1>Paramètres</h1>
        <p class="sub">Toutes les valeurs chiffrées du cahier des charges, modifiables sans développement. Chaque modification est tracée dans le journal d'audit.</p></div></div>
      @if (message()) { <div class="alert ok">{{ message() }}</div> }
      @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }
      @if (dossier(); as d) {
        <div class="alert" [class.ok]="d.accessible" [class.warn]="!d.accessible">
          Dossier partagé lu actuellement : <strong>{{ d.chemin }}</strong>, toutes les {{ d.intervalle_min }} min —
          {{ d.accessible ? 'accessible par le serveur.' : 'introuvable par le serveur : vérifiez le chemin ou le montage.' }}
        </div>
      }

      @for (r of rubriques; track r.titre) {
        <h2 class="rubrique">{{ r.titre }}</h2>
        <div class="grille">
          @for (g of r.groupes; track g.cle) {
            @if (edition()[g.cle]; as v) {
              <section class="card groupe">
                <div class="tete">
                  <h3>{{ g.titre }}</h3>
                  <span class="ref">{{ g.ref }}</span>
                  @if (modifies().includes(g.cle)) { <span class="badge warn">modifié</span> }
                </div>
                <p class="sub">{{ g.aide }}</p>
                @for (c of g.champs; track $index) {
                  <label class="champ" [class.long]="c.type === 'liste' || c.type === 'texte' || c.type === 'chiffres'">
                    <span class="lib">{{ c.libelle }}</span>
                    <span class="saisie">
                      @switch (c.type) {
                        @case ('liste') { <textarea rows="6" [(ngModel)]="v[cle(c)]"></textarea> }
                        @case ('texte') { <input [(ngModel)]="v[cle(c)]" [placeholder]="dossier()?.chemin ?? ''" /> }
                        @case ('chiffres') { <input [(ngModel)]="v[cle(c)]" /> }
                        @default { <input type="number" class="num" [(ngModel)]="v[cle(c)]" [step]="c.type === 'pct' ? 'any' : 1" min="0" /> }
                      }
                      @if (c.unite) { <span class="unite">{{ c.unite }}</span> }
                    </span>
                    @if (c.aide) { <span class="aide">{{ c.aide }}</span> }
                  </label>
                }
                <div class="row actions">
                  <button class="primary" (click)="enregistrer(g)">Enregistrer</button>
                  @if (modifies().includes(g.cle)) { <button class="ghost" (click)="retablir(g)">Valeur par défaut</button> }
                  <span class="spacer"></span>
                  <span class="sub defaut">Défaut : {{ resumeDefaut(g) }}</span>
                </div>
              </section>
            }
          }
        </div>
      }
    </div>
  `,
  styles: `
    .rubrique { font-size: 13px; text-transform: uppercase; letter-spacing: .08em; color: var(--muted); margin: 28px 0 12px; }
    .grille { display: grid; grid-template-columns: repeat(auto-fill, minmax(420px, 1fr)); gap: 16px; align-items: start; }
    .groupe { margin: 0; border-top: 4px solid #000; }
    .tete { display: flex; align-items: center; gap: 8px; }
    .tete h3 { margin: 0; font-size: 16px; }
    .ref { font-size: 11px; font-weight: 700; color: var(--muted); border: 1px solid var(--border-fort); padding: 1px 6px; }
    .champ { display: grid; grid-template-columns: 1fr auto; gap: 4px 12px; align-items: center; padding: 8px 0; border-bottom: 1px solid var(--border); }
    .champ.long { grid-template-columns: 1fr; }
    .lib { font-size: 13px; }
    .saisie { display: flex; align-items: center; gap: 8px; }
    .champ.long .saisie input, .champ.long textarea { width: 100%; }
    .unite { font-size: 12px; color: var(--muted); white-space: nowrap; }
    .aide { font-size: 12px; color: var(--muted); grid-column: 1 / -1; }
    .actions { margin-top: 14px; }
    .defaut { font-size: 12px; max-width: 220px; text-align: right; }
    @media (max-width: 960px) { .grille { grid-template-columns: 1fr; } }
  `,
})
export class Parametres {
  private http = inject(HttpClient);
  rubriques = RUBRIQUES;
  valeurs = signal<Record<string, any>>({});
  defauts = signal<Record<string, any>>({});
  modifies = signal<string[]>([]);
  dossier = signal<any>(null);
  edition = signal<Record<string, Record<string, any>>>({});
  message = signal('');
  erreur = signal('');

  constructor() {
    this.charger();
  }

  cle(c: Champ) {
    return c.k ?? '_';
  }
  private groupe(cle: string) {
    return RUBRIQUES.flatMap((r) => r.groupes).find((g) => g.cle === cle)!;
  }

  /** Valeur du serveur → valeurs affichées (parts en %, listes en texte). */
  private versEcran(g: Groupe, valeur: any): Record<string, any> {
    const e: Record<string, any> = {};
    for (const c of g.champs) {
      const v = c.k === null ? valeur : valeur?.[c.k];
      e[this.cle(c)] = c.type === 'pct' ? Math.round(v * 1000) / 10 : c.type === 'liste' ? (v ?? []).join('\n')
        : c.type === 'chiffres' ? (v ?? []).join(', ') : v;
    }
    return e;
  }
  private versServeur(g: Groupe, e: Record<string, any>): any {
    const conv = (c: Champ) => {
      const v = e[this.cle(c)];
      if (c.type === 'pct') return Number(v) / 100;
      if (c.type === 'nombre') return v === '' || v === null ? null : Number(v);
      if (c.type === 'liste') return String(v ?? '').split(/\r?\n/).map((x) => x.trim()).filter(Boolean);
      if (c.type === 'chiffres') return String(v ?? '').split(/[,;\s]+/).map((x) => x.trim()).filter(Boolean);
      return v ?? '';
    };
    if (g.champs.length === 1 && g.champs[0].k === null) return conv(g.champs[0]);
    return Object.fromEntries(g.champs.map((c) => [c.k!, conv(c)]));
  }
  resumeDefaut(g: Groupe) {
    const d = this.versEcran(g, this.defauts()[g.cle]);
    return g.champs.map((c) => {
      const v = d[this.cle(c)];
      if (c.type === 'liste') return `${String(v).split('\n').length} valeurs`;
      if (c.type === 'texte') return v || "chemin de l'installation";
      return `${v}${c.type === 'pct' ? ' %' : ''}`;
    }).join(' · ');
  }

  async charger() {
    try {
      const p = await firstValueFrom(this.http.get<any>('/api/admin/parametres'));
      this.valeurs.set(p.valeurs);
      this.defauts.set(p.defauts);
      this.modifies.set(p.modifies);
      this.dossier.set(p.dossier_effectif);
      const e: Record<string, Record<string, any>> = {};
      for (const g of RUBRIQUES.flatMap((r) => r.groupes)) e[g.cle] = this.versEcran(g, p.valeurs[g.cle]);
      this.edition.set(e);
    } catch (err) {
      this.erreur.set(messageErreur(err));
    }
  }

  private ok(m: string) {
    this.erreur.set('');
    this.message.set(m);
    setTimeout(() => this.message.set(''), 4000);
  }

  async enregistrer(g: Groupe) {
    try {
      await firstValueFrom(this.http.put(`/api/admin/parametres/${g.cle}`, { valeur: this.versServeur(g, this.edition()[g.cle]) }));
      this.ok(`« ${g.titre} » enregistré.`);
      await this.charger();
    } catch (err) {
      this.message.set('');
      // Le serveur nomme les champs par leur code : on affiche leur libellé
      let m = messageErreur(err);
      for (const c of g.champs) if (c.k) m = m.replaceAll(`« ${c.k} »`, `« ${c.libelle} »`);
      this.erreur.set(`${g.titre} : ${m}`);
    }
  }
  async retablir(g: Groupe) {
    if (!confirm(`Revenir aux valeurs par défaut pour « ${g.titre} » ?`)) return;
    await firstValueFrom(this.http.delete(`/api/admin/parametres/${g.cle}`));
    this.ok(`« ${g.titre} » revient aux valeurs par défaut.`);
    await this.charger();
  }
}
