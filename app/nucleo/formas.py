"""Formas convexas, modelo direto (sombra de cada raio), ajuste e descritores.

Modelo direto: cada sub-raio e uma reta; ela cruza uma forma convexa quando os
pontos da forma ficam dos dois lados da reta. A "penetracao" p (mm) e quanto
a reta entra na forma (negativa se passa ao lado). A fracao bloqueada do
sub-raio e clip(0,5 + p/suavidade, 0, 1), continua para o otimizador.
T do raio = media dos sub-raios de prod(1 - opacidade * bloqueio) entre as formas.

Limitacao fisica: so a sombra e medida, entao concavidades nao aparecem.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage
from scipy.optimize import least_squares

from .anel import Anel


# ---------------------------------------------------------------- formas
class Forma:
    nome = "forma"
    opacidade = 1.0
    # Fracao da luz vermelha, verde e azul que atravessa o material (ex.: celofane
    # vermelho ~ (0,85; 0,10; 0,05)). None = mesma opacidade para todas as cores.
    # Usado so pelo simulador, na comparacao de cores.
    transmissao_rgb: tuple[float, float, float] | None = None

    def extremos(self, P: np.ndarray, n: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Menor e maior distancia com sinal (ao longo de n) dos pontos da forma a reta por P."""
        raise NotImplementedError

    def contorno(self, m: int = 128) -> np.ndarray:
        raise NotImplementedError

    def area(self) -> float:
        c = self.contorno(256)
        x, y = c[:, 0], c[:, 1]
        return float(0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))

    def centro(self) -> tuple[float, float]:
        return float(self.cx), float(self.cy)


class Circulo(Forma):
    nome = "circulo"

    def __init__(self, cx, cy, r, opacidade=1.0):
        self.cx, self.cy, self.r, self.opacidade = cx, cy, r, opacidade

    def extremos(self, P, n):
        c = n[..., 0] * (self.cx - P[..., 0]) + n[..., 1] * (self.cy - P[..., 1])
        return c - self.r, c + self.r

    def contorno(self, m=128):
        t = np.linspace(0, 2 * np.pi, m, endpoint=False)
        return np.column_stack([self.cx + self.r * np.cos(t), self.cy + self.r * np.sin(t)])

    def area(self):
        return float(np.pi * self.r ** 2)


class Elipse(Forma):
    nome = "elipse"

    def __init__(self, cx, cy, a, b, ang, opacidade=1.0):
        self.cx, self.cy, self.a, self.b, self.ang, self.opacidade = cx, cy, a, b, ang, opacidade

    def extremos(self, P, n):
        c = n[..., 0] * (self.cx - P[..., 0]) + n[..., 1] * (self.cy - P[..., 1])
        cu = n[..., 0] * np.cos(self.ang) + n[..., 1] * np.sin(self.ang)
        cv = -n[..., 0] * np.sin(self.ang) + n[..., 1] * np.cos(self.ang)
        h = np.sqrt((self.a * cu) ** 2 + (self.b * cv) ** 2)
        return c - h, c + h

    def contorno(self, m=128):
        t = np.linspace(0, 2 * np.pi, m, endpoint=False)
        x, y = self.a * np.cos(t), self.b * np.sin(t)
        c, s = np.cos(self.ang), np.sin(self.ang)
        return np.column_stack([self.cx + c * x - s * y, self.cy + s * x + c * y])

    def area(self):
        return float(np.pi * self.a * self.b)


class Poligono(Forma):
    """Poligono convexo dado pelos vertices (V, 2), em mm."""

    nome = "poligono"

    def __init__(self, vertices, opacidade=1.0):
        self.v = np.asarray(vertices, float)
        self.opacidade = opacidade
        self.cx, self.cy = self.v.mean(axis=0)

    def extremos(self, P, n):
        d = (n[..., None, 0] * (self.v[:, 0] - P[..., None, 0])
             + n[..., None, 1] * (self.v[:, 1] - P[..., None, 1]))
        return d.min(axis=-1), d.max(axis=-1)

    def contorno(self, m=128):
        return self.v


def _girar(pts, ang, cx, cy):
    c, s = np.cos(ang), np.sin(ang)
    return np.column_stack([cx + c * pts[:, 0] - s * pts[:, 1], cy + s * pts[:, 0] + c * pts[:, 1]])


class Retangulo(Poligono):
    nome = "retangulo"

    def __init__(self, cx, cy, larg, alt, ang=0.0, opacidade=1.0):
        self.larg, self.alt, self.ang = larg, alt, ang
        base = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]]) * [larg / 2, alt / 2]
        super().__init__(_girar(base, ang, cx, cy), opacidade)
        self.cx, self.cy = cx, cy


class Triangulo(Poligono):
    """Triangulo equilatero de lado 'lado', centrado em (cx, cy)."""

    nome = "triangulo"

    def __init__(self, cx, cy, lado, ang=0.0, opacidade=1.0):
        self.lado, self.ang = lado, ang
        r = lado / np.sqrt(3)
        t = np.pi / 2 + np.array([0, 2, 4]) * np.pi / 3
        super().__init__(_girar(r * np.column_stack([np.cos(t), np.sin(t)]), ang, cx, cy), opacidade)
        self.cx, self.cy = cx, cy


# ---------------------------------------------------------------- modelo direto
def _linhas(anel: Anel):
    """Ponto inicial P e normal unitaria n de cada sub-raio, (16, 16, S, 2)."""
    P, Q = anel.subraios()
    d = (Q - P) / np.linalg.norm(Q - P, axis=-1, keepdims=True)
    return P, np.stack([-d[..., 1], d[..., 0]], axis=-1)


def transmissao_formas(anel: Anel, formas, suavidade: float = 0.3) -> np.ndarray:
    """T ideal (16, 16) de cada raio LED x fotodiodo com as formas no anel."""
    return _transmissao_linhas(*_linhas(anel), formas, suavidade)


def _transmissao_linhas(P: np.ndarray, n: np.ndarray, formas, suavidade: float) -> np.ndarray:
    """T de raios dados por seus sub-raios (..., S, 2); o ultimo eixo de S e a media."""
    livre = np.ones(P.shape[:-1])
    for f in formas:
        dmin, dmax = f.extremos(P, n)
        p = np.minimum(dmax, -dmin)
        b = np.clip(0.5 + p / suavidade, 0.0, 1.0) if suavidade > 0 else (p > 0).astype(float)
        livre *= 1.0 - f.opacidade * b
    return livre.mean(axis=-1)


# ---------------------------------------------------------------- ajuste
# Cada modelo: parametros geometricos (a opacidade entra sempre como ultimo),
# construtor e limites. Angulos em radianos, sem limite.
_INF = np.inf
MODELOS = {
    "circulo": (("cx", "cy", "r"), lambda p: Circulo(p[0], p[1], p[2], p[3]),
                ([-35, -35, 1.0], [35, 35, 35])),
    "elipse": (("cx", "cy", "a", "b", "ang"), lambda p: Elipse(*p[:5], opacidade=p[5]),
               ([-35, -35, 0.75, 0.75, -_INF], [35, 35, 35, 35, _INF])),
    "retangulo": (("cx", "cy", "larg", "alt", "ang"), lambda p: Retangulo(*p[:5], opacidade=p[5]),
                  ([-35, -35, 1.5, 1.5, -_INF], [35, 35, 60, 60, _INF])),
    "quadrado": (("cx", "cy", "lado", "ang"), lambda p: Retangulo(p[0], p[1], p[2], p[2], p[3], p[4]),
                 ([-35, -35, 1.5, -_INF], [35, 35, 50, _INF])),
    "triangulo": (("cx", "cy", "lado", "ang"), lambda p: Triangulo(*p[:4], opacidade=p[4]),
                  ([-35, -35, 2.0, -_INF], [35, 35, 60, _INF])),
}


@dataclass
class Ajuste:
    modelo: str         # modelo ajustado (chave de MODELOS)
    classe: str         # forma reconhecida: retangulo/elipse de lados quase iguais viram quadrado/circulo
    forma: Forma
    parametros: dict
    rss: float          # soma dos quadrados dos residuos (ponderados por 1/sigma)
    rms: float          # residuo medio quadratico em T, sem ponderacao
    bic: float          # criterio de informacao bayesiano (menor = melhor)
    rotulo: str
    descartados: tuple[int, ...] = ()   # fotodiodos (1..16) ignorados por nao concordarem com nenhuma forma


PROPORCAO_IGUAL = 1.15   # lados (ou eixos) dentro de 15%: quadrado (ou redondo)
SUAVIDADE_GROSSA = 2.0   # mm, primeira etapa do ajuste
# Perda robusta: residuos acima de ~2 sigma pesam menos (raios ruidosos que
# passaram pela mascara). Em simulacao com referencia medida: 14/18 -> 16/18.
PERDA_ESCALA = 2.0
# Parcimonia: outro modelo so vence o circulo se o BIC for menor por mais que
# isto ("evidencia muito forte", Kass e Raftery, 1995). Com 16 direcoes, um
# objeto redondo no centro e um quadrado do mesmo tamanho dao dados quase iguais.
PREFERENCIA_CIRCULO = 10.0
# Fotodiodo inconsistente: erro medio em T acima de max(limiar, fator x mediana
# dos fotodiodos) mesmo no modelo que melhor o explica. Sao canais que passam na
# calibracao (anel vazio) mas, com objeto, nao seguem a geometria (ex.: diafonia
# entre canais analogicos). Os modelos com mais parametros absorvem esse erro e
# um objeto redondo vira retangulo; por isso o ajuste e refeito sem eles.
INCONSISTENTE_LIMIAR = 0.08
INCONSISTENTE_FATOR = 3.0
MAX_DESCARTADOS = 3


ADJETIVO = {"circulo": "redondo", "quadrado": "quadrado", "retangulo": "retangular",
            "elipse": "oval", "triangulo": "triangular"}


def _classe_tamanho(modelo: str, p: dict) -> tuple[str, str]:
    """Forma reconhecida e tamanho em texto ('21 mm', '28 × 12 mm')."""
    if modelo == "circulo":
        return modelo, f"{2 * p['r']:.0f} mm"
    if modelo in ("quadrado", "triangulo"):
        return modelo, f"{p['lado']:.0f} mm de lado"
    if modelo == "retangulo":
        a, b = sorted((p["larg"], p["alt"]), reverse=True)
        if a / b < PROPORCAO_IGUAL:
            return "quadrado", f"{(a + b) / 2:.0f} mm de lado"
        return modelo, f"{a:.0f} × {b:.0f} mm"
    if modelo == "elipse":
        a, b = sorted((p["a"], p["b"]), reverse=True)
        if a / b < PROPORCAO_IGUAL:
            return "circulo", f"{a + b:.0f} mm"
        return modelo, f"{2 * a:.0f} × {2 * b:.0f} mm"
    return modelo, ""


def _classe_rotulo(modelo: str, p: dict) -> tuple[str, str]:
    classe, tamanho = _classe_tamanho(modelo, p)
    return classe, f"{ADJETIVO.get(classe, classe).capitalize()}, ~{tamanho}"


DIRECOES = ["para a direita", "para cima e à direita", "para cima", "para cima e à esquerda",
            "para a esquerda", "para baixo e à esquerda", "para baixo", "para baixo e à direita"]


def descrever(ajuste: "Ajuste | None", componentes: int = 1, centro_mm: float = 5.0) -> str:
    """O resultado da tomografia numa frase: forma, tamanho e posição.

    componentes: objetos separados na silhueta (0 = nenhum raio bloqueado).
    Até centro_mm do centro do anel conta como 'no centro'.
    """
    if componentes == 0 or ajuste is None:
        return "Nenhum objeto detectado."
    if componentes > 1:
        return f"{componentes} objetos detectados (a estimativa de forma supõe um só)."
    p = ajuste.parametros
    _, tamanho = _classe_tamanho(ajuste.modelo, p)
    adjetivo = ADJETIVO.get(ajuste.classe, ajuste.classe)
    if p.get("opacidade", 1.0) < 0.6:
        adjetivo += " e translúcido"
    d = float(np.hypot(p["cx"], p["cy"]))
    if d < centro_mm:
        onde = "no centro"
    else:
        setor = int(np.round(np.degrees(np.arctan2(p["cy"], p["cx"])) / 45)) % 8
        onde = f"a {d:.0f} mm do centro, {DIRECOES[setor]}"
    return f"Objeto {adjetivo} de ~{tamanho}, {onde}."


def _busca_circulo(anel: Anel, T: np.ndarray, validos: np.ndarray, suavidade: float):
    """Busca grossa de um circulo opaco (centro e raio) para iniciar os ajustes."""
    P, n = _linhas(anel)
    Pv, nv, Tv = P[validos], n[validos], T[validos]          # (m, S, 2), (m,)
    melhor = (np.inf, (0.0, 0.0, 10.0))
    cs = np.arange(-27.5, 27.6, 2.5)
    for r in np.arange(2.0, 32.1, 1.5):
        cx, cy = np.meshgrid(cs, cs)
        ok = np.hypot(cx, cy) + r < anel.raio
        cx, cy = cx[ok], cy[ok]
        if cx.size == 0:
            continue
        c = (nv[None, ..., 0] * (cx[:, None, None] - Pv[None, ..., 0])
             + nv[None, ..., 1] * (cy[:, None, None] - Pv[None, ..., 1]))
        b = np.clip(0.5 + (r - np.abs(c)) / max(suavidade, 1.0), 0, 1)
        e = ((1 - b.mean(axis=-1) - Tv[None, :]) ** 2).sum(axis=1)
        k = int(np.argmin(e))
        if e[k] < melhor[0]:
            melhor = (e[k], (float(cx[k]), float(cy[k]), float(r)))
    return melhor[1]


def _inicios(modelo: str, cx, cy, r, anteriores: dict) -> list[list[float]]:
    """Pontos de partida: varios angulos e, quando ha, a orientacao de ajustes anteriores."""
    graus = lambda *g: np.radians(g)  # noqa: E731
    if modelo == "circulo":
        return [[cx, cy, r]]
    if modelo == "elipse":
        return [[cx, cy, 1.3 * r, 0.7 * r, a] for a in graus(0, 45, 90, 135)]
    if modelo == "retangulo":
        x0 = [[cx, cy, 2.4 * r, 1.2 * r, a] for a in graus(0, 45, 90, 135)]
        if "elipse" in anteriores:   # retangulo de mesma area e orientacao da elipse
            e = anteriores["elipse"]
            x0.append([e["cx"], e["cy"], 1.77 * e["a"], 1.77 * e["b"], e["ang"]])
        return x0
    if modelo == "quadrado":
        x0 = [[cx, cy, 1.6 * r, a] for a in graus(0, 22.5, 45, 67.5)]
        if "retangulo" in anteriores:
            q = anteriores["retangulo"]
            x0.append([q["cx"], q["cy"], (q["larg"] + q["alt"]) / 2, q["ang"]])
        return x0
    return [[cx, cy, 2.6 * r, a] for a in graus(0, 20, 40, 60, 80, 100)]   # triangulo (simetria de 120)


MIN_RAIOS_AJUSTE = 20


def ajustar(anel: Anel, T: np.ndarray, validos: np.ndarray | None = None, modelos=None,
            sigma: np.ndarray | None = None, suavidade: float = 0.5) -> list[Ajuste]:
    """Ajusta cada modelo de forma a transmissao medida T (16, 16).

    sigma (16, 16): incerteza de T em cada raio (calibracao.incerteza); raios
    mais ruidosos pesam menos. Fotodiodos que nenhum modelo explica sao
    descartados e o ajuste e refeito sem eles (Ajuste.descartados).
    Devolve a lista ordenada pelo BIC, com preferencia pelo circulo (o primeiro
    e o modelo escolhido; sua 'classe' e a forma reconhecida).
    """
    validos = ~np.isnan(T) if validos is None else (validos & ~np.isnan(T))
    resultados = _ajustar_modelos(anel, T, validos, modelos, sigma, suavidade)
    ruins = fotodiodos_inconsistentes(anel, T, validos, resultados)
    if ruins:
        sem = validos.copy()
        sem[:, ruins] = False
        if sem.sum() >= MIN_RAIOS_AJUSTE:
            resultados = _ajustar_modelos(anel, T, sem, modelos, sigma, suavidade)
            descartados = tuple(sorted(j + 1 for j in ruins))
            for a in resultados:
                a.descartados = descartados
    return sorted(resultados, key=lambda a: a.bic - (PREFERENCIA_CIRCULO if a.modelo == "circulo" else 0.0))


def fotodiodos_inconsistentes(anel: Anel, T: np.ndarray, validos: np.ndarray,
                              resultados: list[Ajuste]) -> list[int]:
    """Indices (0..15) dos fotodiodos que nenhum modelo ajustado explica, do pior ao melhor."""
    n_raios = validos.sum(axis=0)
    com_raios = np.flatnonzero(n_raios)
    if not resultados or com_raios.size == 0:
        return []
    T0 = np.nan_to_num(T)
    # erro medio em T de cada fotodiodo, em cada modelo: (modelos, fotodiodos com raios)
    erro = np.array([(np.abs(T0 - transmissao_formas(anel, [a.forma])) * validos).sum(axis=0)[com_raios]
                     / n_raios[com_raios] for a in resultados])
    melhor = erro.min(axis=0)                 # no modelo que melhor explica cada fotodiodo
    limite = max(INCONSISTENTE_LIMIAR, INCONSISTENTE_FATOR * float(np.median(melhor)))
    ordem = np.argsort(-melhor)
    return [int(com_raios[k]) for k in ordem if melhor[k] > limite][:MAX_DESCARTADOS]


def _ajustar_modelos(anel: Anel, T: np.ndarray, validos: np.ndarray, modelos, sigma, suavidade) -> list[Ajuste]:
    m = int(validos.sum())
    if m < MIN_RAIOS_AJUSTE:
        raise ValueError(f"so {m} raios validos: poucos para ajustar uma forma")
    peso = 1.0 / sigma[validos] if sigma is not None else 1.0
    cx, cy, r = _busca_circulo(anel, T, validos, suavidade)
    P, n = _linhas(anel)
    Pv, nv, Tv = P[validos], n[validos], T[validos]   # so os raios validos entram na conta
    resultados, anteriores = [], {}
    for nome in modelos or MODELOS:
        nomes, construir, (lo, hi) = MODELOS[nome]
        lo, hi = np.array(lo + [0.05], float), np.array(hi + [1.0], float)

        def residuo(p, s):
            return (_transmissao_linhas(Pv, nv, [construir(p)], s) - Tv) * peso

        # Continuacao: primeiro com a borda bem suavizada (funcao custo mais lisa,
        # menos minimos locais), depois refina com a suavidade normal.
        melhor = None
        for x0 in _inicios(nome, cx, cy, r, anteriores):
            x0 = np.clip(np.array(x0 + [0.95], float), lo + 1e-6, hi - 1e-6)
            for s, perda in ((SUAVIDADE_GROSSA, "linear"), (suavidade, "soft_l1")):
                sol = least_squares(residuo, x0, args=(s,), bounds=(lo, hi), diff_step=1e-3, x_scale="jac",
                                    loss=perda, f_scale=PERDA_ESCALA)
                x0 = np.clip(sol.x, lo + 1e-6, hi - 1e-6)
            if melhor is None or sol.cost < melhor.cost:
                melhor = sol
        rss = float(2 * melhor.cost)  # ponderado, se houver sigma
        k = len(nomes) + 1
        bic = m * np.log(max(rss, 1e-9) / m) + k * np.log(m)
        par = dict(zip(nomes + ("opacidade",), map(float, melhor.x)))
        anteriores[nome] = par
        rms = float(np.sqrt(np.mean((melhor.fun / peso) ** 2)))
        classe, rotulo = _classe_rotulo(nome, par)
        resultados.append(Ajuste(nome, classe, construir(melhor.x), par, rss, rms, float(bic), rotulo))
    return resultados


# ---------------------------------------------------------------- descritores
@dataclass
class Descritores:
    area_mm2: float
    perimetro_mm: float
    circularidade: float      # 4*pi*A/P^2: 1 no circulo, ~0,79 no quadrado
    alongamento: float        # razao entre os eixos (>= 1)
    centro_mm: tuple[float, float]
    diametro_equivalente_mm: float
    componentes: int


def descritores(binaria: np.ndarray, pixel_mm: float, x: np.ndarray, y: np.ndarray) -> Descritores:
    """Descritores da silhueta (imagem booleana n x n, linha 0 em cima)."""
    rot, ncomp = ndimage.label(binaria)
    area = float(binaria.sum()) * pixel_mm ** 2
    if area == 0:
        return Descritores(0.0, 0.0, 0.0, 1.0, (float("nan"), float("nan")), 0.0, 0)
    # perimetro: arestas expostas dos pixels, corrigidas por pi/4 (contorno em escada)
    b = np.pad(binaria.astype(int), 1)
    arestas = np.abs(np.diff(b, axis=0)).sum() + np.abs(np.diff(b, axis=1)).sum()
    perim = float(arestas) * pixel_mm * np.pi / 4
    X, Y = np.meshgrid(x, y)
    xs, ys = X[binaria], Y[binaria]
    cov = np.cov(np.vstack([xs, ys])) if xs.size > 1 else np.eye(2)
    ev = np.sort(np.linalg.eigvalsh(cov + 1e-9 * np.eye(2)))
    return Descritores(area_mm2=area, perimetro_mm=perim,
                       circularidade=float(min(4 * np.pi * area / perim ** 2, 1.0)),
                       alongamento=float(np.sqrt(ev[1] / ev[0])),
                       centro_mm=(float(xs.mean()), float(ys.mean())),
                       diametro_equivalente_mm=float(2 * np.sqrt(area / np.pi)), componentes=int(ncomp))
