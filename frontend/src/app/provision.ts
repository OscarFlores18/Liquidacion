import { Component, DestroyRef, ElementRef, computed, effect, inject, signal, viewChild } from '@angular/core';
import { Api } from './core/api';
import { CuitPipe, ImportePipe } from './core/formato';
import { CuentaXubio, Provision, ProvisionCliente, PruebaXubio, TraidoXubio } from './core/modelos';
import { Planilla } from './core/planilla';
import { Avisos, guardarComo } from './core/ui';

type Tarea = 'bajar' | 'cuentas' | 'probar' | 'subir';

/**
 * El asiento de provisión de IIBB del mes, aparte de las liquidaciones: se eligen clientes de los cargados,
 * el bot baja sus ventas de Xubio, se arma la hoja como el Excel del estudio y el bot crea el asiento en Xubio.
 */
@Component({
  selector: 'app-provision',
  imports: [CuitPipe, ImportePipe, Planilla],
  template: `
    <div class="in-cab">
      <div>
        <h2 class="mf-titulo-pantalla m-0">Provisión de IIBB</h2>
        <p class="mf-sub m-0">Elegí el mes y los clientes. El bot baja de Xubio las ventas de cada uno, se arma el Excel con un bloque por cliente
          y después el bot crea el asiento en Xubio.</p>
      </div>
    </div>

    <div class="pv-grilla">
      <section class="mf-panel" aria-labelledby="pv-mes">
        <div class="mf-panel-titulo"><h2 id="pv-mes"><span class="mf-paso-num" aria-hidden="true">1</span>Mes</h2></div>
        <input class="mf-input w-full" type="month" aria-label="Mes de la provisión" [value]="periodo()" (change)="elegirMes($any($event.target).value)" />
        <p class="mf-ayuda">El asiento va con fecha {{ ultimoDia() }}.</p>

        <div class="mf-panel-titulo pv-sub">
          <h2 id="pv-clientes"><span class="mf-paso-num" aria-hidden="true">2</span>Clientes</h2>
          <span class="mf-badge">{{ elegidos().length }} de {{ clientes().length }} elegidos</span>
        </div>
        @if (clientes().length > 1) {
          <div class="pv-meses" role="group" aria-label="Elegir todos o ninguno">
            <button type="button" class="mf-btn mf-btn-suave mf-btn-mini" (click)="todos(true)">Todos</button>
            <button type="button" class="mf-btn mf-btn-suave mf-btn-mini" (click)="todos(false)">Ninguno</button>
          </div>
        }
        <ul class="pv-clientes" aria-labelledby="pv-clientes">
          @for (c of clientes(); track c.id) {
            <li class="pv-fila" [class.pv-fuera]="!elegidas().has(c.id)">
              <input type="checkbox" class="pv-marca" [id]="'pv-c-' + c.id" [checked]="elegidas().has(c.id)" (change)="cambiar(c.id)" />
              <label class="pv-quien" [for]="'pv-c-' + c.id">
                <strong class="nc-nombre">{{ c.cliente }}</strong>
                <span class="mono mf-tenue text-xs">{{ c.cuit | cuit }}</span>
                @if (c.listo) {
                  <span class="pv-estado pv-estado-ok">✓ {{ c.cantidad }} {{ c.cantidad === 1 ? 'venta' : 'ventas' }} · Base {{ c.base | importe }}</span>
                  <span class="pv-estado">IVA {{ c.iva | importe }}</span>
                } @else if (c.error) {
                  <span class="pv-estado pv-estado-error" [title]="c.error">No se pudo bajar: {{ c.error }}</span>
                } @else {
                  <span class="pv-estado">Sin bajar de Xubio</span>
                }
                @for (a of c.altas; track a) { <span class="pv-estado pv-estado-alta" role="alert">⚠ {{ a }}</span> }
                @for (a of c.avisos; track a) { <span class="pv-estado pv-estado-aviso">{{ a }}</span> }
              </label>
              @if (c.listo) {
                <button type="button" class="mf-icono-btn pv-ojo" (click)="ver(c.id)" [attr.aria-label]="'Ver lo que trajo de Xubio para ' + c.cliente" [title]="'Ver lo que trajo de Xubio (bajado el ' + cuando(c.bajado) + ')'">
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z" /><circle cx="12" cy="12" r="3" /></svg>
                </button>
              }
            </li>
          } @empty {
            <li class="in-vacio">{{ cargando() ? 'Cargando…' : 'No hay clientes cargados: agregalos en Clientes.' }}</li>
          }
        </ul>
        <button type="button" class="mf-btn w-full" [disabled]="!!bot()?.activa || !elegidos().length" (click)="lanzar('bajar')">
          ⬇ {{ bot()?.activa && bot()!.tarea === 'bajar' ? 'Bajando de Xubio…' : 'Bajar ventas de Xubio (' + elegidos().length + ')' }}</button>
      </section>

      <div class="pv-derecha">
    <section class="mf-panel pv-hoja" aria-labelledby="pv-titulo-hoja">
      <div class="mf-panel-titulo">
        <h2 id="pv-titulo-hoja"><span class="mf-paso-num" aria-hidden="true">3</span>Excel · Hoja {{ datos()?.hoja?.nombre ?? '' }}</h2>
        <span class="mf-badge">{{ listos().length }} {{ listos().length === 1 ? 'cliente' : 'clientes' }}</span>
        @if (listos().length) { <span class="mf-sub">Total a provisionar {{ total() | importe }}</span> }
        <button type="button" class="mf-btn mf-btn-chico ml-auto" [disabled]="!listos().length || bajando()" (click)="bajar()">
          {{ bajando() ? 'Armando…' : '⬇ Descargar Excel' }}</button>
      </div>
      @if (listos().length) {
        @if (datos()?.hoja; as h) { <app-planilla [hoja]="h" [logo]="false" ajustar /> }
      } @else {
        <p class="mf-vacio">Elegí clientes y bajá sus ventas de Xubio: acá aparece la hoja entera, como el Excel del estudio.</p>
      }
    </section>

        <section class="mf-panel" aria-labelledby="pv-titulo-xubio">
          <div class="mf-panel-titulo">
            <h2 id="pv-titulo-xubio"><span class="mf-paso-num" aria-hidden="true">4</span>Subir a Xubio</h2>
          </div>
          <p class="mf-sub pv-una">Las cuentas son las de cada empresa en Xubio. Si el asiento del mes ya está, el bot frena y avisa.
            @if (aSubir().length) {
              <button type="button" class="mf-btn-link" [disabled]="!!bot()?.activa" (click)="lanzar('cuentas')">
                {{ bot()?.activa && bot()!.tarea === 'cuentas' ? 'Trayendo cuentas…' : sinCuentas().length ? 'Traer cuentas de Xubio' : 'Actualizar cuentas' }}</button>
            }
          </p>
          @if (aSubir().length > 1) {
            <div class="pv-tabs" role="tablist" aria-label="Asiento de cada cliente">
              @for (x of aSubir(); track x.id) {
                <button type="button" role="tab" class="pv-tab" [class.pv-tab-activa]="x.id === enPestana()?.id" [attr.aria-selected]="x.id === enPestana()?.id"
                  [title]="x.cliente" (click)="pestana.set(x.id); cerrarBusqueda()">
                  <span class="pv-tab-nombre">{{ x.cliente }}</span>
                  @if (x.asiento) { <span class="pv-tab-ya" title="Ya creado en Xubio">✓</span> }
                </button>
              }
            </div>
          }
          @if (enPestana(); as c) {
            <div class="pv-xu" [class.pv-xu-con-tabs]="aSubir().length > 1" role="tabpanel" [attr.aria-label]="'Asiento de ' + c.cliente">
              <div class="pv-xu-arriba">
                @if (aSubir().length === 1) { <strong>{{ c.cliente }}</strong> }
                <span class="mf-tenue">{{ ultimoDia() }} · {{ concepto() }}</span>
                @if (c.asiento) { <span class="mf-badge mf-badge-aviso ml-auto" [title]="'Ya está en Xubio: ' + c.asiento">Ya creado · {{ c.asiento }}</span> }
              </div>
              <div class="pv-xu-fila pv-xu-cab" aria-hidden="true"><span>Cuenta</span><span class="pv-xu-num">Debe</span><span class="pv-xu-num">Haber</span><span>Descripción</span></div>
              @for (lado of lados; track lado.clave) {
                @let elegida = c.cuentas[lado.clave];
                @let abierto = buscando()?.id === c.id && buscando()?.lado === lado.clave;
                <div class="pv-xu-fila">
                  <div class="pv-xu-cuenta">
                    <input class="pv-xu-caja" role="combobox" [attr.aria-expanded]="abierto" [attr.aria-label]="'Cuenta del ' + lado.nombre + ' de ' + c.cliente"
                      [value]="abierto ? texto() : (elegida?.nombre ?? '')" [placeholder]="elegida?.nombre ?? 'Buscar cuenta'" [disabled]="!!bot()?.activa || !c.cuentas.lista.length"
                      [title]="c.cuentas.lista.length ? (elegida ? elegida.nombre + ' · ' + elegida.codigo : '') : 'Traé las cuentas de Xubio para cambiarla'"
                      (focus)="abrirBusqueda(c.id, lado.clave)" (input)="texto.set($any($event.target).value); marcada.set(0)"
                      (keydown)="teclaBusqueda($event, c)" (blur)="cerrarBusqueda()" />
                    <span class="pv-xu-flecha" aria-hidden="true">▾</span>
                    @if (abierto) {
                      @let opciones = encontradas(c, lado.clave);
                      <div class="pv-xu-lista" role="listbox" (mousedown)="$event.preventDefault()">
                        @for (x of opciones; track x.codigo; let i = $index) {
                          <div role="option" class="pv-xu-op" [class.pv-xu-op-marcada]="i === marcada()" [attr.aria-selected]="x.codigo === elegida?.codigo"
                            (mouseenter)="marcada.set(i)" (click)="elegirCuenta(c, lado.clave, x.codigo)">
                            <span>@if (esRecomendada(c, lado.clave, x)) {<span class="pv-xu-rec" title="Recomendada">★ </span>}{{ x.nombre }}</span><span>{{ x.codigo }}</span>
                          </div>
                        } @empty { <div class="pv-xu-op pv-xu-nada">No hay cuentas con «{{ texto() }}»</div> }
                      </div>
                    }
                  </div>
                  <span class="pv-xu-caja pv-xu-num">{{ lado.clave === 'debe' ? xubio(c.anticipo) : '0.00' }}</span>
                  <span class="pv-xu-caja pv-xu-num">{{ lado.clave === 'haber' ? xubio(c.anticipo) : '0.00' }}</span>
                  <span class="pv-xu-caja" [title]="concepto()">{{ concepto() }}</span>
                </div>
              }
              @if (c.cuentas.error) { <small class="pv-aviso">No se pudieron traer las cuentas: {{ c.cuentas.error }}</small> }
            </div>
          }
          <div class="pv-acciones-xubio">
            <button type="button" class="mf-btn" [disabled]="!!bot()?.activa || !aSubir().length" (click)="lanzar('subir')">
              {{ bot()?.activa && bot()!.tarea === 'subir' ? 'Subiendo a Xubio…' : 'Subir a Xubio (' + aSubir().length + ')' }}</button>
            <button type="button" class="mf-btn mf-btn-suave" [disabled]="!!bot()?.activa || !aSubir().length" (click)="lanzar('probar')"
              title="Llena el asiento y no lo guarda">Probar sin guardar</button>
            @if (bot()?.activa) { <button type="button" class="mf-btn mf-btn-suave" (click)="cancelar()">Cancelar</button> }
          </div>
          @if (bot(); as p) {
            @if (p.periodo === periodo() && p.clientes.length) {
              <p class="pv-sin-titulo">{{ titulos[p.tarea || 'bajar'] }}</p>
              @if (p.activa && p.registro.length) { <p class="pv-xubio" role="status">⏳ {{ p.registro.at(-1)!.texto }}…</p> }
              <ul class="pv-resultados">
                @for (r of p.clientes; track r.id) {
                  <li>
                    <div class="pv-res-cab">
                      <strong class="nc-nombre">{{ r.cliente }}</strong>
                      <span [class]="'mf-badge mf-badge-' + nivel(r.estado)">{{ textoEstado(p.tarea, r.estado) }}</span>
                      @if (r.importe) { <span class="ml-auto mono">$ {{ r.importe | importe }}</span> }
                    </div>
                    @if (r.detalle) { <small class="pv-xubio" [class.pv-xubio-error]="r.estado === 'error'" [class.pv-aviso]="r.estado === 'ya'">{{ r.detalle }}</small> }
                    @if (r.ya && p.tarea === 'probar') { <small class="pv-aviso">En Xubio ya hay un asiento de provisión de este mes ({{ r.ya }}): al subir, el bot frena con este cliente y te avisa.</small> }
                    @if (r.foto) {
                      <button type="button" class="pv-foto" (click)="ampliada.set(ampliada() === r.id ? '' : r.id)" [attr.aria-expanded]="ampliada() === r.id"
                        [attr.aria-label]="'Ver grande cómo quedó el asiento de ' + r.cliente">
                        <img [src]="'/api/provision-xubio/foto/' + r.id + '?v=' + vuelta()" [class.pv-foto-grande]="ampliada() === r.id" alt="Cómo quedó el asiento en Xubio" />
                      </button>
                    }
                  </li>
                }
              </ul>
            }
          }
    </section>
      </div>
    </div>

    @if (visto()) {
      <dialog #vista class="mf-dialogo vs" aria-labelledby="pv-titulo-traido" (cancel)="cerrar()" (close)="cerrar()">
        <div class="vs-caja">
          <header class="vs-cab">
            <div>
              <h2 id="pv-titulo-traido"><span class="pv-xl-marca">Xubio</span> Libro IVA Ventas que trajo el bot · {{ nombreDe(visto()) }}</h2>
              <p class="mf-sub">Es el archivo tal cual lo bajó el bot de Xubio (Impuestos → Libro IVA Ventas, {{ periodo().slice(5) }}/{{ periodo().slice(0, 4) }})
                @if (traido(); as d) { el {{ cuando(d.cuando) }}: {{ d.archivo }} }</p>
            </div>
            <button type="button" class="mf-icono-btn" autofocus aria-label="Cerrar" (click)="cerrar()">✕</button>
          </header>
          @if (traido(); as d) {
            @if (d.hojas.length) {
              @let h = d.hojas[hojaVista()] ?? d.hojas[0];
              <div class="pv-xl" role="region" [attr.aria-label]="'Archivo de Xubio, hoja ' + h.nombre">
                <div class="pv-xl-barra"><span class="pv-xl-fx">fx</span><span class="mf-tenue">{{ d.archivo }}</span></div>
                <div class="pv-xl-marco">
                  <table class="pv-xl-hoja">
                    <thead><tr><th class="pv-xl-esquina"></th>@for (l of letras(h.filas); track l) { <th scope="col">{{ l }}</th> }</tr></thead>
                    <tbody>
                      @for (f of h.filas; track $index; let n = $index) {
                        <tr><th scope="row">{{ n + 1 }}</th>
                          @for (l of letras(h.filas); track $index; let k = $index) { <td [class.pv-xl-num]="esNumero(f[k])">{{ f[k] ?? '' }}</td> }
                        </tr>
                      }
                    </tbody>
                  </table>
                </div>
                <div class="pv-xl-pestanas" role="tablist" aria-label="Hojas del archivo">
                  @for (x of d.hojas; track $index; let k = $index) {
                    <button type="button" role="tab" [attr.aria-selected]="h === x" [class.pv-xl-activa]="h === x" (click)="hojaVista.set(k)">{{ x.nombre }}</button>
                  }
                </div>
              </div>
              @if (h.faltan) { <p class="mf-ayuda">Se muestran las primeras filas: faltan {{ h.faltan }}.</p> }
            } @else {
              <p class="pv-aviso pv-xl-aviso">Estas ventas se bajaron antes de que el programa guardara el archivo original: volvé a apretar «Bajar ventas de Xubio» para verlo como vino.</p>
            }
            <p class="pv-xl-lee">El programa toma de ese archivo <strong>{{ d.ventas.length }} comprobantes</strong>. {{ d.mono ? 'Es monotributista: su base es el total facturado, ' + (d.totales.total | importe) + '.' : 'La columna Total no se usa.' }}</p>
            @if (!d.mono) { <dl class="pv-toma">
              <div><dt>Neto gravado 21 %</dt><dd>{{ d.importes.neto['21'] | importe }}</dd></div>
              <div><dt>Neto gravado 10,5 %</dt><dd>{{ d.importes.neto['10.5'] | importe }}</dd></div>
              <div><dt>Neto gravado 27 %</dt><dd>{{ d.importes.neto['27'] | importe }}</dd></div>
              <div><dt>No gravado exento</dt><dd>{{ d.importes.exento | importe }}</dd></div>
              <div class="pv-toma-base"><dt>Suma para la provisión</dt><dd>{{ d.importes.base | importe }}</dd></div>
              <div><dt>IVA 21, 10,5 y 27 %</dt><dd>{{ d.importes.iva | importe }}</dd></div>
            </dl> }
          } @else {
            <p class="mf-vacio">Cargando…</p>
          }
        </div>
      </dialog>
    }

  `,
})
export class PantallaProvision {
  private readonly api = inject(Api);
  private readonly avisos = inject(Avisos);

  protected readonly datos = signal<Provision | null>(null);
  protected readonly periodo = signal('');
  protected readonly cargando = signal(true);
  protected readonly bajando = signal(false);
  /** Los clientes elegidos: se recuerdan para la próxima vez. */
  protected readonly elegidas = signal<ReadonlySet<string>>(new Set(JSON.parse(localStorage.getItem('provision-elegidos') ?? '[]') as string[]));
  protected readonly clientes = computed(() => this.datos()?.clientes ?? []);
  protected readonly elegidos = computed(() => this.clientes().filter((c) => this.elegidas().has(c.id)));
  /** Los elegidos que ya tienen las ventas: los que van a la hoja. */
  protected readonly listos = computed(() => this.elegidos().filter((c) => c.listo));
  protected readonly aSubir = computed(() => this.listos().filter((c) => c.anticipo > 0));
  /** El cliente cuyo asiento se mira: una pestaña por cliente. */
  protected readonly pestana = signal('');
  protected readonly enPestana = computed(() => this.aSubir().find((c) => c.id === this.pestana()) ?? this.aSubir()[0] ?? null);
  protected readonly sinCuentas = computed(() => this.aSubir().filter((c) => !c.cuentas.lista.length));
  protected readonly lados = [{ clave: 'debe', nombre: 'Debe' }, { clave: 'haber', nombre: 'Haber' }] as const;
  protected readonly concepto = computed(() => `Asiento de Provisión de IIBB ${this.periodo().slice(5)}-${this.periodo().slice(0, 4)}`);
  protected readonly total = computed(() => this.listos().reduce((s, c) => s + c.anticipo, 0));
  protected readonly ultimoDia = computed(() => {
    const p = this.periodo();
    return p ? `${new Date(+p.slice(0, 4), +p.slice(5, 7), 0).getDate()}/${p.slice(5)}/${p.slice(0, 4)}` : '';
  });
  protected readonly titulos: Record<string, string> = { bajar: 'Ventas bajadas de Xubio', cuentas: 'Cuentas traídas de Xubio', probar: 'Prueba sin guardar', subir: 'Asientos subidos a Xubio' };

  /** El importe como lo muestra Xubio: 1,422,518.50. */
  protected xubio(valor: number): string {
    return valor.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  /** La casilla de cuenta que se está buscando, como el buscador de Xubio. */
  protected readonly buscando = signal<{ id: string; lado: 'debe' | 'haber' } | null>(null);
  protected readonly texto = signal('');
  protected readonly marcada = signal(0);

  protected abrirBusqueda(id: string, lado: 'debe' | 'haber'): void {
    this.buscando.set({ id, lado });
    this.texto.set('');
    this.marcada.set(0);
  }

  protected cerrarBusqueda(): void {
    this.buscando.set(null);
  }

  private plano(s: string): string {
    return s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  }

  protected esRecomendada(c: ProvisionCliente, lado: 'debe' | 'haber', x: CuentaXubio): boolean {
    return (lado === 'debe' ? c.cuentas.debe_recomendada : c.cuentas.haber_recomendada)?.codigo === x.codigo;
  }

  /** Las cuentas que coinciden con lo escrito (nombre o código); la recomendada, primero. */
  protected encontradas(c: ProvisionCliente, lado: 'debe' | 'haber'): CuentaXubio[] {
    const q = this.plano(this.texto().trim());
    const todas = c.cuentas.lista.filter((x) => !q || this.plano(x.nombre).includes(q) || x.codigo.startsWith(q));
    const rec = todas.filter((x) => this.esRecomendada(c, lado, x));
    return [...rec, ...todas.filter((x) => !rec.includes(x))];
  }

  protected teclaBusqueda(e: KeyboardEvent, c: ProvisionCliente): void {
    const b = this.buscando();
    if (!b) return;
    const n = this.encontradas(c, b.lado).length;
    if (e.key === 'ArrowDown') { e.preventDefault(); this.marcada.set(Math.min(n - 1, this.marcada() + 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); this.marcada.set(Math.max(0, this.marcada() - 1)); }
    else if (e.key === 'Enter') {
      e.preventDefault();
      const x = this.encontradas(c, b.lado)[this.marcada()];
      if (x) void this.elegirCuenta(c, b.lado, x.codigo);
    } else if (e.key === 'Escape') { (e.target as HTMLInputElement).blur(); }
  }

  protected renglones(c: ProvisionCliente): { cuenta: string; debe: string; haber: string }[] {
    const nombre = (x: CuentaXubio | null) => x?.nombre ?? '';
    return [
      { cuenta: nombre(c.cuentas.debe), debe: this.xubio(c.anticipo), haber: '0.00' },
      { cuenta: nombre(c.cuentas.haber), debe: '0.00', haber: this.xubio(c.anticipo) },
    ];
  }

  protected async elegirCuenta(c: ProvisionCliente, lado: 'debe' | 'haber', codigo: string): Promise<void> {
    const otro = lado === 'debe' ? c.cuentas.haber : c.cuentas.debe;
    this.buscando.set(null);
    (document.activeElement as HTMLElement | null)?.blur();
    if (!codigo || !otro) return;
    try {
      const cuentas = await this.api.provisionCuentas(c.id, lado === 'debe' ? codigo : otro.codigo, lado === 'haber' ? codigo : otro.codigo);
      this.datos.update((d) => d && { ...d, clientes: d.clientes.map((x) => (x.id === c.id ? { ...x, cuentas } : x)) });
    } catch (e) {
      this.avisos.error(e);
    }
  }

  protected readonly bot = signal<PruebaXubio | null>(null);
  protected readonly ampliada = signal('');
  protected readonly vuelta = signal(0);
  private reloj?: ReturnType<typeof setTimeout>;

  constructor() {
    void this.cargar();
    void this.mirarBot();
    effect(() => {
      const d = this.dialogo()?.nativeElement;
      if (d && !d.open) d.showModal();
    });
    inject(DestroyRef).onDestroy(() => clearTimeout(this.reloj));
  }

  /** El cliente cuyas ventas se están mirando. */
  protected readonly visto = signal('');
  protected readonly traido = signal<TraidoXubio | null>(null);

  protected nombreDe(id: string): string {
    return this.clientes().find((c) => c.id === id)?.cliente ?? '';
  }

  private readonly dialogo = viewChild<ElementRef<HTMLDialogElement>>('vista');

  /** La hoja del archivo de Xubio que se está mirando. */
  protected readonly hojaVista = signal(0);

  protected letras(filas: string[][]): string[] {
    const n = Math.max(1, ...filas.map((f) => f.length));
    return Array.from({ length: n }, (_, i) => (i >= 26 ? String.fromCharCode(64 + Math.floor(i / 26)) : '') + String.fromCharCode(65 + (i % 26)));
  }

  protected esNumero(v: string | undefined): boolean {
    return !!v && /^-?[\d.]+(,\d+)?$/.test(v);
  }

  protected cerrar(): void {
    this.visto.set('');
    this.traido.set(null);
  }

  protected async ver(id: string): Promise<void> {
    this.visto.set(id);
    this.hojaVista.set(0);
    this.traido.set(null);
    try {
      const d = await this.api.provisionTraido(this.periodo(), id);
      if (this.visto() === id) this.traido.set(d);
    } catch (e) {
      this.avisos.error(e);
    }
  }

  protected cuando(fecha: string): string {
    return fecha ? new Date(fecha).toLocaleString('es-AR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) : '';
  }

  protected elegirMes(periodo: string): void {
    if (periodo && periodo !== this.periodo()) void this.cargar(periodo);
  }

  protected cambiar(id: string): void {
    const s = new Set(this.elegidas());
    if (s.has(id)) s.delete(id);
    else s.add(id);
    this.recordar(s);
    void this.cargar(this.periodo());
  }

  protected todos(si: boolean): void {
    this.recordar(new Set(si ? this.clientes().map((c) => c.id) : []));
    void this.cargar(this.periodo());
  }

  private recordar(s: ReadonlySet<string>): void {
    this.elegidas.set(s);
    localStorage.setItem('provision-elegidos', JSON.stringify([...s]));
  }

  protected nivel(estado: string): string {
    return estado === 'ok' ? 'ok' : estado === 'error' ? 'error' : 'aviso';
  }

  protected textoEstado(tarea: string, estado: string): string {
    const ok = ({ bajar: 'Bajadas', cuentas: 'Cuentas traídas', probar: 'Llenado, sin guardar', subir: 'Asiento creado' } as Record<string, string>)[tarea] ?? 'Listo';
    return ({ pendiente: 'En espera', procesando: 'Trabajando…', ok, ya: 'Ya estaba creado', error: 'No se pudo' } as Record<string, string>)[estado] ?? estado;
  }

  protected async bajar(): Promise<void> {
    this.bajando.set(true);
    try {
      const p = this.periodo();
      guardarComo(await this.api.provisionExcel(p, this.listos().map((c) => c.id)), `Asiento de provision de IIBB ${p.slice(5)}-${p.slice(0, 4)}.xlsx`);
    } catch (e) {
      this.avisos.error(e);
    } finally {
      this.bajando.set(false);
    }
  }

  protected async lanzar(tarea: Tarea): Promise<void> {
    const lista = tarea === 'bajar' ? this.elegidos() : this.aSubir();
    if (tarea !== 'bajar' && tarea !== 'cuentas' && lista.some((c) => !c.cuentas.debe || !c.cuentas.haber)) {
      this.avisos.error(new Error('Falta elegir las cuentas del asiento de algún cliente.'));
      return;
    }
    const quienes = lista.length === 1 ? lista[0].cliente : `${lista.length} clientes`;
    if (tarea === 'subir') {
      const detalle = lista.map((c) => `${c.cliente}: $ ${c.anticipo.toLocaleString('es-AR', { minimumFractionDigits: 2 })}, Debe ${c.cuentas.debe!.nombre} y Haber ${c.cuentas.haber!.nombre}`).join(' · ');
      const si = await this.avisos.confirmar(`¿Crear el asiento de provisión en Xubio de ${quienes}?`,
        `El bot entra a Xubio en segundo plano y guarda el asiento con fecha ${this.ultimoDia()}. ${detalle}. Si el del mes ya está, frena y te avisa: no crea otro.`, 'Crear los asientos');
      if (!si) return;
    } else if (tarea === 'probar') {
      const si = await this.avisos.confirmar(`¿Probar la carga en Xubio de ${quienes}?`,
        `El bot entra a Xubio y llena el asiento con fecha ${this.ultimoDia()}, sin guardarlo. Al terminar queda la captura para que veas cómo quedó.`, 'Probar');
      if (!si) return;
    }
    try {
      this.ampliada.set('');
      this.bot.set(await this.api.provisionXubio(tarea, this.periodo(), lista.map((c) => c.id)));
      this.esperar();
    } catch (e) {
      this.avisos.error(e);
    }
  }

  protected async cancelar(): Promise<void> {
    try {
      this.bot.set(await this.api.cancelarPruebaXubio());
    } catch (e) {
      this.avisos.error(e);
    }
  }

  private async mirarBot(): Promise<void> {
    try {
      const antes = this.bot()?.activa;
      const p = await this.api.pruebaXubio();
      this.bot.set(p);
      this.vuelta.update((v) => v + 1);
      if (p.activa) this.esperar();
      else if (antes) {
        if (p.tarea !== 'probar' && p.periodo === this.periodo()) void this.cargar(this.periodo());
        const mal = p.clientes.filter((c) => c.estado === 'error').length;
        const ya = p.clientes.filter((c) => c.estado === 'ya');
        if (mal) this.avisos.error(new Error(`No se pudo con ${mal} ${mal === 1 ? 'cliente' : 'clientes'}: mirá el detalle.`));
        else if (ya.length) this.avisos.error(new Error(ya.length === 1 ? `${ya[0].cliente} ya tiene creado el asiento de provisión de este mes en Xubio (${ya[0].ya}): no se creó otro.`
          : `${ya.length} clientes ya tienen creado el asiento de provisión de este mes en Xubio: no se crearon otros.`));
        else this.avisos.listo(({ bajar: 'Listo: se bajaron las ventas de Xubio.', cuentas: 'Listo: se trajeron las cuentas de Xubio.', subir: 'Listo: los asientos quedaron creados en Xubio.' } as Record<string, string>)[p.tarea] ?? 'Listo: los asientos quedaron llenados en Xubio, sin guardar.');
      }
    } catch {
      // Sin conexión con el programa: se vuelve a mirar al apretar un botón.
    }
  }

  private esperar(): void {
    clearTimeout(this.reloj);
    this.reloj = setTimeout(() => void this.mirarBot(), 2000);
  }

  private async cargar(periodo?: string): Promise<void> {
    this.cargando.set(true);
    try {
      const d = await this.api.provision(periodo, [...this.elegidas()]);
      this.datos.set(d);
      this.periodo.set(d.periodo);
    } catch (e) {
      this.avisos.error(e);
    } finally {
      this.cargando.set(false);
    }
  }
}
