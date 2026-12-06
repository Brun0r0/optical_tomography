"""Geometria do anel: posicao dos LEDs e fotodiodos, raios e matriz do sistema.

Convencao (foto firmware/Images/Sequencia LED_fotodiodo_MAPEADO.png, vista de
frente): x para a direita, y para cima, origem no centro do anel, em mm.
O LED 1 fica embaixo (-90 graus) e a numeracao segue no sentido anti-horario:
LED 5 a direita, LED 9 em cima, LED 13 a esquerda. O fotodiodo k fica entre o
LED k e o LED k+1. Indices em Python: LED i e fotodiodo j de 0 a 15.

Cada raio (LED i -> fotodiodo j) e um feixe de largura finita, representado
por n_sub x n_sub "sub-raios": linhas que ligam pontos da abertura do LED a
pontos da abertura do fotodiodo (as aberturas ficam na tangente do anel).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

N = 16
RAIO_MM = 37.5           # diametro interno de 75 mm, faces rentes
PASSO = 2 * np.pi / N    # 22,5 graus entre LEDs


@dataclass
class Grade:
    """Grade de pixels quadrados sobre o anel e a matriz do sistema."""

    n: int                    # pixels por lado
    pixel_mm: float
    x: np.ndarray             # (n,) centro das colunas, mm
    y: np.ndarray             # (n,) centro das linhas, mm (linha 0 = y mais alto)
    dentro: np.ndarray        # (n, n) pixel dentro do anel
    A: np.ndarray             # (256, n*n) comprimento medio do raio em cada pixel, mm

    def imagem(self, vetor: np.ndarray) -> np.ndarray:
        """Vetor (n*n,) -> imagem (n, n) com linha 0 em cima."""
        return np.asarray(vetor).reshape(self.n, self.n)

    def extensao(self) -> tuple[float, float, float, float]:
        """(x0, x1, y0, y1) para desenhar a imagem em mm."""
        m = self.n * self.pixel_mm / 2
        return (-m, m, -m, m)


class Anel:
    """Modelo geometrico do anel de 16 LEDs e 16 fotodiodos intercalados."""

    def __init__(self, raio: float = RAIO_MM, abertura_led: float = 3.0,
                 abertura_fd: float = 2.7, n_sub: int = 5, vizinhos_cegos: int = 1):
        self.raio = raio
        self.abertura_led = abertura_led     # mm, largura da regiao que emite
        self.abertura_fd = abertura_fd       # mm, BPW34: area sensivel de 2,7 x 2,7 mm
        self.n_sub = n_sub
        self.vizinhos_cegos = vizinhos_cegos
        self.ang_led = -np.pi / 2 + PASSO * np.arange(N)
        self.ang_fd = self.ang_led + PASSO / 2
        self.pos_led = raio * np.column_stack([np.cos(self.ang_led), np.sin(self.ang_led)])
        self.pos_fd = raio * np.column_stack([np.cos(self.ang_fd), np.sin(self.ang_fd)])
        self._grades: dict[int, Grade] = {}
        self._subraios = None

    # ---- raios ----
    def distancia_meios_passos(self) -> np.ndarray:
        """(16, 16): separacao angular LED i x fotodiodo j em meios passos (11,25 graus).

        Vale 1 para os fotodiodos vizinhos do LED e 15 para os dois opostos.
        """
        a = 2 * np.arange(N)[:, None]          # LED i na posicao 2i
        b = 2 * np.arange(N)[None, :] + 1      # fotodiodo j na posicao 2j+1
        d = np.abs(a - b) % (2 * N)
        return np.minimum(d, 2 * N - d)

    def cegos(self) -> np.ndarray:
        """(16, 16) True nos raios de ponto cego (fotodiodos vizinhos do LED).

        Com vizinhos_cegos=1, cada LED perde os 2 fotodiodos ao lado; com 2,
        perde 4; e assim por diante.
        """
        return self.distancia_meios_passos() <= 2 * self.vizinhos_cegos - 1

    def comprimento(self) -> np.ndarray:
        """(16, 16) comprimento da corda LED i -> fotodiodo j, mm."""
        return np.linalg.norm(self.pos_fd[None, :, :] - self.pos_led[:, None, :], axis=2)

    def subraios(self) -> tuple[np.ndarray, np.ndarray]:
        """Extremos dos sub-raios: P (LED) e Q (fotodiodo), forma (16, 16, S, 2)."""
        if self._subraios is None:
            k = self.n_sub
            u = np.linspace(-0.5, 0.5, k) if k > 1 else np.zeros(1)
            t_led = np.column_stack([-np.sin(self.ang_led), np.cos(self.ang_led)])
            t_fd = np.column_stack([-np.sin(self.ang_fd), np.cos(self.ang_fd)])
            pl = self.pos_led[:, None, :] + self.abertura_led * u[None, :, None] * t_led[:, None, :]  # (16,k,2)
            pf = self.pos_fd[:, None, :] + self.abertura_fd * u[None, :, None] * t_fd[:, None, :]
            P = np.broadcast_to(pl[:, None, :, None, :], (N, N, k, k, 2)).reshape(N, N, k * k, 2)
            Q = np.broadcast_to(pf[None, :, None, :, :], (N, N, k, k, 2)).reshape(N, N, k * k, 2)
            self._subraios = (np.ascontiguousarray(P), np.ascontiguousarray(Q))
        return self._subraios

    # ---- matriz do sistema ----
    def grade(self, n: int = 32, amostras: int = 240) -> Grade:
        """Grade n x n sobre o anel e matriz A (256 raios x n*n pixels).

        A[r, p] e o comprimento medio (mm) dos sub-raios do raio r dentro do
        pixel p, calculado por amostragem ao longo de cada sub-raio.
        O raio r corresponde ao LED r // 16 e ao fotodiodo r % 16.
        """
        if n in self._grades:
            return self._grades[n]
        lado = 2 * self.raio
        px = lado / n
        P, Q = self.subraios()
        S = P.shape[2]
        t = (np.arange(amostras) + 0.5) / amostras
        pts = P[..., None, :] + (Q - P)[..., None, :] * t[:, None]          # (16,16,S,M,2)
        passo = np.linalg.norm(Q - P, axis=-1)[..., None] / amostras / S    # comprimento por amostra
        col = np.floor((pts[..., 0] + self.raio) / px).astype(int)
        lin = np.floor((self.raio - pts[..., 1]) / px).astype(int)
        ok = (col >= 0) & (col < n) & (lin >= 0) & (lin < n)
        raio = np.broadcast_to(np.arange(N * N).reshape(N, N, 1, 1), ok.shape)
        idx = raio[ok] * n * n + lin[ok] * n + col[ok]
        pesos = np.broadcast_to(passo, ok.shape)[ok]
        A = np.bincount(idx, weights=pesos, minlength=N * N * n * n).reshape(N * N, n * n)
        c = -self.raio + px * (np.arange(n) + 0.5)
        X, Y = np.meshgrid(c, c[::-1])
        dentro = X ** 2 + Y ** 2 <= self.raio ** 2
        g = Grade(n=n, pixel_mm=px, x=c, y=c[::-1], dentro=dentro, A=A)
        self._grades[n] = g
        return g
