import { Component, DestroyRef, ElementRef, inject, output, signal } from '@angular/core';
import { Api } from './api';
import { EstadoActualizacion, InfoActualizacion } from './modelos';

/**
 * «Hay una versión nueva»: en la app instalada se baja sola y se instala al cerrarla. La pastilla del
 * encabezado lo cuenta, y «Actualizar ahora» la cierra, la instala y la vuelve a abrir en el momento.
 */
@Component({
  selector: 'app-aviso-actualizacion',
  host: { '(document:click)': 'alClicAfuera($event)', '(document:keydown.escape)': 'abierto.set(false)' },
  styles: `
    :host { position: relative; display: inline-flex; }
    .act-pastilla { display: inline-flex; align-items: center; gap: 6px; height: 24px; padding: 0 10px; border: 1px solid rgba(255, 255, 255, 0.35); border-radius: 999px; background: rgb(4, 120, 87); color: #fff; font-size: 12px; font-weight: 700; white-space: nowrap; cursor: pointer; transition: background-color 0.15s; }
    .act-pastilla:hover { background: rgb(6, 95, 70); }
    .act-pastilla.act-error { background: rgb(185, 28, 28); }
    .act-panel { position: absolute; top: calc(100% + 8px); right: 0; z-index: 60; width: min(460px, calc(100vw / var(--zoom) - 24px)); margin: 0; text-align: left; color: var(--color-texto); background: var(--color-panel); font-weight: 400; box-shadow: 0 12px 32px rgba(15, 23, 42, 0.25); }
    .act { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 14px; }
    .act-texto { flex: 1; min-width: 240px; }
    .act-acciones { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
    .act-notas { flex-basis: 100%; margin: 4px 0 0; padding: 8px 10px; border-radius: 6px; background: rgba(15, 23, 42, 0.05); white-space: pre-wrap; font: inherit; font-size: 0.84rem; max-height: 220px; overflow: auto; }
    .act-barra { flex-basis: 100%; height: 8px; border-radius: 999px; background: rgba(15, 23, 42, 0.1); overflow: hidden; }
    .act-barra span { display: block; height: 100%; background: var(--color-acento); transition: width 0.3s; }
  `,
  template: `
    @if (info(); as i) {
      @if (i.hay_nueva) {
        <button type="button" class="act-pastilla" [class.act-error]="estado().estado === 'error'" (click)="abierto.set(!abierto())"
          [attr.aria-expanded]="abierto()" [title]="'Hay una versión nueva: ' + i.ultima">
          @switch (estado().estado) {
            @case ('bajando') { <span class="mf-punto mf-latido" aria-hidden="true"></span>Bajando {{ estado().porcentaje }}% }
            @case ('instalando') { <span class="mf-punto mf-latido" aria-hidden="true"></span>Instalando… }
            @case ('error') { No se pudo actualizar }
            @default { ↑ Versión {{ i.ultima }} }
          }
        </button>
        @if (abierto()) {
          <div class="mf-aviso act-panel" [class.mf-aviso-error]="estado().estado === 'error'" role="status">
            <div class="act">
              <div class="act-texto">
                @switch (estado().estado) {
                  @case ('bajando') {
                    <strong>Bajando la versión {{ i.ultima }}… {{ estado().porcentaje }}%</strong>
                    <p>Podés seguir usando la app. Se instala sola cuando la cierres.</p>
                  }
                  @case ('instalando') {
                    <strong>Instalando la versión {{ i.ultima }}</strong>
                    <p>La app se cierra y se vuelve a abrir sola en unos segundos.</p>
                  }
                  @case ('lista') {
                    <strong>La versión {{ i.ultima }} está lista</strong>
                    <p>Tenés la {{ i.actual }}. Se instala sola cuando cierres la app; tus clientes y liquidaciones no se tocan.</p>
                  }
                  @case ('error') {
                    <strong>No se pudo actualizar</strong>
                    <p>{{ estado().mensaje }}</p>
                  }
                  @default {
                    <strong>Hay una versión nueva: {{ i.ultima }}</strong>
                    <p>Tenés la {{ i.actual }}. {{ i.puede_instalar ? 'Tus clientes y liquidaciones no se tocan.' : 'Bajá el instalador nuevo desde GitHub e instalalo encima.' }}</p>
                  }
                }
                @if (motivo()) { <p role="alert"><strong>{{ motivo() }}</strong></p> }
              </div>
              @if (estado().estado === 'bajando' || estado().estado === 'instalando') {
                <div class="act-barra" role="progressbar" [attr.aria-valuenow]="estado().porcentaje" aria-valuemin="0" aria-valuemax="100" aria-label="Avance de la actualización">
                  <span [style.width.%]="estado().porcentaje"></span>
                </div>
              } @else {
                <div class="act-acciones">
                  @if (i.notas) {
                    <button type="button" class="mf-btn mf-btn-suave mf-btn-chico" (click)="verNotas.set(!verNotas())" [attr.aria-expanded]="verNotas()">{{ verNotas() ? 'Ocultar cambios' : 'Qué cambió' }}</button>
                  }
                  @if (!i.puede_instalar) {
                    @if (i.pagina) { <a class="mf-btn mf-btn-chico" [href]="i.pagina" target="_blank" rel="noopener">Ir a la descarga</a> }
                  } @else if (estado().estado === 'lista') {
                    <button type="button" class="mf-btn mf-btn-chico" [disabled]="pidiendo()" (click)="pedir(true)">Actualizar ahora</button>
                  } @else {
                    <button type="button" class="mf-btn mf-btn-chico" [disabled]="pidiendo()" (click)="pedir(false)">{{ estado().estado === 'error' ? 'Probar de nuevo' : 'Bajar la versión nueva' }}</button>
                  }
                  <button type="button" class="mf-btn-link text-xs" (click)="abierto.set(false)">Más tarde</button>
                </div>
              }
              @if (verNotas() && i.notas) { <pre class="act-notas">{{ i.notas }}</pre> }
            </div>
          </div>
        }
      }
    }
  `,
})
export class AvisoActualizacion {
  /** La versión que está abierta, para el encabezado. */
  readonly version = output<string>();

  private readonly api = inject(Api);
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);
  protected readonly info = signal<InfoActualizacion | null>(null);
  protected readonly estado = signal<EstadoActualizacion>({ estado: 'inactivo', porcentaje: 0, mensaje: '' });
  protected readonly abierto = signal(false);
  protected readonly verNotas = signal(false);
  protected readonly pidiendo = signal(false);
  /** Por qué no se hizo lo último que se pidió (por ejemplo, hay bots trabajando). */
  protected readonly motivo = signal('');
  private espera?: ReturnType<typeof setTimeout>;

  constructor() {
    // Quien deja la app abierta todo el día también se entera.
    const cada = setInterval(() => void this.buscar(), 60 * 60 * 1000);
    inject(DestroyRef).onDestroy(() => {
      clearInterval(cada);
      clearTimeout(this.espera);
    });
    void this.buscar();
  }

  private async buscar(): Promise<void> {
    try {
      const i = await this.api.actualizacion();
      this.info.set(i);
      this.version.emit(i.actual);
      if (i.hay_nueva) await this.seguir();
    } catch {
      // Sin respuesta no se avisa nada.
    }
  }

  /** Lee cómo va y, mientras baja, vuelve a preguntar cada segundo. */
  private async seguir(): Promise<void> {
    clearTimeout(this.espera);
    const e = await this.api.estadoActualizacion();
    this.estado.set(e);
    if (e.estado === 'bajando') this.espera = setTimeout(() => void this.seguir().catch(() => undefined), 1000);
  }

  protected async pedir(instalar: boolean): Promise<void> {
    this.pidiendo.set(true);
    this.motivo.set('');
    try {
      this.estado.set(await (instalar ? this.api.instalarActualizacion() : this.api.bajarActualizacion()));
      if (!instalar) await this.seguir();
    } catch (e) {
      this.motivo.set(e instanceof Error ? e.message : String(e));
    } finally {
      this.pidiendo.set(false);
    }
  }

  protected alClicAfuera(ev: MouseEvent): void {
    if (this.abierto() && !ev.composedPath().includes(this.host.nativeElement)) this.abierto.set(false);
  }
}
