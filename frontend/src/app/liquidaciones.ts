import { Component, ElementRef, Injector, afterNextRender, computed, inject, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { Api } from './core/api';
import { CuitPipe, FechaPipe, ImportePipe, MesCortoPipe, PeriodoPipe } from './core/formato';
import { Cliente, Control, Cuenta, Resumen, ResumenProyeccion } from './core/modelos';
import { Avisos, Zona } from './core/ui';

/** Un mes de un cliente: su liquidación, su proyección o las dos. */
interface Mes {
  id: string;
  cliente_id: string;
  cliente: string;
  periodo: string;
  l?: Resumen;
  p?: ResumenProyeccion;
}

type Nivel = Control['nivel'] | 'nada';

const ESTADOS: Record<Nivel, { marca: string; texto: string }> = {
  error: { marca: '!', texto: 'Falta algo o hay un error' },
  aviso: { marca: '!', texto: 'Para revisar' },
  ok: { marca: '✓', texto: 'Todo bien' },
  nada: { marca: '–', texto: 'Sin empezar' },
};

/** Inicio: un cliente, un mes, cómo viene esa liquidación y el botón para seguirla. Al medio, las ya hechas. */
@Component({
  selector: 'app-liquidaciones',
  imports: [CuitPipe, FechaPipe, ImportePipe, MesCortoPipe, PeriodoPipe, RouterLink, Zona],
  host: { '(document:keydown.control.enter)': 'conTeclado($event)' },
  template: `
    <section class="ip" aria-labelledby="t-proy">
      <div class="ip-texto">
        <span class="ip-icono" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3v18h18" /><path d="m7 15 4-4 3 3 6-7" /><path d="M15 7h5v5" /></svg></span>
        <div>
          <h2 id="t-proy">Proyección de IVA</h2>
          <p>Cuánto va a pagar el cliente y qué saldo a favor trae, sin esperar a cerrar el mes.</p>
        </div>
      </div>
      <div class="ip-campos">
        <label>Cliente
          <select class="mf-input" [disabled]="!clientes().length" (change)="clienteId.set($any($event.target).value)">
            <option value="" [selected]="!cliente()">Elegí un cliente</option>
            @for (c of clientes(); track c.id) { <option [value]="c.id" [selected]="c.id === clienteId()">{{ c.nombre }}</option> }
          </select>
        </label>
        <div class="ip-meses" role="group" aria-label="Mes a proyectar">
          @for (m of meses; track m) { <button type="button" [attr.aria-pressed]="mesProyeccion() === m" (click)="mesProyeccion.set(m)">{{ nombreMes(m) }}</button> }
        </div>
      </div>
      <div class="ip-resultado" aria-live="polite">
        @if (cliente()?.categoria === 'mono') {
          <span>Es monotributista: no liquida IVA.</span>
        } @else {
          @if (proyectada(); as p) {
            <span>{{ !p.a_pagar && p.a_favor ? 'Tiene a favor' : 'Tiene que pagar' }}</span>
            <strong>$ {{ p.a_pagar || p.a_favor | importe }}</strong>
            <small>Con datos al {{ p.hasta | fecha }}</small>
          } @else {
            <span>{{ cliente() ? nombreMes(mesProyeccion()) + ' todavía no tiene proyección' : 'Elegí un cliente para empezar' }}</span>
          }
          <button type="button" class="ip-boton" [disabled]="!cliente() || ocupada()" (click)="proyectar()">{{ proyectada() ? 'Ver la proyección →' : 'Hacer la proyección →' }}</button>
        }
      </div>
    </section>

    <div class="in-cab">
      <div>
        <h2 class="mf-titulo-pantalla m-0">Liquidación del mes</h2>
        <p class="mf-sub m-0">Elegí el cliente y el mes: el color dice cómo viene y el botón te lleva a lo que sigue.</p>
      </div>
      <ul class="in-leyenda" aria-label="Qué quiere decir cada color">
        @for (n of niveles; track n) { <li><span class="in-marca" [attr.data-nivel]="n" aria-hidden="true">{{ estados[n].marca }}</span>{{ estados[n].texto }}</li> }
      </ul>
    </div>

    <div class="nc-grilla">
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
                <input class="mf-input w-full" type="search" placeholder="Buscar nombre o CUIT…" aria-label="Buscar cliente" [value]="busca()" (input)="busca.set($any($event.target).value)" (keydown.enter)="elegirPrimero($event)" />
              </div>
              <ul class="nc-lista-alta" aria-label="Clientes">
                @for (c of visibles(); track c.id) {
                  <li>
                    <button type="button" class="mf-item" [class.mf-item-elegido]="clienteId() === c.id" [attr.aria-pressed]="clienteId() === c.id" (click)="clienteId.set(c.id)">
                      <span class="in-marca" [attr.data-nivel]="nivelDe(c.id)" aria-hidden="true">{{ estados[nivelDe(c.id)].marca }}</span>
                      <span class="min-w-0 flex-1">
                        <span class="nc-nombre">{{ c.nombre }}</span>
                        <span class="mono mf-tenue block text-xs">{{ c.cuit | cuit }}</span>
                      </span>
                      @if (c.sirtac) { <span class="lq-chip-sirtac lq-chip-mini" title="Tiene SIRTAC: retenciones de tarjetas">SIRTAC</span> }
                      <span class="sr-only">{{ periodo() | periodo }}: {{ estados[nivelDe(c.id)].texto }}</span>
                    </button>
                  </li>
                } @empty {
                  <li class="in-vacio">
                    @if (!cargadas()) { Cargando… } @else if (clientes().length) { Sin resultados. } @else {
                      <strong>Todavía no hay clientes</strong>
                      <a routerLink="/clientes" class="mf-btn mf-btn-chico">Cargar el primero →</a>
                    }
                  </li>
                }
              </ul>
            </div>
          </div>

          <div class="in-columna">
            <div class="mf-panel-titulo">
              <h2>Historial</h2>
              @if (cliente() && hechas().length) {
                <div class="ps-partes in-partes ml-auto" role="group" aria-label="Qué historial ver">
                  <button type="button" [attr.aria-pressed]="!todas()" (click)="todas.set(false)">Este cliente</button>
                  <button type="button" [attr.aria-pressed]="todas()" (click)="todas.set(true)">Todos</button>
                </div>
              }
            </div>
            <div class="mf-lista">
              <div class="mf-lista-cab"><span class="truncate">{{ deTodos() ? 'Todos los clientes' : cliente()!.nombre }} ({{ historial().length }})</span></div>
              <ul class="nc-lista-alta in-historial" aria-label="Liquidaciones hechas">
                @for (x of historial(); track x.id) {
                  <li class="in-hecha" [class.in-activa]="x.cliente_id === clienteId() && x.periodo === periodo()">
                    @if (x.l; as l) {
                    <button type="button" class="mf-item" [attr.aria-pressed]="l.id === actual()?.id" (click)="elegir(l)" (dblclick)="abrir(l.id)">
                      <span class="in-mes" [attr.data-nivel]="l.estado" aria-hidden="true"><strong>{{ l.periodo | mesCorto }}</strong><span>{{ l.periodo.slice(0, 4) }}</span></span>
                      <span class="min-w-0 flex-1">
                        <span class="sr-only">{{ l.periodo | periodo }}. </span>
                        @if (deTodos()) { <span class="nc-nombre">{{ l.cliente }}</span> }
                        <span class="mf-badge" [class]="'mf-badge-' + l.estado">{{ textoDe(l) }}</span>
                        @if (l.faltan) {
                          <span class="mf-tenue block text-xs">Modificada el {{ l.modificada.slice(0, 10) | fecha }}</span>
                        } @else {
                          <span class="in-saldos">
                            <span class="in-saldo in-iibb" [class.in-favor]="!l.iibb_a_pagar"><span>IIBB {{ l.iibb_a_pagar ? 'a pagar' : 'a favor' }}</span> <strong>$ {{ l.iibb_a_pagar || l.iibb_a_favor | importe }}</strong></span>
                            <span class="in-saldo in-iva" [class.in-favor]="ivaAFavor(l)"><span>IVA {{ ivaAFavor(l) ? 'a favor' : 'a pagar' }}</span> <strong>$ {{ l.iva_a_pagar || l.iva_a_favor | importe }}</strong></span>
                          </span>
                        }
                      </span>
                    </button>
                    <a class="mf-btn mf-btn-suave mf-btn-mini" [routerLink]="['/liquidaciones', l.id]" [attr.aria-label]="'Abrir ' + (l.periodo | periodo) + ' de ' + l.cliente">Abrir</a>
                    <button type="button" class="mf-icono-btn mf-icono-btn-peligro" (click)="borrar(l)" [attr.aria-label]="'Borrar ' + (l.periodo | periodo) + ' de ' + l.cliente" title="Borrar">✕</button>
                    } @else {
                      <button type="button" class="mf-item" [attr.aria-pressed]="x.cliente_id === clienteId() && x.periodo === periodo()" (click)="elegir(x)">
                        <span class="in-mes" data-nivel="nada" aria-hidden="true"><strong>{{ x.periodo | mesCorto }}</strong><span>{{ x.periodo.slice(0, 4) }}</span></span>
                        <span class="min-w-0 flex-1">
                          <span class="sr-only">{{ x.periodo | periodo }}. </span>
                          @if (deTodos()) { <span class="nc-nombre">{{ x.cliente }}</span> }
                          <span class="mf-tenue text-xs">Sin liquidar todavía</span>
                        </span>
                      </button>
                    }
                    @if (x.p; as p) {
                      <div class="in-proy">
                        <a [routerLink]="['/proyecciones', p.id]" [attr.aria-label]="'Ver la proyección de IVA de ' + (p.periodo | periodo) + ' de ' + p.cliente">
                          <span><b>Proyección de IVA</b> con datos al {{ p.hasta | fecha }}</span>
                          <strong [class.in-favor]="!p.a_pagar && p.a_favor">{{ !p.a_pagar && p.a_favor ? 'A favor' : 'A pagar' }} $ {{ p.a_pagar || p.a_favor | importe }}</strong>
                        </a>
                        <button type="button" class="mf-icono-btn mf-icono-btn-peligro" (click)="borrarProyeccion(p)" [attr.aria-label]="'Borrar la proyección de ' + (p.periodo | periodo) + ' de ' + p.cliente" title="Borrar la proyección">✕</button>
                      </div>
                    }
                  </li>
                } @empty {
                  <li class="in-vacio">{{ !cargadas() ? 'Cargando…' : deTodos() ? 'Todavía no hay liquidaciones.' : 'Este cliente todavía no tiene liquidaciones.' }}</li>
                }
              </ul>
            </div>
          </div>
        </div>
      </section>

      <div class="nc-lado">
        <section class="mf-panel" aria-labelledby="t-mes">
          <div class="mf-panel-titulo"><h2 id="t-mes"><span class="mf-paso-num" aria-hidden="true">2</span>Mes a liquidar</h2></div>
          <div class="in-meses">
            <input class="mf-input" type="month" aria-label="Mes a liquidar" [max]="esteMes" [value]="periodo()" (change)="periodo.set($any($event.target).value)" />
            @for (m of meses; track m) {
              <button type="button" class="mf-btn mf-btn-suave mf-btn-mini" [class.mf-btn-elegido]="periodo() === m" [attr.aria-pressed]="periodo() === m" (click)="periodo.set(m)" [attr.aria-label]="m | periodo">{{ nombreMes(m) }}</button>
            }
          </div>
          @if (futuro()) { <p class="in-nota in-nota-error" role="alert">Ese mes todavía no empezó.</p> }
          @else if (periodo() === esteMes) { <p class="in-nota in-nota-aviso">El mes todavía no terminó: lo que se baje puede estar incompleto. Para saber cuánto IVA va a pagar, usá la proyección, arriba.</p> }
        </section>

        <section class="mf-panel" aria-labelledby="t-estado" aria-live="polite">
          <div class="mf-panel-titulo">
            <h2 id="t-estado"><span class="mf-paso-num" aria-hidden="true">3</span>Cómo viene</h2>
            @if (actual()?.vencimiento; as v) { <span class="mf-sub ml-auto">Vence el {{ v | fecha }}</span> }
          </div>
          <div class="in-estado" [attr.data-nivel]="nivel()">
            <span class="in-marca" [attr.data-nivel]="nivel()" aria-hidden="true">{{ estados[nivel()].marca }}</span>
            <div class="min-w-0 flex-1">
              <strong>{{ actual() ? textoDe(actual()!) : cliente() ? 'Sin empezar' : 'Elegí un cliente' }}</strong>
              @if (puntos().length) {
                <ul>
                  @for (p of puntos().slice(0, 5); track p.titulo) { <li [attr.data-nivel]="p.nivel"><span class="sr-only">{{ p.nivel === 'error' ? 'Error: ' : 'Para revisar: ' }}</span>{{ p.titulo }}</li> }
                  @if (puntos().length > 5) { <li class="in-mas">y {{ puntos().length - 5 }} más</li> }
                </ul>
              }
            </div>
          </div>
          @if (actual(); as a) {
            @if (!a.faltan) {
              <dl class="in-montos">
                <div><dt>Base imponible</dt><dd>{{ a.base | importe }}</dd></div>
                <div><dt>{{ a.iibb_a_pagar ? 'IIBB a pagar' : 'IIBB a favor' }}</dt><dd class="in-iibb" [class.lq-favor]="!a.iibb_a_pagar">{{ a.iibb_a_pagar || a.iibb_a_favor | importe }}</dd></div>
                <div><dt>{{ ivaAFavor(a) ? 'IVA a favor' : 'IVA a pagar' }}</dt><dd class="in-iva" [class.lq-favor]="ivaAFavor(a)">{{ a.iva_a_pagar || a.iva_a_favor | importe }}</dd></div>
              </dl>
            }
          }
        </section>

        <div class="mf-panel nc-ejecutar">
          <p class="m-0 min-w-0 flex-1 text-sm">
            <strong>{{ cliente()?.nombre ?? 'Ningún cliente' }}</strong>
            @if (cliente()?.sirtac) { <span class="lq-chip-sirtac lq-chip-mini" title="El Excel lleva la hoja «Sirtac» y el bot de ARCA la baja">Con SIRTAC</span> }
            @if (periodo()) { <span class="mf-tenue"> · {{ periodo() | periodo }}</span> } @else { <span class="mf-tenue"> · falta elegir el mes</span> }
          </p>
          <button type="button" class="mf-btn nc-boton" [disabled]="!listo() || ocupada()" (click)="avanzar()">{{ boton() }}</button>
          <span class="nc-atajo mf-tenue" aria-hidden="true"><kbd>Ctrl</kbd> + <kbd>Enter</kbd></span>
        </div>
      </div>
    </div>

    <section class="mf-panel in-fo" aria-labelledby="t-fo">
      <div>
        <h2 id="t-fo">¿Ya tenés la planilla hecha?</h2>
        <p class="mf-sub m-0">Se cargan solos el cliente, las ventas, las compras, las percepciones y los saldos.</p>
      </div>
      <app-zona titulo="Soltá el FO 04-03" ayuda="Un Excel con la hoja «Liq»" tipos=".xlsx" [ocupada]="ocupada()" (archivos)="importar($event[0])" />
    </section>
  `,
})
export class Liquidaciones {
  private readonly api = inject(Api);
  private readonly avisos = inject(Avisos);
  private readonly router = inject(Router);
  private readonly injector = inject(Injector);
  private readonly yo: HTMLElement = inject(ElementRef).nativeElement;

  protected readonly estados = ESTADOS;
  protected readonly niveles: Nivel[] = ['error', 'aviso', 'ok', 'nada'];
  protected readonly lista = signal<Resumen[]>([]);
  protected readonly clientes = signal<Cliente[]>([]);
  private readonly xubio = signal<Cuenta | null>(null);
  private readonly proyecciones = signal<ResumenProyeccion[]>([]);
  protected readonly cargadas = signal(false);
  protected readonly ocupada = signal(false);

  protected readonly esteMes = mesAnterior(0);
  /** El que está en curso va primero: es el que se proyecta. */
  protected readonly meses = [this.esteMes, mesAnterior(1), mesAnterior(2)];
  protected readonly clienteId = signal('');
  protected readonly periodo = signal(this.meses[1]);
  protected readonly futuro = computed(() => this.periodo() > this.esteMes);
  protected readonly cliente = computed(() => this.clientes().find((c) => c.id === this.clienteId()) ?? null);

  protected readonly busca = signal('');
  protected readonly visibles = computed(() => {
    const t = simple(this.busca()), numeros = t.replace(/\D/g, '');
    return this.clientes().filter((c) => !t || simple(c.nombre).includes(t) || (!!numeros && c.cuit.includes(numeros)));
  });

  protected readonly todas = signal(false);
  protected readonly deTodos = computed(() => this.todas() || !this.cliente());
  /** Las liquidaciones y las proyecciones, juntas por cliente y mes, de la más nueva a la más vieja. */
  protected readonly hechas = computed<Mes[]>(() => {
    const salida = new Map<string, Mes>(this.lista().map((l) => [l.id, { ...l, l }]));
    for (const p of this.proyecciones()) {
      const id = `${p.cliente_id}_${p.periodo}`;
      salida.set(id, { id, cliente_id: p.cliente_id, cliente: p.cliente, periodo: p.periodo, l: salida.get(id)?.l, p });
    }
    return [...salida.values()].sort((a, b) => b.periodo.localeCompare(a.periodo));
  });
  protected readonly historial = computed(() => this.hechas().filter((x) => this.deTodos() || x.cliente_id === this.clienteId()));

  /** Cómo está el mes elegido en cada cliente: el color de la lista. */
  private readonly delMes = computed(() => new Map(this.lista().filter((l) => l.periodo === this.periodo()).map((l) => [l.cliente_id, l])));
  protected readonly actual = computed(() => this.delMes().get(this.clienteId()) ?? null);
  protected readonly nivel = computed<Nivel>(() => this.actual()?.estado ?? 'nada');
  /** Lo que falta o hay que mirar. Si todavía no se empezó, lo que conviene cargar antes. */
  protected readonly puntos = computed(() => this.actual()?.problemas ?? this.previos());
  /** El mes de la proyección es aparte del que se liquida: arranca en el que está en curso. */
  protected readonly mesProyeccion = signal(this.esteMes);
  protected readonly proyectada = computed(() => this.proyecciones().find((p) => p.cliente_id === this.clienteId() && p.periodo === this.mesProyeccion()));
  protected readonly listo = computed(() => !!this.cliente() && !!this.periodo() && !this.futuro());
  protected readonly boton = computed(() => {
    const a = this.actual();
    if (!a) return 'Empezar la liquidación →';
    return a.faltan ? 'Seguir: cargar los archivos →' : a.estado === 'ok' ? 'Ver la liquidación →' : 'Seguir: revisar →';
  });

  constructor() {
    void this.traer(true);
  }

  protected nivelDe(id: string): Nivel {
    return this.delMes().get(id)?.estado ?? 'nada';
  }

  protected textoDe(l: Resumen): string {
    if (l.faltan) return l.faltan === 1 ? 'Falta 1 archivo' : `Faltan ${l.faltan} archivos`;
    const errores = l.problemas.filter((p) => p.nivel === 'error').length;
    if (errores) return errores === 1 ? '1 error' : `${errores} errores`;
    return l.problemas.length ? `${l.problemas.length} para revisar` : 'Todo bien';
  }

  protected ivaAFavor(l: Resumen): boolean {
    return !l.iva_a_pagar && !!l.iva_a_favor;
  }

  protected elegir(l: Pick<Mes, 'cliente_id' | 'periodo'>): void {
    this.clienteId.set(l.cliente_id);
    this.periodo.set(l.periodo);
  }

  protected elegirPrimero(e: Event): void {
    e.preventDefault();
    const c = this.visibles()[0];
    if (c) this.clienteId.set(c.id);
  }

  protected abrir(id: string): void {
    void this.router.navigate(['/liquidaciones', id]);
  }

  protected conTeclado(e: Event): void {
    if (this.avisos.abierta()) return;
    e.preventDefault();
    void this.avanzar();
  }

  protected async avanzar(): Promise<void> {
    if (!this.listo()) return;
    const a = this.actual();
    if (a) return this.abrir(a.id);
    await this.hacer(async () => this.abrir((await this.api.crear(this.clienteId(), this.periodo())).id));
  }

  /** La proyección va aparte: no empieza ni cambia la liquidación del mes. */
  protected async proyectar(): Promise<void> {
    if (!this.cliente()) return;
    await this.hacer(async () => {
      const { id } = await this.api.abrirProyeccion(this.clienteId(), this.mesProyeccion());
      await this.router.navigate(['/proyecciones', id]);
    });
  }

  protected async borrarProyeccion(p: ResumenProyeccion): Promise<void> {
    const mes = new PeriodoPipe().transform(p.periodo);
    if (!(await this.avisos.confirmar('¿Borrar la proyección?', `Se borra la proyección de IVA de ${mes} de ${p.cliente}. La liquidación del mes no se toca.`, 'Borrar'))) return;
    await this.hacer(async () => {
      await this.api.borrarProyeccion(p.id);
      await this.traer(false);
    });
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
      await this.traer(false);
    });
  }

  /** «Noviembre»; con el año solo si es otro. */
  protected nombreMes(m: string): string {
    const [mes, anio] = new PeriodoPipe().transform(m).split(' de ');
    return mes.charAt(0).toUpperCase() + mes.slice(1) + (anio === this.esteMes.slice(0, 4) ? '' : ` ${anio}`);
  }

  /** Con muchos clientes, que el elegido no quede fuera de la vista (sin mover la página). */
  private mostrarElegido(): void {
    const item = this.yo.querySelector<HTMLElement>('.nc-lista-alta .mf-item-elegido'), lista = item?.closest('ul');
    if (item && lista) lista.scrollTop += item.getBoundingClientRect().top - lista.getBoundingClientRect().top - lista.clientHeight / 2;
  }

  private previos(): Resumen['problemas'] {
    const c = this.cliente();
    if (!c) return [];
    const tiene = (codigo: number) => c.jurisdicciones.some((j) => j.codigo === codigo);
    const claves = [
      !this.xubio()?.cargada && 'Xubio', !c.claves.arca.cargada && 'ARCA',
      tiene(901) && !c.claves.agip.cargada && 'AGIP', tiene(902) && !c.claves.arba.cargada && 'ARBA',
    ].filter(Boolean);
    return [
      ...(c.jurisdicciones.length ? [] : [{ nivel: 'error' as const, titulo: 'Al cliente le faltan los coeficientes y alícuotas: cargalos en Clientes' }]),
      ...(claves.length ? [{ nivel: 'aviso' as const, titulo: `Sin la clave de ${claves.join(', ')} el bot no puede entrar: cargala en Clientes, o subí esos archivos a mano` }] : []),
    ];
  }

  private async traer(primera: boolean): Promise<void> {
    try {
      const [lista, { clientes, xubio }, proyecciones] = await Promise.all([this.api.liquidaciones(), this.api.clientes(), this.api.proyecciones()]);
      this.proyecciones.set(proyecciones);
      this.lista.set(lista);
      this.clientes.set(clientes);
      this.xubio.set(xubio);
      if (primera) {
        // Se arranca donde se dejó: el último cliente y, si quedó algo pendiente, ese mes.
        const ultima = lista.filter((l) => clientes.some((c) => c.id === l.cliente_id)).sort((a, b) => b.modificada.localeCompare(a.modificada))[0];
        if (ultima) {
          this.clienteId.set(ultima.cliente_id);
          if (ultima.estado !== 'ok') this.periodo.set(ultima.periodo);
        } else if (clientes.length === 1) this.clienteId.set(clientes[0].id);
      }
      this.cargadas.set(true);
      if (primera) afterNextRender(() => this.mostrarElegido(), { injector: this.injector });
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
