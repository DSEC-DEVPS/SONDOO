import { Component, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { Auth, messageErreur } from '../core/auth';

@Component({
  selector: 'app-connexion',
  imports: [FormsModule],
  template: `
    <div class="ecran">
      <section class="marque">
        <div class="operateur">
          <img src="logo-orange-mali.svg" alt="Orange" width="72" height="72" />
          <span>Mali</span>
        </div>
        <div class="logo">SONDOO</div>
        <h1>Vos sondages clients, de la base au reporting.</h1>
        <ul>
          <li>Bases constituées automatiquement à partir des exports</li>
          <li>Questionnaires, appels et rappels dans un seul outil</li>
          <li>Suivi en direct et indicateurs CSAT, NPS, FCR</li>
        </ul>
      </section>
      <section class="formulaire">
        <form (ngSubmit)="valider()">
          <h2>Connexion</h2>
          <p class="sub">Utilisez l'identifiant fourni par votre administrateur.</p>
          @if (message()) { <div class="alert info">{{ message() }}</div> }
          @if (erreur()) { <div class="alert danger" role="alert">{{ erreur() }}</div> }
          <label class="field">Identifiant <input name="login" [(ngModel)]="login" autocomplete="username" autofocus required /></label>
          <label class="field">Mot de passe <input name="mdp" type="password" [(ngModel)]="mdp" autocomplete="current-password" required /></label>
          <button class="primary big" type="submit" [disabled]="enCours() || !login || !mdp">{{ enCours() ? 'Connexion…' : 'Se connecter' }}</button>
        </form>
      </section>
    </div>
  `,
  styles: `
    .ecran { min-height: 100vh; display: grid; grid-template-columns: minmax(0, 5fr) minmax(360px, 4fr); }
    .marque { background: #000; color: #fff; padding: 56px 64px; display: flex; flex-direction: column; justify-content: center; position: relative; }
    .operateur { position: absolute; top: 40px; left: 64px; display: flex; align-items: flex-end; gap: 10px; }
    .operateur img { display: block; width: 72px; height: 72px; }
    .operateur span { font-size: 22px; font-weight: 700; line-height: 1; padding-bottom: 6px; }
    .logo { font-size: 28px; font-weight: 700; letter-spacing: .06em; }
    .logo::after { content: ''; display: block; width: 48px; height: 6px; background: var(--orange); margin-top: 10px; }
    h1 { font-size: 40px; line-height: 1.1; margin: 48px 0 32px; max-width: 520px; }
    ul { list-style: none; padding: 0; margin: 0; color: #ccc; font-size: 15px; }
    li { padding: 8px 0 8px 22px; position: relative; }
    li::before { content: ''; position: absolute; left: 0; top: 15px; width: 10px; height: 4px; background: var(--orange); }
    .formulaire { background: #fff; display: grid; place-items: center; padding: 32px; }
    form { width: 100%; max-width: 360px; display: flex; flex-direction: column; gap: 16px; }
    h2 { font-size: 26px; margin: 0; }
    @media (max-width: 820px) { .ecran { grid-template-columns: 1fr; } .marque { padding: 32px; } .operateur { position: static; margin-bottom: 32px; } h1 { font-size: 28px; margin: 24px 0; } }
  `,
})
export class Connexion {
  private auth = inject(Auth);
  private router = inject(Router);
  message = input<string>();
  login = '';
  mdp = '';
  erreur = signal('');
  enCours = signal(false);

  async valider() {
    this.enCours.set(true);
    this.erreur.set('');
    try {
      await this.auth.connecter(this.login, this.mdp);
      const u = this.auth.utilisateur()!;
      this.router.navigateByUrl(u.doit_changer_mdp ? '/mot-de-passe' : '/');
    } catch (e) {
      this.erreur.set(messageErreur(e));
    } finally {
      this.enCours.set(false);
    }
  }
}
