import { Component, DestroyRef, inject, input, output, signal } from '@angular/core';
import { Api } from './core/api';
import { FechaPipe } from './core/formato';
import { BotPadron, JurisdiccionHallada } from './core/modelos';
import { Avisos } from './core/ui';

/** El botón que manda al bot a mirar en el padrón si el cliente tiene jurisdicciones sin cargar. */
@Component({
  selector: 'app-buscar-jurisdicciones',
  imports: [FechaPipe],
  template: `
    <div class="bj">
      @if (bot()?.activa) {
        <span class="bj-estado" role="status"><span class="ej-spinner" aria-hidden="true"></span> {{ bot()!.paso }}…</span>
        <button type="button" class="mf-btn-link" (click)="frenar()">Frenar</button>
      } @else {
        <button type="button" class="mf-btn mf-btn-suave mf-btn-chico" [disabled]="!!motivo()" (click)="buscar()"
          title="El bot entra con la clave de ARCA y mira en el padrón de SIFERE dónde está dado de alta el cliente. Solo consulta">Buscar jurisdicciones nuevas</button>
        @if (motivo()) { <span class="mf-ayuda">{{ motivo() }}</span> }
      }
      @if (bot(); as b) { @if (!b.activa) {
        <div class="bj-resultado" role="status">
          @if (b.situacion === 'error') {
            <p class="lq-mal">{{ b.detalle }} @if (b.foto) { <button type="button" class="mf-btn-link" (click)="ver()">Ver dónde frenó</button> }</p>
          } @else {
            @for (j of b.nuevas; track j.codigo) { <p class="bj-nueva">✓ Se agregó <strong>{{ j.nombre }}</strong>, alta {{ j.alta | fecha }}. Cargale la alícuota{{ despues() }}.</p> }
            @if (!b.nuevas.length) { <p>No hay jurisdicciones nuevas en el padrón.</p> }
            @for (j of b.otras; track j.codigo) { <p class="cl-ojo">{{ j.nombre }} figura desde el {{ j.alta | fecha }} y no está cargada: agregala con su coeficiente.</p> }
          }
        </div>
      } }
    </div>
  `,
})
export class BuscarJurisdicciones {
  readonly cliente = input.required<string>();
  readonly periodo = input<string>();
  /** Por qué no se puede buscar todavía. */
  readonly motivo = input('');
  /** Qué más hay que hacer después de la alícuota. */
  readonly despues = input('');
  readonly halladas = output<JurisdiccionHallada[]>();
  private readonly api = inject(Api);
  private readonly avisos = inject(Avisos);
  protected readonly bot = signal<BotPadron | null>(null);
  private reloj: ReturnType<typeof setTimeout> | undefined;

  constructor() {
    inject(DestroyRef).onDestroy(() => clearTimeout(this.reloj));
  }

  protected async buscar(): Promise<void> {
    try {
      this.bot.set(await this.api.buscarJurisdicciones(this.cliente(), this.periodo()));
      this.seguir();
    } catch (e) {
      this.avisos.error(e);
    }
  }

  protected async frenar(): Promise<void> {
    try {
      await this.api.cancelarPadron();
    } catch (e) {
      this.avisos.error(e);
    }
  }

  protected async ver(): Promise<void> {
    try {
      window.open(URL.createObjectURL(await this.api.fotoPadron()), '_blank');
    } catch (e) {
      this.avisos.error(e);
    }
  }

  private seguir(): void {
    this.reloj = setTimeout(async () => {
      try {
        const b = await this.api.padron();
        this.bot.set(b);
        if (b.activa) return this.seguir();
        if (b.nuevas.length) this.halladas.emit(b.nuevas);
      } catch (e) {
        this.bot.set(null);
        this.avisos.error(e);
      }
    }, 1200);
  }
}
