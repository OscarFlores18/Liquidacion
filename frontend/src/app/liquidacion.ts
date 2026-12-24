import { Component, DestroyRef, ElementRef, computed, effect, inject, input, signal, viewChild } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Api } from './core/api';
import { CuitPipe, FechaPipe, ImportePipe, PeriodoPipe, escribirNumero } from './core/formato';
import { ArchivoClase, Asiento, Descarga, JURISDICCIONES, Jurisdiccion, Liquidacion, Manual } from './core/modelos';
import { Avisos, CampoImporte, Zona, guardarComo } from './core/ui';
import { Avance } from './avance';
import { BuscarJurisdicciones } from './buscar-jurisdicciones';
import { Comparador } from './comparador';
import { Papel } from './papel';
import { VACIA, Variables, conDetalle } from './variables';
import { Visor } from './visor';

type Paso = 'archivos' | 'revision' | 'calculo' | 'excel';

/** De dónde sale cada archivo. La clave es también la del bot que lo puede bajar. */
const FUENTES = [
  { clave: 'xubio', nombre: 'Xubio', clases: ['ventas', 'compras', 'ventas_provincia', 'xubio_retper'] },
  { clave: 'arca', nombre: 'ARCA y SIFERE', clases: ['arca', 'arca_sire', 'sircreb', 'sirtac', 'sircar_per', 'sircar_ret'] },
  { clave: 'agip', nombre: 'AGIP', clases: ['agip_per', 'agip_ret'] },
  { clave: 'arba', nombre: 'ARBA', clases: ['arba_per', 'arba_ret', 'arba_banc', 'arba_tarj'] },
];

/** Cómo conseguir cada cosa sin el bot. */
const A_MANO: Record<string, string> = {
  xubio: 'En Xubio, elegí la empresa y entrá a Impuestos: Libro IVA Ventas, Libro IVA Compras, Ventas por Provincia (si hay una jurisdicción nueva), y Retenciones y Percepciones. Poné las fechas del mes y exportá cada uno a Excel.',
  agip: 'En AGIP, entrá con Clave Ciudad, elegí el CUIT del cliente y abrí «Gestion-AR Agtes. de Recaudacion». Poné el mes, buscá y descargá el Excel de Retenciones y el de Percepciones.',
  arba: 'En ARBA, entrá a Ingresos Brutos → Deducciones informadas por los Agentes de Recaudación → Deducciones → Descarga para Importar. Poné año y mes y bajá el ZIP.',
  arca: 'En ARCA, abrí «Mis Retenciones», elegí el CUIT del cliente y consultá el impuesto 767 y el 216 con las fechas del mes; exportá a Excel. SIRCREB, SIRTAC y SIRCAR (las demás provincias, de a una) están en «Sifere Web - Consultas», en Deducciones; el saldo a favor del mes anterior, en SIFERE, Resumen de DDJJs y Pagos.',
};

/** Una liquidación, en orden: los archivos, la revisión, el cálculo y el Excel. Sin los archivos no se sigue. */
@Component({
  selector: 'app-liquidacion',
  imports: [Avance, BuscarJurisdicciones, Variables, CampoImporte, Comparador, CuitPipe, FechaPipe, ImportePipe, Papel, PeriodoPipe, RouterLink, Visor, Zona],
  templateUrl: './liquidacion.html',
})
export class PantallaLiquidacion {
  readonly id = input.required<string>();

  private readonly api = inject(Api);
  private readonly avisos = inject(Avisos);
  protected readonly liq = signal<Liquidacion | null>(null);
  protected readonly falta = signal('');
  protected readonly paso = signal<Paso>('archivos');
  protected readonly parte = signal<'iibb' | 'iva' | 'asientos'>('iibb');
  protected readonly partes = [['iibb', 'Ingresos Brutos'], ['iva', 'IVA'], ['asientos', 'Asientos']] as const;
  protected readonly ocupada = signal(false);
  protected readonly guardando = signal(false);
  protected readonly descarga = signal<Descarga | null>(null);

  /** En el último paso: la hoja sola, o al lado de la del estudio. */
  protected readonly comparando = signal(false);

  protected readonly aMano = A_MANO;
  /** Clase del archivo que se está mirando. */
  protected readonly mirando = signal('');
  protected readonly pantalla = signal<{ nombre: string; url: string } | null>(null);
  private readonly dialogoPantalla = viewChild<ElementRef<HTMLDialogElement>>('foto');

  protected readonly r = computed(() => this.liq()?.resultado);
  protected readonly cargados = computed(() => this.liq()?.archivos.filter((a) => a.cargado).length ?? 0);
  /** Los archivos que faltan para que el resultado sea definitivo. */
  protected readonly faltan = computed(() => {
    const clases = this.r()?.faltan ?? [];
    return this.liq()?.archivos.filter((a) => clases.includes(a.clase)) ?? [];
  });
  protected readonly fuentes = computed(() => {
    const d = this.descargaPropia();
    return FUENTES.map((f) => {
      const bot = d?.sitios.find((s) => s.clave === f.clave);
      const propio = d?.registro.filter((x) => bot && x.texto.startsWith(bot.nombre + ': ')).at(-1)?.texto.split(': ').slice(1).join(': ');
      // Si el bot falló, lo que quedó cargado de antes no es de esta corrida: no se muestra como recién bajado.
      const fallo = !!bot?.problemas.length && bot.estado !== 'procesando' && !!bot.desde;
      const archivos = this.liq()!.archivos.filter((a) => f.clases.includes(a.clase) && this.corresponde(a))
        .map((a) => ({ ...a, viejo: fallo && !!a.cargado && a.cargado.cargado < bot!.desde }));
      return { ...f, bot, avance: propio ?? 'Arrancando…', archivos };
    });
  });
  /** A qué sitios mandar los bots: solo donde falta algo; si está todo, a todos. */
  protected readonly paraBajar = computed(() => {
    const faltan = this.faltan().map((a) => a.clase);
    // Con SIRTAC, si no está, también lo busca el bot de ARCA.
    if (this.liq()?.sirtac && !this.liq()!.archivos.some((a) => a.clase === 'sirtac' && a.cargado)) faltan.push('sirtac');
    if (this.usaSircar() && !this.liq()!.archivos.some((a) => a.clase.startsWith('sircar') && a.cargado)) faltan.push('sircar_per');
    const con = FUENTES.filter((f) => f.clases.some((c) => faltan.includes(c)));
    const sitios = con.map((f) => f.clave);
    // El bot de ARCA ya pasa por SIFERE: solo se manda aparte si no hace falta nada más de ahí.
    if (!this.liq()?.sifere && !sitios.includes('arca')) sitios.push('sifere');
    return sitios.length ? sitios : FUENTES.map((f) => f.clave);
  });
  /** Tiene alguna provincia de las que informa SIRCAR (todas menos CABA, Buenos Aires y Tucumán). */
  protected readonly usaSircar = computed(() => !!this.liq()?.jurisdicciones.some((j) => j.codigo > 902 && j.codigo < 924));
  protected readonly pendientes = computed(() => this.r()?.controles.filter((c) => c.nivel !== 'ok') ?? []);
  /** La consulta de los saldos en SIFERE, si se pidió sola. */
  protected readonly consulta = computed(() => this.descargaPropia()?.sitios.find((s) => s.clave === 'sifere'));
  protected readonly saldosSifere = computed(() => {
    const saldos = Object.entries(this.liq()?.sifere?.anterior ?? {});
    return saldos.map(([c, v]) => `${this.nombreJurisdiccion(Number(c))} ${escribirNumero(v)}`).join(' · ') || 'No figura la declaración del mes anterior';
  });
  protected readonly hayErrores = computed(() => this.pendientes().some((c) => c.nivel === 'error'));
  protected readonly bien = computed(() => this.r()?.controles.filter((c) => c.nivel === 'ok') ?? []);
  protected readonly disponibles = computed(() => JURISDICCIONES.filter(([c]) => !this.liq()?.jurisdicciones.some((j) => j.codigo === c)));
  protected readonly descargaPropia = computed(() => (this.descarga()?.liquidacion === this.id() ? this.descarga() : null));
  protected readonly asientos = computed<[string, Asiento][]>(() => {
    const r = this.r();
    return r ? [['Devengamiento de IIBB', r.asiento_iibb], ['Devengamiento de IVA', r.asiento_iva]] : [];
  });
  protected readonly pasos = computed(() => {
    const n = this.faltan().length, revisar = this.pendientes().length;
    return [
      { id: 'archivos' as Paso, nombre: 'Archivos', ayuda: n ? (n === 1 ? 'Falta 1' : `Faltan ${n}`) : 'Están todos', hecho: !n, cerrado: false },
      { id: 'revision' as Paso, nombre: 'Revisión', ayuda: n ? 'Controles' : revisar ? `${revisar} para mirar` : 'Todo bien', hecho: !n && !revisar, cerrado: !!n },
      { id: 'calculo' as Paso, nombre: 'Cálculo', ayuda: 'IIBB, IVA y asientos', hecho: false, cerrado: !!n },
      { id: 'excel' as Paso, nombre: 'Excel', ayuda: 'Vista previa y descarga', hecho: false, cerrado: !!n },
    ];
  });
  private readonly indice = computed(() => this.pasos().findIndex((p) => p.id === this.paso()));
  protected readonly siguiente = computed(() => this.pasos()[this.indice() + 1]);

  private pedido = 0;
  private reloj: ReturnType<typeof setTimeout> | undefined;

  constructor() {
    effect(() => void this.abrir(this.id()));
    effect(() => {
      const d = this.dialogoPantalla()?.nativeElement;
      if (d && !d.open) d.showModal();
    });
    inject(DestroyRef).onDestroy(() => clearTimeout(this.reloj));
  }

  protected ir(paso: Paso): void {
    this.paso.set(paso);
    this.comparando.set(false);
    // Lo que se desplaza es el contenido; el encabezado queda quieto.
    document.querySelector('.mf-main')?.scrollTo({ top: 0 });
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
    // Si las demás ya se reparten todo, la que se agrega es una que recién se abre.
    const nueva = this.r()?.iibb.total.coeficiente === 1;
    const filas = [...this.liq()!.jurisdicciones, { codigo, coeficiente: 0, alicuota: 0, nueva, ajuste_base: 0, saldo_anterior: 0 }];
    this.cambiar({ jurisdicciones: filas.sort((a, b) => a.codigo - b.codigo) });
  }

  /** Las que encontró el bot en el padrón: se agregan acá y en la ficha del cliente. */
  protected aplicarPadron(): Promise<void> {
    return this.hacer(async () => this.liq.set(await this.api.aplicarPadron(this.id())));
  }

  protected readonly abs = Math.abs;
  protected readonly vacia = VACIA;
  protected readonly conDetalle = conDetalle;

  protected marcarNueva(codigo: number, nueva: boolean): void {
    this.cambiarFila(codigo, nueva ? { nueva, coeficiente: 0 } : { nueva, alta: null });
  }

  /** Lo que este cliente no usa no se muestra, salvo que ya tenga algo cargado. */
  private corresponde(a: ArchivoClase): boolean {
    if (a.cargado?.cantidad || this.r()?.faltan.includes(a.clase)) return true;
    if (a.clase === 'sirtac') return !!this.liq()!.sirtac;
    if (a.clase === 'ventas_provincia') return this.liq()!.jurisdicciones.some((j) => j.nueva);
    return !a.clase.startsWith('sircar') || this.usaSircar();
  }

  protected quitarJurisdiccion(codigo: number): void {
    this.cambiar({ jurisdicciones: this.liq()!.jurisdicciones.filter((j) => j.codigo !== codigo) });
  }

  protected cambiarIva(parte: Partial<Manual['iva']>): void {
    this.cambiar({ iva: { ...this.liq()!.iva, ...parte } });
  }

  protected nombreJurisdiccion(codigo: number): string {
    return JURISDICCIONES.find(([c]) => c === codigo)?.[1] ?? String(codigo);
  }

  protected jurisdiccion(codigo: number): Jurisdiccion {
    return this.liq()!.jurisdicciones.find((j) => j.codigo === codigo)!;
  }

  /** Muestra el cambio ya, lo guarda y toma el resultado recalculado. */
  protected async cambiar(parte: Partial<Manual>): Promise<void> {
    const nueva = { ...this.liq()!, ...parte };
    this.liq.set(nueva);
    const { categoria, sirtac, jurisdicciones, transporte, iva, vencimiento } = nueva;
    const este = ++this.pedido;
    this.guardando.set(true);
    try {
      const guardada = await this.api.guardar(nueva.id, { categoria, sirtac, jurisdicciones, transporte, iva, vencimiento });
      // Si mientras tanto se cambió otra cosa, manda la respuesta más nueva.
      if (este === this.pedido) this.liq.set(guardada);
    } catch (e) {
      this.avisos.error(e);
      if (este === this.pedido) await this.traer();
    } finally {
      if (este === this.pedido) this.guardando.set(false);
    }
  }

  /** Todo de nuevo con la ficha del cliente, por si cambió o se probó algo acá. */
  protected async rearmar(): Promise<void> {
    if (!(await this.avisos.confirmar('¿Rearmar la liquidación?',
      'Se hace de nuevo con las jurisdicciones, coeficientes, alícuotas y variables que hoy están en Clientes. ' +
      'Se pierde lo que cambiaste a mano en Cálculo, incluidos los ajustes. Los archivos cargados quedan.', 'Rearmar'))) return;
    await this.hacer(async () => {
      this.liq.set(await this.api.rearmar(this.id()));
      this.avisos.listo('Liquidación rearmada con los datos de Clientes');
    });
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

  protected elegir(campo: HTMLInputElement): void {
    const archivos = [...(campo.files ?? [])];
    campo.value = '';
    if (archivos.length) void this.cargar(archivos);
  }

  protected quitar(clase: string): Promise<void> {
    return this.hacer(async () => this.liq.set(await this.api.quitar(this.id(), clase)));
  }

  protected sinMovimientos(clase: string): Promise<void> {
    return this.hacer(async () => this.liq.set(await this.api.sinMovimientos(this.id(), clase)));
  }

  protected bajarExcel(cual: 'borrador' | 'completo'): Promise<void> {
    return this.hacer(async () => {
      const l = this.liq()!;
      const de = `${l.cliente} ${l.periodo.slice(5)}-${l.periodo.slice(0, 4)}.xlsx`;
      if (cual === 'borrador') guardarComo(await this.api.borradorExcel(l.id), `Borrador del papel de trabajo IVA - IIBB ${de}`);
      else guardarComo(await this.api.excel(l.id), `FO 04-03 Papel de Trabajo IIBB-IVA ${de}`);
    });
  }

  // --- Bots

  protected descargar(sitios: string[]): Promise<void> {
    return this.hacer(async () => {
      this.descarga.set(await this.api.descargar(this.id(), sitios));
      this.seguirDescarga();
    });
  }

  protected cancelarDescarga(): Promise<void> {
    return this.hacer(async () => this.descarga.set(await this.api.cancelarDescarga()));
  }

  /** La pantalla del sitio en el momento en que frenó el bot. */
  /** «21/12 09:21», de una fecha ISO. */
  protected cuando(iso: string): string {
    return `${iso.slice(8, 10)}/${iso.slice(5, 7)} ${iso.slice(11, 16)}`;
  }

  protected verPantalla(sitio: string, nombre: string): Promise<void> {
    return this.hacer(async () => this.pantalla.set({ nombre, url: URL.createObjectURL(await this.api.captura(sitio)) }));
  }

  protected cerrarPantalla(): void {
    URL.revokeObjectURL(this.pantalla()!.url);
    this.pantalla.set(null);
  }

  private seguirDescarga(): void {
    clearTimeout(this.reloj);
    this.reloj = setTimeout(async () => {
      try {
        const d = await this.api.descarga();
        this.descarga.set(d);
        if (d.activa) return this.seguirDescarga();
        await this.traer();
        const mal = d.sitios.filter((s) => s.estado === 'error' || s.estado === 'parcial').map((s) => s.nombre);
        if (d.sitios.every((s) => s.clave === 'sifere')) {
          if (mal.length) this.avisos.error('No se pudo consultar el saldo a favor. Está explicado en Archivos.');
          else if (d.sitios.every((s) => s.estado === 'ok')) this.avisos.listo(`Saldo a favor del mes anterior: ${this.saldosSifere()}`);
        } else if (mal.length) this.avisos.error(`Terminó la descarga, con problemas en ${mal.join(', ')}. Está explicado en Archivos.`);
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
      this.paso.set(l.resultado.faltan.length ? 'archivos' : this.pendientes().length ? 'revision' : 'excel');
      this.descarga.set(await this.api.descarga());
      if (this.descarga()?.activa) this.seguirDescarga();
      if (this.descargaPropia()?.activa) this.paso.set('archivos');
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
