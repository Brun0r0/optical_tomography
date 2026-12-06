"""Fontes de medidas (placa e simulador) e tarefas em segundo plano.

As duas fontes tem a mesma interface: medir(avisar, n, parametros, com_objeto)
devolve uma Varredura e chama avisar(msg) a cada LED, com o mesmo formato da
linha $L da placa ({'v', 'led', 'a', 'e'}), para a tela acompanhar ao vivo.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

import numpy as np
from PySide6 import QtCore

from nucleo.anel import N, Anel
from nucleo.calibracao import Referencia
from nucleo.dados import Varredura
from nucleo.serial_io import Placa
from nucleo.simulador import BRANCO, Simulador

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
        # brilho e cor mudam o sinal mas nao o ruido; acima de ~1,9 V o amplificador satura
        self.sim.ganho = self.ganho_base * parametros.get("brilho", BRILHO_REFERENCIA) / BRILHO_REFERENCIA
        v = self.sim.varredura(self.formas if com_objeto else [], n=n, cor=parametros.get("cor", BRANCO))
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
    """Placa real. Todo acesso a serial passa por uma trava, um por vez.

    Os pedidos de LED guardam so o estado desejado; quem pega a trava aplica o
    pedido mais recente. Assim, cliques rapidos nunca deixam a placa num
    estado antigo (ex.: clicar duas vezes no mesmo LED sempre termina apagado).
    """

    nome = "Placa"
    _DESCONHECIDO = object()

    def __init__(self, placa: Placa):
        self.placa = placa
        self._trava = threading.Lock()
        self._led_desejado = None              # None = tudo apagado
        self._led_atual = self._DESCONHECIDO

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
        with self._trava:
            self._led_atual = self._DESCONHECIDO
            self.placa.configurar(**parametros)
            amb = self.placa.ambiente()          # o firmware apaga tudo antes de ler
            v = self.placa.varrer(n, ao_receber=avisar)
            self._led_atual = self._led_desejado = None   # o SCAN termina com tudo apagado
        v.ambiente = amb
        return v

    def _aplicar_led(self):
        with self._trava:
            alvo = self._led_desejado
            if self._led_atual is not self._DESCONHECIDO and alvo == self._led_atual:
                return
            if alvo is None:
                self.placa.apagar()
            else:
                self.placa.led(alvo + 1)
            self._led_atual = alvo

    def led(self, i: int):
        self._led_desejado = i
        self._aplicar_led()

    def apagar(self):
        self._led_desejado = None
        self._led_atual = self._DESCONHECIDO   # o botao Apagar sempre envia OFF
        self._aplicar_led()

    def parar(self):
        self.placa.parar()   # sem trava: precisa chegar durante a varredura

    def fechar(self):
        """Apaga os LEDs antes de soltar a porta (senao o ultimo LED aceso fica aceso)."""
        if self._trava.acquire(timeout=3):
            try:
                self.placa.apagar()
            except Exception:
                pass
            finally:
                self._trava.release()
        self.placa.fechar()
