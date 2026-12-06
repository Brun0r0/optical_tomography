"""Componentes graficos: anel clicavel, imagem da reconstrucao e matrizes 16 x 16."""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from nucleo.anel import N, Anel

COR_LED = (225, 60, 60)
COR_LED_ACESO = (255, 205, 0)
COR_FD = (40, 110, 220)
COR_FD_SEM_RAIOS = (175, 175, 175)
COR_FD_INCONSISTENTE = (240, 140, 20)   # nao concorda com nenhuma forma nesta medida
COR_CONTORNO = (190, 0, 190)


CORES_PRONTAS = {"Branco": (255, 255, 255), "Vermelho": (255, 0, 0), "Verde": (0, 255, 0),
                 "Azul": (0, 0, 255), "Amarelo": (255, 255, 0), "Ciano": (0, 255, 255),
                 "Magenta": (255, 0, 255), "Laranja": (255, 120, 0)}


def nome_cor(cor) -> str:
    """'Vermelho' para as cores prontas; 'RGB 255,120,40' para as demais."""
    cor = tuple(int(round(c)) for c in cor)
    for nome, c in CORES_PRONTAS.items():
        if c == cor:
            return nome
    return "RGB " + ",".join(map(str, cor))


def cor_na_tela(cor) -> QtGui.QColor:
    """Cor para desenhar a serie: o branco (invisivel no fundo branco) vira cinza."""
    r, g, b = (int(round(c)) for c in cor)
    return QtGui.QColor(150, 150, 150) if min(r, g, b) > 200 else QtGui.QColor(r, g, b)


class SeletorCor(QtWidgets.QWidget):
    """Cores prontas + botao com amostra que abre o seletor completo do Qt.

    O WS2812B tem so emissores vermelho, verde e azul: qualquer outra cor e
    uma mistura deles, com cada canal de 0 a 255.
    """

    mudou = QtCore.Signal(tuple)

    def __init__(self, cor=(255, 255, 255), parent=None):
        super().__init__(parent)
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.combo = QtWidgets.QComboBox()
        for nome, c in CORES_PRONTAS.items():
            self.combo.addItem(self._icone(c), nome, c)
        self.combo.activated.connect(lambda k: self.definir(self.combo.itemData(k)))
        self.botao = QtWidgets.QPushButton("Outra…", clicked=self._escolher)
        self.botao.setToolTip("Escolher qualquer cor (mistura de vermelho, verde e azul)")
        lay.addWidget(self.combo, 1)
        lay.addWidget(self.botao)
        self._cor = None
        self.definir(cor)

    @staticmethod
    def _icone(cor) -> QtGui.QIcon:
        px = QtGui.QPixmap(14, 14)
        px.fill(QtGui.QColor(*cor))
        p = QtGui.QPainter(px)
        p.setPen(QtGui.QColor(110, 110, 110))   # borda: o branco aparece no fundo branco
        p.drawRect(0, 0, 13, 13)
        p.end()
        return QtGui.QIcon(px)

    def cor(self) -> tuple:
        return self._cor

    def definir(self, cor):
        cor = tuple(int(round(c)) for c in cor)
        # findData nao reconhece tuplas do Python: compara item a item
        k = next((i for i in range(self.combo.count()) if tuple(self.combo.itemData(i)) == cor), -1)
        if k < 0:
            self.combo.addItem(self._icone(cor), nome_cor(cor), cor)
            k = self.combo.count() - 1
        self.combo.setCurrentIndex(k)
        if cor != self._cor:
            self._cor = cor
            self.mudou.emit(cor)

    def _escolher(self):
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(*self._cor), self, "Cor dos LEDs")
        if c.isValid():
            self.definir((c.red(), c.green(), c.blue()))


def mapa_cores(nome: str = "magma") -> pg.ColorMap:
    try:
        return pg.colormap.get(nome)
    except Exception:
        return pg.colormap.get(nome, source="matplotlib")


def cor_transmissao(t: float, alfa: int = 200) -> QtGui.QColor:
    """T = 0 (bloqueado) vermelho -> T = 1 (livre) verde."""
    t = float(np.clip(t, 0, 1))
    return QtGui.QColor(int(215 * (1 - t) + 30 * t), int(40 * (1 - t) + 165 * t), int(40 * (1 - t) + 70 * t), alfa)


def _sem_interacao(pw: pg.PlotWidget):
    pw.setMouseEnabled(False, False)
    pw.setMenuEnabled(False)
    pw.getPlotItem().hideButtons()


def _circulo(raio: float, m: int = 241):
    t = np.linspace(0, 2 * np.pi, m)
    return raio * np.cos(t), raio * np.sin(t)


class VistaAnel(pg.PlotWidget):
    """Anel visto de frente (como na foto). Clique num LED ou num fotodiodo."""

    led_clicado = QtCore.Signal(int)   # indice 0..15
    fd_clicado = QtCore.Signal(int)

    def __init__(self, anel: Anel, parent=None):
        super().__init__(parent)
        self.anel = anel
        R = anel.raio
        pi = self.getPlotItem()
        pi.hideAxis("left")
        pi.hideAxis("bottom")
        self.setAspectLocked(True)
        _sem_interacao(self)
        self.plot(*_circulo(R), pen=pg.mkPen((150, 150, 150), width=2))

        self._canetas = [pg.mkPen(cor_transmissao(k / 10), width=1.6) for k in range(11)]
        self._caneta_cinza = pg.mkPen((150, 150, 150, 120), width=1)
        self.raios = []
        for i in range(N):
            for j in range(N):
                c = pg.PlotCurveItem([anel.pos_led[i, 0], anel.pos_fd[j, 0]], [anel.pos_led[i, 1], anel.pos_fd[j, 1]])
                c.setZValue(-1)
                c.hide()
                self.addItem(c)
                self.raios.append(c)
        self._formas: list[QtWidgets.QGraphicsPolygonItem] = []
        self.contorno = pg.PlotCurveItem(pen=pg.mkPen(COR_CONTORNO, width=3))
        self.contorno.setZValue(5)
        self.addItem(self.contorno)

        k = 1.07
        self.leds = pg.ScatterPlotItem(pos=anel.pos_led * k, data=list(range(N)), symbol="o", size=15,
                                       pen=pg.mkPen("k"), brush=pg.mkBrush(COR_LED), hoverable=True)
        self.fds = pg.ScatterPlotItem(pos=anel.pos_fd * k, data=list(range(N)), symbol="s", size=12,
                                      pen=pg.mkPen("k"), brush=pg.mkBrush(COR_FD), hoverable=True)
        for item in (self.leds, self.fds):
            item.setZValue(10)
            self.addItem(item)
        self.leds.sigClicked.connect(lambda _it, pts, *_: self.led_clicado.emit(int(pts[0].data())))
        self.fds.sigClicked.connect(lambda _it, pts, *_: self.fd_clicado.emit(int(pts[0].data())))
        for i in range(N):
            for pos, cor in ((anel.pos_led[i], COR_LED), (anel.pos_fd[i], COR_FD)):
                t = pg.TextItem(str(i + 1), color=cor, anchor=(0.5, 0.5))
                t.setPos(*(pos * 1.17))
                self.addItem(t)
        self.setRange(xRange=(-1.25 * R, 1.25 * R), yRange=(-1.25 * R, 1.25 * R), padding=0)
        self._aceso = None
        self._fd_ok = np.ones(N, bool)
        self._fd_usuario: set[int] = set()
        self._fd_inconsistente: set[int] = set()

    # ---- raios ----
    def mostrar_raios(self, T: np.ndarray | None, valido: np.ndarray | None, modo: str, led: int | None):
        """modo: 'todos' (raios validos), 'led' (so os do LED escolhido) ou 'nenhum'."""
        for i in range(N):
            for j in range(N):
                c = self.raios[i * N + j]
                ok = modo == "todos" or (modo == "led" and i == led)
                if valido is not None:
                    ok &= bool(valido[i, j])
                elif not (modo == "led" and i == led):
                    ok = False
                t = None if T is None else T[i, j]
                if ok and t is not None and not np.isnan(t):
                    c.setPen(self._canetas[int(round(np.clip(t, 0, 1) * 10))])
                    c.show()
                elif ok and modo == "led":
                    c.setPen(self._caneta_cinza)
                    c.show()
                else:
                    c.hide()

    # ---- marcadores ----
    def acender(self, led: int | None):
        self._aceso = led
        self._pintar()

    def definir_fotodiodos(self, com_raios: np.ndarray, excluidos_usuario: set[int]):
        self._fd_ok = np.asarray(com_raios, bool)
        self._fd_usuario = set(excluidos_usuario)
        self._pintar()

    def marcar_inconsistentes(self, fotodiodos):
        """Fotodiodos (0..15) ignorados no ajuste desta medida, em laranja."""
        self._fd_inconsistente = set(fotodiodos)
        self._pintar()

    def _pintar(self):
        self.leds.setBrush([pg.mkBrush(COR_LED_ACESO if i == self._aceso else COR_LED) for i in range(N)])
        self.leds.setSize([21 if i == self._aceso else 15 for i in range(N)])
        self.fds.setBrush([pg.mkBrush(COR_FD_INCONSISTENTE if j in self._fd_inconsistente else
                                      COR_FD if self._fd_ok[j] else COR_FD_SEM_RAIOS) for j in range(N)])
        self.fds.setSymbol(["x" if j in self._fd_usuario else "s" for j in range(N)])

    # ---- formas ----
    def mostrar_contorno(self, xy: np.ndarray | None):
        if xy is None:
            self.contorno.setData([], [])
        else:
            xy = np.vstack([xy, xy[:1]])
            self.contorno.setData(xy[:, 0], xy[:, 1])

    def mostrar_formas(self, contornos):
        """Objetos verdadeiros do simulador, em cinza."""
        for f in self._formas:
            self.removeItem(f)
        self._formas = []
        for xy in contornos:
            p = QtWidgets.QGraphicsPolygonItem(QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in xy]))
            p.setBrush(QtGui.QBrush(QtGui.QColor(120, 120, 120, 110)))
            p.setPen(QtGui.QPen(QtCore.Qt.PenStyle.NoPen))
            p.setZValue(-2)
            self.addItem(p)
            self._formas.append(p)


class VistaImagem(pg.PlotWidget):
    """Imagem reconstruida em mm, com o anel, os LEDs e o contorno ajustado."""

    def __init__(self, anel: Anel, parent=None):
        super().__init__(parent)
        R = anel.raio
        self.setAspectLocked(True)
        _sem_interacao(self)
        self.imagem = pg.ImageItem()
        self.imagem.setLookupTable(mapa_cores("magma").getLookupTable(nPts=256))
        self.addItem(self.imagem)
        self.plot(*_circulo(R), pen=pg.mkPen((150, 150, 150), width=1.5))
        self.plot(anel.pos_led[:, 0] * 1.07, anel.pos_led[:, 1] * 1.07, pen=None, symbol="o", symbolSize=6,
                  symbolBrush=COR_LED)
        self.contorno = pg.PlotCurveItem(pen=pg.mkPen((0, 230, 255), width=2.5))
        self.contorno.setZValue(5)
        self.addItem(self.contorno)
        self.getPlotItem().setLabel("bottom", "x (mm)")
        self.getPlotItem().setLabel("left", "y (mm)")
        self.setRange(xRange=(-1.12 * R, 1.12 * R), yRange=(-1.12 * R, 1.12 * R), padding=0)

    def mostrar(self, img: np.ndarray, extensao, niveis):
        """img (n, n) com a linha 0 em cima; extensao = (x0, x1, y0, y1) em mm."""
        x0, x1, y0, y1 = extensao
        self.imagem.setImage(np.flipud(img), levels=niveis, autoLevels=False)
        self.imagem.setRect(QtCore.QRectF(x0, y0, x1 - x0, y1 - y0))

    def limpar(self):
        self.imagem.clear()
        self.mostrar_contorno(None)

    def mostrar_contorno(self, xy):
        if xy is None:
            self.contorno.setData([], [])
        else:
            xy = np.vstack([xy, xy[:1]])
            self.contorno.setData(xy[:, 0], xy[:, 1])


class VistaMatriz(pg.PlotWidget):
    """Matriz 16 x 16: linhas = LED 1..16 (de cima para baixo), colunas = fotodiodo.

    Para o sinograma, as colunas recebem outro nome e outras marcas
    (rotulo_x, marcas_x = [(coluna 1..16, texto), ...]).
    """

    def __init__(self, titulo: str, mapa: str = "viridis", rotulo_x: str = "fotodíodo",
                 marcas_x=None, parent=None):
        super().__init__(parent)
        self.mapa = mapa_cores(mapa)
        pi = self.getPlotItem()
        pi.setTitle(titulo, size="9pt")
        pi.setLabel("left", "LED")
        pi.setLabel("bottom", rotulo_x)
        marcas = [(k, str(k)) for k in (1, 4, 8, 12, 16)]
        pi.getAxis("left").setTicks([marcas])
        pi.getAxis("bottom").setTicks([marcas_x or marcas])
        self.invertY(True)
        _sem_interacao(self)
        self.imagem = pg.ImageItem()
        self.addItem(self.imagem)
        self.imagem.setRect(QtCore.QRectF(0.5, 0.5, N, N))
        self.destaque = pg.PlotCurveItem(pen=pg.mkPen(COR_LED_ACESO, width=3))
        self.destaque.setZValue(5)
        self.addItem(self.destaque)
        self.setRange(xRange=(0.5, N + 0.5), yRange=(0.5, N + 0.5), padding=0.02)

    def destacar_linha(self, i: int | None):
        """Moldura na linha i (0..15); None tira."""
        if i is None:
            self.destaque.setData([], [])
            return
        y0, y1 = i + 0.5, i + 1.5
        self.destaque.setData([0.5, N + 0.5, N + 0.5, 0.5, 0.5], [y0, y0, y1, y1, y0])

    def mostrar(self, valores: np.ndarray | None, vmin: float, vmax: float):
        if valores is None:
            self.imagem.clear()
            return
        v = np.asarray(valores, float)
        norm = np.clip((v - vmin) / max(vmax - vmin, 1e-9), 0, 1)
        rgba = self.mapa.map(np.nan_to_num(norm).ravel(), mode="byte").reshape(N, N, -1)
        rgba[np.isnan(v)] = (70, 70, 70, 255)
        self.imagem.setImage(rgba, autoLevels=False)
        self.imagem.setRect(QtCore.QRectF(0.5, 0.5, N, N))
