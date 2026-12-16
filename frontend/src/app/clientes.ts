import { Component, computed, inject, signal } from '@angular/core';
import { Api } from './core/api';
import { CuitPipe, ImportePipe } from './core/formato';
import { Cliente, Cuenta, DatosCliente, JURISDICCIONES, JurisdiccionCliente, Sistema } from './core/modelos';
import { Avisos, CampoCuenta, CampoImporte } from './core/ui';

const NUEVO: DatosCliente = {
  nombre: '', cuit: '',
  jurisdicciones: [{ codigo: 901, coeficiente: 0, alicuota: 3 }, { codigo: 902, coeficiente: 0, alicuota: 1.5 }],
};

/** Datos fijos de cada cliente: coeficientes, alícuotas y las claves que usan los bots. */
@Component({
  selector: 'app-clientes',
  imports: [CampoCuenta, CampoImporte, CuitPipe, ImportePipe],
  template: `
    <div class="ej-cab-fila">
      <div class="ej-cab-info">
        <h2 class="mf-titulo-pantalla">Clientes</h2>
        <p class="mf-sub">Los coeficientes y alícuotas se copian a cada liquidación nueva.</p>
      </div>
      <button type="button" class="mf-btn mf-btn-suave mf-btn-chico" (click)="config.click()"
        title="El config.json de la app de escritorio: trae clientes, coeficientes y claves">Importar config.json</button>
      <input #config type="file" accept=".json" hidden (change)="importar(config)" />
      <button type="button" class="mf-btn mf-btn-chico" (click)="elegir(null)">Nuevo cliente</button>
    </div>

    <div class="lq-clientes">
      <section class="mf-panel" aria-label="Lista de clientes">
        @for (c of clientes(); track c.id) {
          <button type="button" class="mf-item" [class.mf-item-elegido]="c.id === elegidoId()" [attr.aria-pressed]="c.id === elegidoId()" (click)="elegir(c)">
            <span class="lq-item-texto"><strong>{{ c.nombre }}</strong><span class="mf-ayuda">{{ c.cuit | cuit }}</span></span>
          </button>
        } @empty {
          <p class="mf-vacio">Todavía no hay clientes.</p>
        }
      </section>

      <div class="lq-columna">
        <form class="mf-panel mf-panel-acento" (submit)="$event.preventDefault(); guardar()">
          <div class="mf-panel-titulo"><h2>{{ elegidoId() ? 'Datos del cliente' : 'Cliente nuevo' }}</h2></div>
          <div class="lq-dos">
            <label class="mf-campo">
              <span>Nombre (igual que en Xubio)</span>
              <input class="mf-input" type="text" [value]="datos().nombre" (input)="cambiar({ nombre: $any($event.target).value })" />
            </label>
            <label class="mf-campo">
              <span>CUIT</span>
              <input class="mf-input" type="text" inputmode="numeric" placeholder="30-12345678-9" [value]="datos().cuit | cuit" (change)="cambiar({ cuit: $any($event.target).value.trim() })" />
            </label>
            <label class="mf-campo">
              <span>Categoría</span>
              <select #cat class="mf-select" [value]="datos().categoria ?? 'ri'" (change)="cambiar({ categoria: $any(cat.value) })">
                <option value="ri">Resp. Inscripto</option><option value="mono">Monotributista</option>
              </select>
            </label>
          </div>

          <h3>Jurisdicciones</h3>
          <table class="mf-tabla lq-jurisdicciones">
            <thead><tr><th>Jurisdicción</th><th class="num">Coeficiente</th><th class="num">Alícuota %</th><th><span class="sr-only">Quitar</span></th></tr></thead>
            <tbody>
              @for (j of datos().jurisdicciones; track j.codigo; let i = $index) {
                <tr>
                  <td>{{ j.codigo }} {{ nombre(j.codigo) }}</td>
                  <td class="num"><app-importe [etiqueta]="'Coeficiente de ' + nombre(j.codigo)" [decimales]="4" [valor]="j.coeficiente" (cambio)="cambiarFila(i, { coeficiente: $event })" /></td>
                  <td class="num"><app-importe [etiqueta]="'Alícuota de ' + nombre(j.codigo)" [decimales]="4" [valor]="j.alicuota" (cambio)="cambiarFila(i, { alicuota: $event })" /></td>
                  <td class="num"><button type="button" class="mf-icono-btn mf-icono-btn-peligro" (click)="quitarFila(i)" [attr.aria-label]="'Quitar ' + nombre(j.codigo)">✕</button></td>
                </tr>
              }
            </tbody>
            <tfoot><tr><td>Suma</td><td class="num" [class.lq-mal]="suma() !== 1"><strong>{{ suma() | importe: 4 }}</strong></td><td colspan="2"></td></tr></tfoot>
          </table>
          <div class="lq-pie-form">
            <select #otra class="mf-select mf-ajustable" aria-label="Agregar jurisdicción" (change)="agregar(otra)">
              <option value="">Agregar jurisdicción…</option>
              @for (j of disponibles(); track j[0]) { <option [value]="j[0]">{{ j[0] }} {{ j[1] }}</option> }
            </select>
            <span class="flex-1"></span>
            @if (elegidoId()) { <button type="button" class="mf-btn mf-btn-peligro mf-btn-chico" (click)="borrar()">Borrar cliente</button> }
            <button type="submit" class="mf-btn mf-btn-chico" [disabled]="!datos().nombre.trim() || !datos().cuit">Guardar</button>
          </div>
        </form>

        @if (elegido(); as c) {
          <section class="mf-panel" aria-labelledby="t-claves">
            <div class="mf-panel-titulo"><h2 id="t-claves">Claves de {{ c.nombre }}</h2></div>
            <p class="mf-ayuda mb-3">Las usan los bots. Quedan en el Administrador de credenciales de Windows y la página nunca las muestra.</p>
            @for (s of sistemas; track s[0]) {
              <app-cuenta [nombre]="s[1]" [cargada]="c.claves[s[0]].cargada" [usuario]="c.claves[s[0]].usuario" (guardar)="guardarClave(c, s[0], $event)" />
            }
          </section>
        }

        <section class="mf-panel" aria-labelledby="t-xubio">
          <div class="mf-panel-titulo"><h2 id="t-xubio">Xubio del estudio</h2><span class="mf-sub">La misma para todos los clientes</span></div>
          <app-cuenta nombre="Xubio" rotuloUsuario="Correo" [cargada]="xubio().cargada" [usuario]="xubio().usuario" (guardar)="guardarXubio($event)" />
        </section>
      </div>
    </div>
  `,
})
export class PantallaClientes {
  private readonly api = inject(Api);
  private readonly avisos = inject(Avisos);
  protected readonly sistemas: [Sistema, string][] = [['agip', 'AGIP'], ['arba', 'ARBA'], ['arca', 'ARCA']];
  protected readonly clientes = signal<Cliente[]>([]);
  protected readonly xubio = signal<Cuenta>({ usuario: '', cargada: false });
  protected readonly elegidoId = signal<string | null>(null);
  protected readonly datos = signal<DatosCliente>(NUEVO);
  protected readonly elegido = computed(() => this.clientes().find((c) => c.id === this.elegidoId()));
  protected readonly suma = computed(() => Math.round(this.datos().jurisdicciones.reduce((s, j) => s + j.coeficiente, 0) * 1e6) / 1e6);
  protected readonly disponibles = computed(() => JURISDICCIONES.filter(([c]) => !this.datos().jurisdicciones.some((j) => j.codigo === c)));

  constructor() {
    void this.hacer(async () => {
      await this.traer();
      this.elegir(this.clientes()[0] ?? null);
    });
  }

  protected nombre(codigo: number): string {
    return JURISDICCIONES.find(([c]) => c === codigo)?.[1] ?? '';
  }

  protected elegir(c: Cliente | null): void {
    this.elegidoId.set(c?.id ?? null);
    this.datos.set(c ? { nombre: c.nombre, cuit: c.cuit, categoria: c.categoria, jurisdicciones: c.jurisdicciones } : NUEVO);
  }

  protected cambiar(parte: Partial<DatosCliente>): void {
    this.datos.update((d) => ({ ...d, ...parte }));
  }

  protected cambiarFila(i: number, parte: Partial<JurisdiccionCliente>): void {
    this.cambiar({ jurisdicciones: this.datos().jurisdicciones.map((j, n) => (n === i ? { ...j, ...parte } : j)) });
  }

  protected quitarFila(i: number): void {
    this.cambiar({ jurisdicciones: this.datos().jurisdicciones.filter((_, n) => n !== i) });
  }

  protected agregar(campo: HTMLSelectElement): void {
    const codigo = Number(campo.value);
    campo.value = '';
    if (!codigo) return;
    const filas = [...this.datos().jurisdicciones, { codigo, coeficiente: 0, alicuota: 0 }];
    this.cambiar({ jurisdicciones: filas.sort((a, b) => a.codigo - b.codigo) });
  }

  protected guardar(): Promise<void> {
    return this.hacer(async () => {
      const c = await this.api.guardarCliente(this.datos(), this.elegidoId() ?? undefined);
      await this.traer();
      this.elegir(c);
      this.avisos.listo('Cliente guardado');
    });
  }

  protected async borrar(): Promise<void> {
    const c = this.elegido();
    if (!c || !(await this.avisos.confirmar('¿Borrar el cliente?', `Se borran los datos y las claves de ${c.nombre}. No se puede deshacer.`, 'Borrar'))) return;
    await this.hacer(async () => {
      await this.api.borrarCliente(c.id);
      await this.traer();
      this.elegir(this.clientes()[0] ?? null);
    });
  }

  protected guardarClave(c: Cliente, sistema: Sistema, cuenta: { usuario: string; clave: string }): Promise<void> {
    return this.hacer(async () => {
      await this.api.guardarClave(c.id, sistema, cuenta.usuario, cuenta.clave);
      await this.traer();
      this.avisos.listo('Clave guardada');
    });
  }

  protected guardarXubio(cuenta: { usuario: string; clave: string }): Promise<void> {
    return this.hacer(async () => {
      await this.api.guardarXubio(cuenta.usuario, cuenta.clave);
      await this.traer();
      this.avisos.listo('Clave de Xubio guardada');
    });
  }

  protected importar(campo: HTMLInputElement): Promise<void> {
    const archivo = campo.files?.[0];
    campo.value = '';
    return this.hacer(async () => {
      if (!archivo) return;
      const r = await this.api.importarClientes(archivo);
      await this.traer();
      this.elegir(this.clientes()[0] ?? null);
      this.avisos.listo(`${r.nuevos} cliente(s) nuevo(s) de ${r.total}. Se guardaron sus claves.`);
      if (r.omitidos.length) this.avisos.error(`Sin CUIT válido, no se cargaron: ${r.omitidos.join(', ')}`);
    });
  }

  private async traer(): Promise<void> {
    const { clientes, xubio } = await this.api.clientes();
    this.clientes.set(clientes);
    this.xubio.set(xubio);
  }

  private async hacer(tarea: () => Promise<void>): Promise<void> {
    try {
      await tarea();
    } catch (e) {
      this.avisos.error(e);
    }
  }
}
