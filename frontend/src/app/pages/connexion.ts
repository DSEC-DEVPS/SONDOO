import { Component, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { Auth, messageErreur } from '../core/auth';

@Component({
  selector: 'app-connexion',
  imports: [FormsModule],
  template: `
    <div class="wrap">
      <form class="card" (ngSubmit)="valider()">
        <h1>SONDOO</h1>
        <p class="sub">Plateforme de gestion des sondages clients</p>
        @if (message()) { <div class="alert info">{{ message() }}</div> }
        @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }
        <label class="field">Identifiant <input name="login" [(ngModel)]="login" autocomplete="username" autofocus required /></label>
        <label class="field">Mot de passe <input name="mdp" type="password" [(ngModel)]="mdp" autocomplete="current-password" required /></label>
        <button class="primary big" type="submit" [disabled]="enCours() || !login || !mdp">Se connecter</button>
      </form>
    </div>
  `,
  styles: `
    .wrap { min-height: 100vh; display: grid; place-items: center; padding: 16px; }
    form { width: 100%; max-width: 360px; display: flex; flex-direction: column; gap: 12px; padding: 28px; }
    h1 { letter-spacing: .08em; }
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
