import { Component, signal } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { AvisoActualizacion } from './core/aviso-actualizacion';
import { PanelAvisos } from './core/ui';

@Component({
  selector: 'app-root',
  imports: [AvisoActualizacion, PanelAvisos, RouterLink, RouterLinkActive, RouterOutlet],
  host: {
    // Un archivo soltado fuera de la zona no tiene que abrirse en el navegador.
    '(dragover)': 'evitar($event)',
    '(drop)': 'evitar($event)',
  },
  template: `
    <header class="cf-header">
      <div class="cf-header-interior">
        <h1>Liquidación IVA e IIBB @if (version()) { <span class="cf-version">v{{ version() }}</span> }</h1>
        <nav class="flex flex-wrap gap-2" aria-label="Secciones">
          <a routerLink="/liquidaciones" routerLinkActive="activo" ariaCurrentWhenActive="page" class="cf-tab">Liquidaciones</a>
          <a routerLink="/probar" routerLinkActive="activo" ariaCurrentWhenActive="page" class="cf-tab">Probar un Excel</a>
          <a routerLink="/clientes" routerLinkActive="activo" ariaCurrentWhenActive="page" class="cf-tab">Clientes</a>
        </nav>
        <app-aviso-actualizacion class="cf-actualizar" (version)="version.set($event)" />
      </div>
    </header>
    <main class="mf-main">
      <router-outlet />
      <footer class="mf-pie">Liquidación IVA e IIBB · FO 04-03{{ version() ? ' · versión ' + version() : '' }}</footer>
    </main>
    <app-avisos />
  `,
})
export class App {
  protected readonly version = signal('');

  protected evitar(e: DragEvent): void {
    if (e.dataTransfer?.types.includes('Files')) e.preventDefault();
  }
}
