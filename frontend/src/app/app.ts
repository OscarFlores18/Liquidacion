import { Component } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { PanelAvisos } from './core/ui';

@Component({
  selector: 'app-root',
  imports: [PanelAvisos, RouterLink, RouterLinkActive, RouterOutlet],
  host: {
    // Un archivo soltado fuera de la zona no tiene que abrirse en el navegador.
    '(dragover)': 'evitar($event)',
    '(drop)': 'evitar($event)',
  },
  template: `
    <header class="cf-header">
      <div class="cf-header-interior">
        <h1>Liquidación IVA e IIBB <span class="cf-version">FO 04-03</span></h1>
        <nav class="flex flex-wrap gap-2" aria-label="Secciones">
          <a routerLink="/liquidaciones" routerLinkActive="activo" ariaCurrentWhenActive="page" class="cf-tab">Liquidaciones</a>
          <a routerLink="/clientes" routerLinkActive="activo" ariaCurrentWhenActive="page" class="cf-tab">Clientes</a>
        </nav>
      </div>
    </header>
    <main class="mf-main">
      <router-outlet />
    </main>
    <app-avisos />
  `,
})
export class App {
  protected evitar(e: DragEvent): void {
    if (e.dataTransfer?.types.includes('Files')) e.preventDefault();
  }
}
