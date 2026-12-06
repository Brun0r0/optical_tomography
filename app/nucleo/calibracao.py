"""Referencia com o anel vazio, mascara de raios validos e transmissao.

A referencia e medida no inicio de cada sessao (anel vazio). A mascara diz
quais raios LED x fotodiodo entram na reconstrucao e guarda o motivo de cada
exclusao, para explicar ao usuario por que um raio ficou de fora.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .anel import N, Anel
from .dados import Varredura

# Motivos, na ordem de prioridade (o primeiro que se aplica e o registrado)
MANUAL = "excluido pelo usuario"
CEGO = "ponto cego (fotodiodo vizinho do LED)"
DUPLICADO = "fotodiodo repete outro canal"
CEGO_FORA = "pontos cegos fora da posicao prevista"
CANAL = "canal com a maioria dos raios invalidos"
BAIXO = "sinal de referencia baixo"
SATURADO = "amplificador saturado"
INSTAVEL = "instavel entre varreduras"


@dataclass
class Referencia:
    """Resumo das varreduras com o anel vazio."""

    dif: np.ndarray          # (16, 16) mediana de aceso - escuro, mV
    ruido: np.ndarray        # (16, 16) desvio entre varreduras, mV (nan se so 1)
    aceso_max: np.ndarray    # (16, 16) maior leitura acesa, mV
    escuro: np.ndarray       # (16, 16) mediana do escuro, mV
    n: int                   # varreduras usadas
    momento: str = ""

    @classmethod
    def de_varreduras(cls, *varreduras: Varredura) -> "Referencia":
        dif = np.concatenate([v.diferenca for v in varreduras])
        aceso = np.concatenate([v.aceso for v in varreduras])
        escuro = np.concatenate([v.escuro for v in varreduras])
        n = dif.shape[0]
        ruido = np.nanstd(dif, axis=0, ddof=1) if n > 1 else np.full((N, N), np.nan)
        return cls(dif=np.nanmedian(dif, axis=0), ruido=ruido, aceso_max=np.nanmax(aceso, axis=0),
                   escuro=np.nanmedian(escuro, axis=0), n=n, momento=varreduras[0].momento)


@dataclass
class Mascara:
    valido: np.ndarray                                   # (16, 16) bool
    motivos: dict = field(default_factory=dict)          # (i, j) -> motivo
    duplicados: dict = field(default_factory=dict)       # fotodiodo j -> fotodiodo copiado k (indices 0..15)

    def resumo(self) -> dict:
        """Quantos raios cada motivo excluiu."""
        r: dict[str, int] = {}
        for m in self.motivos.values():
            r[m] = r.get(m, 0) + 1
        return r

    def fotodiodos_excluidos(self) -> list[int]:
        """Fotodiodos (1..16) sem nenhum raio valido."""
        return [j + 1 for j in range(N) if not self.valido[:, j].any()]


def _assinatura_cega(dif: np.ndarray, anel: Anel, j: int) -> float:
    """Quao bem o fotodiodo j tem os pontos cegos onde a geometria preve (menor = melhor)."""
    col = dif[:, j]
    alto = np.nanmedian(col)
    if not alto > 0:
        return np.inf
    cegos = anel.distancia_meios_passos()[:, j] == 1
    return float(np.nanmean(col[cegos]) / alto)


def construir_mascara(ref: Referencia, anel: Anel | None = None, limiar_mv: float = 30.0,
                      saturacao_mv: float = 1750.0, instavel_rel: float = 0.15,
                      corr_duplicado: float = 0.98, cego_fora: float = 0.85, fracao_canal: float = 0.5,
                      excluir_fd=(), excluir_led=(), excluir_raios=()) -> Mascara:
    """Decide os raios validos. excluir_* usam numeracao 1..16 (raios como pares (LED, fotodiodo))."""
    anel = anel or Anel()
    motivo = np.full((N, N), None, dtype=object)

    def marcar(sel, texto):
        sel = sel & (motivo == None)  # noqa: E711 (comparacao elemento a elemento)
        motivo[sel] = texto

    manual = np.zeros((N, N), bool)
    for j in excluir_fd:
        manual[:, j - 1] = True
    for i in excluir_led:
        manual[i - 1, :] = True
    for i, j in excluir_raios:
        manual[i - 1, j - 1] = True
    marcar(manual, MANUAL)
    cegos = anel.cegos()
    marcar(cegos, CEGO)

    # Canais que repetem outro (ex.: GPIO 1 acoplado ao GPIO 2): colunas quase
    # identicas. Fica o que tem os pontos cegos onde a geometria preve.
    dif = ref.dif
    duplicados = {}
    usaveis = [j for j in range(N) if np.nanmax(dif[:, j]) > limiar_mv and np.nanstd(dif[:, j]) > 1]
    for a_ in usaveis:
        for b_ in usaveis:
            if b_ <= a_ or a_ in duplicados or b_ in duplicados:
                continue
            ok = ~np.isnan(dif[:, a_]) & ~np.isnan(dif[:, b_])
            if ok.sum() < 4 or np.corrcoef(dif[ok, a_], dif[ok, b_])[0, 1] < corr_duplicado:
                continue
            # copia de verdade tem tambem a mesma amplitude (nao so o mesmo formato)
            escala = np.median(np.maximum(np.abs(dif[ok, a_]), np.abs(dif[ok, b_])))
            if np.median(np.abs(dif[ok, a_] - dif[ok, b_])) > 0.2 * escala:
                continue
            fica, sai = sorted((a_, b_), key=lambda j: _assinatura_cega(dif, anel, j))
            duplicados[sai] = fica
    for sai, fica in duplicados.items():
        sel = np.zeros((N, N), bool)
        sel[:, sai] = True
        marcar(sel, f"{DUPLICADO} (fotodiodo {fica + 1})")
    # Canal cujo sinal nao cai nos LEDs vizinhos: le a luz de outro lugar
    # (no teste de 06/12/2026, o GPIO 15 repetia o fotodiodo 1: assinatura ~1,0;
    # canais bons ficaram abaixo de 0,7).
    for j in usaveis:
        if j not in duplicados and _assinatura_cega(dif, anel, j) > cego_fora:
            sel = np.zeros((N, N), bool)
            sel[:, j] = True
            marcar(sel, CEGO_FORA)

    ruim = np.isnan(dif) | (dif < limiar_mv) | (ref.aceso_max > saturacao_mv)
    if ref.n > 1:
        ruim |= ref.ruido > instavel_rel * np.abs(dif)
    for j in range(N):
        candidatos = ~cegos[:, j]
        if ruim[candidatos, j].mean() > fracao_canal:
            sel = np.zeros((N, N), bool)
            sel[:, j] = True
            marcar(sel, CANAL)
    marcar(np.isnan(dif) | (dif < limiar_mv), BAIXO)
    marcar(ref.aceso_max > saturacao_mv, SATURADO)
    if ref.n > 1:
        marcar(ref.ruido > instavel_rel * np.abs(dif), INSTAVEL)

    valido = motivo == None  # noqa: E711
    motivos = {(i, j): motivo[i, j] for i in range(N) for j in range(N) if motivo[i, j] is not None}
    return Mascara(valido=valido.astype(bool), motivos=motivos, duplicados=duplicados)


def transmissao(medida: Varredura | np.ndarray, ref: Referencia, mascara: Mascara | None = None,
                limitar: bool = True) -> np.ndarray:
    """T = (aceso - escuro) com objeto / (aceso - escuro) vazio, por raio.

    'medida' pode ser uma Varredura (usa a mediana das varreduras) ou uma
    matriz (16, 16) de diferencas em mV. Raios fora da mascara ficam NaN.
    """
    dif = np.nanmedian(medida.diferenca, axis=0) if isinstance(medida, Varredura) else np.asarray(medida, float)
    with np.errstate(divide="ignore", invalid="ignore"):
        T = dif / ref.dif
    if limitar:
        T = np.clip(T, 0.0, 1.0)
    if mascara is not None:
        T = np.where(mascara.valido, T, np.nan)
    return T


def comparar_referencias(nova: Referencia, antiga: Referencia, mascara: Mascara,
                         limite_rel: float = 0.15) -> dict:
    """Variacao da referencia entre sessoes (deriva dos LEDs/fotodiodos ou anel sujo/torto)."""
    with np.errstate(divide="ignore", invalid="ignore"):
        rel = np.abs(nova.dif - antiga.dif) / np.abs(antiga.dif)
    rel = np.where(mascara.valido, rel, np.nan)
    mediana = float(np.nanmedian(rel)) if mascara.valido.any() else float("nan")
    mudaram = int(np.nansum(rel > limite_rel))
    aviso = None
    if mediana > limite_rel or mudaram > 0.2 * mascara.valido.sum():
        aviso = (f"A referencia mudou bastante em relacao a anterior (variacao mediana "
                 f"{100 * mediana:.0f}%, {mudaram} raios acima de {100 * limite_rel:.0f}%). "
                 f"Verifique se o anel esta vazio e sem luz externa.")
    return {"variacao_mediana": mediana, "raios_mudaram": mudaram, "aviso": aviso}


def incerteza(ref: Referencia, n_medida: int = 1, padrao: float = 0.03, minimo: float = 0.01) -> np.ndarray:
    """Desvio padrao estimado de T em cada raio (16, 16).

    Usa o desvio entre varreduras da referencia, relativo ao sinal, combinando
    a incerteza da medida (n_medida varreduras) e a da propria referencia.
    """
    with np.errstate(divide="ignore", invalid="ignore"):
        rel = np.abs(ref.ruido / ref.dif)
    rel = np.where(np.isfinite(rel), rel, padrao)
    return np.maximum(rel * np.sqrt(1 / n_medida + 1 / ref.n), minimo)
