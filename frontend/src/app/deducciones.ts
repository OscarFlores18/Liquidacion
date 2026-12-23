import { Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { Api } from './core/api';
import { CuitPipe, ImportePipe } from './core/formato';
import { BotSifere, Deducciones, DeduccionesCliente, Descarga } from './core/modelos';
import { Avisos, guardarComo } from './core/ui';

type Lote = 'percepciones' | 'retenciones';

/**
 * Carga de deducciones en SIFERE Web: por cliente, los lotes de percepciones y retenciones de ARBA y AGIP
 * del mes, armados con el diseño de importación de SIFERE («Insertar deducciones por lotes»).
 */
@Component({
  selector: 'app-deducciones',
  imports: [CuitPipe, ImportePipe],
  template: `
    <div class="in-cab">
      <div>
        <h2 class="mf-titulo-pantalla m-0">Carga de deducciones ARCA</h2>
        <p class="mf-sub m-0">Percepciones y retenciones de ARBA y AGIP, en los lotes que se importan en SIFERE Web.</p>
      </div>
    </div>

    <div class="pv-grilla">
      <section class="mf-panel" aria-labelledby="dd-mes">
        <div class="mf-panel-titulo"><h2 id="dd-mes"><span class="mf-paso-num" aria-hidden="true">1</span>Mes</h2></div>
        <input class="mf-input w-full" type="month" aria-label="Mes de las deducciones" [value]="periodo()" (change)="elegirMes($any($event.target).value)" />

        <div class="mf-panel-titulo pv-sub"><h2 id="dd-clientes"><span class="mf-paso-num" aria-hidden="true">2</span>Cliente</h2></div>
        <ul class="dd-clientes" aria-labelledby="dd-clientes">
          @for (c of clientes(); track c.id) {
            <li>
              <button type="button" class="mf-item" [class.mf-item-elegido]="c.id === elegido()?.id" [attr.aria-pressed]="c.id === elegido()?.id" (click)="elegir.set(c.id)">
                <span class="min-w-0 flex-1">
                  <span class="nc-nombre">{{ c.cliente }}</span>
                  <span class="mono mf-tenue block text-xs">{{ c.cuit | cuit }}</span>
                  <span class="pv-estado" [class.pv-estado-ok]="listo(c)" [class.pv-estado-aviso]="!listo(c)">{{ estado(c) }}</span>
                </span>
              </button>
            </li>
          } @empty {
            <li class="in-vacio">{{ cargando() ? 'Cargando…' : 'No hay clientes cargados: agregalos en Clientes.' }}</li>
          }
        </ul>
      </section>

      <section class="mf-panel dd-derecha" aria-labelledby="dd-lotes">
        @if (elegido(); as c) {
          <div class="mf-panel-titulo">
            <h2 id="dd-lotes"><span class="mf-paso-num" aria-hidden="true">3</span>{{ c.cliente }}</h2>
            @if (c.sitios.length) {
              <button type="button" class="mf-btn mf-btn-suave mf-btn-chico ml-auto" [disabled]="!!descarga()?.activa" (click)="traer(c)">
                {{ trayendo(c) ? 'Trayendo…' : '⬇ Traer de ' + nombresSitios(c) }}</button>
            }
          </div>
          @if (trayendo(c)) { <p class="pv-xubio" role="status">⏳ {{ descarga()?.registro?.at(-1)?.texto ?? 'Arrancando' }}…</p> }
          @if (!c.sitios.length) {
            <p class="pv-aviso">El cliente no tiene CABA ni Buenos Aires entre sus jurisdicciones.</p>
          } @else if (c.liquidacion && c.faltan.length) {
            <p class="pv-aviso">Falta traer: {{ faltantes(c) }}.</p>
          }

          <div class="pv-tabs" role="tablist" aria-label="Lotes">
            @for (l of lotes; track l.clave) {
              <button type="button" role="tab" class="pv-tab" [class.pv-tab-activa]="lote() === l.clave" [attr.aria-selected]="lote() === l.clave" (click)="lote.set(l.clave)">
                {{ l.nombre }} ({{ c.lotes[l.clave].length }})</button>
            }
          </div>
          @let filas = c.lotes[lote()];
          @if (filas.length) {
            <div class="dd-marco" role="tabpanel">
              <table class="dd-tabla">
                <thead>
                  <tr>
                    <th scope="col">Jurisd.</th><th scope="col">CUIT del agente</th><th scope="col">Fecha</th><th scope="col">Sucursal</th>
                    <th scope="col">Constancia</th><th scope="col">Tipo</th><th scope="col">Letra</th><th scope="col" class="dd-num">Importe</th>
                  </tr>
                </thead>
                <tbody>
                  @for (f of filas; track $index) {
                    <tr [title]="f.agente">
                      <td>{{ f.jurisdiccion }}</td><td>{{ f.cuit }}</td><td>{{ f.fecha }}</td><td>{{ f.sucursal }}</td>
                      <td>{{ f.constancia }}</td><td>{{ f.tipo }}</td><td>{{ f.letra }}</td><td class="dd-num">{{ f.importe | importe }}</td>
                    </tr>
                  }
                </tbody>
                <tfoot><tr><td colspan="7">Total</td><td class="dd-num">{{ total(filas) | importe }}</td></tr></tfoot>
              </table>
            </div>
            <div class="dd-pie">
              <span class="mf-sub">En SIFERE va con la jurisdicción «999-Múltiples jurisdicciones»</span>
              <button type="button" class="mf-btn mf-btn-chico ml-auto" (click)="bajarLote(c)">⬇ Descargar lote .txt</button>
            </div>
          } @else {
            <p class="mf-vacio">{{ c.liquidacion && !c.faltan.length ? 'No hubo ' + lote() + ' en el mes.' : 'Traé lo del mes para armar el lote.' }}</p>
          }
          @if (c.lotes.percepciones.length + c.lotes.retenciones.length) {
            <div class="dd-sifere">
              <strong>SIFERE Web</strong>
              <span class="mf-sub">Van al borrador del mes, sin presentarlo.</span>
              @if (bot()?.activa) {
                <button type="button" class="mf-btn mf-btn-suave mf-btn-chico ml-auto" (click)="cancelar()">Cancelar</button>
              } @else {
                <button type="button" class="mf-btn mf-btn-suave mf-btn-chico ml-auto" [disabled]="!listo(c)" (click)="sifere(c, 'probar')">Probar sin importar</button>
                <button type="button" class="mf-btn mf-btn-chico" [disabled]="!listo(c)" (click)="sifere(c, 'importar')">Importar en SIFERE</button>
              }
            </div>
            @if (delBot(c); as b) {
              @if (b.activa) {
                <p class="pv-xubio" role="status">⏳ {{ b.registro.at(-1)?.texto ?? 'Arrancando' }}…</p>
              } @else if (b.detalle) {
                <p class="pv-xubio" role="status" [class.pv-xubio-error]="b.situacion === 'error'">{{ b.situacion === 'ok' ? '✓ ' : '' }}{{ b.detalle }}</p>
                @if (b.foto) {
                  <a [href]="'/api/deducciones-sifere/foto?v=' + vuelta()" target="_blank" rel="noopener" class="pv-xubio">Ver cómo quedó la pantalla</a>
                }
              }
            }
          }
        } @else {
          <p class="mf-vacio">{{ cargando() ? 'Cargando…' : 'Elegí un cliente.' }}</p>
        }
      </section>
    </div>
  `,
})
export class PantallaDeducciones {
  private readonly api = inject(Api);
  private readonly avisos = inject(Avisos);

  protected readonly datos = signal<Deducciones | null>(null);
  protected readonly periodo = signal('');
  protected readonly cargando = signal(true);
  protected readonly elegir = signal('');
  protected readonly lote = signal<Lote>('percepciones');
  protected readonly descarga = signal<Descarga | null>(null);
  protected readonly lotes = [{ clave: 'percepciones', nombre: 'Percepciones' }, { clave: 'retenciones', nombre: 'Retenciones' }] as const;
  protected readonly clientes = computed(() => this.datos()?.clientes ?? []);
  protected readonly elegido = computed(() => this.clientes().find((c) => c.id === this.elegir()) ?? this.clientes()[0] ?? null);
  protected readonly bot = signal<BotSifere | null>(null);
  protected readonly vuelta = signal(0);
  private reloj?: ReturnType<typeof setTimeout>;
  private relojBot?: ReturnType<typeof setTimeout>;

  constructor() {
    void this.cargar();
    void this.mirarDescarga();
    void this.mirarBot();
    inject(DestroyRef).onDestroy(() => {
      clearTimeout(this.reloj);
      clearTimeout(this.relojBot);
    });
  }

  protected nombresSitios(c: DeduccionesCliente): string {
    return c.sitios.map((s) => s.toUpperCase()).join(' y ');
  }

  protected faltantes(c: DeduccionesCliente): string {
    const nombres: Record<string, string> = { agip_per: 'percepciones AGIP', agip_ret: 'retenciones AGIP', arba_per: 'percepciones ARBA', arba_ret: 'retenciones ARBA' };
    return c.faltan.map((x) => nombres[x] ?? x).join(', ');
  }

  protected listo(c: DeduccionesCliente): boolean {
    return !!c.liquidacion && !!c.sitios.length && !c.faltan.length;
  }

  protected estado(c: DeduccionesCliente): string {
    if (!c.sitios.length) return 'Sin CABA ni Buenos Aires';
    if (!c.liquidacion) return 'Sin traer';
    if (c.faltan.length) return 'Falta traer algo';
    return `✓ ${c.lotes.percepciones.length} perc. · ${c.lotes.retenciones.length} ret.`;
  }

  protected total(filas: { importe: number }[]): number {
    return filas.reduce((s, f) => s + f.importe, 0);
  }

  protected trayendo(c: DeduccionesCliente): boolean {
    const d = this.descarga();
    return !!d?.activa && !!c.liquidacion && d.liquidacion === c.liquidacion;
  }

  protected elegirMes(periodo: string): void {
    if (periodo && periodo !== this.periodo()) void this.cargar(periodo);
  }

  protected async bajarLote(c: DeduccionesCliente): Promise<void> {
    const periodo = this.periodo(), lote = this.lote();
    try {
      guardarComo(await this.api.loteSifere(periodo, c.id, lote), `${lote.toUpperCase()}_SIFEREWEB_${c.cuit}_${periodo.replace('-', '')}.txt`);
    } catch (e) {
      this.avisos.error(e);
    }
  }

  protected async traer(c: DeduccionesCliente): Promise<void> {
    try {
      this.descarga.set(await this.api.traerDeducciones(this.periodo(), c.id));
      this.esperar();
      await this.cargar(this.periodo());
    } catch (e) {
      this.avisos.error(e);
    }
  }

  /** Lo del bot de SIFERE solo se muestra en el cliente y el mes con los que corrió. */
  protected delBot(c: DeduccionesCliente): BotSifere | null {
    const b = this.bot();
    return b && b.cliente === c.id && b.periodo === this.periodo() ? b : null;
  }

  protected async sifere(c: DeduccionesCliente, tarea: 'probar' | 'importar', cortar = false): Promise<void> {
    if (!cortar && tarea === 'importar') {
      const si = await this.avisos.confirmar(`¿Importar los lotes de ${c.cliente} en SIFERE?`,
        `${c.lotes.percepciones.length} percepciones y ${c.lotes.retenciones.length} retenciones van al borrador del mes. No lo presenta.`, 'Importar');
      if (!si) return;
    }
    try {
      this.bot.set(await this.api.llevarASifere(tarea, this.periodo(), c.id, cortar));
      this.esperarBot();
    } catch (e) {
      this.avisos.error(e);
    }
  }

  protected async cancelar(): Promise<void> {
    try {
      this.bot.set(await this.api.cancelarSifere());
    } catch (e) {
      this.avisos.error(e);
    }
  }

  private async mirarBot(): Promise<void> {
    try {
      const antes = this.bot()?.activa;
      const b = await this.api.botSifere();
      this.bot.set(b);
      if (b.activa) return this.esperarBot();
      if (!antes) return;
      this.vuelta.update((n) => n + 1);
      if (b.situacion === 'sesion') await this.preguntarSesion(b);
      else if (b.situacion === 'error') this.avisos.error(new Error(b.detalle));
      else this.avisos.listo(b.detalle);
    } catch {
      if (this.bot()?.activa) this.esperarBot();
    }
  }

  /** Nunca se corta sola: solo si la persona dice que sí, y vale para esa vez. */
  private async preguntarSesion(b: BotSifere): Promise<void> {
    const c = this.clientes().find((x) => x.id === b.cliente);
    if (!c || !b.tarea || b.periodo !== this.periodo()) return;
    const si = await this.avisos.confirmar(`¿Cortar la sesión abierta de ${c.cliente}?`,
      'SIFERE deja una sola sesión por CUIT. Si alguien la está usando, lo saca y puede perder lo que no guardó. ' +
      'Si recién corrió el bot, puede ser la suya: se libera sola en unos minutos.', 'Cortarla y seguir');
    if (si) await this.sifere(c, b.tarea, true);
  }

  private esperarBot(): void {
    clearTimeout(this.relojBot);
    this.relojBot = setTimeout(() => void this.mirarBot(), 2000);
  }

  private async mirarDescarga(): Promise<void> {
    try {
      const antes = this.descarga()?.activa;
      const d = await this.api.descarga();
      this.descarga.set(d);
      if (d.activa) this.esperar();
      else if (antes) {
        await this.cargar(this.periodo());
        const mal = d.sitios.filter((s) => s.problemas.length);
        if (mal.length) this.avisos.error(new Error(mal.map((s) => `${s.nombre}: ${s.problemas[0]}`).join(' · ')));
        else this.avisos.listo('Listo: se trajeron las percepciones y retenciones.');
      }
    } catch {
      // Sin conexión con el programa: se vuelve a mirar al apretar un botón.
    }
  }

  private esperar(): void {
    clearTimeout(this.reloj);
    this.reloj = setTimeout(() => void this.mirarDescarga(), 2000);
  }

  private async cargar(periodo?: string): Promise<void> {
    this.cargando.set(true);
    try {
      const d = await this.api.deducciones(periodo);
      this.datos.set(d);
      this.periodo.set(d.periodo);
    } catch (e) {
      this.avisos.error(e);
    } finally {
      this.cargando.set(false);
    }
  }
}
