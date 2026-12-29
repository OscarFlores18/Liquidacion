import { Component, DestroyRef, ElementRef, afterNextRender, booleanAttribute, computed, inject, input, linkedSignal, signal, viewChild } from '@angular/core';
import { escribirNumero } from './formato';
import { CeldaPapel, HojaPapel } from './modelos';

/** Una hoja del papel de trabajo, como se ve en Excel. Al tocar un número muestra de dónde sale. */
@Component({
  selector: 'app-planilla',
  template: `
    @if (!simple()) {
    <div class="pl-formula" aria-live="polite">
      @if (elegida(); as c) {
        <span class="pl-ref">{{ c.ref }}</span>
        <span>{{ c.formula ?? (mostrar(c) || 'Vacía') }}</span>
      } @else {
        <span class="mf-tenue">Tocá una celda para ver su fórmula</span>
      }
      <button type="button" class="mf-btn-link pl-zoom" [attr.aria-pressed]="!!lugar()" (click)="lugar.set(lugar() ? 0 : marco.clientWidth)">{{ lugar() ? 'Tamaño normal' : 'Ver la hoja entera' }}</button>
    </div>
    }
    <div #marco class="pl-marco" tabindex="0" role="region" [attr.aria-label]="'Hoja ' + hoja().nombre">
      <div class="pl-papel" [style.zoom]="escala()">
      <table class="pl-hoja" [style.width.px]="ancho()">
        <colgroup>@for (a of hoja().anchos; track $index) { <col [style.width.px]="a * 7.2" /> }</colgroup>
        <tbody>
          @for (f of hoja().filas; track $index) {
            <tr>
              @for (c of f; track $index) {
                <td [attr.colspan]="c.c ?? 1" [attr.rowspan]="c.r ?? 1" class="pl-{{ c.e ?? 'libre' }}" [class.pl-num]="!!c.f && c.f !== 'fecha' && c.f !== 'mes'"
                  [attr.data-ref]="c.ref" [attr.data-b]="c.b" [class.pl-distinta]="!!c.ref && distintas().has(c.ref)"
                  [class.pl-elegida]="!!c.ref && ref() === c.ref" (click)="ref.set(c.ref ?? '')">@if (c.img) { <img class="pl-imagen" [src]="c.img" [style.width.px]="c.iw" alt="Pantalla de SIFERE: retenciones y coeficientes de SIRCREB" /> } @else { {{ mostrar(c) }} }</td>
              }
            </tr>
          }
        </tbody>
      </table>
      @if (logo()) { <img class="pl-logo" src="logo.jpeg" alt="" /> }
      </div>
    </div>
  `,
})
export class Planilla {
  readonly hoja = input.required<HojaPapel>();
  /** Sin la barra de la fórmula, para ponerla al lado de otra. */
  readonly simple = input(false, { transform: booleanAttribute });
  /** El logo arriba a la izquierda, como en el FO 04-03. */
  readonly logo = input(true);
  /** Recuadros que no coinciden con la otra hoja. */
  readonly distintas = input<ReadonlySet<string>>(new Set<string>());
  /** Se guarda la posición y no la celda: la hoja se vuelve a pedir con cada cambio. */
  protected readonly ref = linkedSignal<string, string>({ source: () => this.hoja().nombre, computation: (hoja, antes) => (antes?.source === hoja ? antes.value : '') });
  protected readonly elegida = computed(() => (this.ref() ? this.hoja().filas.flat().find((c) => c.ref === this.ref()) : undefined));
  protected readonly ancho = computed(() => this.hoja().anchos.reduce((s, a) => s + a * 7.2, 0));

  /** Que la hoja entre entera a lo ancho desde el principio, siguiendo el tamaño de la pantalla. */
  readonly ajustar = input(false, { transform: booleanAttribute });

  /** Ancho disponible cuando se pide la hoja entera; 0 es el tamaño normal. */
  protected readonly lugar = signal(0);
  private readonly marco = viewChild<ElementRef<HTMLElement>>('marco');

  constructor() {
    const destruir = inject(DestroyRef);
    afterNextRender(() => {
      const marco = this.marco()?.nativeElement;
      if (!marco || !this.ajustar()) return;
      const medir = new ResizeObserver(() => this.lugar.set(marco.clientWidth));
      medir.observe(marco);
      destruir.onDestroy(() => medir.disconnect());
    });
  }
  protected readonly escala = computed(() => (this.lugar() ? Math.min(1, (this.lugar() - 24) / this.ancho()) : 1));

  protected mostrar(c: CeldaPapel): string {
    const v = c.v;
    if (v === null || v === undefined) return '';
    if (typeof v === 'string' && c.f === 'mes') return new Date(v + 'T00:00').toLocaleDateString('es-AR', { month: 'short', year: '2-digit' }).replace(' ', '-');
    if (typeof v === 'string') return c.f === 'fecha' ? v.split('-').reverse().join('/') : v;
    switch (c.f) {
      case 'importe':
      case 'pbase':
      case 'pcont':
        return v === 0 ? '-' : escribirNumero(v);
      case 'pcoef':
        return v === 0 ? '-' : v.toLocaleString('es-AR', { minimumFractionDigits: 4, maximumFractionDigits: 4 });
      case 'palic':
        return v === 0 ? '-' : v.toLocaleString('es-AR', { minimumFractionDigits: 3, maximumFractionDigits: 3 });
      case 'pcant':
        return v === 0 ? '-' : Math.round(v).toLocaleString('es-AR');
      case 'coef':
        return v.toLocaleString('es-AR', { minimumFractionDigits: 4, maximumFractionDigits: 4 });
      case 'grande':
        return '$ ' + escribirNumero(v);
      case 'pesos':
        return v === 0 ? '$ -' : '$ ' + escribirNumero(v);
      case 'alic':
        return v.toLocaleString('es-AR', { minimumFractionDigits: 3, maximumFractionDigits: 3 });
      case 'pct':
        return escribirNumero(v * 100) + '%';
      case 'gral':
        return v.toLocaleString('es-AR', { maximumFractionDigits: 6 });
      case 'cant':
        return String(v);
      default:
        return escribirNumero(v);
    }
  }
}
