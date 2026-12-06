"""Avaliacao do reconhecimento de forma no simulador (secao "Simulacao" do TCC).

Para cada objeto virtual (forma, tamanho, posicao), simula a calibracao (anel
vazio, 8 varreduras) e a tomografia (3 varreduras), como nos ensaios reais, e
compara o ajuste com o objeto: forma reconhecida, erro de centro e diametro
equivalente (diametro do circulo de mesma area). Dois cenarios:
  - ideal: anel sem defeitos, ruido de 3 mV;
  - real:  ganho, escuro, ruido e canais duplicados da calibracao real dos ensaios.
Tambem procura o menor circulo detectavel.

Uso: python app/avaliacao_simulador.py [pasta de saida]
Saida: simulacao.csv (um objeto por linha) e o resumo no terminal.
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from nucleo.anel import Anel  # noqa: E402
from nucleo.calibracao import Referencia, construir_mascara, incerteza, transmissao  # noqa: E402
from nucleo.dados import Varredura  # noqa: E402
from nucleo.formas import Circulo, Retangulo, ajustar  # noqa: E402
from nucleo.simulador import Simulador  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
REF_REAL = RAIZ / "dados" / "sessoes" / "2026-12-06_153517" / "001_vazio.json"
SAIDA_PADRAO = RAIZ.parent / "TCC 2 - Gabriel_Brunoro" / "figuras" / "resultados"
N_CAL, N_OBJ = 8, 3            # varreduras, como nos ensaios reais
SEMENTES = (1, 2, 3)           # repeticoes de cada caso (ruido diferente)
POSICOES = {"centro": (0.0, 0.0), "deslocado": (10.0, -6.0), "borda": (-18.0, 8.0)}
TAMANHOS = (10.0, 20.0, 30.0)  # mm: diametro, lado ou largura
DIAMETROS_MINIMOS = (2.0, 3.0, 4.0, 5.0, 6.0, 8.0)
DETECTA_T = 0.85               # um raio "ve" o objeto se T cair abaixo disto
DETECTA_RAIOS = 3              # e pelo menos tantos raios precisam ver
DETECTA_CENTRO_MM = 5.0        # e o centro ajustado precisa estar a menos disto


def objetos():
    """(forma esperada, tamanho, posicao, objeto)."""
    for nome, (cx, cy) in POSICOES.items():
        for t in TAMANHOS:
            if np.hypot(cx, cy) + t / 2 > 33:      # nao cabe com folga no anel de 37,5 mm
                continue
            yield "circulo", t, nome, Circulo(cx, cy, t / 2)
            yield "quadrado", t, nome, Retangulo(cx, cy, t, t, np.radians(20))
            yield "retangulo", t, nome, Retangulo(cx, cy, t, t / 2, np.radians(35))


def medir(sim, anel, formas):
    ref = Referencia.de_varreduras(sim.varredura(n=N_CAL))
    masc = construir_mascara(ref, anel)
    T = transmissao(sim.varredura(formas, n=N_OBJ), ref, masc)
    return T, masc.valido, incerteza(ref, N_OBJ)


def diametro_equivalente(area):
    return 2 * np.sqrt(area / np.pi)


def main(saida: Path) -> None:
    anel = Anel()
    ref_real = Referencia.de_varreduras(Varredura.carregar(REF_REAL))
    cenarios = {"ideal": None, "real": ref_real}
    linhas = []
    for cenario, ref in cenarios.items():
        for semente in SEMENTES:
            for esperada, tam, pos, obj in objetos():
                sim = Simulador(anel, ref, semente=semente)
                T, valido, sigma = medir(sim, anel, [obj])
                a = ajustar(anel, T, valido, sigma=sigma)[0]
                cx, cy = a.parametros["cx"], a.parametros["cy"]
                ox, oy = obj.centro()
                linhas.append({
                    "cenario": cenario, "semente": semente, "forma": esperada, "tamanho_mm": tam, "posicao": pos,
                    "reconhecida": a.classe, "acertou": int(a.classe == esperada),
                    "erro_centro_mm": round(float(np.hypot(cx - ox, cy - oy)), 2),
                    "diam_eq_real_mm": round(float(diametro_equivalente(obj.area())), 1),
                    "diam_eq_ajuste_mm": round(float(diametro_equivalente(a.forma.area())), 1),
                    "raios_validos": int(valido.sum()), "descartados": " ".join(map(str, a.descartados)),
                })
    saida.mkdir(parents=True, exist_ok=True)
    with open(saida / "simulacao.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(linhas[0]), delimiter=";")
        w.writeheader()
        w.writerows(linhas)

    print("Reconhecimento de forma (acertos / casos), erro medio de centro, erro medio do diametro equivalente")
    for cenario in cenarios:
        for chave, rotulo in (("forma", "por forma"), ("posicao", "por posicao"), ("tamanho_mm", "por tamanho")):
            grupos = sorted({l[chave] for l in linhas})
            for g in grupos:
                sel = [l for l in linhas if l["cenario"] == cenario and l[chave] == g]
                ac = sum(l["acertou"] for l in sel)
                ec = np.mean([l["erro_centro_mm"] for l in sel])
                ed = np.mean([abs(l["diam_eq_ajuste_mm"] - l["diam_eq_real_mm"]) for l in sel])
                print(f"  {cenario:5s} {rotulo:12s} {str(g):10s} {ac:2d}/{len(sel):2d}  centro {ec:4.1f} mm  diametro {ed:4.1f} mm")
        sel = [l for l in linhas if l["cenario"] == cenario]
        print(f"  {cenario:5s} TOTAL {sum(l['acertou'] for l in sel)}/{len(sel)}")

    print("\nMenor circulo detectavel (deteccoes / repeticoes; diametro ajustado medio)")
    for cenario, ref in cenarios.items():
        for pos in ("centro", "deslocado"):
            cx, cy = POSICOES[pos]
            for d in DIAMETROS_MINIMOS:
                det, diams = 0, []
                for semente in SEMENTES:
                    sim = Simulador(anel, ref, semente=semente)
                    T, valido, sigma = medir(sim, anel, [Circulo(cx, cy, d / 2)])
                    a = ajustar(anel, T, valido, sigma=sigma)[0]
                    vistos = int(np.sum((T < DETECTA_T) & valido))
                    perto = np.hypot(a.parametros["cx"] - cx, a.parametros["cy"] - cy) < DETECTA_CENTRO_MM
                    if vistos >= DETECTA_RAIOS and perto:
                        det += 1
                        diams.append(diametro_equivalente(a.forma.area()))
                dm = f"{np.mean(diams):.1f} mm" if diams else "-"
                print(f"  {cenario:5s} {pos:9s} d={d:4.1f} mm  {det}/{len(SEMENTES)}  ajustado {dm}")
    print(f"\nsimulacao.csv em {saida}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else SAIDA_PADRAO)
