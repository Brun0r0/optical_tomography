"""Fontes de medidas (placa e simulador) e tarefas em segundo plano.

As duas fontes tem a mesma interface: medir(avisar, n, parametros, com_objeto)
devolve uma Varredura e chama avisar(msg) a cada LED, com o mesmo formato da
linha $L da placa ({'v', 'led', 'a', 'e'}), para a tela acompanhar ao vivo.
"""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
from PySide6 import QtCore

from nucleo.anel import N, Anel
from nucleo.calibracao import Referencia
from nucleo.dados import Varredura
from nucleo.serial_io import Placa
from nucleo.simulador import Simulador

SATURACAO_MV = 1900.0   # saida do LM324 alimentado com ~3,3 V
BRILHO_REFERENCIA = 60  # brilho em que a referencia real foi medida


class Tarefa(QtCore.QThread):
    """Roda funcao(avisar, *args) fora da interface; avisar(x) emite 'progresso'."""

    progresso = QtCore.Signal(object)
    pronto = QtCore.Signal(object)
    falhou = QtCore.Signal(str)

    def __init__(self, funcao, *args, **kwargs):
        super().__init__()
        self.funcao, self.args, self.kwargs = funcao, args, kwargs

    def run(self):
        try:
            r = self.funcao(self.progresso.emit, *self.args, **self.kwargs)
        except Exception as e:  # a mensagem vai para a tela e para o registro
            self.falhou.emit(str(e) or type(e).__name__)
            return
        self.pronto.emit(r)


def leds_da_lista(texto: str) -> list[int]:
    """'1-16' ou '1,3,5-8' -> indices 0..15 (mesma sintaxe do comando CFG LEDS=)."""
    leds = set()
    for parte in texto.replace(";", ",").split(","):
        parte = parte.strip()
        if not parte:
            continue
        a, _, b = parte.partition("-")
        ini, fim = int(a), int(b or a)
        if not (1 <= ini <= fim <= N):
            raise ValueError(f"LEDs invalidos: {texto!r}")
        leds.update(range(ini - 1, fim))
    return sorted(leds)


class FonteSimulador:
    nome = "Simulador"

    def __init__(self, referencia_real: Path | None = None, atraso_s: float = 0.02):
        self.anel = Anel()
        ref = Referencia.de_varreduras(Varredura.carregar(referencia_real)) if referencia_real else None
        self.sim = Simulador(self.anel, ref)
        self.ganho_base = self.sim.ganho.copy()
        self.formas = []
        self.atraso_s = atraso_s
        self._parar = False

    def medir(self, avisar, n: int, parametros: dict, com_objeto: bool = True) -> Varredura:
        self._parar = False
        # brilho muda o sinal mas nao o ruido; acima de ~1,9 V o amplificador satura
        self.sim.ganho = self.ganho_base * parametros.get("brilho", BRILHO_REFERENCIA) / BRILHO_REFERENCIA
        v = self.sim.varredura(self.formas if com_objeto else [], n=n)
        v.aceso = np.minimum(v.aceso, SATURACAO_MV)
        usados = leds_da_lista(parametros.get("leds", "1-16"))
        fora = np.setdiff1d(np.arange(N), usados)
        for arr in (v.aceso, v.escuro, v.desvio_aceso, v.desvio_escuro):
            arr[:, fora, :] = np.nan
        v.parametros.update({k: parametros[k] for k in ("brilho", "leds") if k in parametros})
        for k in range(n):
            for i in usados:
                if self._parar:
                    v.abortado = True
                    v.aceso[k:], v.escuro[k:] = np.nan, np.nan
                    return v
                time.sleep(self.atraso_s)
                avisar({"v": k + 1, "led": i + 1, "a": v.aceso[k, i].tolist(), "e": v.escuro[k, i].tolist()})
        return v

    def led(self, i: int):
        pass

    def apagar(self):
        pass

    def parar(self):
        self._parar = True

    def fechar(self):
        self._parar = True


class FontePlaca:
    nome = "Placa"

    def __init__(self, placa: Placa):
        self.placa = placa

    @staticmethod
    def conectar(avisar, porta: str | None) -> "FontePlaca":
        placa = Placa(porta or None)
        try:
            placa.info()
        except Exception:
            placa.fechar()
            raise
        return FontePlaca(placa)

    def medir(self, avisar, n: int, parametros: dict, com_objeto: bool = True) -> Varredura:
        self.placa.configurar(**parametros)
        amb = self.placa.ambiente()
        v = self.placa.varrer(n, ao_receber=avisar)
        v.ambiente = amb
        return v

    def led(self, i: int):
        self.placa.led(i + 1)

    def apagar(self):
        self.placa.apagar()

    def parar(self):
        self.placa.parar()

    def fechar(self):
        self.placa.fechar()
