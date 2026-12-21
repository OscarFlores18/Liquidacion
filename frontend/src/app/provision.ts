import { Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Api } from './core/api';
import { CuitPipe, ImportePipe, PeriodoPipe } from './core/formato';
import { Provision, SubidaProvision } from './core/modelos';
import { Planilla } from './core/planilla';
import { Avisos, guardarComo } from './core/ui';

/** El asiento de provisión de IIBB del mes: un bloque por cliente, como el Excel del estudio. */
@Component({
  selector: 'app-provision',
  imports: [CuitPipe, ImportePipe, PeriodoPipe, Planilla, RouterLink],
  template: `
    <div class="in-cab">
      <div>
        <h2 class="mf-titulo-pantalla m-0">Provisión de IIBB</h2>
        <p class="mf-sub m-0">El asiento de provisión del mes: la base de cada cliente repartida entre jurisdicciones, con su anticipo.</p>
      </div>
    </div>

    <div class="pv-grilla">
      <section class="mf-panel" aria-labelledby="pv-mes">
        <div class="mf-panel-titulo"><h2 id="pv-mes"><span class="mf-paso-num" aria-hidden="true">1</span>Mes</h2></div>
        <input class="mf-input w-full" type="month" aria-label="Mes de la provisión" [value]="periodo()" (change)="elegir($any($event.target).value)" />
        @if (datos()?.meses?.length) {
          <div class="pv-meses" role="group" aria-label="Meses con liquidaciones">
            @for (m of datos()!.meses.slice(0, 6); track m) {
              <button type="button" class="mf-btn mf-btn-suave mf-btn-mini" [class.mf-btn-elegido]="m === periodo()" [attr.aria-pressed]="m === periodo()" (click)="elegir(m)">{{ m | periodo }}</button>
            }
          </div>
        }

        <div class="mf-panel-titulo pv-sub"><h2><span class="mf-paso-num" aria-hidden="true">2</span>Clientes del mes</h2><span class="mf-badge">{{ clientes().length }}</span></div>
        <ul class="pv-clientes" aria-label="Clientes con liquidación en el mes">
          @for (c of clientes(); track c.id) {
            <li>
              <div class="min-w-0 flex-1">
                <strong class="nc-nombre">{{ c.cliente }}</strong>
                <span class="mono mf-tenue block text-xs">{{ c.cuit | cuit }}</span>
                <dl class="pv-numeros">
                  <div><dt>Base imponible</dt><dd>{{ c.base | importe }}</dd></div>
                  <div><dt>Anticipo</dt><dd>{{ c.anticipo | importe }}</dd></div>
                </dl>
                @if (c.estado !== 'ok') { <small class="pv-aviso">La liquidación tiene cosas para revisar: los números pueden cambiar.</small> }
                @if (subida()?.subidos?.[c.id]; as s) {
                  @if (s.periodo === periodo()) {
                    <small class="pv-xubio pv-xubio-ok">✓ {{ s.detalle }} <span class="mf-tenue">{{ cuando(s.cuando) }}</span></small>
                  }
                }
                @if (subida(); as s) {
                  @if (s.liquidacion === c.id && s.periodo === periodo()) {
                    @if (s.activa) {
                      <small class="pv-xubio" role="status">⏳ {{ s.registro.at(-1)?.texto ?? 'Abriendo Xubio' }}…</small>
                    } @else if (s.estado === 'error' || s.estado === 'cancelado') {
                      <small class="pv-xubio pv-xubio-error" role="alert">{{ s.detalle }}</small>
                      @if (s.captura) {
                        <button type="button" class="mf-btn-link" (click)="pantalla.set(!pantalla())">{{ pantalla() ? 'Ocultar la pantalla' : 'Ver dónde frenó' }}</button>
                        @if (pantalla()) { <img class="pv-captura" [src]="'/api/provision-xubio/captura?v=' + vuelta()" alt="La pantalla de Xubio donde frenó el bot" /> }
                      }
                    }
                  }
                }
              </div>
              <div class="pv-acciones">
                <a class="mf-btn mf-btn-suave mf-btn-mini" [routerLink]="['/liquidaciones', c.id]">Ver liquidación</a>
                <button type="button" class="mf-btn mf-btn-mini" [disabled]="!!subida()?.activa || c.anticipo <= 0" (click)="subir(c)">Subir a Xubio</button>
              </div>
            </li>
          } @empty {
            <li class="in-vacio">{{ cargando() ? 'Cargando…' : 'No hay liquidaciones de este mes. Creá la del cliente en Liquidaciones.' }}</li>
          }
        </ul>
        @if (clientes().length) {
          <p class="pv-total"><span>Total del mes</span><strong>{{ total() | importe }}</strong></p>
        }
      </section>

      <section class="mf-panel pv-hoja" aria-labelledby="pv-titulo-hoja">
        <div class="mf-panel-titulo">
          <h2 id="pv-titulo-hoja"><span class="mf-paso-num" aria-hidden="true">3</span>Hoja {{ datos()?.hoja?.nombre ?? '' }}</h2>
          <button type="button" class="mf-btn mf-btn-chico ml-auto" [disabled]="!clientes().length || bajando()" (click)="bajar()">
            {{ bajando() ? 'Armando…' : '⬇ Descargar Excel' }}</button>
        </div>
        @if (datos()?.hoja; as h) { <app-planilla [hoja]="h" [logo]="false" /> }
      </section>
    </div>
  `,
})
export class PantallaProvision {
  private readonly api = inject(Api);
  private readonly avisos = inject(Avisos);

  protected readonly datos = signal<Provision | null>(null);
  protected readonly periodo = signal('');
  protected readonly cargando = signal(true);
  protected readonly bajando = signal(false);
  protected readonly clientes = computed(() => this.datos()?.clientes ?? []);
  protected readonly total = computed(() => this.clientes().reduce((s, c) => s + c.anticipo, 0));

  protected readonly subida = signal<SubidaProvision | null>(null);
  protected readonly pantalla = signal(false);
  protected readonly vuelta = signal(0);
  private reloj?: ReturnType<typeof setTimeout>;

  constructor() {
    void this.cargar();
    void this.mirarSubida();
    inject(DestroyRef).onDestroy(() => clearTimeout(this.reloj));
  }

  protected cuando(iso: string): string {
    return iso ? `el ${iso.slice(8, 10)}/${iso.slice(5, 7)} a las ${iso.slice(11, 16)}` : '';
  }

  /** Carga el asiento en Xubio. Solo después de que la persona lo confirma. */
  protected async subir(c: Provision['clientes'][number]): Promise<void> {
    const p = this.periodo();
    const fin = new Date(+p.slice(0, 4), +p.slice(5, 7), 0).getDate();
    const importe = c.anticipo.toLocaleString('es-AR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    const si = await this.avisos.confirmar(
      `¿Subir el asiento de ${c.cliente} a Xubio?`,
      `Se carga un asiento manual con fecha ${fin}/${p.slice(5)}/${p.slice(0, 4)} y concepto «Asiento de Provisión de IIBB ${p.slice(5)}-${p.slice(0, 4)}»: ` +
        `Debe Ingresos Brutos $ ${importe} y Haber Provisión Ingresos Brutos $ ${importe}. ` +
        'Si ese mes ya está cargado en Xubio, no se carga de nuevo.',
      'Subir a Xubio',
    );
    if (!si) return;
    try {
      this.pantalla.set(false);
      this.subida.set(await this.api.subirProvision(p, c.id));
      this.esperar();
    } catch (e) {
      this.avisos.error(e);
    }
  }

  private async mirarSubida(): Promise<void> {
    try {
      const antes = this.subida()?.activa;
      const s = await this.api.subidaProvision();
      this.subida.set(s);
      if (s.activa) this.esperar();
      else if (antes) {
        this.vuelta.update((v) => v + 1);
        if (s.estado === 'ok') this.avisos.listo(s.detalle);
        else this.avisos.error(new Error(s.detalle || 'No se pudo subir el asiento.'));
      }
    } catch {
      // Sin conexión con el programa: se vuelve a mirar al apretar el botón.
    }
  }

  private esperar(): void {
    clearTimeout(this.reloj);
    this.reloj = setTimeout(() => void this.mirarSubida(), 2000);
  }

  protected elegir(periodo: string): void {
    if (periodo && periodo !== this.periodo()) void this.cargar(periodo);
  }

  protected async bajar(): Promise<void> {
    this.bajando.set(true);
    try {
      const p = this.periodo();
      guardarComo(await this.api.provisionExcel(p), `Asiento de provision de IIBB ${p.slice(5)}-${p.slice(0, 4)}.xlsx`);
    } catch (e) {
      this.avisos.error(e);
    } finally {
      this.bajando.set(false);
    }
  }

  private async cargar(periodo?: string): Promise<void> {
    this.cargando.set(true);
    try {
      const d = await this.api.provision(periodo);
      this.datos.set(d);
      this.periodo.set(d.periodo);
    } catch (e) {
      this.avisos.error(e);
    } finally {
      this.cargando.set(false);
    }
  }
}
