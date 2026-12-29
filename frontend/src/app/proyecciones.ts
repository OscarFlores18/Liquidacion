import { Component, computed, inject, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { Api } from './core/api';
import { CuitPipe, FechaPipe, ImportePipe, MesCortoPipe, PeriodoPipe, mesAnterior, nombreMes, simple } from './core/formato';
import { Cliente, ResumenProyeccion } from './core/modelos';
import { Avisos } from './core/ui';

/** Las proyecciones de IVA: el historial de cada cliente y el botón para hacer la de un mes. */
@Component({
  selector: 'app-proyecciones',
  imports: [CuitPipe, FechaPipe, ImportePipe, MesCortoPipe, PeriodoPipe, RouterLink],
  template: `
    <div class="in-cab">
      <div class="pr-titulo">
        <span class="pr-icono" aria-hidden="true"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 17l6-6 4 4 8-8M15 7h6v6" /></svg></span>
        <div>
          <h2 class="mf-titulo-pantalla m-0">Proyecciones de IVA <span class="pr-chip">Estimación</span></h2>
          <p class="mf-sub m-0">Cuánto IVA va a pagar un cliente con lo registrado hasta un día del mes. No es la liquidación, ni la toca.</p>
        </div>
      </div>
    </div>

    <div class="nc-grilla pr-pantalla">
      <section class="mf-panel" aria-label="Cliente e historial">
        <div class="in-listas">
          <div class="in-columna">
            <div class="mf-panel-titulo">
              <h2><span class="mf-paso-num" aria-hidden="true">1</span>Cliente</h2>
              <a routerLink="/clientes" class="mf-btn mf-btn-suave mf-btn-mini ml-auto">Administrar</a>
            </div>
            <div class="mf-lista">
              <div class="mf-lista-cab"><span>Elegí uno ({{ clientes().length }})</span></div>
              <div class="p-1.5">
                <input class="mf-input w-full" type="search" placeholder="Buscar nombre o CUIT…" aria-label="Buscar cliente" [value]="busca()" (input)="busca.set($any($event.target).value)" />
              </div>
              <ul class="nc-lista-alta" aria-label="Clientes">
                @for (c of visibles(); track c.id) {
                  <li>
                    <button type="button" class="mf-item" [class.mf-item-elegido]="clienteId() === c.id" [attr.aria-pressed]="clienteId() === c.id" (click)="elegirCliente(c.id)">
                      <span class="min-w-0 flex-1">
                        <span class="nc-nombre">{{ c.nombre }}</span>
                        <span class="mono mf-tenue block text-xs">{{ c.cuit | cuit }}</span>
                      </span>
                    </button>
                  </li>
                } @empty {
                  <li class="in-vacio">{{ !cargadas() ? 'Cargando…' : clientes().length ? 'Sin resultados.' : 'No hay clientes para proyectar: cargalos en Clientes.' }}</li>
                }
              </ul>
            </div>
            @if (monos()) { <p class="mf-ayuda">Los monotributistas no aparecen: no liquidan IVA.</p> }
          </div>

          <div class="in-columna">
            <div class="mf-panel-titulo">
              <h2>Historial</h2>
              @if (cliente() && lista().length) {
                <div class="ps-partes in-partes ml-auto" role="group" aria-label="Qué historial ver">
                  <button type="button" [attr.aria-pressed]="!todas()" (click)="todas.set(false)">Este cliente</button>
                  <button type="button" [attr.aria-pressed]="todas()" (click)="todas.set(true)">Todos</button>
                </div>
              }
            </div>
            <div class="mf-lista">
              <div class="mf-lista-cab"><span class="truncate">{{ deTodos() ? 'Todos los clientes' : cliente()!.nombre }} ({{ historial().length }})</span></div>
              <ul class="nc-lista-alta in-historial" aria-label="Proyecciones hechas">
                @for (p of historial(); track p.id) {
                  <li class="in-hecha" [class.in-activa]="p.id === actual()?.id">
                    <button type="button" class="mf-item" [attr.aria-pressed]="p.id === actual()?.id" (click)="elegir(p)" (dblclick)="abrir(p.id)">
                      <span class="in-mes" data-nivel="nada" aria-hidden="true"><strong>{{ p.periodo | mesCorto }}</strong><span>{{ p.periodo.slice(0, 4) }}</span></span>
                      <span class="min-w-0 flex-1">
                        <span class="sr-only">{{ p.periodo | periodo }}. </span>
                        @if (deTodos()) { <span class="nc-nombre">{{ p.cliente }}</span> }
                        @if (p.cargada) {
                          <span class="pr-chip">Proyección</span> <span class="mf-tenue text-xs">al {{ p.hasta | fecha }}</span>
                          <span class="in-saldos"><span class="in-saldo in-iva" [class.in-favor]="aFavor(p)"><span>IVA {{ aFavor(p) ? 'a favor' : 'a pagar' }}</span> <strong>$ {{ p.a_pagar || p.a_favor | importe }}</strong></span></span>
                        } @else { <span class="pr-chip">Proyección</span> <span class="mf-tenue text-xs">sin datos todavía</span> }
                      </span>
                    </button>
                    <a class="mf-btn mf-btn-suave mf-btn-mini" [routerLink]="['/proyecciones', p.id]" [attr.aria-label]="'Abrir la proyección de ' + (p.periodo | periodo) + ' de ' + p.cliente">Abrir</a>
                    <button type="button" class="mf-icono-btn mf-icono-btn-peligro" [disabled]="ocupada()" (click)="borrar(p)" [attr.aria-label]="'Borrar la proyección de ' + (p.periodo | periodo) + ' de ' + p.cliente" title="Borrar">✕</button>
                  </li>
                } @empty {
                  <li class="in-vacio">{{ !cargadas() ? 'Cargando…' : deTodos() ? 'Todavía no hay proyecciones.' : 'Este cliente todavía no tiene proyecciones.' }}</li>
                }
              </ul>
            </div>
          </div>
        </div>
      </section>

      <div class="nc-lado">
        <section class="mf-panel" aria-labelledby="t-mes">
          <div class="mf-panel-titulo"><h2 id="t-mes"><span class="mf-paso-num" aria-hidden="true">2</span>Mes a proyectar</h2></div>
          <div class="in-meses">
            <input class="mf-input" type="month" aria-label="Mes a proyectar" [max]="esteMes" [value]="periodo()" (change)="periodo.set($any($event.target).value)" />
            @for (m of meses; track m) {
              <button type="button" class="mf-btn mf-btn-suave mf-btn-mini" [class.mf-btn-elegido]="periodo() === m" [attr.aria-pressed]="periodo() === m" (click)="periodo.set(m)" [attr.aria-label]="m | periodo">{{ nombreMes(m) }}</button>
            }
          </div>
          @if (futuro()) { <p class="in-nota in-nota-error" role="alert">Ese mes todavía no empezó.</p> }
          @else { <p class="mf-ayuda">El día hasta el que se proyecta se elige adentro.</p> }
        </section>

        <div class="mf-panel nc-ejecutar">
          <div class="nc-quien">
            @if (periodo(); as m) { <span class="in-mes" data-nivel="nada" aria-hidden="true"><strong>{{ m | mesCorto }}</strong><span>{{ m.slice(0, 4) }}</span></span> }
            <p>
              <strong>{{ cliente()?.nombre ?? 'Elegí un cliente' }}</strong>
              <span class="mf-tenue">{{ periodo() ? (periodo() | periodo) : 'Falta elegir el mes' }}</span>
            </p>
          </div>
          @if (actual(); as a) { <p class="mf-ayuda">{{ a.cargada ? 'Ese mes ya está proyectado, con datos al ' + (a.hasta | fecha) + '.' : 'Ese mes ya está creado: falta traer los datos.' }}</p> }
          <button type="button" class="mf-btn nc-boton" [disabled]="!listo() || ocupada()" (click)="crear()">{{ actual() ? 'Abrir la proyección →' : 'Crear la proyección →' }}</button>
        </div>
      </div>
    </div>
  `,
})
export class Proyecciones {
  private readonly api = inject(Api);
  private readonly avisos = inject(Avisos);
  private readonly router = inject(Router);

  protected readonly nombreMes = nombreMes;
  protected readonly lista = signal<ResumenProyeccion[]>([]);
  protected readonly clientes = signal<Cliente[]>([]);
  protected readonly monos = signal(false);
  protected readonly cargadas = signal(false);
  protected readonly ocupada = signal(false);

  protected readonly esteMes = mesAnterior(0);
  protected readonly meses = [this.esteMes, mesAnterior(1), mesAnterior(2)];
  protected readonly periodo = signal(this.esteMes);
  protected readonly futuro = computed(() => this.periodo() > this.esteMes);
  protected readonly clienteId = signal('');
  protected readonly cliente = computed(() => this.clientes().find((c) => c.id === this.clienteId()) ?? null);

  protected readonly busca = signal('');
  protected readonly visibles = computed(() => {
    const t = simple(this.busca()), numeros = t.replace(/\D/g, '');
    return this.clientes().filter((c) => !t || simple(c.nombre).includes(t) || (!!numeros && c.cuit.includes(numeros)));
  });

  /** Se entra viendo el historial de todos. */
  protected readonly todas = signal(true);
  protected readonly deTodos = computed(() => this.todas() || !this.cliente());
  protected readonly historial = computed(() =>
    this.lista().filter((p) => this.deTodos() || p.cliente_id === this.clienteId())
      .sort((a, b) => b.periodo.localeCompare(a.periodo) || a.cliente.localeCompare(b.cliente)));
  /** La que ya está hecha de ese cliente y ese mes. */
  protected readonly actual = computed(() => this.lista().find((p) => p.cliente_id === this.clienteId() && p.periodo === this.periodo()) ?? null);
  protected readonly listo = computed(() => !!this.cliente() && !!this.periodo() && !this.futuro());

  constructor() {
    void this.traer();
  }

  protected aFavor(p: ResumenProyeccion): boolean {
    return !p.a_pagar && !!p.a_favor;
  }

  protected elegirCliente(id: string): void {
    this.clienteId.set(id);
    this.todas.set(false);
  }

  protected elegir(p: ResumenProyeccion): void {
    this.clienteId.set(p.cliente_id);
    this.periodo.set(p.periodo);
  }

  protected abrir(id: string): void {
    void this.router.navigate(['/proyecciones', id]);
  }

  protected async crear(): Promise<void> {
    if (!this.listo()) return;
    const a = this.actual();
    if (a) return this.abrir(a.id);
    await this.hacer(async () => this.abrir((await this.api.abrirProyeccion(this.clienteId(), this.periodo())).id));
  }

  protected async borrar(p: ResumenProyeccion): Promise<void> {
    const mes = new PeriodoPipe().transform(p.periodo);
    if (!(await this.avisos.confirmar('¿Borrar la proyección?', `Se borra la proyección de IVA de ${mes} de ${p.cliente}. La liquidación del mes no se toca.`, 'Borrar'))) return;
    await this.hacer(async () => {
      await this.api.borrarProyeccion(p.id);
      this.lista.set(await this.api.proyecciones());
    });
  }

  private async traer(): Promise<void> {
    try {
      const [lista, { clientes }] = await Promise.all([this.api.proyecciones(), this.api.clientes()]);
      this.lista.set(lista);
      this.clientes.set(clientes.filter((c) => c.categoria !== 'mono'));
      this.monos.set(clientes.some((c) => c.categoria === 'mono'));
      if (this.clientes().length === 1) this.clienteId.set(this.clientes()[0].id);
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
