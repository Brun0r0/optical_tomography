"""Figuras explicativas do TCC, desenhadas com o proprio nucleo do software.

  - eletronica/calibracao_raios.png: calibracao por raio num anel simplificado
    de 4 LEDs e 4 fotodiodos (leituras ilustrativas);
  - software/esquema_reconstrucao.png: modelo do anel, raios de um LED e a
    retroprojecao linear de um LED e dos 16 LEDs (objeto simulado);
  - resultados/simulacao_exemplos.png: tres objetos simulados com as
    caracteristicas da placa real, reconstrucao e forma ajustada.

Uso: python app/figuras_esquemas.py [pasta figuras do TCC]
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.patches import Circle, Polygon, Rectangle  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))

from nucleo import reconstrucao as rc  # noqa: E402
from nucleo.anel import Anel  # noqa: E402
from nucleo.calibracao import Referencia, construir_mascara, incerteza, transmissao  # noqa: E402
from nucleo.dados import Varredura  # noqa: E402
from nucleo.formas import Circulo, Retangulo, ajustar, descrever  # noqa: E402
from nucleo.simulador import Simulador  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
FIGURAS_PADRAO = RAIZ.parent / "TCC 2 - Gabriel_Brunoro" / "figuras"
REF_REAL = RAIZ / "dados" / "sessoes" / "2026-12-06_153517" / "001_vazio.json"

# mesmas cores da interface (gui/vistas.py)
COR_LED = "#e13c3c"
COR_LED_ACESO = "#ffcd00"
COR_FD = "#286edc"
COR_AJUSTE = "#00e6ff"
COR_OBJETO = "#9a9a9a"


def cor_transmissao(t: float):
    """T = 0 (bloqueado) vermelho -> T = 1 (livre) verde, como na interface."""
    t = float(np.clip(t, 0, 1))
    return ((215 * (1 - t) + 30 * t) / 255, (40 * (1 - t) + 165 * t) / 255, (40 * (1 - t) + 70 * t) / 255)


def eixo_anel(ax, raio: float, margem: float = 1.18):
    ax.set_aspect("equal")
    ax.set_xlim(-raio * margem, raio * margem)
    ax.set_ylim(-raio * margem, raio * margem)
    ax.axis("off")
    ax.add_patch(Circle((0, 0), raio, fill=False, ec="#969696", lw=1.5))


def desenhar_emissores(ax, pos_led, pos_fd, aceso=None, numerar=(), tam=1.0, rotulo_fd=False):
    for i, (x, y) in enumerate(pos_led):
        cor = COR_LED_ACESO if i == aceso else COR_LED
        ax.add_patch(Circle((x, y), 1.9 * tam, fc=cor, ec="k", lw=0.8, zorder=5))
    for j, (x, y) in enumerate(pos_fd):
        s = 3.2 * tam
        ax.add_patch(Rectangle((x - s / 2, y - s / 2), s, s, fc=COR_FD, ec="k", lw=0.8, zorder=5))
        if rotulo_fd:
            r = np.hypot(x, y)
            ax.text(x * (1 + 6.5 / r), y * (1 + 6.5 / r), f"F{j + 1}", ha="center", va="center", fontsize=10)
    for i in numerar:
        x, y = pos_led[i]
        r = np.hypot(x, y)
        ax.text(x * (1 + 6.5 / r), y * (1 + 6.5 / r), f"{i + 1}", ha="center", va="center", fontsize=9,
                fontweight="bold")


def desenhar_forma(ax, forma, **kw):
    ax.add_patch(Polygon(forma.contorno(), closed=True, **kw))


def mostrar_imagem(ax, img, extensao, raio, vmax):
    """Imagem da reconstrucao recortada no circulo do anel."""
    im = ax.imshow(img, extent=extensao, cmap="magma", vmin=0, vmax=vmax, zorder=1)
    im.set_clip_path(Circle((0, 0), raio, transform=ax.transData))
    ax.add_patch(Circle((0, 0), raio, fill=False, ec="#969696", lw=1.5, zorder=2))


def tabela(ax, cabecalho, linhas, rotulos, destaque=None, larg=1.0, alt=0.6):
    """Tabela simples desenhada com retangulos: cabecalho em cima e rotulos a esquerda."""
    ax.axis("off")
    n_lin, n_col = len(linhas) + 1, len(cabecalho) + 1
    ax.set_xlim(0, n_col * larg)
    ax.set_ylim(0, n_lin * alt)
    ax.set_aspect("equal")
    for i in range(n_lin):
        for j in range(n_col):
            x, y = j * larg, (n_lin - 1 - i) * alt
            if i == 0:
                texto, cor, fundo = ([""] + list(cabecalho))[j], "k", "#e8e8e8"
            elif j == 0:
                texto, cor, fundo = rotulos[i - 1], "k", "#e8e8e8"
            else:
                texto = linhas[i - 1][j - 1]
                cor = "#8a8a8a" if texto == "cego" else "k"
                fundo = "#fff3b0" if destaque == i - 1 else "white"
            ax.add_patch(Rectangle((x, y), larg, alt, fc=fundo, ec="k", lw=0.8))
            ax.text(x + larg / 2, y + alt / 2, texto, ha="center", va="center", fontsize=11, color=cor)


# ---------------------------------------------------------------------------
# Calibracao por raio (anel simplificado de 4 x 4)
# ---------------------------------------------------------------------------
def figura_calibracao(saida: Path) -> None:
    raio = 37.5
    ang_led = -np.pi / 2 + np.arange(4) * np.pi / 2
    ang_fd = ang_led + np.pi / 4
    pos_led = raio * np.column_stack([np.cos(ang_led), np.sin(ang_led)])
    pos_fd = raio * np.column_stack([np.cos(ang_fd), np.sin(ang_fd)])
    # leituras ilustrativas em mV (LED 1 aceso; F1 e F4 sao vizinhos do LED 1: pontos cegos)
    aceso = [27, 640, 615, 31]
    escuro = [21, 23, 19, 24]
    # referencia (aceso - escuro) de cada raio; None = ponto cego (fotodiodo vizinho do LED)
    ref = [[None, 617, 596, None],
           [None, None, 604, 588],
           [611, None, None, 629],
           [593, 622, None, None]]

    fig = plt.figure(figsize=(15, 4.4))
    grade = fig.add_gridspec(1, 5, width_ratios=[1.3, 0.55, 1.3, 0.55, 1.9], wspace=0.12)

    def painel(col, led_aceso, leituras, titulo, letra):
        ax = fig.add_subplot(grade[0, col])
        eixo_anel(ax, raio, 1.3)
        if led_aceso is not None:
            for j in (1, 2):
                ax.plot(*np.column_stack([pos_led[led_aceso], pos_fd[j]]), color=COR_LED_ACESO, lw=2, ls="--")
        desenhar_emissores(ax, pos_led, pos_fd, aceso=led_aceso, tam=1.6, rotulo_fd=True)
        x, y = pos_led[0]
        ax.text(x, y - 9, "LED 1", ha="center", va="top", fontsize=10, fontweight="bold")
        ax.set_title(titulo, fontsize=11)
        ax.text(0.5, -0.12, letra, transform=ax.transAxes, ha="center", fontsize=13)
        tabela(fig.add_subplot(grade[0, col + 1]), ["mV"], [[str(v)] for v in leituras],
               rotulos=[f"F{j + 1}" for j in range(4)])

    painel(0, 0, aceso, "LED 1 aceso", "(a)")
    painel(2, None, escuro, "LEDs apagados (escuro)", "(b)")

    ax = fig.add_subplot(grade[0, 4])
    celulas = [[("cego" if v is None else str(v)) for v in linha] for linha in ref]
    tabela(ax, [f"F{j + 1}" for j in range(4)], celulas, rotulos=[f"LED {i + 1}" for i in range(4)], destaque=0)
    ax.set_title("Referência de cada raio\n(aceso − escuro, mV)", fontsize=11)
    ax.text(0.5, -0.12, "(c)", transform=ax.transAxes, ha="center", fontsize=13)

    fig.savefig(saida, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ---------------------------------------------------------------------------
# Esquema da reconstrucao (modelo do anel e LBP)
# ---------------------------------------------------------------------------
def figura_reconstrucao(saida: Path) -> None:
    anel = Anel()
    R = anel.raio
    objeto = Circulo(9.0, 7.0, 10.0)
    sim = Simulador(anel, semente=1)
    ref = Referencia.de_varreduras(sim.varredura(n=8))
    masc = construir_mascara(ref, anel)
    T = transmissao(sim.varredura([objeto], n=3), ref, masc)
    valido = masc.valido
    g = anel.grade(32)
    so_led1 = np.zeros_like(valido)
    so_led1[0] = valido[0]
    img1 = rc.lbp(g, T, so_led1)
    img16 = rc.lbp(g, T, valido)
    a = ajustar(anel, T, valido, sigma=incerteza(ref, 3))[0]

    fig, eixos = plt.subplots(1, 4, figsize=(16, 4.6))
    # (a) modelo do anel: LEDs, fotodiodos, numeracao e grade de pixels
    ax = eixos[0]
    eixo_anel(ax, R)
    lado = 2 * R
    for k in range(17):
        c = -R + k * lado / 16
        ax.plot([c, c], [-R, R], color="#d0d0d0", lw=0.6, zorder=1)
        ax.plot([-R, R], [c, c], color="#d0d0d0", lw=0.6, zorder=1)
    desenhar_forma(ax, objeto, fc=COR_OBJETO, ec="none", alpha=0.8, zorder=2)
    desenhar_emissores(ax, anel.pos_led, anel.pos_fd, numerar=(0, 4, 8, 12))
    ax.annotate("", xy=(R * 0.55, -R * 0.55), xytext=(R * 0.1, -R * 0.75),
                arrowprops=dict(arrowstyle="->", color="k", lw=1.2, connectionstyle="arc3,rad=0.3"))
    ax.set_title("Anel e grade de pixels", fontsize=11)

    # (b) raios do LED 1 com o objeto
    ax = eixos[1]
    eixo_anel(ax, R)
    desenhar_forma(ax, objeto, fc=COR_OBJETO, ec="none", alpha=0.8, zorder=2)
    for j in range(16):
        if valido[0, j]:
            ax.plot(*np.column_stack([anel.pos_led[0], anel.pos_fd[j]]), color=cor_transmissao(T[0, j]), lw=1.8,
                    zorder=3)
    desenhar_emissores(ax, anel.pos_led, anel.pos_fd, aceso=0, numerar=(0,))
    ax.set_title("Raios do LED 1", fontsize=11)

    # (c) e (d) retroprojecao
    ext = g.extensao()
    for ax, img, titulo in ((eixos[2], img1, "Retroprojeção do LED 1"),
                            (eixos[3], img16, "Retroprojeção dos 16 LEDs")):
        eixo_anel(ax, R)
        mostrar_imagem(ax, img, ext, R, max(float(img16.max()), 1e-6))
        desenhar_emissores(ax, anel.pos_led, anel.pos_fd, aceso=0 if img is img1 else None, tam=0.8)
        ax.set_title(titulo, fontsize=11)
    desenhar_forma(eixos[3], a.forma, fill=False, ec=COR_AJUSTE, lw=2.2, zorder=4)
    for k, ax in enumerate(eixos):
        ax.text(0.5, -0.06, f"({'abcd'[k]})", transform=ax.transAxes, ha="center", fontsize=13)
    fig.subplots_adjust(wspace=0.05)
    fig.savefig(saida, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("reconstrucao:", descrever(a), "(objeto: circulo de 20 mm em (9; 7) mm)")


# ---------------------------------------------------------------------------
# Exemplos do simulador com as caracteristicas da placa real
# ---------------------------------------------------------------------------
CASOS = [
    ("Círculo de 20 mm,\ndeslocado", Circulo(10.0, -6.0, 10.0)),
    ("Quadrado de 20 mm,\npróximo da borda", Retangulo(-18.0, 8.0, 20.0, 20.0, np.radians(20))),
    ("Retângulo de 30 × 15 mm,\nno centro", Retangulo(0.0, 0.0, 30.0, 15.0, np.radians(35))),
]


def figura_simulacao(saida: Path) -> None:
    anel = Anel()
    R = anel.raio
    ref_real = Referencia.de_varreduras(Varredura.carregar(REF_REAL))
    g = anel.grade(32)
    fig, eixos = plt.subplots(1, len(CASOS), figsize=(5 * len(CASOS), 5.6))
    for k, (ax, (titulo, objeto)) in enumerate(zip(eixos, CASOS)):
        sim = Simulador(anel, ref_real, semente=1)
        ref = Referencia.de_varreduras(sim.varredura(n=8))
        masc = construir_mascara(ref, anel)
        T = transmissao(sim.varredura([objeto], n=3), ref, masc)
        valido = masc.valido
        img = rc.lbp(g, T, valido)
        a = ajustar(anel, T, valido, sigma=incerteza(ref, 3))[0]
        n_obj = rc.contar_objetos(rc.escultura(g, T, valido).ocupado)
        frase = descrever(a, n_obj)
        eixo_anel(ax, R)
        mostrar_imagem(ax, img, g.extensao(), R, max(float(img.max()), 1e-6))
        desenhar_forma(ax, a.forma, fill=False, ec=COR_AJUSTE, lw=2.2, zorder=4)
        desenhar_emissores(ax, anel.pos_led, anel.pos_fd, tam=0.8)
        ax.set_title(titulo, fontsize=12)
        ax.text(0.5, -0.04, frase.replace(", ", ",\n", 1), transform=ax.transAxes, ha="center", va="top",
                fontsize=11)
        ax.text(0.5, -0.20, f"({'abc'[k]})", transform=ax.transAxes, ha="center", fontsize=13)
        print(f"simulacao {k + 1}: {frase} | raios validos: {int(valido.sum())}")
    fig.subplots_adjust(wspace=0.05)
    fig.savefig(saida, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def main(figuras: Path) -> None:
    figura_calibracao(figuras / "eletronica" / "calibracao_raios.png")
    figura_reconstrucao(figuras / "software" / "esquema_reconstrucao.png")
    figura_simulacao(figuras / "resultados" / "simulacao_exemplos.png")
    print(f"Figuras salvas em {figuras}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else FIGURAS_PADRAO)
