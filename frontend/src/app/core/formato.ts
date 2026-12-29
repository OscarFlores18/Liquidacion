import { Pipe, PipeTransform } from '@angular/core';

const formatos = new Map<number, Intl.NumberFormat>();

/** 1234.5 → «1.234,50». */
export function escribirNumero(valor: number, decimales = 2): string {
  let f = formatos.get(decimales);
  if (!f) {
    f = new Intl.NumberFormat('es-AR', { minimumFractionDigits: 2, maximumFractionDigits: Math.max(decimales, 2), useGrouping: true });
    formatos.set(decimales, f);
  }
  // «-0,00» confunde: un cero es un cero.
  return f.format(Math.abs(valor) < 10 ** -Math.max(decimales, 2) / 2 ? 0 : valor);
}

/** «1.234,50», «1234.5» o «1234,5» → 1234.5. null si no es un número. */
export function leerNumero(texto: string, decimales = 2): number | null {
  let t = texto.replace(/[\s$%]/g, '');
  if (!t) return 0;
  if (!/^-?[\d.,]+$/.test(t)) return null;
  if (t.includes(',')) t = t.replace(/\./g, '').replace(',', '.');
  // Un solo punto con tres cifras después es de miles en un importe, pero decimal en un coeficiente.
  else if ((t.match(/\./g) ?? []).length > 1 || (decimales <= 2 && /\.\d{3}$/.test(t))) t = t.replace(/\./g, '');
  const n = Number(t);
  return Number.isFinite(n) ? n : null;
}

@Pipe({ name: 'importe' })
export class ImportePipe implements PipeTransform {
  transform(valor: number, decimales = 2): string {
    return escribirNumero(valor, decimales);
  }
}

/** «2026-10» → «octubre de 2026». */
@Pipe({ name: 'periodo' })
export class PeriodoPipe implements PipeTransform {
  transform(valor: string): string {
    const [anio, mes] = valor.split('-').map(Number);
    return new Date(anio, mes - 1, 1).toLocaleDateString('es-AR', { month: 'long', year: 'numeric' });
  }
}

/** «2026-10» → «oct». */
@Pipe({ name: 'mesCorto' })
export class MesCortoPipe implements PipeTransform {
  transform(valor: string): string {
    return new Date(2000, Number(valor.slice(5)) - 1, 1).toLocaleDateString('es-AR', { month: 'short' }).replace('.', '');
  }
}

@Pipe({ name: 'cuit' })
export class CuitPipe implements PipeTransform {
  transform(valor: string): string {
    return valor.length === 11 ? `${valor.slice(0, 2)}-${valor.slice(2, 10)}-${valor.slice(10)}` : valor;
  }
}

/** «2026-10-31» → «31/10/2026». */
@Pipe({ name: 'fecha' })
export class FechaPipe implements PipeTransform {
  transform(valor: string | null): string {
    return valor ? valor.slice(0, 10).split('-').reverse().join('/') : '';
  }
}

/** «2026-10», tantos meses para atrás; con 0, el que está en curso. */
export function mesAnterior(cuantos: number): string {
  const hoy = new Date();
  const d = new Date(hoy.getFullYear(), hoy.getMonth() - cuantos, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

/** «Noviembre»; con el año solo si no es el de hoy. */
export function nombreMes(m: string): string {
  const [mes, anio] = new PeriodoPipe().transform(m).split(' de ');
  return mes.charAt(0).toUpperCase() + mes.slice(1) + (anio === mesAnterior(0).slice(0, 4) ? '' : ` ${anio}`);
}

/** Sin acentos ni mayúsculas, para buscar. */
export const simple = (t: string) => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
