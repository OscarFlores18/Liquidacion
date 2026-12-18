import { provideHttpClient } from '@angular/common/http';
import { provideBrowserGlobalErrorListeners } from '@angular/core';
import { bootstrapApplication } from '@angular/platform-browser';
import { provideRouter, withComponentInputBinding } from '@angular/router';
import { App } from './app/app';

bootstrapApplication(App, {
  providers: [
    provideBrowserGlobalErrorListeners(),
    provideHttpClient(),
    provideRouter(
      [
        { path: 'liquidaciones', title: 'Liquidaciones', loadComponent: () => import('./app/liquidaciones').then((m) => m.Liquidaciones) },
        { path: 'liquidaciones/:id', title: 'Liquidación', loadComponent: () => import('./app/liquidacion').then((m) => m.PantallaLiquidacion) },
        { path: 'probar', title: 'Probar un Excel', loadComponent: () => import('./app/probar').then((m) => m.Probar) },
        { path: 'clientes', title: 'Clientes', loadComponent: () => import('./app/clientes').then((m) => m.PantallaClientes) },
        { path: '**', redirectTo: 'liquidaciones' },
      ],
      withComponentInputBinding(),
    ),
  ],
}).catch((e) => console.error(e));
