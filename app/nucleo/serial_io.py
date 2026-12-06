"""Comunicacao com o firmware de aquisicao (firmware/src/main.cpp).

Linhas da placa: $TIPO,chave=valor,...*XX, com XX = XOR dos caracteres entre
'$' e '*'. Listas de 16 valores vem separadas por ';'.
"""
from __future__ import annotations

import re
import time
from typing import Callable

import numpy as np
import serial
import serial.tools.list_ports

from .dados import N_FD, N_LEDS, Ambiente, Varredura

_PADRAO = re.compile(r"^\$(.+)\*([0-9A-Fa-f]{2})$")

# VID do USB nativo do ESP32-S3 e dos conversores USB-serial mais comuns
VIDS_PLACA = (0x303A, 0x1A86, 0x10C4)


class ErroPlaca(RuntimeError):
    """A placa respondeu $ERR ou nao respondeu no prazo."""


def soma_verificacao(corpo: str) -> int:
    cs = 0
    for c in corpo.encode("ascii", errors="replace"):
        cs ^= c
    return cs


def _valor(v: str):
    if ";" in v:
        itens = v.split(";")
        return [float(x) for x in itens] if all(_numerico(x) for x in itens) else v
    if _numerico(v):
        return int(v) if re.fullmatch(r"-?\d+", v) else float(v)
    return v


def _numerico(v: str) -> bool:
    return re.fullmatch(r"-?\d+(\.\d+)?", v) is not None


def decodificar(linha: str) -> dict | None:
    """'$L,seq=3,led=1,a=1;2;...*4F' -> {'tipo': 'L', 'seq': 3, ...}.

    Devolve None se a linha nao for do protocolo ou a soma nao conferir.
    """
    m = _PADRAO.match(linha.strip())
    if not m or soma_verificacao(m.group(1)) != int(m.group(2), 16):
        return None
    partes = m.group(1).split(",")
    msg = {"tipo": partes[0]}
    livres = []
    for p in partes[1:]:
        if "=" in p:
            k, v = p.split("=", 1)
            msg[k] = _valor(v)
        else:
            livres.append(p)
    if livres:
        msg["texto"] = ",".join(livres)
    return msg


def detectar_porta() -> str | None:
    for p in serial.tools.list_ports.comports():
        if p.vid in VIDS_PLACA:
            return p.device
    return None


class Placa:
    """Conexao com o tomografo pela serial USB."""

    def __init__(self, porta: str | None = None, timeout: float = 0.1):
        porta = porta or detectar_porta()
        if not porta:
            raise ErroPlaca("nenhuma placa encontrada nas portas seriais")
        # DTR e RTS desligados ANTES de abrir: no USB nativo do ESP32-S3 o
        # chaveamento dessas linhas e interpretado como pedido de reset.
        self.ser = serial.Serial(None, 115200, timeout=timeout)
        self.ser.port = porta
        self.ser.dtr = False
        self.ser.rts = False
        self.ser.open()
        self.porta = porta
        self.linhas_invalidas = 0  # linhas com soma de verificacao errada
        self.versao_firmware = ""

    def fechar(self):
        if self.ser.is_open:
            self.ser.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.fechar()

    # ---- baixo nivel ----
    def enviar(self, comando: str):
        self.ser.write((comando.strip() + "\n").encode("ascii"))

    def ler_mensagem(self, prazo: float) -> dict | None:
        """Proxima mensagem valida em ate 'prazo' segundos (None se nada chegar)."""
        fim = time.monotonic() + prazo
        while time.monotonic() < fim:
            bruta = self.ser.readline()
            if not bruta:
                continue
            texto = bruta.decode("ascii", errors="replace").strip()
            if not texto.startswith("$"):
                continue
            msg = decodificar(texto)
            if msg is None:
                self.linhas_invalidas += 1
                continue
            return msg
        return None

    def limpar_entrada(self):
        time.sleep(0.05)
        self.ser.reset_input_buffer()

    def comando(self, comando: str, tipos: tuple[str, ...], prazo: float = 3.0) -> dict:
        """Envia um comando e espera uma resposta de um dos tipos dados."""
        self.limpar_entrada()
        self.enviar(comando)
        fim = time.monotonic() + prazo
        while time.monotonic() < fim:
            msg = self.ler_mensagem(fim - time.monotonic())
            if msg is None:
                break
            if msg["tipo"] == "ERR":
                raise ErroPlaca(msg.get("texto", "erro"))
            if msg["tipo"] in tipos:
                return msg
        raise ErroPlaca(f"sem resposta para {comando!r}")

    # ---- comandos ----
    def info(self) -> dict:
        msg = self.comando("INFO", ("INFO",))
        self.versao_firmware = str(msg.get("versao", ""))
        return msg

    def configurar(self, **parametros) -> dict:
        """configurar(brilho=60, cor=(255,255,255), janela=20, espera=30,
        escuro='LED', leitura='RODIZIO', leds='1-16')."""
        partes = []
        for k, v in parametros.items():
            if isinstance(v, (tuple, list)):
                v = ",".join(str(int(x)) for x in v)
            partes.append(f"{k.upper()}={v}")
        return self.comando("CFG " + " ".join(partes), ("CFG",))

    def configuracao(self) -> dict:
        return self.comando("CFG", ("CFG",))

    def ambiente(self, janela_ms: int = 200) -> Ambiente:
        msg = self.comando(f"AMB {janela_ms}", ("AMB",), prazo=janela_ms / 1000 + 3)
        return Ambiente(np.array(msg["m"]), np.array(msg["d"]), msg["janela"], msg["n"])

    def led(self, i: int):
        self.comando(f"LED {i}", ("OK",))

    def apagar(self):
        self.comando("OFF", ("OK",))

    def parar(self):
        self.enviar("PARAR")

    def varrer(self, n: int = 1, ao_receber: Callable[[dict], None] | None = None,
               prazo_por_led: float = 5.0) -> Varredura:
        """Executa SCAN n. 'ao_receber' e chamado a cada linha de LED (ao vivo)."""
        self.limpar_entrada()
        self.enviar(f"SCAN {n}")
        ini = None
        forma = (n, N_LEDS, N_FD)
        aceso, escuro = np.full(forma, np.nan), np.full(forma, np.nan)
        d_aceso, d_escuro = np.full(forma, np.nan), np.full(forma, np.nan)
        t_ms = np.full((n, N_LEDS), np.nan)
        amostras = 0
        while True:
            msg = self.ler_mensagem(prazo_por_led)
            if msg is None:
                self.parar()
                raise ErroPlaca("varredura interrompida: a placa parou de responder")
            tipo = msg["tipo"]
            if tipo == "ERR":
                if ini is None:
                    raise ErroPlaca(msg.get("texto", "erro"))
                continue  # erro durante a varredura: o FIM informa abortado
            if tipo == "INI":
                ini = msg
            elif tipo == "L" and ini is not None and msg["seq"] == ini["seq"]:
                v, led = msg["v"] - 1, msg["led"] - 1
                aceso[v, led], escuro[v, led] = msg["a"], msg["e"]
                d_aceso[v, led], d_escuro[v, led] = msg["da"], msg["de"]
                t_ms[v, led] = msg["t"]
                amostras = msg["n"]
                if ao_receber:
                    ao_receber(msg)
            elif tipo == "FIM" and ini is not None and msg["seq"] == ini["seq"]:
                break
        parametros = {k: ini[k] for k in ("brilho", "cor", "janela", "espera", "escuro", "leitura", "leds")}
        if isinstance(parametros["leds"], list):
            parametros["leds"] = ";".join(str(x) for x in parametros["leds"])
        return Varredura(parametros=parametros, aceso=aceso, escuro=escuro, desvio_aceso=d_aceso,
                         desvio_escuro=d_escuro, t_ms=t_ms, amostras=amostras,
                         tempo_total_ms=msg["tempo_ms"], abortado=bool(msg["abortado"]),
                         versao_firmware=self.versao_firmware)
