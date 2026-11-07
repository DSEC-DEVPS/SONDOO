import { HttpClient } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';

/** Télécharge un fichier de l'API (le jeton est ajouté par l'intercepteur, d'où le passage par un blob). */
export async function telecharger(http: HttpClient, url: string, params: Record<string, any> = {}) {
  const r = await firstValueFrom(http.get(url, { params: nettoyer(params), observe: 'response', responseType: 'blob' }));
  const nom = /filename="?([^";]+)"?/.exec(r.headers.get('Content-Disposition') ?? '')?.[1] ?? 'export';
  const lien = document.createElement('a');
  lien.href = URL.createObjectURL(r.body!);
  lien.download = decodeURIComponent(nom);
  lien.click();
  setTimeout(() => URL.revokeObjectURL(lien.href), 10_000);
}

export function nettoyer(params: Record<string, any>) {
  return Object.fromEntries(Object.entries(params).filter(([, v]) => v !== null && v !== undefined && v !== ''));
}
