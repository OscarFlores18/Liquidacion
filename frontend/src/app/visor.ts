import { Component, ElementRef, effect, inject, input, output, signal, viewChild } from '@angular/core';
import { Api } from './core/api';
import { CuitPipe, FechaPipe, ImportePipe } from './core/formato';
import { VistaArchivo } from './core/modelos';
import { Avisos, guardarComo } from './core/ui';

/** Vista previa de un archivo: lo que se tomó de él y el archivo como vino. */
@Component({
  selector: 'app-visor',
  imports: [CuitPipe, FechaPipe, ImportePipe],
  template: `
    <dialog #dialogo class="mf-dialogo vs" aria-labelledby="t-visor" (cancel)="cerrar.emit()" (click)="$event.target === dialogo && cerrar.emit()">
      <div class="vs-caja">
        <header class="vs-cab">
          <div>
            <h2 id="t-visor">{{ vista()?.titulo ?? 'Abriendo…' }}</h2>
            <p class="mf-sub">{{ vista()?.nombre }}</p>
          </div>
          <button type="button" class="mf-icono-btn" autofocus aria-label="Cerrar la vista previa" (click)="cerrar.emit()">✕</button>
        </header>
        @if (falla()) {
          <div class="mf-aviso mf-aviso-error" role="alert">{{ falla() }}</div>
        }
        @if (vista(); as v) {
          <div class="ej-pestanas" role="tablist" aria-label="Qué mirar">
            <button type="button" role="tab" class="ej-pestana" [attr.aria-selected]="solapa() === 'original'" (click)="solapa.set('original')">El archivo</button>
            <button type="button" role="tab" class="ej-pestana" [attr.aria-selected]="solapa() === 'leido'" (click)="solapa.set('leido')">
              Lo que se tomó <span class="ej-pestana-num ej-pestana-num-tenue">{{ v.leido.filas.length }}</span>
            </button>
          </div>
          @for (a of v.avisos; track $index) {
            <div class="mf-aviso mf-aviso-alerta">{{ a }}</div>
          }
          @if (solapa() === 'leido') {
            @if (v.leido.otro_mes.length) {
              <div class="mf-aviso mf-aviso-alerta">{{ v.leido.otro_mes.length }} registro(s) con fecha de otro mes: están marcados en amarillo.</div>
            }
            <div class="vs-tabla">
              <table class="mf-tabla">
                <thead>
                  <tr>@for (c of v.leido.columnas; track c; let i = $index) { <th [class.num]="esImporte(i)">{{ c }}</th> }</tr>
                </thead>
                <tbody>
                  @for (f of v.leido.filas; track $index; let n = $index) {
                    <tr [class.vs-otro-mes]="v.leido.otro_mes.includes(n)">
                      @for (c of f; track $index; let i = $index) {
                        @if (esImporte(i)) { <td class="num">{{ $any(c) | importe }}</td> }
                        @else if (i === 0) { <td>{{ $any(c) | fecha }}</td> }
                        @else if (v.leido.columnas[i] === 'CUIT') { <td>{{ $any(c ?? '') | cuit }}</td> }
                        @else { <td>{{ c }}</td> }
                      }
                    </tr>
                  } @empty {
                    <tr><td class="mf-vacio" [attr.colspan]="v.leido.columnas.length">Sin movimientos en el mes.</td></tr>
                  }
                </tbody>
                @if (v.leido.filas.length) {
                  <tfoot>
                    <tr>
                      <td [attr.colspan]="v.leido.columnas.length - v.leido.importes">Total</td>
                      @for (t of v.leido.totales; track $index) { <td class="num">{{ t | importe }}</td> }
                    </tr>
                  </tfoot>
                }
              </table>
            </div>
          } @else if (!v.original) {
            <p class="mf-vacio">De este no quedó una copia: se cargó antes de que existiera la vista previa o se marcó a mano. Volvé a cargarlo, o bajalo con el bot, para verlo acá.</p>
          } @else {
            @if (v.original.length > 1) {
              <label class="mf-campo vs-hojas"><span>Hoja</span>
                <select #sel class="mf-select" (change)="hoja.set(+sel.value)">
                  @for (h of v.original; track $index) { <option [value]="$index">{{ h.nombre }} ({{ h.filas.length }})</option> }
                </select></label>
            }
            @if (v.original[hoja()]; as h) {
              <div class="vs-tabla">
                <table class="mf-tabla vs-cruda">
                  <tbody>
                    @for (f of h.filas; track $index; let n = $index) {
                      <tr><th scope="row">{{ n + 1 }}</th>@for (c of f; track $index) { <td>{{ c }}</td> }</tr>
                    } @empty {
                      <tr><td class="mf-vacio">El archivo vino vacío: no hubo movimientos.</td></tr>
                    }
                  </tbody>
                </table>
              </div>
              @if (h.faltan) {
                <p class="mf-ayuda">Hay {{ h.faltan }} renglones más: descargalo para verlos todos.</p>
              }
            } @else {
              <p class="mf-vacio">Este archivo no se puede mostrar acá. Descargalo para abrirlo.</p>
            }
          }
          <footer class="vs-pie">
            <button type="button" class="mf-btn mf-btn-suave mf-btn-chico" [disabled]="!v.original" (click)="bajar()">Descargar el original</button>
          </footer>
        }
      </div>
    </dialog>
  `,
})
export class Visor {
  readonly id = input.required<string>();
  readonly clase = input.required<string>();
  readonly cerrar = output<void>();

  private readonly api = inject(Api);
  private readonly avisos = inject(Avisos);
  private readonly dialogo = viewChild.required<ElementRef<HTMLDialogElement>>('dialogo');
  protected readonly vista = signal<VistaArchivo | null>(null);
  protected readonly falla = signal('');
  protected readonly solapa = signal<'leido' | 'original'>('leido');
  protected readonly hoja = signal(0);

  constructor() {
    effect(() => {
      const d = this.dialogo().nativeElement;
      if (!d.open) d.showModal();
    });
    effect(() => void this.traer(this.id(), this.clase()));
  }

  protected esImporte(i: number): boolean {
    const l = this.vista()!.leido;
    return i >= l.columnas.length - l.importes;
  }

  protected async bajar(): Promise<void> {
    try {
      guardarComo(await this.api.original(this.id(), this.clase()), this.vista()!.nombre);
    } catch (e) {
      this.avisos.error(e);
    }
  }

  private async traer(id: string, clase: string): Promise<void> {
    try {
      const v = await this.api.vista(id, clase);
      this.solapa.set(v.original?.length ? 'original' : 'leido');
      this.vista.set(v);
    } catch (e) {
      this.falla.set((e as Error).message);
    }
  }
}
