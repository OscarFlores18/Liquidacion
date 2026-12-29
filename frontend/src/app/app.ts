import { Component, inject, signal } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { AvisoActualizacion } from './core/aviso-actualizacion';
import { Avisos } from './core/ui';

@Component({
  selector: 'app-root',
  imports: [AvisoActualizacion, RouterLink, RouterLinkActive, RouterOutlet],
  host: {
    // Un archivo soltado fuera de la zona no tiene que abrirse en el navegador.
    '(dragover)': 'evitar($event)',
    '(drop)': 'evitar($event)',
  },
  template: `
    <header class="cf-header">
      <div class="cf-header-interior">
        <div class="flex flex-wrap items-center justify-between gap-x-6 gap-y-1">
          <h1 class="m-0 font-extrabold tracking-tight">Liquidación IVA e IIBB @if (version()) { <span class="cf-version">v{{ version() }}</span> }</h1>
          <app-aviso-actualizacion (version)="version.set($event)" />
        </div>
        <nav class="flex flex-wrap gap-2" aria-label="Secciones">
          <a routerLink="/liquidaciones" routerLinkActive="activo" ariaCurrentWhenActive="page" class="cf-tab">Liquidaciones</a>
          <a routerLink="/proyecciones" routerLinkActive="activo" ariaCurrentWhenActive="page" class="cf-tab">Proyecciones</a>
          <a routerLink="/provision" routerLinkActive="activo" ariaCurrentWhenActive="page" class="cf-tab">Provisión de IIBB</a>
          <a routerLink="/deducciones" routerLinkActive="activo" ariaCurrentWhenActive="page" class="cf-tab">Deducciones ARCA</a>
          <a routerLink="/clientes" routerLinkActive="activo" ariaCurrentWhenActive="page" class="cf-tab">Clientes</a>
        </nav>
      </div>
    </header>
    <main class="mf-main">
      <router-outlet />
      <footer class="mf-pie">Liquidación IVA e IIBB · FO 04-03{{ version() ? ' · versión ' + version() : '' }}</footer>
    </main>
  `,
})
export class App {
  protected readonly version = signal('');
  /** Desde el arranque: también avisa cuando la app de escritorio termina de guardar un archivo. */
  protected readonly avisos = inject(Avisos);

  protected evitar(e: DragEvent): void {
    if (e.dataTransfer?.types.includes('Files')) e.preventDefault();
  }
}
