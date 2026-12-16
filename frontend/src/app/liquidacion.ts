import { Component, DestroyRef, computed, effect, inject, input, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Api } from './core/api';
import { CuitPipe, FechaPipe, ImportePipe, PeriodoPipe } from './core/formato';
import { Asiento, Descarga, JURISDICCIONES, Jurisdiccion, Liquidacion, Manual } from './core/modelos';
import { Avisos, CampoImporte, Zona } from './core/ui';

type Pestana = 'iibb' | 'iva' | 'asientos' | 'controles' | 'archivos';

/** Una liquidación: se cargan archivos y saldos, y todo se recalcula en el momento. */
@Component({
  selector: 'app-liquidacion',
  imports: [CampoImporte, CuitPipe, FechaPipe, ImportePipe, PeriodoPipe, RouterLink, Zona],
  templateUrl: './liquidacion.html',
})
export class PantallaLiquidacion {
  readonly id = input.required<string>();

  private readonly api = inject(Api);
  private readonly avisos = inject(Avisos);
  protected readonly liq = signal<Liquidacion | null>(null);
  protected readonly falta = signal('');
  protected readonly pestana = signal<Pestana>('iibb');
  protected readonly ocupada = signal(false);
  protected readonly guardando = signal(false);
  protected readonly descarga = signal<Descarga | null>(null);
  protected readonly sitios = signal<string[]>(['xubio', 'agip', 'arba', 'arca']);
  protected readonly opcionesSitios = [['xubio', 'Xubio'], ['agip', 'AGIP'], ['arba', 'ARBA'], ['arca', 'ARCA']];

  protected readonly r = computed(() => this.liq()?.resultado);
  protected readonly cargados = computed(() => this.liq()?.archivos.filter((a) => a.cargado).length ?? 0);
  protected readonly pendientes = computed(() => this.r()?.controles.filter((c) => c.nivel !== 'ok') ?? []);
  protected readonly disponibles = computed(() => JURISDICCIONES.filter(([c]) => !this.liq()?.jurisdicciones.some((j) => j.codigo === c)));
  protected readonly descargaPropia = computed(() => (this.descarga()?.liquidacion === this.id() ? this.descarga() : null));
  protected readonly asientos = computed<[string, Asiento][]>(() => {
    const r = this.r();
    return r ? [['Devengamiento de IIBB', r.asiento_iibb], ['Devengamiento de IVA', r.asiento_iva]] : [];
  });
  protected readonly pestanas = computed<{ id: Pestana; nombre: string; num?: string; clase?: string }[]>(() => [
    { id: 'iibb', nombre: 'Ingresos Brutos' },
    { id: 'iva', nombre: 'IVA' },
    { id: 'asientos', nombre: 'Asientos' },
    {
      id: 'controles', nombre: 'Controles', num: String(this.pendientes().length || '✓'),
      clase: this.pendientes().some((c) => c.nivel === 'error') ? 'ej-pestana-num-grave' : this.pendientes().length ? '' : 'ej-pestana-num-ok',
    },
    { id: 'archivos', nombre: 'Archivos', num: `${this.cargados()}/${this.liq()?.archivos.length ?? 0}`, clase: 'ej-pestana-num-tenue' },
  ]);

  private pedido = 0;
  private reloj: ReturnType<typeof setTimeout> | undefined;

  constructor() {
    effect(() => void this.abrir(this.id()));
    inject(DestroyRef).onDestroy(() => clearTimeout(this.reloj));
  }

  // --- Lo que carga la persona

  protected cambiarFila(codigo: number, parte: Partial<Jurisdiccion>): void {
    const l = this.liq()!;
    this.cambiar({ jurisdicciones: l.jurisdicciones.map((j) => (j.codigo === codigo ? { ...j, ...parte } : j)) });
  }

  protected agregar(campo: HTMLSelectElement): void {
    const codigo = Number(campo.value);
    campo.value = '';
    if (!codigo) return;
    const filas = [...this.liq()!.jurisdicciones, { codigo, coeficiente: 0, alicuota: 0, ajuste_base: 0, saldo_anterior: 0 }];
    this.cambiar({ jurisdicciones: filas.sort((a, b) => a.codigo - b.codigo) });
  }

  protected quitarJurisdiccion(codigo: number): void {
    this.cambiar({ jurisdicciones: this.liq()!.jurisdicciones.filter((j) => j.codigo !== codigo) });
  }

  protected cambiarIva(parte: Partial<Manual['iva']>): void {
    this.cambiar({ iva: { ...this.liq()!.iva, ...parte } });
  }

  protected cambiarTransporte(parte: Partial<Manual['transporte']>): void {
    this.cambiar({ transporte: { ...this.liq()!.transporte, ...parte } });
  }

  protected jurisdiccion(codigo: number): Jurisdiccion {
    return this.liq()!.jurisdicciones.find((j) => j.codigo === codigo)!;
  }

  /** Muestra el cambio ya, lo guarda y toma el resultado recalculado. */
  protected async cambiar(parte: Partial<Manual>): Promise<void> {
    const nueva = { ...this.liq()!, ...parte };
    this.liq.set(nueva);
    const { categoria, jurisdicciones, transporte, iva, vencimiento, fecha_pago } = nueva;
    const este = ++this.pedido;
    this.guardando.set(true);
    try {
      const guardada = await this.api.guardar(nueva.id, { categoria, jurisdicciones, transporte, iva, vencimiento, fecha_pago });
      // Si mientras tanto se cambió otra cosa, manda la respuesta más nueva.
      if (este === this.pedido) this.liq.set(guardada);
    } catch (e) {
      this.avisos.error(e);
      if (este === this.pedido) await this.traer();
    } finally {
      if (este === this.pedido) this.guardando.set(false);
    }
  }

  // --- Archivos

  protected cargar(archivos: File[]): Promise<void> {
    return this.hacer(async () => {
      const antes = this.cargados();
      const liq = await this.api.cargar(this.id(), archivos);
      this.liq.set(liq);
      if (liq.omitidos.length) this.avisos.listo(`No hacían falta o estaban repetidos: ${liq.omitidos.join(', ')}`);
      this.avisos.listo(this.cargados() > antes ? 'Archivos cargados: se recalculó todo' : 'Se reemplazó lo que estaba cargado');
    });
  }

  protected quitar(clase: string): Promise<void> {
    return this.hacer(async () => this.liq.set(await this.api.quitar(this.id(), clase)));
  }

  protected sinMovimientos(clase: string): Promise<void> {
    return this.hacer(async () => this.liq.set(await this.api.sinMovimientos(this.id(), clase)));
  }

  protected bajarExcel(): Promise<void> {
    return this.hacer(async () => {
      const l = this.liq()!;
      const url = URL.createObjectURL(await this.api.excel(l.id));
      const a = document.createElement('a');
      a.href = url;
      a.download = `FO 04-03 Papel de Trabajo IIBB-IVA ${l.cliente.replace(/[\\/:*?"<>|]/g, '')} ${l.periodo.slice(5)}-${l.periodo.slice(0, 4)}.xlsx`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
    });
  }

  // --- Bots

  protected alternarSitio(sitio: string): void {
    this.sitios.update((s) => (s.includes(sitio) ? s.filter((x) => x !== sitio) : [...s, sitio]));
  }

  protected descargar(): Promise<void> {
    return this.hacer(async () => {
      this.descarga.set(await this.api.descargar(this.id(), this.sitios()));
      this.seguirDescarga();
    });
  }

  protected cancelarDescarga(): Promise<void> {
    return this.hacer(async () => this.descarga.set(await this.api.cancelarDescarga()));
  }

  private seguirDescarga(): void {
    clearTimeout(this.reloj);
    this.reloj = setTimeout(async () => {
      try {
        const d = await this.api.descarga();
        this.descarga.set(d);
        if (d.activa) return this.seguirDescarga();
        await this.traer();
        const mal = d.sitios.filter((s) => s.estado === 'error').length;
        if (mal) this.avisos.error(`Terminó la descarga, pero ${mal} sitio(s) fallaron.`);
        else this.avisos.listo('Terminó la descarga');
      } catch (e) {
        this.avisos.error(e);
      }
    }, 1500);
  }

  // ---

  private async abrir(id: string): Promise<void> {
    this.liq.set(null);
    this.falta.set('');
    try {
      const l = await this.api.liquidacion(id);
      this.liq.set(l);
      // Sin ventas no hay nada para mirar: se arranca por cargar los archivos.
      this.pestana.set(l.resultado.ventas.cantidad ? 'iibb' : 'archivos');
      this.descarga.set(await this.api.descarga());
      if (this.descarga()?.activa) this.seguirDescarga();
    } catch (e) {
      this.falta.set((e as Error).message);
    }
  }

  private async traer(): Promise<void> {
    this.liq.set(await this.api.liquidacion(this.id()));
  }

  private async hacer(tarea: () => Promise<unknown>): Promise<void> {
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
