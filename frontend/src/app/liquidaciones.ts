import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { Api } from './core/api';
import { CuitPipe, ImportePipe, PeriodoPipe } from './core/formato';
import { Cliente, Resumen } from './core/modelos';
import { Avisos, Zona } from './core/ui';

/** Inicio: crear la liquidación de un mes y volver a las ya hechas. */
@Component({
  selector: 'app-liquidaciones',
  imports: [CuitPipe, FormsModule, ImportePipe, PeriodoPipe, RouterLink, Zona],
  template: `
    <div>
      <h2 class="mf-titulo-pantalla">Liquidaciones</h2>
      <p class="mf-sub">Elegí el cliente y el mes, o soltá un papel de trabajo FO 04-03 que ya tengas.</p>
    </div>

    <div class="lq-inicio">
      <section class="mf-panel mf-panel-acento" aria-labelledby="t-nueva">
        <div class="mf-panel-titulo"><h2 id="t-nueva">Nueva liquidación</h2></div>
        <form class="lq-nueva" (ngSubmit)="crear()">
          <label class="mf-campo">
            <span>Cliente</span>
            <select class="mf-select" name="cliente" [(ngModel)]="clienteId" [disabled]="!clientes().length">
              <option value="">{{ clientes().length ? 'Elegí un cliente' : 'Todavía no hay clientes' }}</option>
              @for (c of clientes(); track c.id) {
                <option [value]="c.id">{{ c.nombre }}</option>
              }
            </select>
          </label>
          <label class="mf-campo">
            <span>Mes a liquidar</span>
            <input class="mf-input" type="month" name="periodo" [(ngModel)]="periodo" />
          </label>
          <button type="submit" class="mf-btn" [disabled]="!clienteId || !periodo || ocupada()">Crear</button>
        </form>
        @if (!clientes().length && cargadas()) {
          <p class="mf-ayuda mt-3">Cargá el primero en <a class="lq-link" routerLink="/clientes">Clientes</a>, o soltá un FO 04-03 y se crea solo.</p>
        }
      </section>

      <app-zona titulo="Soltá el FO 04-03 en Excel" ayuda="Toma ventas, compras, percepciones, coeficientes y saldos" tipos=".xlsx"
        [ocupada]="ocupada()" (archivos)="importar($event[0])" />
    </div>

    <section class="mf-panel" aria-labelledby="t-hechas">
      <div class="mf-panel-titulo"><h2 id="t-hechas">Hechas hasta ahora</h2></div>
      @if (lista().length) {
        <div class="mf-scroll">
          <table class="mf-tabla">
            <thead>
              <tr>
                <th>Mes</th><th>Cliente</th><th class="num">Base imponible</th><th class="num">IIBB a pagar</th>
                <th class="num">IIBB a favor</th><th class="num">IVA a pagar</th><th>Controles</th><th><span class="sr-only">Acciones</span></th>
              </tr>
            </thead>
            <tbody>
              @for (l of lista(); track l.id) {
                <tr class="mf-fila" (click)="abrir(l.id)">
                  <td><a class="lq-link inline-block first-letter:uppercase" [routerLink]="['/liquidaciones', l.id]" (click)="$event.stopPropagation()">{{ l.periodo | periodo }}</a></td>
                  <td>{{ l.cliente }} <span class="mf-tenue">· {{ l.cuit | cuit }}</span></td>
                  <td class="num">{{ l.base | importe }}</td>
                  <td class="num">{{ l.iibb_a_pagar | importe }}</td>
                  <td class="num">{{ l.iibb_a_favor | importe }}</td>
                  <td class="num"><strong>{{ l.iva_a_pagar | importe }}</strong></td>
                  <td>
                    @if (l.pendientes) {
                      <span class="mf-badge mf-badge-aviso">{{ l.pendientes }} para revisar</span>
                    } @else {
                      <span class="mf-badge mf-badge-ok">Todo bien</span>
                    }
                  </td>
                  <td class="num">
                    <button type="button" class="mf-icono-btn mf-icono-btn-peligro" (click)="$event.stopPropagation(); borrar(l)"
                      [attr.aria-label]="'Borrar ' + (l.periodo | periodo) + ' de ' + l.cliente" title="Borrar">✕</button>
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      } @else {
        <p class="mf-vacio">{{ cargadas() ? 'Todavía no hay liquidaciones.' : 'Cargando…' }}</p>
      }
    </section>
  `,
})
export class Liquidaciones {
  private readonly api = inject(Api);
  private readonly avisos = inject(Avisos);
  private readonly router = inject(Router);
  protected readonly lista = signal<Resumen[]>([]);
  protected readonly clientes = signal<Cliente[]>([]);
  protected readonly cargadas = signal(false);
  protected readonly ocupada = signal(false);
  protected clienteId = '';
  protected periodo = mesPasado();

  constructor() {
    void this.traer();
  }

  protected abrir(id: string): void {
    void this.router.navigate(['/liquidaciones', id]);
  }

  protected crear(): Promise<void> {
    return this.hacer(async () => this.abrir((await this.api.crear(this.clienteId, this.periodo)).id));
  }

  protected importar(archivo: File): Promise<void> {
    return this.hacer(async () => {
      const liq = await this.api.importarPapel(archivo);
      this.avisos.listo(`Se cargó ${archivo.name}`);
      this.abrir(liq.id);
    });
  }

  protected async borrar(l: Resumen): Promise<void> {
    const mes = new PeriodoPipe().transform(l.periodo);
    if (!(await this.avisos.confirmar('¿Borrar la liquidación?', `Se borra ${mes} de ${l.cliente}, con sus archivos y saldos. No se puede deshacer.`, 'Borrar'))) return;
    await this.hacer(async () => {
      await this.api.borrar(l.id);
      await this.traer();
    });
  }

  private async traer(): Promise<void> {
    try {
      const [lista, { clientes }] = await Promise.all([this.api.liquidaciones(), this.api.clientes()]);
      this.lista.set(lista);
      this.clientes.set(clientes);
      this.cargadas.set(true);
    } catch (e) {
      this.avisos.error(e);
    }
  }

  private async hacer(tarea: () => Promise<void>): Promise<void> {
    if (this.ocupada()) return;
    this.ocupada.set(true);
    try {
      await tarea();
    } catch (e) {
      this.avisos.error(e);
    } finally {
      this.ocupada.set(false);
    }
  }
}

/** Se liquida el mes que ya cerró. */
function mesPasado(): string {
  const hoy = new Date();
  const d = new Date(hoy.getFullYear(), hoy.getMonth() - 1, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}
