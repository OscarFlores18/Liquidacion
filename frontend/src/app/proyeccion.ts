import { Component, DestroyRef, computed, effect, inject, input, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Avance } from './avance';
import { Api } from './core/api';
import { CuitPipe, FechaPipe, ImportePipe, PeriodoPipe } from './core/formato';
import { Descarga, Proyeccion } from './core/modelos';
import { Planilla } from './core/planilla';
import { Avisos, CampoImporte, guardarComo } from './core/ui';

/** Cuánto IVA va a pagar el cliente con lo registrado hasta un día del mes. Va aparte: no toca la liquidación. */
@Component({
  selector: 'app-pantalla-proyeccion',
  imports: [Avance, CampoImporte, CuitPipe, FechaPipe, ImportePipe, PeriodoPipe, Planilla, RouterLink],
  template: `
    @if (error(); as e) { <div class="mf-aviso mf-aviso-error" role="alert">{{ e }} <a class="lq-link" routerLink="/proyecciones">Volver a la lista</a></div> }
    @if (datos(); as d) {
      <section class="mf-panel ej-cab lq-cab">
        <div class="ej-cab-fila">
          <a class="lq-volver" routerLink="/proyecciones" aria-label="Volver a Proyecciones" title="Volver a Proyecciones"><span aria-hidden="true">←</span> Proyecciones</a>
          <div class="ej-cab-info">
            <h2 class="mf-titulo-pantalla">{{ d.cliente }}</h2>
            <p class="mf-sub"><strong>Proyección de IVA de {{ d.periodo | periodo }}</strong> · CUIT {{ d.cuit | cuit }}</p>
          </div>
          <div class="mf-filtros ml-auto">
            @if (d.cargado) {
              <button type="button" class="mf-btn mf-btn-suave" title="Trae de nuevo lo de Xubio y ARCA" [disabled]="ocupada()" (click)="traer()">↻ Actualizar datos</button>
              <button type="button" class="mf-btn" [disabled]="ocupada()" (click)="bajar(d)">Descargar Excel</button>
            }
          </div>
        </div>
      </section>
      <div class="lq-columna py-cuerpo">
        @if (propia(); as b) {
          @if (b.activa) { <app-avance [descarga]="b" (frenar)="frenar()" /> }
          @else if (problemas().length) {
            <div class="mf-aviso" [class.mf-aviso-error]="fallo()" [class.mf-aviso-alerta]="!fallo()" role="alert"><strong>{{ fallo() ? 'No se pudo traer todo.' : 'Se trajo, con algo para mirar.' }}</strong><ul>@for (p of problemas(); track $index) { <li>{{ p }}</li> }</ul></div>
          }
        }
        @if (!d.cargado) {
          @if (!propia()?.activa) {
            <section class="mf-panel py-vacia">
              <span class="py-vacia-icono" aria-hidden="true">%</span>
              <h3>Todavía no hay datos de {{ d.periodo | periodo }}</h3>
              <p>El bot entra a Xubio, trae las ventas, las compras y las percepciones{{ d.sin_arca ? '' : ', y de ARCA el saldo de IVA de la declaración presentada' }}. Tarda unos minutos.</p>
              <button type="button" class="mf-btn" [disabled]="ocupada()" (click)="traer()">{{ d.sin_arca ? 'Traer de Xubio' : 'Traer de Xubio y ARCA' }}</button>
            </section>
          }
        } @else {
          <section class="py-resumen" aria-label="Resultado" aria-live="polite">
            <div class="py-cuenta">
              <div class="py-dato"><span>IVA de las ventas</span><strong>$ {{ d.iva.debito | importe }}</strong><small>{{ d.cantidad.ventas }} comprobantes</small></div>
              <span class="py-op" aria-label="menos">−</span>
              <div class="py-dato"><span>IVA de las compras</span><strong>$ {{ d.iva.credito | importe }}</strong><small>{{ d.cantidad.compras }} comprobantes</small></div>
              <span class="py-op" aria-label="menos">−</span>
              <div class="py-dato"><span>Ya tiene a favor</span><strong>$ {{ descuentos() | importe }}</strong><small>Saldos anteriores, retenciones y percepciones</small></div>
              <span class="py-op" aria-label="igual">=</span>
            </div>
            <div class="py-total-grande" [class.py-a-favor]="aFavor()">
              <span>{{ aFavor() ? 'Le queda a favor' : 'Tiene que pagar' }}</span>
              <strong>$ {{ (aFavor() ? d.a_favor : d.iva.a_pagar) | importe }}</strong>
              <small>Con datos al {{ d.hasta | fecha }}</small>
            </div>
          </section>

          @if (d.faltan.length) { <div class="mf-aviso mf-aviso-alerta">Falta traer {{ d.faltan.join(', ') }}: el resultado no está completo.</div> }
          @else if (d.vieja) { <div class="mf-aviso mf-aviso-alerta">Lo de Xubio se trajo el {{ d.cargado.slice(0, 10) | fecha }}: lo registrado después no está. Traelo de nuevo para actualizarlo.</div> }

          @if (d.sin_impuesto.length) {
            <div class="mf-aviso mf-aviso-alerta">
              <div class="py-sin-cab">
                <strong>Hay $ {{ d.sin_impuesto_total | importe }} en Xubio que no se descontaron</strong>
                <button type="button" class="mf-btn mf-btn-suave mf-btn-mini" [attr.aria-expanded]="!sinOculto()" aria-controls="py-sin" (click)="alternarSin()">{{ sinOculto() ? 'Ver detalle (' + d.sin_impuesto.length + ')' : 'Ocultar' }}</button>
              </div>
              @if (!sinOculto()) {
              <div id="py-sin">
              No dicen si son de IVA o de Ingresos Brutos. Mirá qué percepción dice cada factura. Si es de IVA, corregí el concepto en Xubio y tocá «Actualizar datos».
              <div class="py-sin">
                <table>
                  <thead><tr><th scope="col">Fecha</th><th scope="col">Proveedor</th><th scope="col">Factura</th><th scope="col">Concepto en Xubio</th><th scope="col">Importe</th></tr></thead>
                  <tbody>
                    @for (x of d.sin_impuesto; track $index) { <tr><td>{{ x.fecha | fecha }}</td><td>{{ x.nombre || 'Sin nombre' }}</td><td>{{ x.numero || 'Sin número' }}</td><td>{{ x.concepto }}</td><td>{{ x.importe | importe }}</td></tr> }
                  </tbody>
                  <tfoot><tr><th scope="row" colspan="4">Total ({{ d.sin_impuesto.length }})</th><td>{{ d.sin_impuesto_total | importe }}</td></tr></tfoot>
                </table>
              </div>
              </div>
              }
            </div>
          }
          @if (d.avisos.length) { <div class="mf-aviso mf-aviso-alerta"><strong>Para revisar en Xubio:</strong><ul>@for (a of d.avisos; track $index) { <li>{{ a }}</li> }</ul></div> }
          <div class="py-grilla">
            <div class="lq-columna">
              <section class="mf-panel" aria-labelledby="t-hasta">
                <h3 id="t-hasta" class="py-titulo">¿Hasta qué día de {{ d.periodo | periodo }}?</h3>
                <div class="py-mes" role="group" aria-labelledby="t-hasta">
                  @for (s of semana; track $index) { <span aria-hidden="true">{{ s }}</span> }
                  @for (x of calendario(); track x.dia) {
                    <button type="button" [style.grid-column-start]="x.columna" [class.py-dentro]="x.dia < d.hasta" [attr.aria-pressed]="x.dia === d.hasta" [attr.aria-label]="x.dia | fecha"
                      [disabled]="ocupada() || x.dia > d.tope" [title]="x.dia > d.tope ? 'Todavía no hay datos de ese día' : ''" (click)="cambiar({ hasta: x.dia })">{{ x.numero }}</button>
                  }
                </div>
                <div class="py-dias">
                  @for (x of dias(); track x.dia) {
                    <button type="button" class="mf-btn mf-btn-suave mf-btn-mini" [class.mf-btn-elegido]="d.hasta === x.dia" [attr.aria-pressed]="d.hasta === x.dia" [disabled]="ocupada()" (click)="cambiar({ hasta: x.dia })">{{ x.nombre }}</button>
                  }
                </div>
                @if (d.cargado) {
                  <p class="mf-ayuda px-1">Son solo datos de {{ d.periodo | periodo }}, traídos de Xubio del {{ d.desde | fecha }} al {{ (d.cargado.slice(0, 10) < d.fin ? d.cargado.slice(0, 10) : d.fin) | fecha }}.
                    Al elegir un día se suma hasta ese día, sin volver a buscar. Se trajeron el {{ d.cargado.slice(0, 10) | fecha }}: para traer lo nuevo, tocá «Actualizar datos».</p>
                }
              </section>

              @if (d.arca?.compensado) {
                <section class="mf-panel" aria-labelledby="t-comp">
                  <h3 id="t-comp" class="py-titulo">Compensación de IVA de meses anteriores</h3>
                  <div class="py-saldo"><span>Saldo a favor <small>Portal IVA</small></span><b>{{ d.arca!.libre | importe }}</b></div>
                  <div class="py-saldo"><span>Se le restó <small>Lo que debía de meses anteriores</small></span><b class="py-resta">−{{ d.arca!.compensado | importe }}</b></div>
                  <div class="py-saldo py-final"><span>Saldo a favor final <small>Cuentas Tributarias</small></span><b>{{ d.arca!.disponible ?? 0 | importe }}</b></div>
                  <p class="py-explica">{{ d.arca!.explicacion.join(' ') }}</p>
                </section>
              }

              <section class="mf-panel" aria-labelledby="t-saldos">
                <h3 id="t-saldos" class="py-titulo">Saldo de IVA a favor que viene de {{ mesPrevio() | periodo }}</h3>
                <div class="py-saldo"><span>1.º párrafo <small>Saldo técnico</small></span>
                  <app-importe etiqueta="Saldo técnico a favor del mes anterior" [valor]="d.saldo_tecnico" (cambio)="cambiar({ saldo_tecnico: $event })" /></div>
                <div class="py-saldo"><span>2.º párrafo <small>Libre disponibilidad</small></span>
                  <app-importe etiqueta="Libre disponibilidad del mes anterior" [valor]="d.saldo_libre" (cambio)="cambiar({ saldo_libre: $event })" /></div>
                @if (d.saldo_de === 'arca') { <p class="mf-ayuda">Sale de ARCA{{ d.arca?.compensado ? ': el 2.º párrafo es el saldo final de Cuentas Tributarias' : ', de la declaración presentada' }}.</p> }
                @else if (d.saldo_de === 'liquidacion') { <p class="mf-ayuda">Es el cierre del mes anterior que liquidaste acá.</p> }
                @else if (d.saldo_de === 'xubio') { <p class="mf-ayuda">Lo dice Xubio, y puede ser un saldo viejo: el mes anterior no está liquidado acá, o le faltan archivos. Revisalo.</p> }
                @if (d.saldo_de === 'arca' && avisosSaldo().length) {
                  <button type="button" class="mf-btn-link" [attr.aria-expanded]="otros()" (click)="otros.set(!otros())">{{ otros() ? 'Ocultar los otros saldos' : 'Ver qué saldo dice ' + quienes() }}</button>
                }
                @if (d.saldo_de !== 'arca' || otros()) {
                  @for (a of avisosSaldo(); track a.origen) {
                    <div class="py-propuesta">
                      <strong>{{ ORIGEN[a.origen] }} dice, de {{ a.periodo | periodo }}:</strong>
                      <span>1.º párrafo <b>{{ a.saldo_tecnico | importe }}</b></span>
                      <span>2.º párrafo <b>{{ a.saldo_libre | importe }}</b></span>
                      @if (!a.completo) { <small>A ese mes le faltan archivos: puede no ser el definitivo.</small> }
                      @if (a.distinto) { <button type="button" class="mf-btn mf-btn-suave mf-btn-mini" [disabled]="ocupada()" [attr.aria-label]="'Usar los saldos de ' + ORIGEN[a.origen]" (click)="cambiar({ saldo_tecnico: a.saldo_tecnico, saldo_libre: a.saldo_libre })">Usar esos saldos</button> }
                    </div>
                  }
                }
              </section>

              @if (d.arca && d.arca.disponible === null && d.arca.libre) {
                <p class="mf-ayuda px-1">{{ d.arca.posterior
                  ? 'Es el saldo que se declaró. Como ya se presentó un mes más nuevo, ARCA no muestra si después se usó una parte para pagar otras deudas.'
                  : 'Es el saldo que se declaró. No se comprobó si después se usó una parte para pagar otras deudas.' }}</p>
              }
              @else if (!d.arca && d.sin_arca) { <p class="mf-ayuda px-1">Para tomar el saldo de la declaración presentada falta la clave de ARCA del cliente: se carga en Clientes.</p> }
            </div>

            <section class="mf-panel py-previa" aria-labelledby="t-previa">
              <div class="mf-panel-titulo"><h2 id="t-previa">Vista previa</h2><span class="mf-sub">Así le llega al cliente</span></div>
              <div class="py-mesa"><div class="py-papel" [class.py-cargando]="guardando()"><app-planilla [hoja]="d.hoja" simple ajustar /></div></div>
            </section>
          </div>
        }
      </div>
    } @else if (!error()) { <p class="mf-vacio">Cargando…</p> }
  `,
})
export class PantallaProyeccion {
  readonly id = input.required<string>();

  protected readonly ORIGEN = { arca: 'ARCA', liquidacion: 'La liquidación hecha acá', xubio: 'Xubio' };
  private readonly api = inject(Api);
  private readonly avisos = inject(Avisos);
  protected readonly datos = signal<Proyeccion | null>(null);
  protected readonly error = signal('');
  protected readonly guardando = signal(false);
  private readonly descarga = signal<Descarga | null>(null);
  protected readonly propia = computed(() => (this.descarga()?.liquidacion === this.id() ? this.descarga() : null));
  protected readonly ocupada = computed(() => this.guardando() || !!this.descarga()?.activa);
  protected readonly problemas = computed(() => this.propia()?.sitios.flatMap((s) => (s.problemas.length ? s.problemas : s.estado === 'error' ? [s.detalle] : []).map((p) => `${s.nombre}: ${p}`)) ?? []);
  protected readonly fallo = computed(() => !!this.propia()?.sitios.some((s) => s.estado === 'error'));
  /** Los saldos conocidos que no son los que se están usando, o que salen de un mes sin terminar. */
  protected readonly avisosSaldo = computed(() => {
    const d = this.datos();
    return (d?.saldos ?? [])
      .map((a) => ({ ...a, distinto: Math.abs(a.saldo_tecnico - d!.saldo_tecnico) > 0.005 || Math.abs(a.saldo_libre - d!.saldo_libre) > 0.005 }))
      .filter((a) => a.distinto || !a.completo);
  });
  /** Todo lo que descuenta, además de las compras. */
  protected readonly descuentos = computed(() => {
    const i = this.datos()!.iva;
    return i.tecnico_anterior + i.libre_anterior + i.retenciones + i.percepciones + i.compensaciones;
  });
  protected readonly aFavor = computed(() => !this.datos()!.iva.a_pagar && this.datos()!.a_favor > 0);
  /** Atajos para el día: la quincena y el último que tiene datos (hoy, o el cierre si el mes ya terminó). */
  protected readonly dias = computed(() => {
    const d = this.datos()!, quincena = `${d.periodo}-15`;
    return [...(quincena < d.tope ? [{ nombre: 'Día 15', dia: quincena }] : []), { nombre: d.tope < d.fin ? 'Hoy' : 'Fin de mes', dia: d.tope }];
  });
  private reloj: ReturnType<typeof setTimeout> | undefined;

  constructor() {
    effect(() => void this.abrir(this.id()));
    inject(DestroyRef).onDestroy(() => clearTimeout(this.reloj));
  }

  private async abrir(id: string): Promise<void> {
    try {
      const [d, b] = await Promise.all([this.api.proyeccion(id), this.api.descarga()]);
      this.datos.set(d);
      this.descarga.set(b);
      this.error.set('');
      if (b.activa) this.seguir();
    } catch (e) {
      this.error.set((e as Error).message);
    }
  }

  /** El detalle de lo que no se descontó: se recuerda si se ocultó. */
  protected readonly sinOculto = signal(localStorage.getItem('proyeccion-sin-oculto') === '1');

  protected alternarSin(): void {
    this.sinOculto.update((x) => !x);
    localStorage.setItem('proyeccion-sin-oculto', this.sinOculto() ? '1' : '0');
  }

  /** Con el saldo de ARCA, los demás quedan guardados: solo sirven para comparar. */
  protected readonly otros = signal(false);
  protected readonly quienes = computed(() => this.avisosSaldo().map((a) => (a.origen === 'xubio' ? 'Xubio' : 'la liquidación hecha acá')).join(' y '));
  protected readonly mesPrevio = computed(() => {
    const [anio, mes] = this.datos()!.periodo.split('-').map(Number);
    return mes === 1 ? `${anio - 1}-12` : `${anio}-${String(mes - 1).padStart(2, '0')}`;
  });

  protected readonly semana = ['L', 'M', 'M', 'J', 'V', 'S', 'D'];
  /** Solo los días del mes que se proyecta: no se puede ir a otro. */
  protected readonly calendario = computed(() => {
    const { periodo, fin } = this.datos()!, [anio, mes] = periodo.split('-').map(Number);
    return Array.from({ length: Number(fin.slice(8)) }, (_, i) => ({
      numero: i + 1, dia: `${periodo}-${String(i + 1).padStart(2, '0')}`, columna: i ? null : ((new Date(anio, mes - 1, 1).getDay() + 6) % 7) + 1,
    }));
  });

  protected cambiar(datos: Partial<Pick<Proyeccion, 'hasta' | 'saldo_tecnico' | 'saldo_libre'>>): Promise<void> {
    return this.hacer(async () => this.datos.set(await this.api.cambiarProyeccion(this.id(), datos)));
  }

  protected traer(): Promise<void> {
    return this.hacer(async () => {
      this.descarga.set(await this.api.traerProyeccion(this.id()));
      this.seguir();
    });
  }

  protected frenar(): Promise<void> {
    return this.hacer(async () => this.descarga.set(await this.api.cancelarDescarga()));
  }

  protected bajar(d: Proyeccion): Promise<void> {
    return this.hacer(async () => guardarComo(await this.api.proyeccionExcel(d.id), `Proyección IVA ${d.cliente} al ${d.hasta.split('-').reverse().join('-')}.xlsx`));
  }

  private seguir(): void {
    clearTimeout(this.reloj);
    this.reloj = setTimeout(async () => {
      try {
        const b = await this.api.descarga();
        this.descarga.set(b);
        if (b.activa) return this.seguir();
        this.datos.set(await this.api.proyeccion(this.id()));
        if (!this.propia()) return;
        if (this.fallo()) this.avisos.error('No se pudo traer todo: está explicado arriba.');
        else if (b.sitios.every((s) => s.estado !== 'cancelado')) this.avisos.listo('Proyección actualizada');
      } catch (e) {
        this.avisos.error(e);
      }
    }, 1500);
  }

  private async hacer(tarea: () => Promise<void>): Promise<void> {
    this.guardando.set(true);
    try {
      await tarea();
    } catch (e) {
      this.avisos.error(e);
    } finally {
      this.guardando.set(false);
    }
  }
}
