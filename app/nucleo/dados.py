"""Estruturas de dados das medidas e gravacao em JSON.

Convencao de indices: LED 1..16 e fotodiodo 1..16 viram indices 0..15.
Matrizes de uma varredura tem forma (varreduras, 16 LEDs, 16 fotodiodos);
LEDs que nao participaram ficam com NaN (null no JSON).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np

N_LEDS = 16
N_FD = 16
VERSAO_FORMATO = 1


def _lista(m: np.ndarray):
    """ndarray -> listas aninhadas, com NaN como None (JSON valido)."""
    return np.where(np.isnan(m), None, np.round(m, 2)).tolist()


def _matriz(x) -> np.ndarray:
    return np.array(x, dtype=float)  # None vira nan


@dataclass
class Ambiente:
    """Leitura dos 16 canais com todos os LEDs apagados (comando AMB)."""

    media: np.ndarray            # (16,) mV
    desvio: np.ndarray           # (16,) mV
    janela_ms: int
    amostras: int
    momento: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))

    def para_dict(self) -> dict:
        return {"media": _lista(self.media), "desvio": _lista(self.desvio),
                "janela_ms": self.janela_ms, "amostras": self.amostras, "momento": self.momento}

    @classmethod
    def de_dict(cls, d: dict) -> "Ambiente":
        return cls(_matriz(d["media"]), _matriz(d["desvio"]), d["janela_ms"], d["amostras"], d["momento"])


@dataclass
class Varredura:
    """Uma coleta (comando SCAN n): n varreduras dos 16 LEDs x 16 fotodiodos."""

    parametros: dict             # brilho, cor, janela, espera, escuro, leitura, leds
    aceso: np.ndarray            # (n, 16, 16) media com o LED aceso, mV
    escuro: np.ndarray           # (n, 16, 16) media com o LED apagado, mV
    desvio_aceso: np.ndarray     # (n, 16, 16) desvio padrao, mV
    desvio_escuro: np.ndarray    # (n, 16, 16)
    t_ms: np.ndarray             # (n, 16) instante de cada LED desde o inicio
    amostras: int                # leituras do ADC por canal em cada janela
    tempo_total_ms: int
    abortado: bool = False
    momento: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    versao_firmware: str = ""
    objeto: str = ""             # "vazio" ou descricao do objeto no anel
    observacao: str = ""
    ambiente: Ambiente | None = None

    @property
    def n_varreduras(self) -> int:
        return self.aceso.shape[0]

    @property
    def diferenca(self) -> np.ndarray:
        """Aceso - escuro (desconta a luz ambiente), forma (n, 16, 16)."""
        return self.aceso - self.escuro

    def para_dict(self) -> dict:
        return {
            "formato": VERSAO_FORMATO,
            "momento": self.momento,
            "versao_firmware": self.versao_firmware,
            "objeto": self.objeto,
            "observacao": self.observacao,
            "parametros": self.parametros,
            "amostras": self.amostras,
            "tempo_total_ms": self.tempo_total_ms,
            "abortado": self.abortado,
            "indices": "matrizes [varredura][LED 1..16][fotodiodo 1..16], mV",
            "aceso": _lista(self.aceso),
            "escuro": _lista(self.escuro),
            "desvio_aceso": _lista(self.desvio_aceso),
            "desvio_escuro": _lista(self.desvio_escuro),
            "t_ms": _lista(self.t_ms),
            "ambiente": self.ambiente.para_dict() if self.ambiente else None,
        }

    @classmethod
    def de_dict(cls, d: dict) -> "Varredura":
        return cls(
            parametros=d["parametros"],
            aceso=_matriz(d["aceso"]),
            escuro=_matriz(d["escuro"]),
            desvio_aceso=_matriz(d["desvio_aceso"]),
            desvio_escuro=_matriz(d["desvio_escuro"]),
            t_ms=_matriz(d["t_ms"]),
            amostras=d["amostras"],
            tempo_total_ms=d["tempo_total_ms"],
            abortado=d["abortado"],
            momento=d["momento"],
            versao_firmware=d.get("versao_firmware", ""),
            objeto=d.get("objeto", ""),
            observacao=d.get("observacao", ""),
            ambiente=Ambiente.de_dict(d["ambiente"]) if d.get("ambiente") else None,
        )

    def salvar(self, caminho: str | Path) -> Path:
        caminho = Path(caminho)
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(json.dumps(self.para_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
        return caminho

    @classmethod
    def carregar(cls, caminho: str | Path) -> "Varredura":
        """Le o JSON. Se o objeto nao tem nome (campo 'objeto' generico), usa o do
        arquivo renomeado a mao: '012_objeto_Controle remoto.json' -> 'Controle remoto'."""
        caminho = Path(caminho)
        v = cls.de_dict(json.loads(caminho.read_text(encoding="utf-8")))
        if v.objeto in ("", "objeto"):
            nome = caminho.stem.split("_", 1)[-1]                 # sem o numero 'NNN_'
            nome = nome[len("objeto_"):] if nome.startswith("objeto_") else nome
            if nome and nome != "objeto":
                v.objeto = nome
        return v


def pasta_sessao(raiz: str | Path, momento: datetime | None = None) -> Path:
    """Pasta de uma sessao de testes: <raiz>/AAAA-MM-DD_HHMMSS."""
    momento = momento or datetime.now()
    return Path(raiz) / momento.strftime("%Y-%m-%d_%H%M%S")


def proximo_arquivo(pasta: str | Path, objeto: str) -> Path:
    """001_vazio.json, 002_caneta.json, ... dentro da pasta da sessao."""
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    n = len(list(pasta.glob("*.json"))) + 1
    nome = "".join(c if c.isalnum() or c in "-_" else "_" for c in objeto.strip().lower()) or "medida"
    return pasta / f"{n:03d}_{nome}.json"
