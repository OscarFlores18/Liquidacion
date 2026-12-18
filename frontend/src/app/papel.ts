import { Component, computed, effect, inject, input, signal } from '@angular/core';
import { Api } from './core/api';
import { HojaPapel, Liquidacion } from './core/modelos';
import { Planilla } from './core/planilla';

/** Los papeles en pantalla: las hojas del FO 04-03 y las tres del borrador, como salen en el Excel. */
@Component({
  selector: 'app-papel',
  imports: [Planilla],
  template: `
      @if (falla()) {
        <div class="mf-aviso mf-aviso-error" role="alert">{{ falla() }}</div>
      }
      @if (actual(); as h) {
        <app-planilla [hoja]="h" />
        <div class="pl-solapas" role="group" aria-label="Hojas">
          @for (x of hojas(); track x.nombre; let i = $index) {
            @if (i === 0) { <span class="pl-grupo">FO 04-03</span> }
            @if (i === delFo()) { <span class="pl-grupo">Borrador</span> }
            <button type="button" class="pl-solapa" [attr.aria-pressed]="x.nombre === h.nombre" (click)="elegida.set(x.nombre)">{{ x.nombre }}</button>
          }
        </div>
      } @else if (!falla()) {
        <p class="mf-vacio">Armando el papel…</p>
      }
  `,
})
export class Papel {
  readonly liq = input.required<Liquidacion>();

  private readonly api = inject(Api);
  protected readonly hojas = signal<HojaPapel[]>([]);
  protected readonly delFo = signal(0);
  protected readonly elegida = signal('');
  protected readonly falla = signal('');
  protected readonly actual = computed(() => this.hojas().find((h) => h.nombre === this.elegida()) ?? this.hojas().find((h) => h.nombre.startsWith('Liq')));
  private pedido = 0;

  constructor() {
    effect(() => void this.traer(this.liq().id));
  }

  private async traer(id: string): Promise<void> {
    const este = ++this.pedido;
    try {
      const [fo, borrador] = await Promise.all([this.api.hojaLiq(id), this.api.borrador(id)]);
      if (este !== this.pedido) return;
      this.delFo.set(fo.length);
      this.hojas.set([...fo, ...borrador]);
      this.falla.set('');
    } catch (e) {
      if (este === this.pedido) this.falla.set((e as Error).message);
    }
  }
}
