import { Component, OnDestroy, computed, inject, output, signal } from '@angular/core';
import { Api } from './core/api';
import { CuitPipe, ImportePipe } from './core/formato';
import { ClienteLeido, ClientesLeidos, OrigenClientes, nombreJurisdiccion } from './core/modelos';
import { Avisos, Zona, guardarComo } from './core/ui';

const EJEMPLO = `EMPRESA EJEMPLO SRL, CUIT 30-71234567-1
CABA 0,60 al 3%
Buenos Aires 0,40 al 1,5%

OTRA EMPRESA SA, CUIT 30-50000001-1, CABA 1 al 3%`;

const ROTULOS: Record<ClienteLeido['estado'], [string, string]> = {
  nuevo: ['Nuevo', 'mf-badge-acento'],
  cambia: ['Se actualiza', 'mf-badge-aviso'],
  igual: ['Sin cambios', ''],
  error: ['No se carga', 'mf-badge-error'],
};

/** Cargar clientes desde un Excel o un texto: primero muestra qué leyó y recién después guarda. */
@Component({
  selector: 'app-clientes-carga',
  imports: [Zona, CuitPipe, ImportePipe],
  template: `
    <section class="mf-panel mf-panel-acento" aria-labelledby="t-carga">
      <div class="mf-panel-titulo">
        <h2 id="t-carga">Cargar varios clientes</h2>
        <div class="ps-partes cl-modos" role="group" aria-label="Desde dónde">
          <button type="button" [attr.aria-pressed]="modo() === 'excel'" (click)="pasarA('excel')">Excel</button>
          <button type="button" [attr.aria-pressed]="modo() === 'texto'" (click)="pasarA('texto')">Texto</button>
        </div>
        <button type="button" class="mf-icono-btn cl-cerrar" (click)="cerrar.emit(null)" aria-label="Cerrar la carga de clientes">✕</button>
      </div>

      <div class="cl-carga">
        <div class="cl-entrada">
          @if (modo() === 'excel') {
            <div class="cl-paso"><span class="mf-paso-num" aria-hidden="true">1</span>
              <span><strong>Bajá el modelo y completalo</strong><small>Una fila por cliente. Trae un ejemplo.</small></span>
              <button type="button" class="mf-btn mf-btn-chico" (click)="bajarModelo()">Descargar modelo</button></div>
            <div class="cl-paso"><span class="mf-paso-num" aria-hidden="true">2</span><strong>Subilo acá</strong></div>
            <app-zona [titulo]="archivo()?.name ?? 'Soltá acá el Excel completado'" [ayuda]="archivo() ? 'Tocá para elegir otro' : 'O tocá para elegirlo'"
              tipos=".xlsx,.xlsm,.xls,.csv,.txt,.json" [ocupada]="leyendo()" (archivos)="elegir($event[0])" />
          } @else {
            <textarea class="mf-input cl-texto" rows="9" spellcheck="false" autocomplete="off" aria-label="Texto con los clientes"
              [placeholder]="ejemplo" [value]="texto()" (input)="escribir($any($event.target).value)"></textarea>
            <p class="mf-ayuda">
              Nombre, CUIT y, por jurisdicción, coeficiente y alícuota. También se puede pegar lo copiado de una planilla.
              Para las claves: «AGIP: CUIT / clave», una por renglón.
            </p>
          }
        </div>

        <div class="cl-leidos" aria-live="polite" [attr.aria-busy]="leyendo()">
          @if (error(); as e) {
            <div class="mf-aviso mf-aviso-error">{{ e }}</div>
          } @else if (leidos(); as l) {
            <ul>
              @for (c of l.clientes; track $index) {
                <li class="cl-leido" [class.cl-leido-mal]="c.error">
                  <div class="cl-leido-cab">
                    <strong>{{ c.nombre || c.renglon }}</strong>
                    <span class="mf-ayuda">{{ c.cuit | cuit }}</span>
                    <span class="mf-badge {{ rotulos[c.estado][1] }}">{{ rotulos[c.estado][0] }}</span>
                  </div>
                  @if (c.error) {
                    <p class="cl-mal">{{ c.renglon }}: {{ c.error }}</p>
                  } @else {
                    <div class="cl-fichas">
                      @for (j of c.jurisdicciones; track j.codigo) {
                        <span class="cl-ficha">{{ nombre(j.codigo) }} <b>{{ j.coeficiente | importe: 6 }}</b> al {{ j.alicuota | importe: 4 }} %</span>
                      }
                      @for (s of c.claves; track s) { <span class="cl-ficha cl-ficha-clave">Clave {{ s.toUpperCase() }}</span> }
                    </div>
                    @for (x of c.cambios; track x) { <p class="mf-ayuda">{{ x }}</p> }
                  }
                  @for (a of c.avisos; track a) { <p class="cl-ojo">{{ a }}</p> }
                </li>
              }
            </ul>
            @for (a of l.avisos; track a) { <p class="cl-ojo">{{ a }}</p> }
            @if (!l.clientes.length) { <p class="mf-vacio">No se encontró ningún cliente.</p> }
          } @else {
            <p class="mf-vacio">{{ leyendo() ? 'Leyendo…' : 'Acá vas a ver qué clientes trae, antes de guardar nada.' }}</p>
          }
        </div>
      </div>

      <div class="lq-pie-form">
        @if (conClaves() && modo() === 'excel') { <span class="mf-ayuda">El Excel tiene claves a la vista: después de cargarlo, conviene borrarlo.</span> }
        <span class="flex-1"></span>
        <button type="button" class="mf-btn mf-btn-suave mf-btn-chico" (click)="cerrar.emit(null)">Cancelar</button>
        <button type="button" class="mf-btn mf-btn-chico" [disabled]="!cantidad() || leyendo() || guardando()" (click)="guardar()">
          {{ guardando() ? 'Guardando…' : !cantidad() ? 'Cargar clientes' : cantidad() === 1 ? 'Cargar 1 cliente' : 'Cargar ' + cantidad() + ' clientes' }}
        </button>
      </div>
    </section>
  `,
})
export class CargaClientes implements OnDestroy {
  private readonly api = inject(Api);
  private readonly avisos = inject(Avisos);
  /** El id del primer cliente cargado, o null si se canceló. */
  readonly cerrar = output<string | null>();
  protected readonly ejemplo = EJEMPLO;
  protected readonly rotulos = ROTULOS;
  protected readonly nombre = nombreJurisdiccion;
  protected readonly modo = signal<'excel' | 'texto'>('excel');
  protected readonly archivo = signal<File | null>(null);
  protected readonly texto = signal('');
  protected readonly leidos = signal<ClientesLeidos | null>(null);
  protected readonly error = signal('');
  protected readonly leyendo = signal(false);
  protected readonly guardando = signal(false);
  private readonly cargables = computed(() => this.leidos()?.clientes.filter((c) => c.estado === 'nuevo' || c.estado === 'cambia') ?? []);
  protected readonly cantidad = computed(() => this.cargables().length);
  protected readonly conClaves = computed(() => this.cargables().some((c) => c.claves.length));
  private espera?: ReturnType<typeof setTimeout>;
  private vuelta = 0;

  ngOnDestroy(): void {
    clearTimeout(this.espera);
  }

  protected pasarA(modo: 'excel' | 'texto'): void {
    if (modo === this.modo()) return;
    this.modo.set(modo);
    void this.leer();
  }

  protected elegir(archivo: File): void {
    this.archivo.set(archivo);
    void this.leer();
  }

  protected escribir(texto: string): void {
    this.texto.set(texto);
    // Lo que se ve tiene que ser lo que se guarda: hasta releer, no se puede cargar.
    this.vuelta++;
    this.leyendo.set(true);
    clearTimeout(this.espera);
    this.espera = setTimeout(() => void this.leer(), 400);
  }

  private origen(): OrigenClientes | null {
    if (this.modo() === 'excel') return this.archivo();
    return this.texto().trim() ? this.texto() : null;
  }

  private async leer(): Promise<void> {
    clearTimeout(this.espera);
    const vuelta = ++this.vuelta;
    const origen = this.origen();
    this.error.set('');
    if (!origen) {
      this.leidos.set(null);
      this.leyendo.set(false);
      return;
    }
    this.leyendo.set(true);
    try {
      const leidos = await this.api.importarClientes(origen, false);
      if (vuelta === this.vuelta) this.leidos.set(leidos);
    } catch (e) {
      if (vuelta !== this.vuelta) return;
      this.leidos.set(null);
      this.error.set(e instanceof Error ? e.message : String(e));
    } finally {
      if (vuelta === this.vuelta) this.leyendo.set(false);
    }
  }

  protected async guardar(): Promise<void> {
    const origen = this.origen();
    if (!origen) return;
    this.guardando.set(true);
    try {
      const { clientes } = await this.api.importarClientes(origen, true);
      const nuevos = clientes.filter((c) => c.estado === 'nuevo').length;
      const cambiados = clientes.filter((c) => c.estado === 'cambia').length;
      const partes = [nuevos ? `${nuevos} nuevo${nuevos > 1 ? 's' : ''}` : '', cambiados ? `${cambiados} actualizado${cambiados > 1 ? 's' : ''}` : ''];
      this.avisos.listo(`Clientes cargados: ${partes.filter(Boolean).join(' y ')}.`);
      this.cerrar.emit(clientes.find((c) => c.estado !== 'error')?.id ?? null);
    } catch (e) {
      this.avisos.error(e);
    } finally {
      this.guardando.set(false);
    }
  }

  protected async bajarModelo(): Promise<void> {
    try {
      guardarComo(await this.api.modeloClientes(), 'Clientes - modelo.xlsx');
    } catch (e) {
      this.avisos.error(e);
    }
  }
}
