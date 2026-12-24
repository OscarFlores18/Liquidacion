import { Component, computed, inject, signal } from '@angular/core';
import { BuscarJurisdicciones } from './buscar-jurisdicciones';
import { CargaClientes } from './clientes-carga';
import { VACIA, Variables, conDetalle, resumen } from './variables';
import { Api } from './core/api';
import { CuitPipe, ImportePipe } from './core/formato';
import { Cliente, Cuenta, DatosCliente, JURISDICCIONES, JurisdiccionCliente, JurisdiccionHallada, Sistema, nombreJurisdiccion } from './core/modelos';
import { Avisos, CampoCuenta, CampoImporte } from './core/ui';

const NUEVO: DatosCliente = {
  nombre: '', cuit: '', categoria: 'ri', sirtac: false,
  jurisdicciones: [{ codigo: 901, coeficiente: 0, alicuota: 3 }, { codigo: 902, coeficiente: 0, alicuota: 1.5 }],
};

type Filtro = 'todos' | 'completos' | 'faltantes';

const sumar = (filas: JurisdiccionCliente[]) => Math.round(filas.reduce((s, j) => s + j.coeficiente, 0) * 1e6) / 1e6;

/** Suman 1, o son todas nuevas y todavía no hay coeficientes. */
const reparteBien = (filas: JurisdiccionCliente[]) => sumar(filas) === 1 || (filas.length > 0 && filas.every((j) => j.nueva));

/** Lo que le falta a un cliente para liquidar y para que entren los bots. */
function faltantes(c: Cliente): string[] {
  const hay = (codigo: number) => c.jurisdicciones.some((j) => j.codigo === codigo);
  const falta: string[] = [];
  if (!reparteBien(c.jurisdicciones)) falta.push('coeficientes');
  if (hay(901) && !c.claves.agip.cargada) falta.push('clave de AGIP');
  if (hay(902) && !c.claves.arba.cargada) falta.push('clave de ARBA');
  if (!c.claves.arca.cargada) falta.push('clave de ARCA');
  return falta;
}

/** Las dos letras del redondel: «M&M COMEX CONSULTING» es MC. */
const iniciales = (nombre: string) => nombre.split(/\s+/).filter((p) => p.length > 1).slice(0, 2).map((p) => p[0]).join('').toUpperCase();

/** Siempre el mismo color para el mismo cliente. */
const tono = (nombre: string) => [...nombre].reduce((s, l) => s + l.charCodeAt(0), 0) % 5;

const plano = (t: string) => t.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();

/** Datos fijos de cada cliente: coeficientes, alícuotas y las claves que usan los bots. */
@Component({
  selector: 'app-clientes',
  imports: [BuscarJurisdicciones, Variables, CampoCuenta, CampoImporte, CargaClientes, CuitPipe, ImportePipe],
  template: `
    <div class="ej-cab-fila">
      <div class="ej-cab-info">
        <h2 class="mf-titulo-pantalla">Clientes</h2>
      </div>
      <button type="button" class="mf-btn mf-btn-suave mf-btn-chico" [attr.aria-expanded]="cargando()" (click)="cargando.set(!cargando())">Cargar desde Excel o texto</button>
      <button type="button" class="mf-btn mf-btn-chico" (click)="elegir(null)">Nuevo cliente</button>
    </div>

    @if (cargando()) { <app-clientes-carga (cerrar)="terminarCarga($event)" /> }

    <div class="lq-clientes">
      <div class="lq-columna">
        <section class="mf-panel" aria-labelledby="t-lista">
          <h2 id="t-lista" class="sr-only">Listado</h2>
          @if (conBuscador()) {
            <input class="mf-input" type="search" placeholder="Buscar nombre o CUIT…" aria-label="Buscar cliente" [value]="busqueda()" (input)="busqueda.set($any($event.target).value)" />
            <div class="cl-filtros" role="group" aria-label="Filtrar clientes">
              @for (f of filtros(); track f.id) {
                <button type="button" class="cl-filtro" [attr.aria-pressed]="filtro() === f.id" (click)="filtro.set(f.id)">{{ f.texto }} <span>{{ f.cantidad }}</span></button>
              }
            </div>
          }
          <div class="cl-lista">
            @for (c of visibles(); track c.id) {
              <div class="cl-fila">
                <button type="button" class="cl-item" [class.cl-item-elegido]="c.id === elegidoId()" [attr.aria-pressed]="c.id === elegidoId()" (click)="elegir(c)">
                  <span [class]="'cl-avatar cl-tono-' + tono(c.nombre)" aria-hidden="true">{{ iniciales(c.nombre) }}</span>
                  <span class="cl-item-texto">
                    <strong>{{ c.nombre }}</strong>
                    <span class="mf-ayuda">{{ c.cuit | cuit }}</span>
                  </span>
                  @if (falta(c).length) { <span class="mf-badge mf-badge-aviso" [title]="'Falta: ' + falta(c).join(', ')">Falta{{ falta(c).length > 1 ? 'n ' + falta(c).length : ' 1' }}</span> }
                  @else { <span class="cl-completo" role="img" aria-label="Completo" title="Completo">✓</span> }
                </button>
                <button type="button" class="mf-icono-btn mf-icono-btn-peligro cl-borrar" title="Borrar" [attr.aria-label]="'Borrar ' + c.nombre" (click)="borrar(c)">
                  <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5" /></svg>
                </button>
              </div>
            } @empty {
              <p class="mf-vacio">{{ clientes().length ? 'Ningún cliente coincide.' : 'Todavía no hay clientes. Cargalos desde un Excel o de a uno.' }}</p>
            }
          </div>
        </section>

        <section class="mf-panel cl-xubio" aria-labelledby="t-xubio">
          <h2 id="t-xubio" class="sr-only">Xubio del estudio</h2>
          <app-cuenta nombre="Xubio del estudio" rotuloUsuario="Correo" [cargada]="xubio().cargada" [usuario]="xubio().usuario" (guardar)="guardarXubio($event)" />
        </section>
      </div>

      <div class="lq-columna">
        <form class="mf-panel mf-panel-acento" (submit)="$event.preventDefault(); guardar()">
          <header class="cl-portada">
            <span class="cl-avatar cl-avatar-grande" aria-hidden="true">{{ iniciales(datos().nombre) || '+' }}</span>
            <div class="cl-portada-texto">
              <h2>{{ datos().nombre || 'Cliente nuevo' }}</h2>
              <p>{{ datos().cuit ? (datos().cuit | cuit) : 'Completá los datos y guardá' }}</p>
            </div>
            @if (elegido(); as c) {
              <span class="cl-estado" [class.cl-estado-falta]="falta(c).length" [title]="falta(c).length ? 'Falta: ' + falta(c).join(', ') : ''">{{ falta(c).length ? 'Falta ' + falta(c).join(' y ') : '✓ Completo' }}</span>
            }
          </header>
          <div class="cl-datos">
            <label class="mf-campo">
              <span title="Tiene que ser igual que en Xubio">Nombre en Xubio</span>
              <input class="mf-input" type="text" maxlength="120" [value]="datos().nombre" (input)="cambiar({ nombre: $any($event.target).value })" />
            </label>
            <label class="mf-campo">
              <span>CUIT</span>
              <input class="mf-input" type="text" inputmode="numeric" placeholder="30-12345678-9" [value]="datos().cuit | cuit" (input)="cambiar({ cuit: $any($event.target).value.replace(noDigitos, '') })" />
            </label>
            <label class="mf-campo">
              <span>Categoría</span>
              <select #cat class="mf-select" [value]="datos().categoria ?? 'ri'" (change)="cambiar({ categoria: $any(cat.value) })">
                <option value="ri">Resp. Inscripto</option><option value="mono">Monotributista</option>
              </select>
            </label>
            <label class="mf-check cl-sirtac" title="Retenciones de tarjetas de crédito y débito: el Excel suma la hoja «Sirtac»">
              <input type="checkbox" [checked]="!!datos().sirtac" (change)="cambiar({ sirtac: $any($event.target).checked })" />
              <span>Tiene SIRTAC</span>
            </label>
          </div>

          <div class="cl-reparto-cab">
            <h3>Reparto por jurisdicción</h3>
            <span class="mf-badge" [class.mf-badge-ok]="reparte()" [class.mf-badge-aviso]="!reparte()">
              {{ suma() === 1 ? '✓ Los coeficientes suman 1' : reparte() ? 'Todas nuevas: sin coeficientes' : 'Suman ' + (suma() | importe: 6) + ': tienen que sumar 1' }}
            </span>
          </div>
          <div class="cl-reparto" aria-hidden="true">
            @for (j of datos().jurisdicciones; track j.codigo; let i = $index) {
              <span [class]="'cl-tono-' + (i % 5)" [style.width.%]="(j.coeficiente / mayor()) * 100">@if (j.coeficiente / mayor() > 0.14) { {{ nombre(j.codigo) }} {{ j.coeficiente * 100 | importe }} % }</span>
            }
          </div>
          <table class="mf-tabla lq-jurisdicciones cl-tabla">
            <thead><tr><th>Jurisdicción</th><th class="num">Coeficiente</th><th class="num">Alícuota %</th><th>Variable</th><th><span class="sr-only">Quitar</span></th></tr></thead>
            <tbody>
              @for (j of datos().jurisdicciones; track j.codigo; let i = $index) {
                <tr>
                  <td><span [class]="'cl-codigo cl-tono-' + (i % 5)">{{ j.codigo }}</span> <strong>{{ nombre(j.codigo) }}</strong>
                    @if (j.nueva || !j.coeficiente) { <label class="lq-nueva" title="Recién dada de alta: no tiene coeficiente hasta la declaración anual (abril). Tributa por lo vendido en esa provincia y el resto se reparte entre las demás.">
                      <input type="checkbox" [checked]="!!j.nueva" (change)="marcarNueva(i, $any($event.target).checked)" /> Nueva</label> }</td>
                  <td class="num">@if (j.nueva) { <span class="mf-tenue">Por sus ventas</span> } @else { <app-importe [etiqueta]="'Coeficiente de ' + nombre(j.codigo)" [decimales]="6" [valor]="j.coeficiente" (cambio)="cambiarFila(i, { coeficiente: $event })" /> }</td>
                  <td class="num"><app-importe [etiqueta]="'Alícuota de ' + nombre(j.codigo)" [decimales]="4" [valor]="j.alicuota" (cambio)="cambiarFila(i, { alicuota: $event })" /></td>
                  <td><label class="lq-nueva lq-variable" title="Marcalo si en esa provincia se le suma o se le resta un porcentaje al impuesto">
                    <input type="checkbox" [attr.aria-label]="nombre(j.codigo) + ' tiene variable'" [checked]="!!j.variables?.length" (change)="cambiarFila(i, { variables: $any($event.target).checked ? [vacia] : [] })" /> {{ resumen(j.variables) }}</label></td>
                  <td class="num"><button type="button" class="mf-icono-btn mf-icono-btn-peligro" (click)="quitarFila(i)" [attr.aria-label]="'Quitar ' + nombre(j.codigo)">✕</button></td>
                </tr>
                @if (conDetalle(j)) { <tr class="va-renglon"><td colspan="5"><app-variables [codigo]="j.codigo" [nombre]="nombre(j.codigo)" [variables]="j.variables" (cambio)="cambiarFila(i, { variables: $event })" /></td></tr> }
              } @empty {
                <tr><td colspan="5" class="mf-tenue">Agregá al menos una jurisdicción.</td></tr>
              }
            </tbody>
          </table>
          <div class="lq-pie-form">
            <select #otra class="mf-select mf-ajustable" aria-label="Agregar jurisdicción" (change)="agregar(otra)">
              <option value="">Agregar jurisdicción…</option>
              @for (j of disponibles(); track j[0]) { <option [value]="j[0]">{{ j[0] }} {{ j[1] }}</option> }
            </select>
            @for (c of elegidos(); track c.id) {
              <app-buscar-jurisdicciones [cliente]="c.id" [motivo]="c.claves.arca.cargada ? '' : 'Falta la clave de ARCA'" despues=" y guardá el cliente" (halladas)="sumarHalladas($event)" />
            }
            <span class="flex-1"></span>
            @if (elegidoId() && sinGuardar()) { <span class="cl-ojo">Cambios sin guardar</span> }
            <button type="submit" class="mf-btn mf-btn-chico" [disabled]="!datos().nombre.trim() || !datos().cuit || !sinGuardar()">Guardar</button>
          </div>
        </form>

        <!-- Con @for y el id, al cambiar de cliente no queda escrita la clave del anterior. -->
        @for (c of elegidos(); track c.id) {
          <section class="mf-panel" aria-labelledby="t-claves">
            <h2 id="t-claves" class="cl-titulo" title="Quedan guardadas en Windows; la página nunca las muestra">Claves para los bots</h2>
            <div class="cl-claves">
              @for (s of sistemasDe(c); track s[0]) {
                <app-cuenta [nombre]="s[1]" [cargada]="c.claves[s[0]].cargada" [usuario]="c.claves[s[0]].usuario" (guardar)="guardarClave(c, s[0], $event)" />
              }
            </div>
          </section>
        }
      </div>
    </div>
  `,
})
export class PantallaClientes {
  private readonly api = inject(Api);
  private readonly avisos = inject(Avisos);
  protected readonly sistemas: [Sistema, string][] = [['agip', 'AGIP'], ['arba', 'ARBA'], ['arca', 'ARCA']];
  /** AGIP es de CABA y ARBA de Buenos Aires: si el cliente no está ahí, no se piden. */
  protected sistemasDe(c: Cliente): [Sistema, string][] {
    const esta = (codigo: number) => c.jurisdicciones.some((j) => j.codigo === codigo);
    return this.sistemas.filter(([s]) => c.claves[s].cargada || s === 'arca' || esta(s === 'agip' ? 901 : 902));
  }
  protected readonly noDigitos = /\D/g;
  protected readonly nombre = nombreJurisdiccion;
  protected readonly falta = faltantes;
  protected readonly iniciales = iniciales;
  protected readonly tono = tono;
  protected readonly clientes = signal<Cliente[]>([]);
  protected readonly xubio = signal<Cuenta>({ usuario: '', cargada: false });
  protected readonly cargando = signal(false);
  protected readonly busqueda = signal('');
  protected readonly filtro = signal<Filtro>('todos');
  protected readonly elegidoId = signal<string | null>(null);
  protected readonly datos = signal<DatosCliente>(NUEVO);
  private readonly original = signal<DatosCliente>(NUEVO);
  protected readonly elegido = computed(() => this.clientes().find((c) => c.id === this.elegidoId()));
  protected readonly elegidos = computed(() => this.clientes().filter((c) => c.id === this.elegidoId()));
  protected readonly sinGuardar = computed(() => JSON.stringify(this.datos()) !== JSON.stringify(this.original()));
  protected readonly suma = computed(() => sumar(this.datos().jurisdicciones));
  protected readonly reparte = computed(() => reparteBien(this.datos().jurisdicciones));
  /** El ancho total de la barra: si los coeficientes pasan de 1, se achican para entrar. */
  protected readonly mayor = computed(() => Math.max(this.suma(), 1));
  protected readonly disponibles = computed(() => JURISDICCIONES.filter(([c]) => !this.datos().jurisdicciones.some((j) => j.codigo === c)));
  protected readonly filtros = computed<{ id: Filtro; texto: string; cantidad: number }[]>(() => {
    const todos = this.clientes().length;
    const completos = this.clientes().filter((c) => !faltantes(c).length).length;
    return [
      { id: 'todos', texto: 'Todos', cantidad: todos },
      { id: 'completos', texto: 'Completos', cantidad: completos },
      { id: 'faltantes', texto: 'Incompletos', cantidad: todos - completos },
    ];
  });
  /** Con pocos clientes se ven todos: no hace falta buscar ni filtrar. */
  protected readonly conBuscador = computed(() => this.clientes().length > 6);
  protected readonly visibles = computed(() => {
    if (!this.conBuscador()) return this.clientes();
    const buscado = plano(this.busqueda().trim());
    const digitos = /^[\d-]+$/.test(buscado) ? buscado.replace(/-/g, '') : '';
    return this.clientes().filter((c) =>
      (this.filtro() === 'todos' || (this.filtro() === 'completos') === !faltantes(c).length) &&
      (plano(c.nombre).includes(buscado) || (digitos !== '' && c.cuit.includes(digitos))));
  });

  constructor() {
    void this.hacer(async () => {
      await this.traer();
      this.abrir(this.clientes()[0] ?? null);
    });
  }

  protected async elegir(c: Cliente | null): Promise<void> {
    if (this.sinGuardar() && !(await this.avisos.confirmar('¿Descartar los cambios?', 'Hay cambios sin guardar en este cliente.', 'Descartar'))) return;
    this.abrir(c);
  }

  private abrir(c: Cliente | null): void {
    const datos: DatosCliente = c ? { nombre: c.nombre, cuit: c.cuit, categoria: c.categoria ?? 'ri', sirtac: !!c.sirtac, jurisdicciones: c.jurisdicciones } : NUEVO;
    this.elegidoId.set(c?.id ?? null);
    this.datos.set(datos);
    this.original.set(datos);
  }

  protected terminarCarga(id: string | null): void {
    this.cargando.set(false);
    if (!id) return;
    void this.hacer(async () => {
      const abierto = this.elegidoId();
      const pendiente = this.sinGuardar();
      await this.traer();
      // Lo que se estaba escribiendo a mano no se pierde.
      if (pendiente) return;
      this.abrir(this.clientes().find((c) => c.id === id) ?? this.clientes().find((c) => c.id === abierto) ?? null);
    });
  }

  protected cambiar(parte: Partial<DatosCliente>): void {
    this.datos.update((d) => ({ ...d, ...parte }));
  }

  protected cambiarFila(i: number, parte: Partial<JurisdiccionCliente>): void {
    this.cambiar({ jurisdicciones: this.datos().jurisdicciones.map((j, n) => (n === i ? { ...j, ...parte } : j)) });
  }

  protected readonly vacia = VACIA;
  protected readonly conDetalle = conDetalle;
  protected readonly resumen = resumen;

  protected marcarNueva(i: number, nueva: boolean): void {
    this.cambiarFila(i, nueva ? { nueva, coeficiente: 0 } : { nueva, alta: null });
  }

  protected quitarFila(i: number): void {
    this.cambiar({ jurisdicciones: this.datos().jurisdicciones.filter((_, n) => n !== i) });
  }

  protected agregar(campo: HTMLSelectElement): void {
    const codigo = Number(campo.value);
    campo.value = '';
    if (!codigo) return;
    // Si las demás ya se reparten todo, la que se agrega es una que recién se abre.
    const filas = [...this.datos().jurisdicciones, { codigo, coeficiente: 0, alicuota: 0, nueva: this.suma() === 1 }];
    this.cambiar({ jurisdicciones: filas.sort((a, b) => a.codigo - b.codigo) });
  }

  /** Lo que encontró el bot en el padrón queda en la ficha, para completar la alícuota y guardar. */
  protected sumarHalladas(halladas: JurisdiccionHallada[]): void {
    const filas = this.datos().jurisdicciones;
    const faltan = halladas.filter((h) => !filas.some((j) => j.codigo === h.codigo))
      .map((h) => ({ codigo: h.codigo, coeficiente: 0, alicuota: 0, nueva: true, alta: h.alta.slice(0, 7) }));
    this.cambiar({ jurisdicciones: [...filas, ...faltan].sort((a, b) => a.codigo - b.codigo) });
  }

  protected guardar(): Promise<void> {
    return this.hacer(async () => {
      const c = await this.api.guardarCliente(this.datos(), this.elegidoId() ?? undefined);
      await this.traer();
      this.abrir(c);
      this.avisos.listo('Cliente guardado');
    });
  }

  protected async borrar(c: Cliente): Promise<void> {
    if (!(await this.avisos.confirmar('¿Borrar el cliente?', `Se borran los datos y las claves de ${c.nombre}. No se puede deshacer.`, 'Borrar'))) return;
    await this.hacer(async () => {
      await this.api.borrarCliente(c.id);
      await this.traer();
      // Si se borró otro, el que está abierto queda como estaba, con lo que se le estaba cambiando.
      if (c.id === this.elegidoId()) this.abrir(this.clientes()[0] ?? null);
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
