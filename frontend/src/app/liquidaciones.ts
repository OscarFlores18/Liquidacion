import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { Api } from './core/api';
import { CuitPipe, FechaPipe, ImportePipe, MesCortoPipe, PeriodoPipe } from './core/formato';
import { Cliente, Resumen } from './core/modelos';
import { Avisos, Zona } from './core/ui';

/** Inicio: crear la liquidación de un mes y volver a las ya hechas. */
@Component({
  selector: 'app-liquidaciones',
  imports: [CuitPipe, FechaPipe, FormsModule, ImportePipe, MesCortoPipe, PeriodoPipe, RouterLink, Zona],
  template: `
    <section class="nl" aria-labelledby="t-nueva">
      <form class="nl-form" (ngSubmit)="crear()">
        <div>
          <h2 id="t-nueva" class="nl-titulo">Nueva liquidación</h2>
          <p>Elegí el cliente y el mes. Después te pide los archivos.</p>
        </div>

        <fieldset class="nl-grupo">
          <legend>Cliente</legend>
          @if (clientes().length > 6) {
            <select class="mf-select" name="cliente" aria-label="Cliente" [ngModel]="clienteId()" (ngModelChange)="clienteId.set($event)">
              <option value="">Elegí un cliente</option>
              @for (c of clientes(); track c.id) { <option [value]="c.id">{{ c.nombre }}</option> }
            </select>
          } @else if (clientes().length) {
            <div class="nl-clientes">
              @for (c of clientes(); track c.id) {
                <label class="nl-cliente" [class.nl-elegido]="clienteId() === c.id">
                  <input type="radio" class="sr-only" name="cliente" [value]="c.id" [checked]="clienteId() === c.id" (change)="clienteId.set(c.id)" />
                  <span class="nl-inicial" aria-hidden="true">{{ c.nombre.charAt(0) }}</span>
                  <span class="nl-cliente-texto"><strong>{{ c.nombre }}</strong><small>{{ c.cuit | cuit }}</small></span>
                </label>
              }
            </div>
          } @else if (cargadas()) {
            <p class="nl-vacio">Todavía no hay clientes. Cargá el primero en <a class="lq-link" routerLink="/clientes">Clientes</a>, o soltá un FO 04-03 y se crea solo.</p>
          }
        </fieldset>

        <fieldset class="nl-grupo">
          <legend>Mes a liquidar</legend>
          <div class="nl-meses">
            @for (m of meses; track m) {
              <label class="nl-mes" [class.nl-elegido]="periodo() === m">
                <input type="radio" class="sr-only" name="mes" [value]="m" [checked]="periodo() === m" (change)="periodo.set(m)" />
                {{ m | periodo }}
              </label>
            }
            <label class="nl-otro"><span>Otro:</span><input class="mf-input" type="month" name="periodo" [ngModel]="periodo()" (ngModelChange)="periodo.set($event)" /></label>
          </div>
        </fieldset>

        <div class="nl-pie">
          @if (existente(); as e) {
            <button type="button" class="mf-btn" (click)="abrir(e.id)">Abrir {{ e.periodo | periodo }} →</button>
            <span>Ese mes ya está empezado para este cliente.</span>
          } @else {
            <button type="submit" class="mf-btn" [disabled]="!clienteId() || !periodo() || ocupada()">Crear liquidación →</button>
            @if (!clienteId() && clientes().length) { <span>Falta elegir el cliente.</span> }
            @else if (periodo() && !cerrado()) { <span class="nl-ojo">Ojo: {{ periodo() | periodo }} todavía no terminó.</span> }
          }
        </div>
      </form>

      <div class="nl-fo">
        <h3>¿Ya tenés la planilla hecha?</h3>
        <p>Soltala y se cargan solos el cliente, las ventas, las compras, las percepciones y los saldos.</p>
        <app-zona titulo="Soltá el FO 04-03" ayuda="Un Excel con la hoja «Liq»" tipos=".xlsx" [ocupada]="ocupada()" (archivos)="importar($event[0])" />
        <p>¿Solo querés ver cómo queda? <a class="lq-link" routerLink="/probar">Probalo sin guardar nada</a>.</p>
      </div>
    </section>

    <section aria-labelledby="t-hechas" class="lq-columna">
      <div class="lt-cab">
        <h2 id="t-hechas">Tus liquidaciones @if (lista().length) { <span class="lt-cuantas">{{ lista().length }}</span> }</h2>
        @if (lista().length > 5) {
          <input class="mf-input lt-buscar" type="search" placeholder="Buscar por cliente, CUIT o mes" aria-label="Buscar liquidaciones" [value]="busca()" (input)="busca.set($any($event.target).value)" />
        }
      </div>
      @for (l of visibles(); track l.id) {
        <article class="lt" [class.lt-falta]="l.faltan" [class.lt-revisar]="!l.faltan && l.pendientes" (click)="abrir(l.id)">
          <div class="lt-mes" aria-hidden="true"><strong>{{ l.periodo | mesCorto }}</strong><span>{{ l.periodo.slice(0, 4) }}</span></div>
          <div class="lt-quien">
            <h3><a [routerLink]="['/liquidaciones', l.id]" (click)="$event.stopPropagation()">{{ l.cliente }}<span class="sr-only">, {{ l.periodo | periodo }}</span></a></h3>
            <p>{{ l.cuit | cuit }}@if (l.vencimiento) { · vence el {{ l.vencimiento | fecha }} }</p>
            @if (l.faltan) {
              <span class="mf-badge mf-badge-error">{{ l.faltan === 1 ? 'Falta 1 archivo' : 'Faltan ' + l.faltan + ' archivos' }}</span>
            } @else if (l.pendientes) {
              <span class="mf-badge mf-badge-aviso">{{ l.pendientes }} para revisar</span>
            } @else {
              <span class="mf-badge mf-badge-ok">Todo bien</span>
            }
          </div>
          @if (l.faltan) {
            <p class="lt-espera">Los importes aparecen cuando estén todos los archivos.</p>
          } @else {
            <dl class="lt-montos">
              <div><dt>Base imponible</dt><dd>{{ l.base | importe }}</dd></div>
              <div><dt>{{ l.iibb_a_pagar ? 'IIBB a pagar' : 'IIBB a favor' }}</dt><dd [class.lq-favor]="!l.iibb_a_pagar">{{ l.iibb_a_pagar || l.iibb_a_favor | importe }}</dd></div>
              <div><dt>{{ l.iva_a_pagar || !l.iva_a_favor ? 'IVA a pagar' : 'IVA a favor' }}</dt><dd [class.lq-favor]="!l.iva_a_pagar && l.iva_a_favor">{{ l.iva_a_pagar || l.iva_a_favor | importe }}</dd></div>
            </dl>
          }
          <div class="lt-acciones">
            <span class="lt-abrir" aria-hidden="true">{{ l.faltan ? 'Seguir' : 'Abrir' }} →</span>
            <button type="button" class="mf-icono-btn mf-icono-btn-peligro" (click)="$event.stopPropagation(); borrar(l)"
              [attr.aria-label]="'Borrar ' + (l.periodo | periodo) + ' de ' + l.cliente" title="Borrar">✕</button>
          </div>
        </article>
      } @empty {
        <p class="mf-panel mf-vacio">{{ !cargadas() ? 'Cargando…' : lista().length ? 'Ninguna coincide con la búsqueda.' : 'Todavía no hay liquidaciones. Creá la primera acá arriba.' }}</p>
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
  protected readonly meses = [mesAnterior(1), mesAnterior(2), mesAnterior(3)];
  protected readonly clienteId = signal('');
  protected readonly periodo = signal(this.meses[0]);
  protected readonly cerrado = computed(() => this.periodo() <= this.meses[0]);
  protected readonly existente = computed(() => this.lista().find((l) => l.cliente_id === this.clienteId() && l.periodo === this.periodo()));
  protected readonly busca = signal('');
  protected readonly visibles = computed(() => {
    const t = simple(this.busca());
    const mes = new PeriodoPipe();
    return this.lista().filter((l) => !t || simple(`${l.cliente} ${l.cuit} ${mes.transform(l.periodo)}`).includes(t));
  });

  constructor() {
    void this.traer();
  }

  protected abrir(id: string): void {
    void this.router.navigate(['/liquidaciones', id]);
  }

  protected crear(): Promise<void> {
    return this.hacer(async () => this.abrir((await this.api.crear(this.clienteId(), this.periodo())).id));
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
      if (clientes.length === 1) this.clienteId.set(clientes[0].id);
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

/** «2026-10», tantos meses para atrás. Se liquida el mes que ya cerró. */
function mesAnterior(cuantos: number): string {
  const hoy = new Date();
  const d = new Date(hoy.getFullYear(), hoy.getMonth() - cuantos, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

const simple = (t: string) => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
