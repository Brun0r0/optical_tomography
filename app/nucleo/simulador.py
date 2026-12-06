"""Simulador do tomografo: gera Varreduras sinteticas a partir de formas.

Com uma Referencia real (anel vazio medido), o simulador usa o ganho, o
escuro e o ruido de cada raio da placa, e copia o comportamento dos canais
duplicados (ex.: fotodiodo 6 repetindo o 5). Assim o mesmo caminho de
calibracao, mascara e reconstrucao e exercitado sem a placa.
Sem referencia, usa um anel ideal (ganho geometrico, todos os canais bons).
"""
from __future__ import annotations

from datetime import datetime

import numpy as np

from .anel import N, Anel
from .calibracao import Mascara, Referencia, construir_mascara
from .dados import Varredura
from .formas import transmissao_formas


def ganho_geometrico(anel: Anel, pico_mv: float = 600.0) -> np.ndarray:
    """Sinal (mV) de cada raio num anel ideal: cai com o angulo de incidencia.

    A corda faz o mesmo angulo com a normal nas duas pontas; o sinal segue
    cos^2 desse angulo (emissao do LED x recepcao do fotodiodo). Os vizinhos
    do LED ficam com menos de 2% do pico (ponto cego).
    """
    delta = anel.distancia_meios_passos() * np.pi / N      # angulo central da corda
    incid = (np.pi - delta) / 2
    return pico_mv * np.cos(incid) ** 2


class Simulador:
    def __init__(self, anel: Anel | None = None, referencia: Referencia | None = None,
                 mascara: Mascara | None = None, ruido_mv: float = 3.0, semente: int | None = None):
        self.anel = anel or Anel()
        self.rng = np.random.default_rng(semente)
        if referencia is None:
            self.ganho = ganho_geometrico(self.anel)
            self.escuro = np.full((N, N), 20.0)
            self.ruido = np.full((N, N), ruido_mv)
            self.duplicados = {}
        else:
            self.ganho = referencia.dif.copy()
            self.escuro = referencia.escuro.copy()
            r = referencia.ruido
            self.ruido = np.where(np.isnan(r), ruido_mv, np.maximum(r, 1.0))
            mascara = mascara or construir_mascara(referencia, self.anel)
            self.duplicados = dict(mascara.duplicados)

    def transmissao(self, formas) -> np.ndarray:
        """T ideal (16, 16), com os canais duplicados copiando o canal de origem."""
        T = transmissao_formas(self.anel, formas)
        for copia, origem in self.duplicados.items():
            T[:, copia] = T[:, origem]
        return T

    def varredura(self, formas=(), n: int = 1, objeto: str = "") -> Varredura:
        T = self.transmissao(formas)
        forma = (n, N, N)
        escuro = np.broadcast_to(self.escuro, forma) + self.rng.normal(0, 1.0, forma)
        aceso = escuro + self.ganho * T + self.rng.normal(0, 1.0, forma) * self.ruido
        t_ms = np.tile(np.arange(N, dtype=float) * 55.0, (n, 1))
        return Varredura(
            parametros={"brilho": 0, "cor": "simulado", "janela": 0, "espera": 0,
                        "escuro": "VARREDURA", "leitura": "SIMULADOR", "leds": "1-16"},
            aceso=aceso, escuro=escuro, desvio_aceso=np.broadcast_to(self.ruido, forma).copy(),
            desvio_escuro=np.ones(forma), t_ms=t_ms, amostras=0, tempo_total_ms=int(n * N * 55),
            momento=datetime.now().isoformat(timespec="seconds"), versao_firmware="simulador",
            objeto=objeto or ("vazio" if not formas else "simulado"),
            observacao="; ".join(type(f).__name__ for f in formas))
