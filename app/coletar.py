"""Coleta pela linha de comando: le o ambiente, faz varreduras e grava em JSON.

Uso (na pasta Codigo):
  .venv\\Scripts\\python.exe app\\coletar.py --objeto vazio --n 3
  .venv\\Scripts\\python.exe app\\coletar.py --objeto "caneta centro" --brilho 60 --sessao dados\\sessoes\\2026-12-06_150000

Sem --sessao, cria uma pasta nova em dados\\sessoes\\. Cada execucao grava um
arquivo 001_vazio.json, 002_caneta_centro.json, ...
"""
import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nucleo.dados import pasta_sessao, proximo_arquivo  # noqa: E402
from nucleo.serial_io import Placa  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]


def main():
    ap = argparse.ArgumentParser(description="Coleta de varreduras do tomografo")
    ap.add_argument("--porta", help="ex.: COM7 (padrao: detectar)")
    ap.add_argument("--objeto", default="vazio", help="'vazio' ou descricao do objeto no anel")
    ap.add_argument("--obs", default="", help="observacao livre")
    ap.add_argument("--n", type=int, default=1, help="numero de varreduras")
    ap.add_argument("--brilho", type=int, default=60)
    ap.add_argument("--cor", default="255,255,255")
    ap.add_argument("--janela", type=int, default=20, help="ms de media por estado")
    ap.add_argument("--espera", type=int, default=30, help="ms apos mudar o LED")
    # Escuro por varredura: mais rapido e mais proximo do valor estavel (teste de
    # 06/12/2026 em dados/validacao_firmware). Use LED se a luz ambiente variar.
    ap.add_argument("--escuro", default="VARREDURA", choices=["LED", "VARREDURA"])
    ap.add_argument("--leitura", default="RODIZIO", choices=["RODIZIO", "SEQUENCIAL"])
    ap.add_argument("--leds", default="1-16")
    ap.add_argument("--sessao", help="pasta da sessao (padrao: nova em dados/sessoes)")
    a = ap.parse_args()

    pasta = Path(a.sessao) if a.sessao else pasta_sessao(RAIZ / "dados" / "sessoes")
    with Placa(a.porta) as placa:
        info = placa.info()
        print(f"Placa em {placa.porta}, firmware {info['versao']}")
        placa.configurar(brilho=a.brilho, cor=a.cor, janela=a.janela, espera=a.espera,
                         escuro=a.escuro, leitura=a.leitura, leds=a.leds)
        amb = placa.ambiente()
        print("Ambiente (mV):", " ".join(f"{v:.0f}" for v in amb.media))

        def progresso(msg):
            print(f"\r  varredura {msg['v']}/{a.n}  LED {msg['led']:2d}", end="", flush=True)

        varr = placa.varrer(a.n, ao_receber=progresso)
        print()
        varr.ambiente = amb
        varr.objeto = a.objeto
        varr.observacao = a.obs
        arq = varr.salvar(proximo_arquivo(pasta, a.objeto))
        if placa.linhas_invalidas:
            print(f"Aviso: {placa.linhas_invalidas} linha(s) com soma de verificacao errada")

    dif = np.nanmedian(varr.diferenca, axis=0)
    print(f"Tempo: {varr.tempo_total_ms} ms para {a.n} varredura(s); {varr.amostras} leituras por canal por janela")
    print("Mediana por fotodiodo (aceso - escuro, mV):")
    print("  " + " ".join(f"{f + 1}:{np.nanmedian(dif[:, f]):.0f}" for f in range(16)))
    print(f"Gravado em {arq}")


if __name__ == "__main__":
    main()
