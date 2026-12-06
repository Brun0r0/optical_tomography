"""Testes do nucleo (sem placa). Na pasta Codigo:

    .venv\\Scripts\\python.exe -m unittest discover -s app\\testes -v

Usam a referencia real gravada em dados/validacao_firmware para que o
simulador reproduza os canais com defeito da placa.
"""
import sys
import tempfile
import unittest
import warnings
from pathlib import Path

import numpy as np

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
warnings.filterwarnings("ignore", category=RuntimeWarning)

from nucleo import reconstrucao as rc  # noqa: E402
from nucleo.anel import Anel  # noqa: E402
from nucleo.calibracao import (Referencia, comparar_referencias, construir_mascara,  # noqa: E402
                               incerteza, transmissao, verificar_leds)
from nucleo.dados import Ambiente  # noqa: E402
from nucleo.dados import Varredura  # noqa: E402
from nucleo.formas import (Circulo, Retangulo, Triangulo, ajustar, descrever, descritores,  # noqa: E402
                           transmissao_formas)
from nucleo.serial_io import decodificar, soma_verificacao  # noqa: E402
from nucleo.simulador import Simulador  # noqa: E402

REF_REAL = APP.parent / "dados" / "validacao_firmware" / "rodizio_j20_escuro_varredura_n3.json"
ANEL = Anel()


def referencia_real():
    return Referencia.de_varreduras(Varredura.carregar(REF_REAL))


class TestProtocolo(unittest.TestCase):
    def linha(self, corpo):
        return f"${corpo}*{soma_verificacao(corpo):02X}"

    def test_decodifica_listas_e_numeros(self):
        msg = decodificar(self.linha("L,seq=3,led=2,a=1.5;2;3,leds=1;3-5"))
        self.assertEqual(msg["tipo"], "L")
        self.assertEqual(msg["seq"], 3)
        self.assertEqual(msg["a"], [1.5, 2.0, 3.0])
        self.assertEqual(msg["leds"], "1;3-5")  # lista com intervalo fica texto

    def test_rejeita_soma_errada(self):
        corpo = "INFO,versao=1.0"
        self.assertIsNone(decodificar(f"${corpo}*{soma_verificacao(corpo) ^ 0xFF:02X}"))
        self.assertIsNone(decodificar("lixo sem formato"))


class TestAnel(unittest.TestCase):
    def test_posicoes_da_foto(self):
        np.testing.assert_allclose(ANEL.pos_led[0], [0, -37.5], atol=1e-9)    # LED 1 embaixo
        np.testing.assert_allclose(ANEL.pos_led[4], [37.5, 0], atol=1e-9)     # LED 5 a direita
        np.testing.assert_allclose(ANEL.pos_led[8], [0, 37.5], atol=1e-9)     # LED 9 em cima
        # fotodiodo 1 entre o LED 1 e o LED 2
        meio = (ANEL.pos_led[0] + ANEL.pos_led[1]) / 2
        self.assertAlmostEqual(np.arctan2(*ANEL.pos_fd[0][::-1]), np.arctan2(*meio[::-1]))

    def test_pontos_cegos(self):
        c = ANEL.cegos()
        self.assertEqual(c.sum(), 32)
        self.assertTrue(c[0, 0] and c[0, 15])         # LED 1: fotodiodos 1 e 16
        self.assertTrue(c[4, 4] and c[4, 3])          # LED 5: fotodiodos 5 e 4
        self.assertEqual(Anel(vizinhos_cegos=2).cegos().sum(), 64)

    def test_matriz_do_sistema(self):
        g = ANEL.grade(32)
        # sub-raios das bordas sao um pouco mais longos que a corda central
        np.testing.assert_allclose(g.A.sum(axis=1), ANEL.comprimento().ravel(), rtol=1e-3)

    def test_zona_central_sem_raios(self):
        # a corda mais proxima do centro passa a R*cos(84,375 graus)
        P, Q = ANEL.pos_led[:, None, :], ANEL.pos_fd[None, :, :]
        u = Q - P
        d = np.abs(u[..., 0] * P[..., 1] - u[..., 1] * P[..., 0]) / np.linalg.norm(u, axis=-1)
        self.assertAlmostEqual(d.min(), 37.5 * np.cos(np.radians(84.375)), places=6)


class TestCalibracao(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ref = referencia_real()
        cls.masc = construir_mascara(cls.ref, ANEL)

    def test_canais_com_defeito_conhecidos(self):
        # 06/12/2026: fotodiodo 6 repete o 5 (GPIO 1 e 2); fotodiodo 7 repete o 1;
        # fotodiodos 2, 3 e 15 mudos; fotodiodo 10 instavel/negativo
        self.assertEqual(self.masc.duplicados.get(5), 4)
        self.assertEqual(sorted(self.masc.fotodiodos_excluidos()), [2, 3, 6, 7, 10, 15])
        self.assertGreater(self.masc.valido.sum(), 100)

    def test_referencia_contra_ela_mesma(self):
        T = transmissao(self.ref.dif, self.ref, self.masc)
        np.testing.assert_allclose(T[self.masc.valido], 1.0)
        self.assertTrue(np.isnan(T[~self.masc.valido]).all())

    def test_aviso_de_deriva(self):
        self.assertIsNone(comparar_referencias(self.ref, self.ref, self.masc)["aviso"])
        outra = Referencia(self.ref.dif * 0.6, self.ref.ruido, self.ref.aceso_max, self.ref.escuro, self.ref.n)
        self.assertIsNotNone(comparar_referencias(outra, self.ref, self.masc)["aviso"])

    def test_exclusao_manual(self):
        m = construir_mascara(self.ref, ANEL, excluir_fd=[4], excluir_raios=[(1, 9)])
        self.assertFalse(m.valido[:, 3].any())
        self.assertFalse(m.valido[0, 8])


class TestVerificarLeds(unittest.TestCase):
    """Falha real de 06/12/2026: fita sem dados a partir do LED 5 e um LED travado aceso."""

    @classmethod
    def setUpClass(cls):
        cls.ref = referencia_real()
        cls.masc = construir_mascara(cls.ref, ANEL)

    def medida(self, mortos_desde=None, luz_extra=0.0):
        sim = Simulador(ANEL, self.ref, self.masc, semente=3)
        if mortos_desde is not None:
            sim.ganho[mortos_desde - 1:] = 0.0
            sim.ruido[mortos_desde - 1:] = 1.0   # LED apagado: aceso = escuro, quase sem variacao
        v = sim.varredura([Circulo(0, 0, 10)], n=1)
        v.ambiente = Ambiente(np.full(16, 10.0) + luz_extra * (np.arange(16) == 10), np.ones(16), 200, 100)
        return v

    def test_sem_falha(self):
        ref = Referencia(self.ref.dif, self.ref.ruido, self.ref.aceso_max, self.ref.escuro, self.ref.n,
                         ambiente=np.full(16, 10.0))
        self.assertEqual(verificar_leds(self.medida(), ref, self.masc), [])

    def test_fita_sem_dados_a_partir_do_led_5(self):
        avisos = verificar_leds(self.medida(mortos_desde=5), self.ref, self.masc)
        self.assertEqual(len(avisos), 1)
        self.assertIn("LEDs 5 a 16", avisos[0])
        self.assertIn("LED 4 e o LED 5", avisos[0])
        # tambem sem referencia (primeira medida da sessao)
        self.assertIn("LEDs 5 a 16", verificar_leds(self.medida(mortos_desde=5))[0])

    def test_led_travado_aceso(self):
        ref = Referencia(self.ref.dif, self.ref.ruido, self.ref.aceso_max, self.ref.escuro, self.ref.n,
                         ambiente=np.full(16, 10.0))
        avisos = verificar_leds(self.medida(luz_extra=300), ref, self.masc)
        self.assertEqual(len(avisos), 1)
        self.assertIn("fotodíodo 11", avisos[0])


class TestDados(unittest.TestCase):
    def test_salvar_e_carregar(self):
        v = Simulador(ANEL, semente=1).varredura([Circulo(0, 0, 8)], n=2, objeto="caneta")
        with tempfile.TemporaryDirectory() as d:
            w = Varredura.carregar(v.salvar(Path(d) / "001_caneta.json"))
        np.testing.assert_allclose(w.diferenca, v.diferenca, atol=0.01)
        self.assertEqual(w.objeto, "caneta")

    def test_nome_pelo_arquivo(self):
        """Arquivo renomeado a mao da o nome ao objeto sem nome; 'vazio' e nomes proprios ficam."""
        sim = Simulador(ANEL, semente=1)
        with tempfile.TemporaryDirectory() as d:
            for objeto, arquivo, esperado in (("objeto", "012_objeto_Controle remoto.json", "Controle remoto"),
                                              ("objeto", "011_objeto.json", "objeto"),
                                              ("vazio", "001_vazio.json", "vazio"),
                                              ("caneta", "002_outro nome.json", "caneta")):
                v = sim.varredura([], n=1, objeto=objeto)
                with self.subTest(arquivo=arquivo):
                    self.assertEqual(Varredura.carregar(v.salvar(Path(d) / arquivo)).objeto, esperado)


class TestFormas(unittest.TestCase):
    def test_modelo_direto(self):
        self.assertTrue(np.allclose(transmissao_formas(ANEL, []), 1.0))
        T = transmissao_formas(ANEL, [Circulo(0, 0, 10)])
        self.assertLess(T[0, 7], 0.01)                # LED 1 -> fotodiodo 8 cruza o centro
        self.assertGreater(T[0, 2], 0.99)             # LED 1 -> fotodiodo 3 passa longe

    def verificar(self, sim, ref, masc, n, casos, tol_centro):
        for esperado, forma in casos:
            T = transmissao(sim.varredura([forma], n=n), ref, masc)
            aj = ajustar(ANEL, T, masc.valido, sigma=incerteza(ref, n))[0]
            with self.subTest(forma=esperado):
                self.assertEqual(aj.classe, esperado, aj.rotulo)
                erro = np.hypot(aj.parametros["cx"] - forma.cx, aj.parametros["cy"] - forma.cy)
                self.assertLess(erro, tol_centro)

    def test_ajuste_anel_ideal(self):
        sim = Simulador(ANEL, semente=4)
        ref = Referencia.de_varreduras(sim.varredura(n=5))
        masc = construir_mascara(ref, ANEL)
        self.verificar(sim, ref, masc, 1, [
            ("circulo", Circulo(6, -4, 10)), ("quadrado", Retangulo(-3, 5, 20, 20, 0.3)),
            ("retangulo", Retangulo(2, 0, 26, 12, 1.0)), ("triangulo", Triangulo(0, -3, 26, 0.4))], 0.5)

    def test_ajuste_com_defeitos_reais(self):
        ref = referencia_real()
        masc = construir_mascara(ref, ANEL)
        sim = Simulador(ANEL, ref, masc, semente=2)
        self.verificar(sim, ref, masc, 3, [
            ("circulo", Circulo(6, -4, 12)), ("quadrado", Retangulo(-4, 5, 20, 20, 0.3)),
            ("retangulo", Retangulo(2, 0, 28, 12, 1.0)), ("triangulo", Triangulo(0, -3, 26, 0.4))],
            ANEL.grade(32).pixel_mm)  # dentro de um pixel


    def test_fotodiodo_inconsistente(self):
        """Canal que le a luz de outro (diafonia): o circulo continua circulo e o canal e descartado."""
        rng = np.random.default_rng(5)
        for forma, esperado in ((Circulo(3, 2, 9), "circulo"), (Retangulo(2, -1, 26, 11, 0.7), "retangulo")):
            T = transmissao_formas(ANEL, [forma])
            T[:, 6] = 1.0 - 0.9 * (1.0 - T[:, 10])          # fotodiodo 7 repete o 11, quase sem sombra
            T = T + rng.normal(0, 0.02, T.shape)
            aj = ajustar(ANEL, T, ~ANEL.cegos(), sigma=np.full((16, 16), 0.03))[0]
            with self.subTest(forma=esperado):
                self.assertEqual(aj.classe, esperado, aj.rotulo)
                self.assertIn(7, aj.descartados)

    def test_sem_descarte_em_dados_bons(self):
        aj = ajustar(ANEL, transmissao_formas(ANEL, [Circulo(0, 0, 10)]))[0]
        self.assertEqual(aj.descartados, ())


class TestDescrever(unittest.TestCase):
    """A frase unica do resultado."""

    def frase(self, forma):
        return descrever(ajustar(ANEL, transmissao_formas(ANEL, [forma]))[0])

    def test_centro_e_lado(self):
        self.assertEqual(self.frase(Circulo(0, 0, 10.5)), "Objeto redondo de ~21 mm, no centro.")
        self.assertEqual(self.frase(Retangulo(-15, 0, 28, 12)),
                         "Objeto retangular de ~28 × 12 mm, a 15 mm do centro, para a esquerda.")
        self.assertIn("para cima e à direita", self.frase(Circulo(10, 10, 8)))

    def test_nenhum_e_varios(self):
        aj = ajustar(ANEL, transmissao_formas(ANEL, [Circulo(0, 0, 8)]))[0]
        self.assertEqual(descrever(aj, 0), "Nenhum objeto detectado.")
        self.assertTrue(descrever(aj, 2).startswith("2 objetos detectados"))


class TestSinograma(unittest.TestCase):
    def test_centro_e_senoide(self):
        s = rc.sinograma(ANEL, transmissao_formas(ANEL, [Circulo(0, 0, 6)]))
        self.assertTrue(np.all(np.diff(s.ang_leque) > 0))                 # colunas em ordem de angulo
        pico = np.argmax(np.nan_to_num(s.sombra), axis=1)
        self.assertTrue(np.all(np.abs(s.ang_leque[pico]) < 10))          # no centro: faixa no meio do leque
        s = rc.sinograma(ANEL, transmissao_formas(ANEL, [Circulo(15, 0, 5)]))
        pico = s.ang_leque[np.argmax(np.nan_to_num(s.sombra), axis=1)]
        self.assertGreater(pico.max() - pico.min(), 30)                   # fora do centro: oscila
        self.assertGreater(pico.max(), 0)
        self.assertLess(pico.min(), 0)
        # cada celula aponta para o fotodiodo certo
        T = np.arange(256.0).reshape(16, 16) / 256
        s = rc.sinograma(ANEL, T)
        np.testing.assert_allclose(s.sombra, 1 - T[np.arange(16)[:, None], s.fotodiodo])

    def test_contar_objetos_ignora_lascas(self):
        b = np.zeros((20, 20), bool)
        b[2:10, 2:10] = True
        b[15, 15:17] = True                                 # lasca de 2 pixels
        self.assertEqual(rc.contar_objetos(b), 1)
        b[12:18, 12:18] = True
        self.assertEqual(rc.contar_objetos(b), 2)
        self.assertEqual(rc.contar_objetos(np.zeros((5, 5), bool)), 0)


class TestCores(unittest.TestCase):
    def test_filtro_vermelho(self):
        sim = Simulador(ANEL, semente=3)
        filtro = Circulo(0, 0, 10)
        filtro.transmissao_rgb = (0.85, 0.10, 0.05)
        T = {}
        for nome, cor in (("vermelho", (255, 0, 0)), ("verde", (0, 255, 0)), ("azul", (0, 0, 255)),
                          ("amarelo", (255, 255, 0))):
            T[nome] = sim.sinal([filtro], cor)[0, 7] / sim.sinal([], cor)[0, 7]   # raio pelo centro
        self.assertAlmostEqual(T["vermelho"], 0.85, places=2)
        self.assertAlmostEqual(T["azul"], 0.05, places=2)
        self.assertTrue(T["verde"] < T["amarelo"] < T["vermelho"])
        # sem filtro, todas as cores sao bloqueadas igual e o branco soma o ganho todo
        np.testing.assert_allclose(sim.sinal([], (255, 255, 255)), sim.ganho)


class TestReconstrucao(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sim = Simulador(ANEL, semente=5)
        cls.ref = Referencia.de_varreduras(cls.sim.varredura(n=5))
        cls.masc = construir_mascara(cls.ref, ANEL)
        cls.g = ANEL.grade(32)

    def T(self, formas):
        return transmissao(self.sim.varredura(formas, n=1), self.ref, self.masc)

    def test_centro_nos_tres_metodos(self):
        alvo = Circulo(8, -6, 8)
        T = self.T([alvo])
        imagens = {"lbp": rc.lbp(self.g, T, self.masc.valido), "sart": rc.sart(self.g, T, self.masc.valido),
                   "escultura": rc.escultura(self.g, T, self.masc.valido).ocupado.astype(float)}
        for nome, img in imagens.items():
            d = descritores(rc.limiarizar(img), self.g.pixel_mm, self.g.x, self.g.y)
            with self.subTest(metodo=nome):
                self.assertLess(np.hypot(d.centro_mm[0] - 8, d.centro_mm[1] + 6), 3.0)
                if nome != "lbp":  # a LBP limiarizada tem rastros dos raios
                    self.assertEqual(d.componentes, 1)

    def test_escultura_contem_o_objeto(self):
        alvo = Circulo(-5, 4, 10)
        esc = rc.escultura(self.g, self.T([alvo]), self.masc.valido)
        d = descritores(esc.ocupado, self.g.pixel_mm, self.g.x, self.g.y)
        self.assertGreater(d.area_mm2, 0.8 * alvo.area())   # casco visual >= objeto
        self.assertLess(d.area_mm2, 2.0 * alvo.area())
        self.assertGreater(d.circularidade, 0.7)

    def test_dois_objetos(self):
        esc = rc.escultura(self.g, self.T([Circulo(-12, 0, 5), Circulo(12, 5, 5)]), self.masc.valido)
        d = descritores(esc.ocupado, self.g.pixel_mm, self.g.x, self.g.y)
        self.assertEqual(d.componentes, 2)

    def test_sart_converge(self):
        T = self.T([Circulo(0, 5, 9)])
        erros = []

        def ao_iterar(k, img):
            p = self.g.A[self.masc.valido.ravel()] @ img.ravel()
            erros.append(np.linalg.norm(p - rc.atenuacao(T[self.masc.valido])))

        rc.sart(self.g, T, self.masc.valido, iteracoes=15, ao_iterar=ao_iterar)
        self.assertEqual(len(erros), 15)
        self.assertLess(erros[-1], 0.5 * erros[0])


if __name__ == "__main__":
    unittest.main()
