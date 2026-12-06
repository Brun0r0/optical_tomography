"""Capturas da interface para o TCC (secao "Interface grafica").

Abre a interface sem janela e salva, em <saida>:
  - interface_simulador.png:   aba Simulador, com um objeto virtual medido;
  - interface_cores.png:       aba Cores, com calibracao e tomografia em varias cores (simulador);
  - interface_principal.png:   aba Coleta, com uma medida real carregada (borrifador de vidro);
  - interface_calibracao.png:  aba Calibracao da mesma medida real.

Uso: python app/capturas_interface.py [pasta de saida]
"""
from __future__ import annotations

import sys
from pathlib import Path

from figuras_tcc import SESSOES, esperar  # tambem configura o modo offscreen e as fontes

import pyqtgraph as pg  # noqa: E402
from PySide6 import QtGui, QtWidgets  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
SAIDA_PADRAO = RAIZ.parent / "TCC 2 - Gabriel_Brunoro" / "figuras" / "software"
TAMANHO = (1600, 900)
S = "2026-12-06_153517/"
REAL = [S + "003_vazio.json", S + "004_objeto_Borrifador de vidro.json"]


def aba(j, nome: str) -> None:
    for i in range(j.abas.count()):
        if j.abas.tabText(i) == nome:
            j.abas.setCurrentIndex(i)
            return
    raise ValueError(f"aba {nome} nao encontrada")


def salvar(app, j, arquivo: Path) -> None:
    app.processEvents()
    j.grab().save(str(arquivo))
    print(f"  {arquivo.name}")


def nova_janela(fonte: str):
    from gui.principal import JanelaPrincipal
    j = JanelaPrincipal(fonte)
    j.resize(*TAMANHO)
    j.show()
    return j


def main(saida: Path) -> None:
    pg.setConfigOptions(imageAxisOrder="row-major", antialias=True)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    app.setFont(QtGui.QFont("Segoe UI", 9))   # sem isso o modo offscreen escolhe uma fonte condensada
    QtWidgets.QMessageBox.warning = staticmethod(lambda *a, **k: print("  aviso:", a[2]))
    saida.mkdir(parents=True, exist_ok=True)

    # --- simulador: um objeto virtual fora do centro
    j = nova_janela("Simulador")
    esperar(app, lambda: j.ref is not None and not j.ocupado)
    j.cb_forma.setCurrentText("Quadrado")
    j.sp_cx.setValue(8)
    j.sp_cy.setValue(-6)
    j.sp_tam.setValue(18)
    j.adicionar_forma()
    j.medir(False)
    esperar(app, lambda: j.ajuste is not None and not j.ocupado)
    aba(j, "Simulador")
    salvar(app, j, saida / "interface_simulador.png")

    # --- cores: o mesmo quadrado, agora de celofane vermelho
    j.limpar_formas()
    j.cb_filtro.setCurrentIndex(1)
    j.adicionar_forma()
    aba(j, "Cores")
    j.medir_cores(False)
    esperar(app, lambda: not j.ocupado)
    j.medir_cores(True)
    esperar(app, lambda: not j.ocupado)
    j.ajuste = None
    j.medir(False)   # atualiza o anel e a reconstrucao com o objeto colorido (luz branca)
    esperar(app, lambda: j.ajuste is not None and not j.ocupado)
    salvar(app, j, saida / "interface_cores.png")
    j.close()

    # --- medida real gravada: borrifador de vidro
    arquivos = [str(SESSOES / a) for a in REAL]
    QtWidgets.QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: (arquivos, ""))
    j = nova_janela("Simulador")
    esperar(app, lambda: j.ref is not None and not j.ocupado)
    j.cb_metodo.setCurrentIndex(j.cb_metodo.findData("sart"))
    j.abrir_medidas()
    esperar(app, lambda: j.ajuste is not None and not j.ocupado)
    aba(j, "Coleta")
    salvar(app, j, saida / "interface_principal.png")
    aba(j, "Calibração")
    salvar(app, j, saida / "interface_calibracao.png")
    j.close()
    print(f"Capturas em {saida}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else SAIDA_PADRAO)
