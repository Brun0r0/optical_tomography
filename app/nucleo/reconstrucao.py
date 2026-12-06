"""Reconstrucao da imagem do corte a partir da transmissao T (16, 16).

- lbp: retroprojecao linear. Cada raio espalha sua sombra (1 - T) pelos
  pixels que atravessa; a imagem e a media das sombras em cada pixel.
- sart: tecnica algebrica de reconstrucao simultanea. Corrige a imagem raio
  a raio ate que as projecoes calculadas (A x) concordem com as medidas,
  com x >= 0. Mostra a imagem se formando a cada iteracao.
- escultura: casco visual. Um raio livre (T alto) prova que os pixels que
  atravessa estao vazios; sobra ocupado o que so raios bloqueados cruzam.

Todas recebem a Grade do anel (anel.grade(n)) e a mascara de raios validos.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
from scipy import ndimage

from .anel import Anel, Grade


def _selecao(grade: Grade, T: np.ndarray, validos: np.ndarray | None):
    T = np.asarray(T, float).ravel()
    v = ~np.isnan(T) if validos is None else (np.asarray(validos).ravel() & ~np.isnan(T))
    return grade.A[v], T[v]


def sombra(T: np.ndarray) -> np.ndarray:
    """Fracao de luz bloqueada, 1 - T."""
    return 1.0 - np.clip(T, 0.0, 1.0)


def atenuacao(T: np.ndarray, t_min: float = 0.05) -> np.ndarray:
    """-ln T (integral de linha da atenuacao), com T limitado a t_min."""
    return -np.log(np.clip(T, t_min, 1.0))


def lbp(grade: Grade, T: np.ndarray, validos: np.ndarray | None = None) -> np.ndarray:
    """Retroprojecao linear normalizada pela cobertura. Imagem (n, n) de 0 a 1."""
    A, t = _selecao(grade, T, validos)
    num = A.T @ sombra(t)
    cob = A.sum(axis=0)
    img = np.where(cob > 1e-6 * cob.max(), num / np.maximum(cob, 1e-12), 0.0)
    return grade.imagem(img) * grade.dentro


def sart(grade: Grade, T: np.ndarray, validos: np.ndarray | None = None, iteracoes: int = 20,
         relaxacao: float = 0.5, x_max: float | None = None,
         ao_iterar: Callable[[int, np.ndarray], bool | None] | None = None) -> np.ndarray:
    """SART sobre p = -ln T. Imagem (n, n) em mm^-1 (coeficiente de atenuacao).

    ao_iterar(k, imagem) e chamado a cada iteracao; se devolver True, para.
    """
    A, t = _selecao(grade, T, validos)
    p = atenuacao(t)
    dentro = grade.dentro.ravel()
    A = A * dentro                                   # so pixels dentro do anel
    soma_lin = A.sum(axis=1)
    soma_col = A.sum(axis=0)
    ok_l = soma_lin > 1e-9
    ok_c = soma_col > 1e-9
    x = np.zeros(A.shape[1])
    for k in range(iteracoes):
        r = np.zeros_like(p)
        r[ok_l] = (p[ok_l] - A[ok_l] @ x) / soma_lin[ok_l]
        corr = np.zeros_like(x)
        corr[ok_c] = (A[:, ok_c].T @ r) / soma_col[ok_c]
        x = np.clip(x + relaxacao * corr, 0.0, x_max if x_max is not None else np.inf)
        if ao_iterar is not None and ao_iterar(k + 1, grade.imagem(x)):
            break
    return grade.imagem(x)


@dataclass
class Escultura:
    ocupado: np.ndarray       # (n, n) bool: so raios bloqueados atravessam
    livres: np.ndarray        # (n, n) quantos raios livres atravessam o pixel
    bloqueados: np.ndarray    # (n, n) quantos raios bloqueados atravessam
    desconhecido: np.ndarray  # (n, n) bool: nenhum raio valido atravessa

    def imagem(self) -> np.ndarray:
        """1 ocupado, 0 livre, 0,5 sem informacao."""
        return np.where(self.desconhecido, 0.5, self.ocupado.astype(float))


def escultura(grade: Grade, T: np.ndarray, validos: np.ndarray | None = None, t_livre: float = 0.8,
              t_bloqueado: float = 0.5, fracao_pixel: float = 0.3, tolerancia: int = 0,
              min_pixels: int = 3) -> Escultura:
    """Casco visual pelos raios livres.

    Um raio atravessa um pixel quando seu comprimento medio no pixel passa de
    fracao_pixel x lado do pixel. tolerancia: quantos raios livres um pixel
    ocupado ainda pode ter (protege contra um raio ruidoso). Regioes ocupadas
    com menos de min_pixels sao descartadas (bordas cruzadas por poucos raios).
    """
    A, t = _selecao(grade, T, validos)
    cruza = A >= fracao_pixel * grade.pixel_mm
    livres = cruza[t >= t_livre].sum(axis=0)
    bloq = cruza[t <= t_bloqueado].sum(axis=0)
    algum = cruza.sum(axis=0) > 0
    dentro = grade.dentro.ravel()
    ocupado = grade.imagem((livres <= tolerancia) & (bloq > 0) & dentro)
    if min_pixels > 1:
        rot, n = ndimage.label(ocupado)
        tam = ndimage.sum(ocupado, rot, index=np.arange(1, n + 1))
        ocupado = np.isin(rot, 1 + np.flatnonzero(tam >= min_pixels))
    # Furos na silhueta (ex.: a pequena regiao central que nenhum raio cruza,
    # pois a corda mais proxima do centro passa a R*cos(84,4 graus) ~ 3,7 mm)
    # sao preenchidos: com sombras nao ha como ver furos.
    ocupado = ndimage.binary_fill_holes(ocupado)
    return Escultura(ocupado=ocupado, livres=grade.imagem(livres),
                     bloqueados=grade.imagem(bloq), desconhecido=grade.imagem(~algum & dentro))


@dataclass
class Sinograma:
    sombra: np.ndarray       # (16, 16): linha = LED, coluna = posicao no leque; NaN fora da mascara
    ang_led: np.ndarray      # (16,) angulo de cada LED no anel (graus)
    ang_leque: np.ndarray    # (16,) angulo de cada coluna no leque (graus, 0 = raio pelo centro)
    fotodiodo: np.ndarray    # (16, 16) indice 0..15 do fotodiodo de cada celula


def sinograma(anel: Anel, T: np.ndarray) -> Sinograma:
    """Organiza T em leque: cada LED e uma projecao, cada coluna um angulo do leque.

    O fotodiodo j visto pelo LED i fica na coluna da posicao relativa
    k = (j - i) mod 16, ordenada pelo angulo entre o raio e a linha LED -> centro.
    Pela simetria do anel esse angulo so depende de k. Um objeto fora do
    centro desenha uma senoide ao longo das linhas.
    """
    n = len(anel.pos_led)
    rel = np.arange(n)
    para_centro = -anel.pos_led[0]
    para_fd = anel.pos_fd[rel] - anel.pos_led[0]
    gama = np.degrees(np.arctan2(para_centro[0] * para_fd[:, 1] - para_centro[1] * para_fd[:, 0],
                                 para_centro @ para_fd.T))
    ordem = np.argsort(gama)
    fd = (np.arange(n)[:, None] + ordem[None, :]) % n
    T = np.asarray(T, float)
    return Sinograma(sombra=sombra(T[np.arange(n)[:, None], fd]),
                     ang_led=np.degrees(anel.ang_led), ang_leque=gama[ordem], fotodiodo=fd)


def contar_objetos(binaria: np.ndarray, fracao: float = 0.25) -> int:
    """Quantos objetos separados ha na silhueta.

    Pedacos com menos de 'fracao' da area do maior nao contam: sao lascas da
    escultura nas bordas de um objeto (raios ruidosos), nao outro objeto.
    """
    rot, n = ndimage.label(binaria)
    if n == 0:
        return 0
    tam = ndimage.sum(binaria, rot, index=np.arange(1, n + 1))
    return int(np.sum(tam >= fracao * tam.max()))


def limiarizar(imagem: np.ndarray, fracao: float = 0.5) -> np.ndarray:
    """Silhueta: pixels acima de 'fracao' do maximo."""
    m = float(np.max(imagem))
    return imagem >= fracao * m if m > 0 else np.zeros_like(imagem, bool)
