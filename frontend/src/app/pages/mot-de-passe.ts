import { HttpClient } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { Auth, messageErreur } from '../core/auth';

@Component({
  selector: 'app-mot-de-passe',
  imports: [FormsModule],
  template: `
    <div class="wrap">
      <form class="card" (ngSubmit)="valider()">
        <h1>Nouveau mot de passe</h1>
        <p class="sub">Votre mot de passe a été initialisé par l'administrateur : choisissez-en un nouveau.</p>
        @if (erreur()) { <div class="alert danger">{{ erreur() }}</div> }
        <label class="field">Mot de passe actuel <input name="a" type="password" [(ngModel)]="ancien" /></label>
        <label class="field">Nouveau mot de passe (8 caractères minimum) <input name="n" type="password" [(ngModel)]="nouveau" /></label>
        <label class="field">Confirmation <input name="c" type="password" [(ngModel)]="confirmation" /></label>
        <button class="primary" [disabled]="nouveau.length < 8 || nouveau !== confirmation">Enregistrer</button>
      </form>
    </div>
  `,
  styles: `
    .wrap { min-height: 100vh; display: grid; place-items: center; padding: 16px; }
    form { width: 100%; max-width: 380px; display: flex; flex-direction: column; gap: 12px; padding: 28px; }
  `,
})
export class MotDePasse {
  private http = inject(HttpClient);
  private auth = inject(Auth);
  ancien = '';
  nouveau = '';
  confirmation = '';
  erreur = signal('');

  async valider() {
    try {
      await firstValueFrom(this.http.post('/api/auth/mot-de-passe', { ancien: this.ancien, nouveau: this.nouveau }));
      this.auth.deconnecter('Mot de passe modifié : reconnectez-vous.');
    } catch (e) {
      this.erreur.set(messageErreur(e));
    }
  }
}
