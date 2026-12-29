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
        { path: 'proyecciones', title: 'Proyecciones de IVA', loadComponent: () => import('./app/proyecciones').then((m) => m.Proyecciones) },
        { path: 'proyecciones/:id', title: 'Proyección de IVA', loadComponent: () => import('./app/proyeccion').then((m) => m.PantallaProyeccion) },
        { path: 'deducciones', title: 'Carga de deducciones ARCA', loadComponent: () => import('./app/deducciones').then((m) => m.PantallaDeducciones) },
        { path: 'provision', title: 'Provisión de IIBB', loadComponent: () => import('./app/provision').then((m) => m.PantallaProvision) },
        { path: 'clientes', title: 'Clientes', loadComponent: () => import('./app/clientes').then((m) => m.PantallaClientes) },
        { path: '**', redirectTo: 'liquidaciones' },
      ],
      withComponentInputBinding(),
    ),
  ],
}).catch((e) => console.error(e));
