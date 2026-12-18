"""Genera assets/icono.ico, assets/icono.png y el favicon de la página: una calculadora con un «%».

    python assets/generar_icono.py

Necesita Pillow (pip install pillow); solo para regenerar el ícono, no para correr la app.
"""
from pathlib import Path

from PIL import Image, ImageDraw

RAIZ = Path(__file__).resolve().parents[1]
S = 1024
VERDE_CLARO, VERDE_OSCURO = (16, 185, 129), (6, 78, 59)
BLANCO, PANTALLA, TECLA, NARANJA = (255, 255, 255), (6, 78, 59), (167, 215, 197), (245, 158, 11)

# Todo lo que se dibuja, una sola vez para el .ico y para el .svg: (x0, y0, x1, y1, radio, color).
CUERPO = (232, 132, 792, 892, 84, BLANCO)
VISOR = (306, 206, 718, 452, 40, PANTALLA)
TECLAS = [(306 + c * 144, 516 + f * 108, 306 + c * 144 + 124, 516 + f * 108 + 84, 26, NARANJA if c == 2 else TECLA) for f in range(3) for c in range(3)]
# El «%» del visor: la barra y los dos círculos.
BARRA = (572, 262, 452, 396, 40)
CIRCULOS = [(444, 280), (580, 378)]
RADIO, TRAZO = 40, 26


def imagen() -> Image.Image:
    fondo = Image.new("RGB", (S, S))
    px = fondo.load()
    for y in range(S):
        for x in range(S):
            t = (x + y) / (2 * S)
            px[x, y] = tuple(round(a + (b - a) * t) for a, b in zip(VERDE_CLARO, VERDE_OSCURO))
    mascara = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mascara).rounded_rectangle((0, 0, S - 1, S - 1), radius=220, fill=255)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(fondo, (0, 0), mascara)
    d = ImageDraw.Draw(img)
    for x0, y0, x1, y1, r, color in (CUERPO, VISOR, *TECLAS):
        d.rounded_rectangle((x0, y0, x1, y1), radius=r, fill=color)
    xa, ya, xb, yb, ancho = BARRA
    d.line((xa, ya, xb, yb), fill=BLANCO, width=ancho)
    for x, y in CIRCULOS:
        d.ellipse((x - RADIO, y - RADIO, x + RADIO, y + RADIO), outline=BLANCO, width=TRAZO)
    return img


def svg() -> str:
    def color(c): return "#%02x%02x%02x" % c
    xa, ya, xb, yb, ancho = BARRA
    return "".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {S} {S}"><defs><linearGradient id="f" x1="0" y1="0" x2="1" y2="1">',
        f'<stop stop-color="{color(VERDE_CLARO)}"/><stop offset="1" stop-color="{color(VERDE_OSCURO)}"/></linearGradient></defs>',
        f'<rect width="{S}" height="{S}" rx="220" fill="url(#f)"/>',
        *(f'<rect x="{a}" y="{b}" width="{c - a}" height="{d - b}" rx="{r}" fill="{color(k)}"/>' for a, b, c, d, r, k in (CUERPO, VISOR, *TECLAS)),
        f'<path d="M{xa} {ya}L{xb} {yb}" stroke="#fff" stroke-width="{ancho}"/>',
        *(f'<circle cx="{x}" cy="{y}" r="{RADIO - TRAZO // 2}" fill="none" stroke="#fff" stroke-width="{TRAZO}"/>' for x, y in CIRCULOS),
        "</svg>\n"])


if __name__ == "__main__":
    img = imagen()
    img.save(RAIZ / "assets/icono.png")
    img.save(RAIZ / "assets/icono.ico", sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
    (RAIZ / "frontend/public/favicon.svg").write_text(svg(), encoding="utf-8", newline="\n")
    print("ok")
