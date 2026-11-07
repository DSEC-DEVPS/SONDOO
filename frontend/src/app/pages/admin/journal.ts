import { DatePipe, JsonPipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';

@Component({
  selector: 'app-journal',
  imports: [DatePipe, JsonPipe, FormsModule],
  template: `
    <div class="page">
      <div class="page-head"><div><h1>Journal d'audit</h1><p class="sub">Validations, annulations, ajustements, calculettes, paramètres, affectations, consultations de numéros.</p></div>
        <div class="row"><input placeholder="Filtrer par action (ex. lancement)" [(ngModel)]="action" (keyup.enter)="charger()" /><button (click)="charger()">Filtrer</button></div></div>
      <div class="card"><div class="table-wrap"><table>
        <tr><th>Date</th><th>Utilisateur</th><th>Action</th><th>Objet</th><th>Détail</th></tr>
        @for (j of lignes(); track j.id) {
          <tr><td>{{ j.horodatage | date: 'dd/MM/yyyy HH:mm:ss' }}</td><td>{{ j.utilisateur }}</td><td>{{ j.action }}</td><td>{{ j.objet }}</td>
            <td class="mono detail">@if (j.avant) { {{ j.avant | json }} → } @if (j.apres) { {{ j.apres | json }} } @if (j.commentaire) { « {{ j.commentaire }} » }</td></tr>
        }
      </table></div></div>
    </div>
  `,
  styles: `.detail { font-size: 11px; max-width: 520px; word-break: break-word; }`,
})
export class Journal {
  private http = inject(HttpClient);
  lignes = signal<any[]>([]);
  action = '';
  constructor() {
    this.charger();
  }
  charger() {
    const params: any = this.action ? { action: this.action } : {};
    this.http.get<any[]>('/api/admin/journal', { params }).subscribe((l) => this.lignes.set(l));
  }
}
