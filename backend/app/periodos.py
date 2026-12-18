"""Cuentas con meses escritos como AAAA-MM."""


def mes_anterior(periodo: str) -> str:
    anio, mes = map(int, periodo.split("-"))
    return f"{anio - 1}-12" if mes == 1 else f"{anio}-{mes - 1:02d}"
