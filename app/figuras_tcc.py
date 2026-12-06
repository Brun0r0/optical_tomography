"""Figuras do TCC: captura do resultado do software para cada teste real.

Abre a interface sem janela, carrega cada par (calibracao, objeto) como o
usuario faria em "Abrir medidas", espera o ajuste e salva:
  - <saida>/<nome>.png: anel com os raios | reconstrucao com o contorno ajustado,
    e embaixo a frase do resultado;
  - <saida>/resultados.csv: forma, tamanho, posicao, erro e fotodiodos de cada teste.

Uso: python app/figuras_tcc.py [pasta de saida]
Para novos testes, acrescente pares em TESTES.
"""
from __future__ import annotations

import csv
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")   # o modo offscreen nao acha as fontes sozinho
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pyqtgraph as pg  # noqa: E402
from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
SESSOES = RAIZ / "dados" / "sessoes"
SAIDA_PADRAO = RAIZ.parent / "TCC 2 - Gabriel_Brunoro" / "figuras" / "resultados"
METODO = "sart"   # reconstrucao mostrada: lbp, sart ou escultura

# (nome do arquivo de saida, calibracao(oes), medida com objeto), caminhos relativos a dados/sessoes
S = "2026-12-06_153517/"
TESTES = [
    ("sugador_de_solda", [S + "001_vazio.json"], S + "002_objeto_sugador de solda.json"),
    ("borrifador_de_vidro", [S + "003_vazio.json"], S + "004_objeto_Borrifador de vidro.json"),
    ("placa_ilhada", [S + "005_vazio.json"], S + "006_objeto_Placa ilhada.json"),
    ("pote_de_fluxo", [S + "007_vazio.json", S + "008_vazio.json"], S + "009_objeto_Pote de fluxo de solda.json"),
    ("controle_remoto_teste1", [S + "010_vazio.json"], S + "011_objeto.json"),
    ("controle_remoto_teste2", [S + "010_vazio.json"], S + "012_objeto_Controle remoto.json"),
]


def esperar(app, cond, prazo=180.0) -> bool:
    t = time.time()
    while not cond() and time.time() - t < prazo:
        app.processEvents()
        time.sleep(0.01)
    return cond()


def compor(anel: QtGui.QPixmap, imagem: QtGui.QPixmap, frase: str) -> QtGui.QImage:
    """Anel e reconstrucao lado a lado, com a frase do resultado embaixo."""
    margem, faixa = 10, 56
    larg = anel.width() + imagem.width() + 3 * margem
    alt = max(anel.height(), imagem.height()) + faixa + 2 * margem
    img = QtGui.QImage(larg, alt, QtGui.QImage.Format.Format_RGB32)
    img.fill(QtGui.QColor("white"))
    p = QtGui.QPainter(img)
    p.drawPixmap(margem, margem, anel)
    p.drawPixmap(2 * margem + anel.width(), margem, imagem)
    fonte = QtGui.QFont("Arial", 15)
    fonte.setBold(True)
    p.setFont(fonte)
    p.setPen(QtGui.QColor("black"))
    p.drawText(QtCore.QRect(0, alt - faixa - margem, larg, faixa), QtCore.Qt.AlignmentFlag.AlignCenter, frase)
    p.end()
    return img


def main(saida: Path) -> None:
    pg.setConfigOptions(imageAxisOrder="row-major", antialias=True, background="w", foreground="k")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    app.setFont(QtGui.QFont("Segoe UI", 9))   # sem isso o modo offscreen escolhe uma fonte condensada
    from gui.principal import JanelaPrincipal

    # avisos (ex.: "a calibracao mudou") vao para o terminal em vez de abrir janela
    QtWidgets.QMessageBox.warning = staticmethod(lambda *a, **k: print("  aviso:", a[2]))
    saida.mkdir(parents=True, exist_ok=True)
    linhas = []
    for nome, calibracoes, objeto in TESTES:
        arquivos = [str(SESSOES / c) for c in calibracoes] + [str(SESSOES / objeto)]
        QtWidgets.QFileDialog.getOpenFileNames = staticmethod(lambda *a, _x=arquivos, **k: (_x, ""))
        j = JanelaPrincipal("Simulador")
        j.resize(1700, 950)
        j.show()
        esperar(app, lambda: j.ref is not None and not j.ocupado)   # calibracao do simulador ao abrir
        j.cb_metodo.setCurrentIndex(j.cb_metodo.findData(METODO))
        j.abrir_medidas()
        if not esperar(app, lambda: j.ajuste is not None and not j.ocupado):
            print(f"{nome}: o ajuste nao terminou")
            j.close()
            continue
        app.processEvents()
        frase = j.lb_rotulo.text()
        compor(j.vista_anel.grab(), j.vista_img.grab(), frase).save(str(saida / f"{nome}.png"))
        a, p = j.ajuste, j.ajuste.parametros
        linhas.append({
            "teste": nome, "arquivo": objeto, "frase": frase, "forma": a.classe, "rotulo": a.rotulo,
            "cx_mm": f"{p['cx']:.1f}", "cy_mm": f"{p['cy']:.1f}", "opacidade": f"{p['opacidade']:.2f}",
            "erro_T": f"{a.rms:.3f}", "raios_validos": int(j._valido().sum()),
            "fotodiodos_descartados": " ".join(map(str, a.descartados)),
        })
        print(f"{nome}: {frase}")
        j.close()
    if linhas:
        with open(saida / "resultados.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(linhas[0]), delimiter=";")
            w.writeheader()
            w.writerows(linhas)
    print(f"Figuras e resultados.csv em {saida}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else SAIDA_PADRAO)
