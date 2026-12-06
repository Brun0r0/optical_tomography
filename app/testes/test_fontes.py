"""Testes da fonte Placa com uma placa falsa (ordem dos comandos de LED)."""
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gui.fontes import FontePlaca, leds_da_lista  # noqa: E402


class PlacaFalsa:
    """Registra os comandos; cada um demora um pouco, como na serial."""

    def __init__(self):
        self.comandos = []
        self.aberta = True

    def _cmd(self, c):
        threading.Event().wait(0.01)
        self.comandos.append(c)

    def led(self, i):
        self._cmd(f"LED {i}")

    def apagar(self):
        self._cmd("OFF")

    def parar(self):
        self.comandos.append("PARAR")

    def fechar(self):
        self.aberta = False


class TestFontePlaca(unittest.TestCase):
    def test_cliques_rapidos_terminam_no_ultimo_pedido(self):
        for _ in range(20):
            placa = PlacaFalsa()
            f = FontePlaca(placa)
            # acende o LED 3 e, logo em seguida, apaga (dois cliques no mesmo LED)
            t1 = threading.Thread(target=f.led, args=(2,))
            t2 = threading.Thread(target=f.apagar)
            t1.start()
            t2.start()
            t1.join()
            t2.join()
            self.assertEqual(placa.comandos[-1], "OFF")

    def test_nao_repete_comando_igual(self):
        placa = PlacaFalsa()
        f = FontePlaca(placa)
        f.led(4)
        f.led(4)
        self.assertEqual(placa.comandos, ["LED 5"])

    def test_fechar_apaga_os_leds(self):
        placa = PlacaFalsa()
        f = FontePlaca(placa)
        f.led(7)
        f.fechar()
        self.assertEqual(placa.comandos, ["LED 8", "OFF"])
        self.assertFalse(placa.aberta)


class TestListaDeLeds(unittest.TestCase):
    def test_sintaxe(self):
        self.assertEqual(leds_da_lista("1-3,5"), [0, 1, 2, 4])
        with self.assertRaises(ValueError):
            leds_da_lista("0-4")



class TestSeletorCor(unittest.TestCase):
    def test_nao_repete_cores(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6 import QtWidgets
        _app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])  # noqa: F841
        from gui.vistas import CORES_PRONTAS, SeletorCor
        s = SeletorCor()
        for cor in [(255, 255, 255), (255, 0, 0), (255, 255, 255), (10, 20, 30), (10, 20, 30)]:
            s.definir(cor)
        self.assertEqual(s.combo.count(), len(CORES_PRONTAS) + 1)   # so a cor nova (10, 20, 30) entra
        self.assertEqual(s.cor(), (10, 20, 30))


if __name__ == "__main__":
    unittest.main()
