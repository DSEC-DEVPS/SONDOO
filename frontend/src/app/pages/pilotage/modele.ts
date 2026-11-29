import { DatePipe, DecimalPipe, JsonPipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';
import { Auth, messageErreur } from '../../core/auth';
import { ListeCampagnes, dateParDefaut } from '../../core/campagnes';
import { Champ, ConditionModele } from '../../shared/condition-modele';

interface SourceCat { code: string; nom: string; systeme: boolean; actif: boolean; colonnes: { cle: string; libelle: string; type: string }[]; colonnes_date: string[] }

const STRATEGIES_AIDE: Record<string, string> = {
  echantillon: 'Chaque ligne de la calculette reçoit son échantillon, plafonné au disponible. Les lignes « tout prendre » reçoivent tout.',
  capacite_prorata: 'La capacité du jour est répartie : chaque ligne reçoit son échantillon, puis le reste au prorata du groupe et du sous-groupe (« service site »).',
  capacite_planchers: 'Les lignes à plancher sont servies d’abord (au moins leur plancher), puis le reste de la capacité va aux lignes de la calculette.',
  tous: 'Tous les clients éligibles sont retenus, sans calculette.',
  volume: 'Le nombre de clients est choisi à chaque lancement (une valeur par défaut se règle dans la campagne).',
};

/** Éditeur d'un modèle de campagne : les étapes d'un lancement, sans code, avec un aperçu à blanc. */
@Component({
  selector: 'app-modele',
  imports: [FormsModule, RouterLink, DatePipe, DecimalPipe, JsonPipe, ConditionModele],
  template: `
    <div class="page">
      @if (fiche(); as m) {
        <div class="page-head">
          <div>
            <p class="sub"><a routerLink="/modeles">Modèles de campagne</a></p>
            <h1>{{ m.nom }}</h1>
            <p class="sub">{{ m.description }}</p>
          </div>
          <div class="row">
            @if (brouillon()) { <span class="badge warn">Brouillon v{{ version()?.numero }}</span> }
            @else if (version()) { <span class="badge ok">Version {{ version()?.numero }} publiée</span> }
            @if (peutModifier() && !brouillon()) { <button class="primary" (click)="nouveauBrouillon()">Modifier (nouveau brouillon)</button> }
          </div>
        </div>
        @if (message()) { <div class="alert ok">{{ message() }}</div> }
        @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }
        @if (!brouillon() && m.campagnes.length) {
          <div class="alert info">Utilisé par {{ m.campagnes.length }} campagne(s) : {{ nomsCampagnes() }}. Une nouvelle version ne change que les lancements calculés après sa publication.</div>
        }

        @if (d) {
          <div class="tabs">
            @for (o of onglets; track o[0]) { <button [class.active]="onglet() === o[0]" (click)="onglet.set(o[0])">{{ o[1] }}</button> }
          </div>

          @switch (onglet()) {
            @case ('deroule') {
              <!-- 1. Sources -->
              <div class="card etape">
                <h2><span class="pastille-etape">1</span> Sources et fenêtre de dates</h2>
                <p class="sub">Les lignes lues pour la date de référence d'un lancement. Plusieurs sources se cumulent (par ex. clôtures et créations).</p>
                <table>
                  <tr><th>Source</th><th class="n">Jours lus</th><th>Date utilisée</th><th>Plus récent d'un même client selon</th><th>Libellé dans l'entonnoir</th><th></th></tr>
                  @for (s of d.sources; track $index; let i = $index) {
                    <tr>
                      <td><select [(ngModel)]="s.source" (ngModelChange)="changerSource(s)" [disabled]="ro()">
                        @for (c of sourcesCatalogue(); track c.code) { <option [value]="c.code" [disabled]="!c.actif">{{ c.nom }}</option> }</select></td>
                      <td class="n"><input type="number" class="num" min="1" max="31" [(ngModel)]="s.fenetre.jours" [disabled]="ro()" /></td>
                      <td>@for (c of colonnesDate(s.source); track c.cle) {
                        <label class="chk"><input type="checkbox" [checked]="s.fenetre.colonnes.includes(c.cle)" (change)="basculerDate(s.fenetre.colonnes, c.cle)" [disabled]="ro() || !estSysteme(s.source)" /> {{ c.libelle }}</label> }
                        <div class="sub">la première renseignée</div></td>
                      <td>@for (c of colonnesDate(s.source); track c.cle) {
                        <label class="chk"><input type="checkbox" [checked]="(s.recence ?? []).includes(c.cle)" (change)="basculerDate(s.recence, c.cle)" [disabled]="ro()" /> {{ c.libelle }}</label> }</td>
                      <td><input [(ngModel)]="s.libelle" [disabled]="ro()" /></td>
                      <td>@if (!ro()) { <button class="ghost danger" (click)="retirer(d.sources, i)">retirer</button> }</td>
                    </tr>
                  }
                </table>
                @if (!ro()) { <button class="ghost" (click)="ajouterSource()">+ ajouter une source</button> }
                <div class="row" style="margin-top:12px">
                  <label class="field">Date de référence proposée
                    <select [(ngModel)]="d.date_par_defaut" [disabled]="ro()"><option value="veille">La veille</option><option value="semaine_precedente">Le lundi de la semaine précédente</option></select></label>
                  <label class="field">Données attendues
                    <select [(ngModel)]="d.completude.mode" [disabled]="ro()"><option value="chaque">chaque source doit être chargée</option><option value="une_au_moins">au moins une source chargée</option></select></label>
                </div>
              </div>

              <!-- 2. Jointure -->
              <div class="card etape">
                <h2><span class="pastille-etape">2</span> Jointure avec une autre source <span class="sub">facultatif</span></h2>
                <label class="chk"><input type="checkbox" [checked]="!!d.jointure" (change)="basculerJointure()" [disabled]="ro()" /> Compléter chaque ligne avec la ligne la plus récente d'une autre source</label>
                @if (d.jointure; as j) {
                  <div class="row" style="margin-top:10px">
                    <label class="field">Source jointe <select [(ngModel)]="j.source" [disabled]="ro()">@for (c of sourcesCatalogue(); track c.code) { <option [value]="c.code">{{ c.nom }}</option> }</select></label>
                    <label class="field">Colonne commune (sources) <select [(ngModel)]="j.colonne" [disabled]="ro()">@for (c of champsSources(); track c.cle) { <option [value]="c.cle">{{ c.libelle }}</option> }</select></label>
                    <label class="field">… égale à (source jointe) <select [(ngModel)]="j.colonne_jointe" [disabled]="ro()">@for (c of colonnes(j.source); track c.cle) { <option [value]="c.cle">{{ c.libelle }}</option> }</select></label>
                    <label class="field">Plus récente selon <select [(ngModel)]="j.recence" [disabled]="ro()"><option [ngValue]="null">—</option>@for (c of colonnesDate(j.source); track c.cle) { <option [value]="c.cle">{{ c.libelle }}</option> }</select></label>
                  </div>
                  <p class="sub">Si rien n'est trouvé, la ligne garde ses propres valeurs. Les colonnes jointes s'utilisent dans les champs calculés.</p>
                }
              </div>

              <!-- 3. Champs calculés -->
              <div class="card etape">
                <h2><span class="pastille-etape">3</span> Champs calculés <span class="sub">facultatif</span></h2>
                <p class="sub">Un champ prend la première valeur renseignée d'une liste (colonne jointe, colonne de la ligne, valeur selon la source…), puis peut être normalisé.</p>
                @for (ch of champsCalcules(); track ch.nom) {
                  <div class="champ-calc">
                    <div class="row"><strong>{{ ch.nom }}</strong> =
                      <span class="sub">premier non vide parmi</span>
                      <span class="spacer"></span>
                      @if (!ro()) { <button class="ghost danger" (click)="retirerChamp(ch.nom)">retirer le champ</button> }</div>
                    @for (x of ch.expr.premier_non_vide ?? []; track $index; let k = $index) {
                      <div class="row">
                        <select [ngModel]="typeElement(x)" (ngModelChange)="changerTypeElement(ch.expr.premier_non_vide, k, $event)" [disabled]="ro()">
                          <option value="colonne">colonne de la ligne</option><option value="jointe">colonne jointe</option>
                          <option value="valeur">valeur fixe</option><option value="selon_source">valeur selon la source</option></select>
                        @switch (typeElement(x)) {
                          @case ('colonne') { <select [(ngModel)]="x.colonne" [disabled]="ro()">@for (c of champsSources(); track c.cle) { <option [value]="c.cle">{{ c.libelle }}</option> }</select> }
                          @case ('jointe') { <select [(ngModel)]="x.jointe" [disabled]="ro()">@for (c of colonnes(d.jointure?.source); track c.cle) { <option [value]="c.cle">{{ c.libelle }}</option> }</select> }
                          @case ('valeur') { <input [(ngModel)]="x.valeur" [disabled]="ro()" /> }
                          @case ('selon_source') { @for (s of d.sources; track s.source) { <label class="field petit">{{ nomSource(s.source) }} <input [(ngModel)]="x.selon_source[s.source]" [disabled]="ro()" /></label> } }
                        }
                        @if (!ro()) { <button class="ghost danger" (click)="retirer(ch.expr.premier_non_vide, k)">retirer</button> }
                      </div>
                    }
                    @if (!ro()) { <button class="ghost" (click)="ch.expr.premier_non_vide.push({ colonne: champsSources()[0]?.cle })">+ ajouter une valeur</button> }
                    <div class="row" style="margin-top:6px">
                      <label class="chk"><input type="checkbox" [checked]="!!ch.expr.normaliser" (change)="basculerNormalisation(ch.expr)" [disabled]="ro()" /> Normaliser le libellé</label>
                      @if (ch.expr.normaliser; as n) {
                        <label class="chk"><input type="checkbox" [(ngModel)]="n.majuscule_initiale" [disabled]="ro()" /> Majuscule initiale</label>
                        <label class="field petit">Renommages modifiables par la campagne
                          <select [ngModel]="n.renommer?.param ?? ''" (ngModelChange)="n.renommer = $event ? { param: $event } : undefined" [disabled]="ro()">
                            <option value="">aucun</option>@for (p of parametresDeType('renommages'); track p.cle) { <option [value]="p.cle">réglage « {{ p.libelle }} »</option> }</select></label>
                        <label class="field petit">Synonymes (un par ligne : reçu = devient)
                          <textarea rows="3" [ngModel]="texteSynonymes(n)" (ngModelChange)="majSynonymes(n, $event)" [disabled]="ro()"></textarea></label>
                      }
                    </div>
                  </div>
                }
                @if (!ro()) { <div class="row"><input [(ngModel)]="nouveauChamp" placeholder="nom du champ (ex. canal)" /><button class="ghost" [disabled]="!nouveauChamp.trim()" (click)="ajouterChamp()">+ ajouter un champ calculé</button></div> }
              </div>

              <!-- 4. Découpage -->
              <div class="card etape">
                <h2><span class="pastille-etape">4</span> Découpage en lignes de quota</h2>
                <div class="row">
                  <label class="chk"><input type="radio" name="dec" [checked]="d.decoupage.type !== 'correspondance'" (change)="typeDecoupage('regles')" [disabled]="ro()" /> Règles « si … alors ligne X », puis un cas par défaut</label>
                  <label class="chk"><input type="radio" name="dec" [checked]="d.decoupage.type === 'correspondance'" (change)="typeDecoupage('correspondance')" [disabled]="ro()" /> Table de correspondance (valeur → ligne de la calculette)</label>
                </div>
                @if (d.decoupage.type === 'correspondance') {
                  <div class="row" style="margin-top:10px">
                    <label class="field">Valeur rattachée <select [(ngModel)]="d.decoupage.champ" [disabled]="ro()">@for (c of champsAvantDecoupage(); track c.cle) { <option [value]="c.cle">{{ c.libelle }}</option> }</select></label>
                    @for (s of d.sources; track s.source) {
                      <label class="field">Valeur inconnue dans « {{ nomSource(s.source) }} »
                        <select [ngModel]="d.decoupage.inconnue?.[s.source] ?? 'rejeter'" (ngModelChange)="majInconnue(s.source, $event)" [disabled]="ro()">
                          <option value="rejeter">écarter la ligne</option><option value="bloquer">bloquer le lancement</option></select></label>
                    }
                  </div>
                  <p class="sub">La table elle-même se remplit dans chaque campagne (onglet « Correspondances »). Une valeur rattachée pour une autre source n'est jamais bloquante.</p>
                } @else {
                  @for (r of d.decoupage.regles; track $index; let i = $index) {
                    <div class="regle">
                      <div class="row"><strong>Règle {{ i + 1 }}</strong><span class="spacer"></span>
                        @if (!ro()) { <button class="ghost" [disabled]="i === 0" (click)="deplacer(d.decoupage.regles, i, -1)">↑</button>
                          <button class="ghost danger" (click)="retirer(d.decoupage.regles, i)">retirer</button> }</div>
                      <app-condition-modele [(condition)]="r.si" [champs]="champsAvantDecoupage()" [parametres]="d.parametres" [lectureSeule]="ro()" />
                      <div class="row">Alors ligne <input [(ngModel)]="r.ligne" [disabled]="ro()" />
                        @if (d.bases) { base <select [(ngModel)]="r.base" [disabled]="ro()"><option [ngValue]="undefined">—</option>@for (b of d.bases.liste; track b) { <option [value]="b">{{ b }}</option> }</select> }</div>
                    </div>
                  }
                  @if (!ro()) { <button class="ghost" (click)="ajouterRegle()">+ ajouter une règle</button> }
                  <div class="regle defaut">
                    <strong>{{ d.decoupage.regles.length ? 'Sinon' : 'Toutes les lignes' }}</strong>
                    <div class="row">
                      <select [ngModel]="typeDefaut()" (ngModelChange)="changerDefaut($event)" [disabled]="ro()">
                        <option value="ligne">une ligne fixe</option><option value="champ">la valeur d'un champ</option>
                        <option value="calculette">la ligne de la calculette qui porte ce nom</option></select>
                      @switch (typeDefaut()) {
                        @case ('ligne') { <input [(ngModel)]="d.decoupage.defaut.ligne" [disabled]="ro()" placeholder="nom de la ligne" /> }
                        @case ('champ') { <select [(ngModel)]="d.decoupage.defaut.champ" [disabled]="ro()">@for (c of champsAvantDecoupage(); track c.cle) { <option [value]="c.cle">{{ c.libelle }}</option> }</select>
                          <label class="chk"><input type="checkbox" [(ngModel)]="d.decoupage.defaut.tout_prendre" [disabled]="ro()" /> tout prendre</label> }
                        @case ('calculette') { <input [(ngModel)]="d.decoupage.defaut.calculette" [disabled]="ro()" placeholder="{service} {site}" />
                          <span class="sub">Variables : {{ variablesColonnes() }}</span> }
                      }
                      @if (d.bases) { base <select [(ngModel)]="d.decoupage.defaut.base" [disabled]="ro()"><option [ngValue]="undefined">—</option>@for (b of d.bases.liste; track b) { <option [value]="b">{{ b }}</option> }</select> }
                    </div>
                    @if (typeDefaut() !== 'ligne') { <label class="field petit">Motif de rejet si aucune ligne ne correspond <input [(ngModel)]="d.decoupage.defaut.rejet" [disabled]="ro()" /></label> }
                  </div>
                }
              </div>

              <!-- 5. Filtres -->
              <div class="card etape">
                <h2><span class="pastille-etape">5</span> Filtres</h2>
                <p class="sub">Appliqués après le découpage, dans l'ordre. Chaque ligne écartée est comptée sous son motif dans l'entonnoir.</p>
                @for (f of d.filtres; track $index; let i = $index) {
                  <div class="regle">
                    <div class="row">
                      <select [(ngModel)]="f.action" [disabled]="ro()"><option value="garder">Garder seulement si</option><option value="exclure">Exclure si</option></select>
                      <span class="spacer"></span>
                      <label class="field petit">Motif dans l'entonnoir <input [(ngModel)]="f.rejet" [disabled]="ro()" /></label>
                      @if (!ro()) { <button class="ghost danger" (click)="retirer(d.filtres, i)">retirer</button> }
                    </div>
                    <app-condition-modele [(condition)]="f.si" [champs]="champsFiltres()" [parametres]="d.parametres" [lectureSeule]="ro()" />
                  </div>
                } @empty { <p class="sub">Aucun filtre.</p> }
                @if (!ro()) { <button class="ghost" (click)="d.filtres.push({ action: 'garder', rejet: 'filtre', si: null })">+ ajouter un filtre</button> }
              </div>

              <!-- 6. Données du ticket -->
              <div class="card etape">
                <h2><span class="pastille-etape">6</span> Données gardées sur l'entrée</h2>
                <p class="sub">Elles s'affichent au poste agent et servent de variables dans les questionnaires, par exemple <code>{{ '{' }}motif{{ '}' }}</code>.</p>
                <table>
                  <tr><th>Variable</th><th>Valeur</th><th></th></tr>
                  @for (x of donnees(); track x.nom) {
                    <tr><td><code>{{ '{' + x.nom + '}' }}</code></td>
                      <td class="row">
                        <select [ngModel]="typeDonnee(x.expr)" (ngModelChange)="changerTypeDonnee(x.nom, $event)" [disabled]="ro()">
                          <option value="colonne">colonne</option><option value="date_jj">date (jj/mm/aaaa)</option><option value="champ">champ calculé ou ligne</option><option value="valeur">valeur fixe</option></select>
                        @switch (typeDonnee(x.expr)) {
                          @case ('colonne') { <select [(ngModel)]="x.expr.colonne" [disabled]="ro()">@for (c of champsSources(); track c.cle) { <option [value]="c.cle">{{ c.libelle }}</option> }</select> }
                          @case ('date_jj') { @for (c of toutesDates(); track c.cle) { <label class="chk"><input type="checkbox" [checked]="x.expr.date_jj.colonnes.includes(c.cle)" (change)="basculerDate(x.expr.date_jj.colonnes, c.cle)" [disabled]="ro()" /> {{ c.libelle }}</label> } }
                          @case ('champ') { <select [(ngModel)]="x.expr.champ" [disabled]="ro()">@for (c of champsCalculesEtLigne(); track c.cle) { <option [value]="c.cle">{{ c.libelle }}</option> }</select> }
                          @case ('valeur') { <input [(ngModel)]="x.expr.valeur" [disabled]="ro()" /> }
                        }
                      </td>
                      <td>@if (!ro()) { <button class="ghost danger" (click)="retirerDonnee(x.nom)">retirer</button> }</td></tr>
                  }
                </table>
                @if (!ro()) { <div class="row" style="margin-top:8px"><input [(ngModel)]="nouvelleDonnee" placeholder="nom (ex. offre)" /><button class="ghost" [disabled]="!nouvelleDonnee.trim()" (click)="ajouterDonnee()">+ ajouter une donnée</button></div> }
              </div>

              <!-- 7. Exclusions -->
              <div class="card etape">
                <h2><span class="pastille-etape">7</span> Doublons</h2>
                <p class="sub">Numéros invalides, DEJA SONDE et numéros PERMANENT sont toujours écartés, comme pour toutes les campagnes.</p>
                <div class="row">
                  <label class="field">Un client est compté une fois
                    <select [(ngModel)]="d.dedoublonnage" [disabled]="ro()"><option value="numero">par numéro</option><option value="source_numero">par numéro et par source</option></select></label>
                  <label class="field">À la validation, un numéro est retenu
                    <select [(ngModel)]="d.unicite" [disabled]="ro()"><option value="numero">une seule fois</option><option value="numero_ligne">une fois par ligne (par ex. par canal)</option></select></label>
                </div>
              </div>

              <!-- 8. Dimensionnement -->
              <div class="card etape">
                <h2><span class="pastille-etape">8</span> Dimensionnement</h2>
                <div class="strategies">
                  @for (s of catalogue()?.strategies ?? []; track s.code) {
                    <label class="strategie" [class.on]="d.dimensionnement.strategie === s.code">
                      <input type="radio" name="strat" [checked]="d.dimensionnement.strategie === s.code" (change)="changerStrategie(s.code)" [disabled]="ro()" />
                      <span><strong>{{ s.libelle }}</strong><br /><span class="sub">{{ aide(s.code) }}</span></span></label>
                  }
                </div>
                @if (d.dimensionnement.strategie === 'capacite_prorata') {
                  <label class="field" style="margin-top:10px">Sous-groupes répartis au prorata (la fin du nom de ligne, séparés par des virgules)
                    <input [ngModel]="(d.dimensionnement.sous_groupes_repartis ?? []).join(', ')" (ngModelChange)="d.dimensionnement.sous_groupes_repartis = liste($event)" [disabled]="ro()" /></label>
                }
                @if (d.dimensionnement.strategie === 'capacite_planchers') {
                  <label class="field" style="margin-top:10px">Lignes à plancher (données par les règles du découpage)
                    <input [ngModel]="(d.dimensionnement.planchers ?? []).join(', ')" (ngModelChange)="d.dimensionnement.planchers = liste($event)" [disabled]="ro()" /></label>
                }
                <div style="margin-top:14px">
                  <label class="chk"><input type="checkbox" [checked]="!!d.bases" (change)="basculerBases()" [disabled]="ro()" /> Un questionnaire par base (comme au SVI)</label>
                  @if (d.bases; as b) {
                    <div class="row" style="margin-top:6px">
                      <label class="field">Bases <input [ngModel]="b.liste.join(', ')" (ngModelChange)="b.liste = liste($event)" [disabled]="ro()" /></label>
                      <label class="field">Base par défaut <select [(ngModel)]="b.defaut" [disabled]="ro()">@for (x of b.liste; track x) { <option [value]="x">{{ x }}</option> }</select></label>
                    </div>
                    <p class="sub">La base d'une ligne est celle donnée par la règle du découpage qui la produit ; sinon la base par défaut.</p>
                  }
                </div>
              </div>
            }

            @case ('reglages') {
              <div class="card">
                <h2>Réglages propres à chaque campagne</h2>
                <p class="sub">Un réglage est une valeur que chaque campagne de ce modèle choisit (un mot du motif, une liste de groupes…). Les filtres et les règles l'utilisent comme « réglage ».</p>
                <table>
                  <tr><th>Nom interne</th><th>Libellé affiché</th><th>Type</th><th>Valeur par défaut</th><th></th></tr>
                  @for (p of d.parametres; track $index; let i = $index) {
                    <tr><td><input [(ngModel)]="p.cle" [disabled]="ro()" /></td><td><input [(ngModel)]="p.libelle" [disabled]="ro()" style="width:100%" /></td>
                      <td><select [ngModel]="p.type" (ngModelChange)="changerTypeParametre(p, $event)" [disabled]="ro()">@for (t of typesParametre; track t[0]) { <option [value]="t[0]">{{ t[1] }}</option> }</select></td>
                      <td>@switch (p.type) {
                        @case ('liste') { <input [ngModel]="(p.defaut ?? []).join(', ')" (ngModelChange)="p.defaut = liste($event)" [disabled]="ro()" /> }
                        @case ('booleen') { <input type="checkbox" [(ngModel)]="p.defaut" [disabled]="ro()" /> }
                        @case ('nombre') { <input type="number" class="num" [(ngModel)]="p.defaut" [disabled]="ro()" /> }
                        @case ('renommages') { <span class="sub">{{ p.defaut | json }}</span> }
                        @default { <input [(ngModel)]="p.defaut" [disabled]="ro()" /> }
                      }</td>
                      <td>@if (!ro()) { <button class="ghost danger" (click)="retirer(d.parametres, i)">retirer</button> }</td></tr>
                  } @empty { <tr><td colspan="5" class="empty">Aucun réglage.</td></tr> }
                </table>
                @if (!ro()) { <button class="ghost" (click)="d.parametres.push({ cle: 'nouveau_reglage', libelle: 'Nouveau réglage', type: 'texte', defaut: '' })">+ ajouter un réglage</button> }
              </div>
              <div class="card">
                <h2>Libellés de l'entonnoir et des alertes</h2>
                <div class="row">
                  <label class="field">Étape de chargement <input [(ngModel)]="d.entonnoir.chargement" [disabled]="ro()" style="min-width:320px" /></label>
                  <label class="chk"><input type="checkbox" [(ngModel)]="d.entonnoir.detail_chargement" [disabled]="ro()" /> détail par source</label>
                  <label class="field">Étape de sélection <input [(ngModel)]="d.entonnoir.selection" [disabled]="ro()" style="min-width:320px" /></label>
                  <label class="field">Détail de la sélection <select [(ngModel)]="d.entonnoir.detail_selection" [disabled]="ro()"><option [ngValue]="undefined">aucun</option><option value="base">par base</option><option value="jointure">lignes jointes</option></select></label>
                </div>
                <p class="sub">Variables possibles : <code>{{ '{debut}' }}</code>, <code>{{ '{fin}' }}</code>, <code>{{ '{jour}' }}</code> et les réglages, par exemple <code>{{ '{' }}{{ d.parametres[0]?.cle ?? 'reglage' }}{{ '}' }}</code>.</p>
                @for (s of d.sources; track s.source) {
                  <label class="field" style="margin-top:8px">Alerte si « {{ nomSource(s.source) }} » n'est pas chargée <input [(ngModel)]="s.absence" [disabled]="ro()" style="width:100%" /></label>
                }
                @if (d.completude.mode === 'une_au_moins') {
                  <label class="field" style="margin-top:8px">Alerte si aucune source n'est chargée <input [(ngModel)]="d.completude.message" [disabled]="ro()" style="width:100%" /></label>
                }
              </div>
            }

            @case ('apercu') {
              <div class="card">
                <h2>Aperçu à blanc</h2>
                <p class="sub">Fait tourner {{ brouillon() ? 'ce brouillon' : 'cette version' }} sur les données d'une campagne et d'une date : entonnoir, grille et exemples d'entrées. Rien n'est créé.
                  @if (brouillon() && modifie()) { <strong>Enregistrez d'abord le brouillon pour tester vos dernières modifications.</strong> }</p>
                <div class="row">
                  <label class="field">Campagne (ses réglages et sa calculette) <select [(ngModel)]="apercuCampagne">@for (c of campagnesApercu(); track c.id) { <option [ngValue]="c.id">{{ c.nom }}</option> }</select></label>
                  <label class="field">Date de référence <input type="date" [(ngModel)]="apercuDate" /></label>
                  <label class="field">Capacité <input type="number" class="num" [(ngModel)]="apercuCapacite" placeholder="défaut" /></label>
                  <label class="field">Volume <input type="number" class="num" [(ngModel)]="apercuVolume" placeholder="défaut" /></label>
                  <button class="primary" style="align-self:flex-end" [disabled]="!apercuCampagne" (click)="lancerApercu()">Faire tourner</button>
                </div>
              </div>
              @if (apercu(); as a) {
                @if (a.erreurs?.length) { <div class="alert danger">@for (e of a.erreurs; track $index) { <div>{{ e }}</div> }</div> }
                @else {
                  @for (x of a.completude; track $index) { <div class="alert warn">{{ x }}</div> }
                  @for (x of a.blocages; track $index) { <div class="alert danger">Bloquant : {{ x }}</div> }
                  @for (x of a.alertes; track $index) { <div class="alert warn">{{ x }}</div> }
                  <div class="grid-2">
                    <div class="card">
                      <h2>Entonnoir du {{ a.date_reference | date: 'dd/MM/yyyy' }}</h2>
                      <table>@for (e of a.entonnoir; track $index) {
                        <tr><td>{{ e.etape }}@if (e.detail) { <div class="sub">@for (k of entrees(e.detail); track k[0]) { {{ k[0] }} : {{ k[1] | number }} · } </div> }
                          @if (e.rejets) { <div class="sub rejet">@for (k of entrees(e.rejets); track k[0]) { − {{ k[1] | number }} {{ k[0] }} · } </div> }</td>
                          <td class="n"><strong>{{ e.lignes | number }}</strong></td></tr> }</table>
                    </div>
                    <div class="card">
                      <h2>Grille</h2>
                      <table><tr><th>Ligne</th><th class="n">Échantillon</th><th class="n">Disponible</th><th class="n">Quota</th></tr>
                        @for (l of a.grille; track l.ligne) { <tr><td>{{ l.ligne }} @if (l.tout_prendre) { <span class="badge">tout prendre</span> }</td><td class="n">{{ l.echantillon }}</td><td class="n">{{ l.disponible | number }}</td><td class="n"><strong>{{ l.quota_calcule | number }}</strong></td></tr> }
                        <tr class="total"><td>Total</td><td></td><td class="n">{{ somme(a.grille, 'disponible') | number }}</td><td class="n">{{ somme(a.grille, 'quota_calcule') | number }}</td></tr></table>
                    </div>
                  </div>
                  <div class="card">
                    <h2>Exemples d'entrées</h2>
                    <table><tr><th>Ligne</th><th>Numéro</th><th>Données</th></tr>
                      @for (x of a.exemples; track $index) { <tr><td>{{ x.ligne }}</td><td class="mono">{{ x.numero }}</td><td class="sub">@for (k of entrees(x.donnees); track k[0]) { <span class="kv">{{ k[0] }} : <strong>{{ k[1] ?? '—' }}</strong></span> }</td></tr> }
                      @empty { <tr><td colspan="3" class="empty">Aucun client éligible.</td></tr> }</table>
                  </div>
                }
              }
            }

            @case ('json') {
              <div class="card">
                <h2>Mode JSON avancé</h2>
                <p class="sub">La définition complète du modèle. Utile pour une condition imbriquée ou pour copier un modèle d'une installation à l'autre.</p>
                <textarea class="json" rows="28" [(ngModel)]="texteJson" [disabled]="ro()"></textarea>
                @if (!ro()) { <div class="row" style="margin-top:8px"><button (click)="appliquerJson()">Appliquer</button></div> }
              </div>
            }

            @case ('versions') {
              <div class="card">
                <h2>Versions</h2>
                <table><tr><th>Version</th><th>Statut</th><th>Créée le</th><th>Publiée le</th><th>Commentaire</th></tr>
                  @for (v of m.versions; track v.id) { <tr><td>v{{ v.numero }}</td><td>{{ statut(v.statut) }}</td><td>{{ v.cree_le | date: 'dd/MM/yyyy HH:mm' }}</td><td>{{ v.publiee_le | date: 'dd/MM/yyyy HH:mm' }}</td><td class="sub">{{ v.commentaire }}</td></tr> }</table>
                <p class="sub" style="margin-top:8px">Chaque lancement garde la définition de la version en vigueur à son calcul, pour le rejeu du tirage.</p>
              </div>
              @if (peutModifier()) {
                <div class="card">
                  <h2>Identité du modèle</h2>
                  <div class="row">
                    <label class="field">Nom <input [(ngModel)]="identite.nom" style="min-width:320px" /></label>
                    <label class="chk"><input type="checkbox" [(ngModel)]="identite.actif" /> Actif</label>
                  </div>
                  <label class="field" style="margin-top:8px">Description <input [(ngModel)]="identite.description" style="width:100%" /></label>
                  <button style="margin-top:10px" (click)="enregistrerIdentite()">Enregistrer</button>
                </div>
              }
            }
          }

          @if (brouillon()) {
            <div class="barre">
              @if (erreurs().length) {
                <div class="erreurs"><strong>À corriger avant de publier :</strong>
                  <ul>@for (e of erreurs(); track $index) { <li>{{ e }}</li> }</ul></div>
              } @else if (verifie()) { <span class="badge ok">Modèle cohérent</span> }
              <span class="spacer"></span>
              <input [(ngModel)]="commentaire" placeholder="Commentaire de version (facultatif)" style="min-width:260px" />
              <button (click)="abandonner()" class="ghost danger">Abandonner le brouillon</button>
              <button (click)="enregistrer()">Enregistrer le brouillon</button>
              <button class="primary" (click)="publier()">Publier</button>
            </div>
          }
        }
      }
    </div>
  `,
  styles: `
    .etape h2 { display: flex; align-items: center; gap: 10px; }
    .pastille-etape { display: inline-flex; width: 26px; height: 26px; align-items: center; justify-content: center; background: var(--noir); color: #fff; font-size: 13px; }
    .chk { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; margin-right: 12px; }
    td .chk { display: flex; margin: 2px 0; }
    .regle, .champ-calc { border-left: 3px solid var(--border-fort); padding: 8px 12px; margin: 10px 0; background: var(--surface-2); }
    .regle.defaut { border-left-color: var(--orange); }
    .regle .row, .champ-calc .row { margin: 6px 0; }
    .field.petit { font-size: 11px; }
    .field.petit input, .field.petit select, .field.petit textarea { font-size: 13px; }
    .strategies { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 8px; }
    .strategie { display: flex; gap: 10px; padding: 10px; border: 1px solid var(--border); cursor: pointer; align-items: flex-start; }
    .strategie.on { border: 2px solid var(--orange); background: var(--orange-pale); }
    .barre { position: sticky; bottom: 0; background: #fff; border-top: 4px solid var(--orange); padding: 12px 16px; display: flex; gap: 8px;
      align-items: center; flex-wrap: wrap; box-shadow: 0 -4px 12px rgba(0,0,0,.06); z-index: 5; }
    .erreurs { color: var(--danger-texte); font-size: 13px; max-width: 60%; }
    .erreurs ul { margin: 4px 0 0; padding-left: 18px; }
    textarea.json { width: 100%; font-family: ui-monospace, Consolas, monospace; font-size: 12px; }
    .rejet { color: var(--danger-texte); }
    .kv { margin-right: 10px; white-space: nowrap; }
    .mono { font-family: ui-monospace, Consolas, monospace; }
  `,
})
export class ModelePage {
  id = input.required<string>();
  auth = inject(Auth);
  private http = inject(HttpClient);
  private router = inject(Router);
  private campagnes = inject(ListeCampagnes);
  fiche = signal<any>(null);
  version = signal<any>(null);
  catalogue = signal<any>(null);
  erreur = signal('');
  message = signal('');
  erreurs = signal<string[]>([]);
  verifie = signal(false);
  modifie = signal(false);
  apercu = signal<any>(null);
  onglet = signal<string>('deroule');
  onglets: [string, string][] = [['deroule', 'Déroulé'], ['reglages', 'Réglages et libellés'], ['apercu', 'Aperçu à blanc'], ['json', 'JSON avancé'], ['versions', 'Versions']];
  typesParametre: [string, string][] = [['texte', 'texte'], ['liste', 'liste de valeurs'], ['nombre', 'nombre'], ['booleen', 'oui / non'], ['renommages', 'renommages']];
  d: any = null;
  texteJson = '';
  commentaire = '';
  nouveauChamp = '';
  nouvelleDonnee = '';
  identite = { nom: '', description: '', actif: true };
  apercuCampagne: number | null = null;
  apercuDate = '';
  apercuCapacite: number | null = null;
  apercuVolume: number | null = null;

  brouillon = computed(() => this.version()?.statut === 'brouillon');
  peutModifier = computed(() => this.auth.peut('modeles.gerer'));
  sourcesCatalogue = computed<SourceCat[]>(() => this.catalogue()?.sources ?? []);
  nomsCampagnes = computed(() => (this.fiche()?.campagnes ?? []).map((c: any) => c.nom).join(', '));
  campagnesApercu = computed(() => {
    const propres = this.fiche()?.campagnes ?? [];
    return propres.length ? propres : this.campagnes.campagnes();
  });

  constructor() {
    this.http.get<any>('/api/modeles/catalogue').subscribe((c) => this.catalogue.set(c));
    if (!this.campagnes.campagnes().length) this.campagnes.recharger();
    effect(() => {
      this.id();
      untracked(() => this.charger());
    });
  }

  ro() {
    return !this.brouillon() || !this.peutModifier();
  }

  async charger() {
    const m = await firstValueFrom(this.http.get<any>(`/api/modeles/${this.id()}`));
    this.fiche.set(m);
    this.identite = { nom: m.nom, description: m.description ?? '', actif: m.actif };
    const v = m.brouillon ?? m.publiee;
    this.version.set(v);
    this.d = v ? this.normaliser(JSON.parse(JSON.stringify(v.definition))) : null;
    this.texteJson = JSON.stringify(this.d, null, 2);
    this.commentaire = v?.commentaire ?? '';
    this.apercuCampagne ??= this.campagnesApercu()[0]?.id ?? null;
    this.apercuDate ||= dateParDefaut({ date_par_defaut: this.d?.date_par_defaut } as any);
    this.modifie.set(false);
    if (this.brouillon()) this.verifier();
  }

  /** Complète une définition avec les clés attendues par l'éditeur (une définition saisie en JSON peut en omettre). */
  normaliser(d: any) {
    d.sources ??= [];
    for (const s of d.sources) {
      s.fenetre ??= { colonnes: [], jours: 1 };
      s.fenetre.colonnes ??= [];
      s.recence ??= [...s.fenetre.colonnes];
    }
    d.completude ??= { mode: 'chaque' };
    d.champs ??= {};
    d.decoupage ??= { type: 'regles', regles: [], defaut: { ligne: 'Toutes' } };
    if (d.decoupage.type !== 'correspondance') {
      d.decoupage.type = 'regles';
      d.decoupage.regles ??= [];
      d.decoupage.defaut ??= { ligne: 'Toutes' };
    }
    d.filtres ??= [];
    d.donnees ??= {};
    d.dimensionnement ??= { strategie: 'volume' };
    d.entonnoir ??= {};
    d.parametres ??= [];
    d.dedoublonnage ??= 'numero';
    d.unicite ??= 'numero';
    d.date_par_defaut ??= 'veille';
    return d;
  }

  // --- Listes de champs ---
  colonnes(code: string | undefined) {
    return this.sourcesCatalogue().find((s) => s.code === code)?.colonnes ?? [];
  }
  colonnesDate(code: string) {
    return this.colonnes(code).filter((c) => c.type === 'date');
  }
  estSysteme(code: string) {
    return !!this.sourcesCatalogue().find((s) => s.code === code)?.systeme;
  }
  nomSource(code: string) {
    return this.sourcesCatalogue().find((s) => s.code === code)?.nom ?? code;
  }
  champsSources(): Champ[] {
    const vus = new Map<string, string>();
    for (const s of this.d?.sources ?? []) for (const c of this.colonnes(s.source)) if (!vus.has(c.cle)) vus.set(c.cle, c.libelle);
    return [...vus].map(([cle, libelle]) => ({ cle, libelle }));
  }
  toutesDates(): Champ[] {
    const vus = new Map<string, string>();
    for (const s of this.d?.sources ?? []) for (const c of this.colonnesDate(s.source)) if (!vus.has(c.cle)) vus.set(c.cle, c.libelle);
    return [...vus].map(([cle, libelle]) => ({ cle, libelle }));
  }
  champsCalcules() {
    return Object.entries(this.d?.champs ?? {}).map(([nom, expr]) => ({ nom, expr: expr as any }));
  }
  champsAvantDecoupage(): Champ[] {
    return [{ cle: '_source', libelle: 'Source de la ligne' }, ...this.champsSources(),
      ...this.champsCalcules().map((c) => ({ cle: c.nom, libelle: `${c.nom} (calculé)` }))];
  }
  champsFiltres(): Champ[] {
    return [...this.champsAvantDecoupage(), { cle: '_ligne', libelle: 'Ligne de quota' }, { cle: '_base', libelle: 'Base' }];
  }
  champsCalculesEtLigne(): Champ[] {
    return [...this.champsCalcules().map((c) => ({ cle: c.nom, libelle: c.nom })), { cle: '_ligne', libelle: 'Ligne de quota' },
      { cle: '_base', libelle: 'Base' }, { cle: '_source', libelle: 'Source de la ligne' }];
  }
  variablesColonnes() {
    return this.champsSources().map((c) => `{${c.cle}}`).join(' ');
  }
  parametresDeType(t: string) {
    return (this.d?.parametres ?? []).filter((p: any) => p.type === t);
  }
  donnees() {
    return Object.entries(this.d?.donnees ?? {}).map(([nom, expr]) => ({ nom, expr: expr as any }));
  }

  // --- Modifications ---
  retirer(liste: any[], i: number) {
    liste.splice(i, 1);
  }
  deplacer(liste: any[], i: number, sens: number) {
    const [x] = liste.splice(i, 1);
    liste.splice(i + sens, 0, x);
  }
  liste(texte: string) {
    return texte.split(',').map((x) => x.trim()).filter(Boolean);
  }
  basculerDate(liste: string[], cle: string) {
    const i = liste.indexOf(cle);
    if (i >= 0) liste.splice(i, 1);
    else liste.push(cle);
  }
  ajouterSource() {
    const code = this.sourcesCatalogue().find((s) => s.actif && !this.d.sources.some((x: any) => x.source === s.code))?.code;
    if (!code) return;
    const s = { source: code, fenetre: { colonnes: [], jours: 1 }, recence: [], libelle: this.nomSource(code) } as any;
    this.changerSource(s);
    this.d.sources.push(s);
  }
  changerSource(s: any) {
    const cat = this.sourcesCatalogue().find((x) => x.code === s.source);
    s.fenetre.colonnes = [...(cat?.colonnes_date ?? [])];
    s.recence = [...(cat?.colonnes_date ?? [])];
    s.libelle = cat?.nom ?? s.source;
  }
  basculerJointure() {
    this.d.jointure = this.d.jointure ? null : { source: this.sourcesCatalogue()[0]?.code, colonne: null, colonne_jointe: null, recence: null,
      libelle_trouve: 'avec ligne jointe', libelle_absent: "valeur d'origine conservée" };
  }
  ajouterChamp() {
    const nom = this.nouveauChamp.trim().toLowerCase().replace(/[^a-z0-9_]/g, '_');
    if (!this.d.champs[nom]) this.d.champs[nom] = { premier_non_vide: [{ colonne: this.champsSources()[0]?.cle }] };
    this.nouveauChamp = '';
  }
  retirerChamp(nom: string) {
    delete this.d.champs[nom];
  }
  typeElement(x: any) {
    return ['colonne', 'jointe', 'valeur', 'selon_source'].find((k) => k in x) ?? 'colonne';
  }
  changerTypeElement(liste: any[], k: number, t: string) {
    liste[k] = t === 'selon_source' ? { selon_source: {} } : t === 'valeur' ? { valeur: '' } : { [t]: null };
  }
  basculerNormalisation(expr: any) {
    if (expr.normaliser) delete expr.normaliser;
    else expr.normaliser = { majuscule_initiale: true, synonymes: {} };
  }
  texteSynonymes(n: any) {
    return Object.entries(n.synonymes ?? {}).map(([a, b]) => `${a} = ${b}`).join('\n');
  }
  majSynonymes(n: any, texte: string) {
    n.synonymes = Object.fromEntries(texte.split(/\r?\n/).map((l) => l.split('=').map((x) => x.trim())).filter((p) => p.length === 2 && p[0]));
  }
  typeDecoupage(t: string) {
    this.d.decoupage = t === 'correspondance'
      ? { type: 'correspondance', champ: this.champsSources()[0]?.cle, inconnue: {}, rejet_inconnue: 'valeur hors campagne', rejet_ecartee: 'valeur écartée',
          blocage: 'La valeur « {valeur} » ({n} lignes) n’est rattachée à aucune ligne de quota.' }
      : { type: 'regles', regles: [], defaut: { ligne: 'Toutes' } };
  }
  majInconnue(source: string, v: string) {
    this.d.decoupage.inconnue = { ...(this.d.decoupage.inconnue ?? {}), [source]: v };
  }
  ajouterRegle() {
    this.d.decoupage.regles.push({ si: null, ligne: '' });
  }
  typeDefaut() {
    const x = this.d?.decoupage?.defaut ?? {};
    return 'calculette' in x ? 'calculette' : 'champ' in x ? 'champ' : 'ligne';
  }
  changerDefaut(t: string) {
    const base = this.d.decoupage.defaut?.base;
    this.d.decoupage.defaut = t === 'ligne' ? { ligne: 'Toutes' } : t === 'champ' ? { champ: this.champsAvantDecoupage()[1]?.cle, rejet: 'valeur absente' }
      : { calculette: '', rejet: 'hors grille' };
    if (base) this.d.decoupage.defaut.base = base;
  }
  typeDonnee(x: any) {
    return ['colonne', 'date_jj', 'champ', 'valeur'].find((k) => k in x) ?? 'colonne';
  }
  changerTypeDonnee(nom: string, t: string) {
    this.d.donnees[nom] = t === 'date_jj' ? { date_jj: { colonnes: [] } } : t === 'valeur' ? { valeur: '' } : { [t]: null };
  }
  ajouterDonnee() {
    const nom = this.nouvelleDonnee.trim().toLowerCase().replace(/[^a-z0-9_]/g, '_');
    if (!this.d.donnees[nom]) this.d.donnees[nom] = { colonne: this.champsSources()[0]?.cle };
    this.nouvelleDonnee = '';
  }
  retirerDonnee(nom: string) {
    delete this.d.donnees[nom];
  }
  changerStrategie(code: string) {
    this.d.dimensionnement = { strategie: code };
    if (code === 'capacite_prorata') this.d.dimensionnement.sous_groupes_repartis = ['CM', 'TCC'];
    if (code === 'capacite_planchers') this.d.dimensionnement.planchers = [];
  }
  aide(code: string) {
    return STRATEGIES_AIDE[code] ?? '';
  }
  basculerBases() {
    this.d.bases = this.d.bases ? null : { liste: ['GLOBALE'], par_ligne: {}, defaut: 'GLOBALE' };
  }
  changerTypeParametre(p: any, t: string) {
    p.type = t;
    p.defaut = t === 'liste' ? [] : t === 'booleen' ? false : t === 'nombre' ? null : t === 'renommages' ? {} : '';
  }

  /** Avant d'enregistrer : la base de chaque ligne (règles du découpage) est déduite pour le choix du questionnaire. */
  private preparer() {
    if (this.d.bases && this.d.decoupage.type === 'regles') {
      this.d.bases.par_ligne = Object.fromEntries(this.d.decoupage.regles.filter((r: any) => r.ligne && r.base).map((r: any) => [r.ligne, r.base]));
    }
    return this.d;
  }

  // --- Enregistrement ---
  async verifier() {
    const r = await firstValueFrom(this.http.get<any>(`/api/modeles/versions/${this.version().id}/verifier`));
    this.erreurs.set(r.erreurs);
    this.verifie.set(true);
  }
  async enregistrer(silencieux = false) {
    try {
      const r = await firstValueFrom(this.http.put<any>(`/api/modeles/versions/${this.version().id}`, { definition: this.preparer(), commentaire: this.commentaire || null }));
      this.erreurs.set(r.erreurs);
      this.verifie.set(true);
      this.modifie.set(false);
      this.texteJson = JSON.stringify(this.d, null, 2);
      this.erreur.set('');
      if (!silencieux) this.ok(r.erreurs.length ? 'Brouillon enregistré, avec des points à corriger avant publication.' : 'Brouillon enregistré.');
      return r.erreurs.length === 0;
    } catch (e) {
      this.erreur.set(messageErreur(e));
      return false;
    }
  }
  async publier() {
    if (!(await this.enregistrer(true))) {
      this.erreur.set('Le modèle n’est pas cohérent : corrigez les points signalés en bas de page.');
      return;
    }
    if (!confirm('Publier cette version ? Elle servira aux prochains lancements des campagnes de ce modèle.')) return;
    try {
      await firstValueFrom(this.http.post(`/api/modeles/versions/${this.version().id}/publier`, {}));
      this.campagnes.recharger();
      await this.charger();
      this.ok('Version publiée.');
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
  async nouveauBrouillon() {
    try {
      await firstValueFrom(this.http.post(`/api/modeles/${this.id()}/brouillon`, {}));
      await this.charger();
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
  async abandonner() {
    if (!confirm('Abandonner ce brouillon ? Ses modifications seront perdues.')) return;
    try {
      await firstValueFrom(this.http.delete(`/api/modeles/versions/${this.version().id}`));
      await this.charger();
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
  appliquerJson() {
    try {
      this.d = this.normaliser(JSON.parse(this.texteJson));
      this.modifie.set(true);
      this.ok('Définition appliquée : enregistrez le brouillon pour la garder.');
    } catch (e: any) {
      this.erreur.set(`JSON invalide : ${e.message}`);
    }
  }
  async enregistrerIdentite() {
    try {
      await firstValueFrom(this.http.put(`/api/modeles/${this.id()}`, this.identite));
      await this.charger();
      this.ok('Modèle enregistré.');
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }
  async lancerApercu() {
    if (this.brouillon() && this.peutModifier()) await this.enregistrer(true);
    try {
      this.apercu.set(await firstValueFrom(this.http.post<any>('/api/modeles/apercu', {
        version_id: this.version().id, campagne_id: this.apercuCampagne, date_reference: this.apercuDate || null,
        capacite: this.apercuCapacite || null, volume: this.apercuVolume || null })));
    } catch (e) { this.erreur.set(messageErreur(e)); }
  }

  entrees(o: Record<string, any> | null | undefined): [string, any][] {
    return Object.entries(o ?? {});
  }
  somme(l: any[], k: string) {
    return l.reduce((s, x) => s + (x[k] ?? 0), 0);
  }
  statut(s: string) {
    return ({ brouillon: 'Brouillon', publie: 'Publiée', archive: 'Archivée' } as any)[s] ?? s;
  }
  private ok(m: string) {
    this.message.set(m);
    setTimeout(() => this.message.set(''), 4000);
  }
}
