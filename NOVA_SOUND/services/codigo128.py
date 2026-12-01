"""Código de barras Code128 (subconjunto B) como SVG, sin dependencias externas."""
from markupsafe import Markup, escape

# Anchos (barra, espacio, barra, espacio, barra, espacio) de los 107 símbolos, índice 0..106.
_PATRONES = (
    "212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 221312 231212 112232 122132 122231 113222 "
    "123122 123221 223211 221132 221231 213212 223112 312131 311222 321122 321221 312212 322112 322211 212123 212321 "
    "232121 111323 131123 131321 112313 132113 132311 211313 231113 231311 112133 112331 132131 113123 113321 133121 "
    "313121 211331 231131 213113 213311 213131 311123 311321 331121 312113 312311 332111 314111 221411 431111 111224 "
    "111422 121124 121421 141122 141221 112214 112412 122114 122411 142112 142211 241211 221114 413111 241112 134111 "
    "111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 214121 412121 111143 111341 131141 114113 "
    "114311 411113 411311 113141 114131 311141 411131 211412 211214 211232 2331112"
).split()
_START_B, _STOP = 104, 106


def _simbolos(texto):
    codigos = [_START_B]
    for ch in texto:
        v = ord(ch) - 32
        if not 0 <= v <= 94:
            raise ValueError(f"Carácter no válido para Code128-B: {ch!r}")
        codigos.append(v)
    suma = codigos[0] + sum(i * c for i, c in enumerate(codigos[1:], start=1))
    codigos.append(suma % 103)
    codigos.append(_STOP)
    return codigos


def codigo128_svg(texto, alto=44, modulo=2):
    """SVG con las barras de `texto` (ASCII imprimible). Escala al ancho del contenedor."""
    texto = "".join(c if 32 <= ord(c) <= 126 else "?" for c in str(texto or ""))
    barras, x = [], 10 * modulo                       # zona silenciosa de 10 módulos
    for cod in _simbolos(texto):
        for i, ancho in enumerate(_PATRONES[cod]):
            w = int(ancho) * modulo
            if i % 2 == 0:
                barras.append(f'<rect x="{x}" y="0" width="{w}" height="{alto}"/>')
            x += w
    total = x + 10 * modulo
    return Markup(
        f'<svg class="code128" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {alto}" '
        f'preserveAspectRatio="none" style="width:100%;height:{alto}px;display:block;background:#fff" '
        f'role="img" aria-label="Código de barras {escape(texto)}"><g fill="#000">{"".join(barras)}</g></svg>'
    )
