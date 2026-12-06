"""Janela principal do tomografo ("bancada unica").

Barra de cima: fonte das medidas (Simulador, Placa, Arquivo), porta e luz ambiente.
Centro: anel clicavel (LED: escolhe/acende; fotodiodo: exclui/inclui) e a
imagem reconstruida com a forma ajustada. Direita: coleta, simulador,
calibracao e registro.
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from nucleo import reconstrucao as rc
from nucleo.anel import N, Anel
from nucleo.calibracao import (Referencia, comparar_referencias, construir_mascara, incerteza,
                               transmissao, verificar_leds)
from nucleo.dados import Varredura, pasta_sessao, proximo_arquivo
from nucleo.formas import (PREFERENCIA_CIRCULO, Circulo, Elipse, Retangulo, Triangulo, ajustar, descrever,
                           descritores)

from .fontes import FontePlaca, FonteSimulador, Tarefa, leds_da_lista
from .vistas import CORES_PRONTAS, SeletorCor, VistaAnel, VistaImagem, VistaMatriz, cor_na_tela, nome_cor

RAIZ = Path(__file__).resolve().parents[2]
REF_PADRAO = RAIZ / "dados" / "validacao_firmware" / "rodizio_j20_escuro_varredura_n3.json"
GPIO_DO_FD = [7, 6, 5, 4, 2, 1, 15, 16, 17, 8, 13, 14, 12, 11, 10, 9]
# filtros coloridos do simulador: fracao da luz vermelha, verde e azul que atravessa
FILTROS = [("Nenhum", None), ("Celofane vermelho", (0.85, 0.10, 0.05)),
           ("Celofane verde", (0.10, 0.80, 0.10)), ("Celofane azul", (0.05, 0.15, 0.80))]
CORES_INICIAIS = ["Branco", "Vermelho", "Verde", "Azul"]
MAX_CORES = 8
METODOS = [("LBP (retroprojeção linear)", "lbp"), ("SART (algébrica)", "sart"),
           ("Escultura (raios livres)", "escultura")]
MODOS_RAIOS = [("Todos os raios válidos", "todos"), ("Só o LED escolhido", "led"), ("Sem raios", "nenhum")]
FORMAS_SIM = ["Círculo", "Quadrado", "Retângulo", "Elipse", "Triângulo"]
MIN_RAIOS = 40   # abaixo disso a reconstrucao nao tem sentido (normal: ~100 a 140)


def _spin(minimo, maximo, valor, passo=1, sufixo="", decimais=None):
    s = QtWidgets.QDoubleSpinBox() if decimais is not None else QtWidgets.QSpinBox()
    if decimais is not None:
        s.setDecimals(decimais)
    s.setRange(minimo, maximo)
    s.setSingleStep(passo)
    s.setValue(valor)
    if sufixo:
        s.setSuffix(sufixo)
    return s


def _combo(itens):
    c = QtWidgets.QComboBox()
    for item in itens:
        if isinstance(item, tuple):
            c.addItem(item[0], item[1])
        else:
            c.addItem(item)
    return c


class JanelaPrincipal(QtWidgets.QMainWindow):
    def __init__(self, fonte_inicial: str = "Simulador"):
        super().__init__()
        self.setWindowTitle("Tomógrafo óptico educacional")
        self.resize(1560, 900)
        self.anel = Anel()
        self.fonte = None
        self.ref: Referencia | None = None
        self.mascara = None
        self.atual: Varredura | None = None
        self.T = None
        self.T_vivo = None
        self.historico: list[dict] = []
        self.excl_fd: set[int] = set()        # indices 0..15 excluidos pelo usuario
        self.led_sel: int | None = None
        self.ajuste = None
        self.formas_sim = []
        self.pasta: Path | None = None
        self.ocupado = False
        self._id_ajuste = 0
        self._tarefas: set[Tarefa] = set()
        self._passos = 0
        self._k_animacao = 0
        self._k_retro = 0
        self._componentes = 1
        self.descartados: tuple[int, ...] = ()   # fotodiodos (0..15) inconsistentes na medida atual
        self._desc_texto = ""
        self.cor_ref: tuple | None = None          # cor em que a calibracao atual foi medida
        self.refs_cor: dict[tuple, Referencia] = {}   # aba Cores: calibracao de cada cor
        self.medidas_cor: dict[tuple, Varredura] = {}

        self._montar()
        self._timer_ajuste = QtCore.QTimer(self, singleShot=True, interval=250, timeout=self._ajustar)
        self._timer_animacao = QtCore.QTimer(self, interval=180, timeout=self._passo_animacao)
        self._timer_retro = QtCore.QTimer(self, interval=700, timeout=self._passo_retro)
        self.cb_fonte.setCurrentText(fonte_inicial)
        self.trocar_fonte(self.cb_fonte.currentText())
        self.cb_fonte.currentTextChanged.connect(self.trocar_fonte)

    # ================================================================ montagem
    def _montar(self):
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        raiz = QtWidgets.QVBoxLayout(central)

        # barra superior
        barra = QtWidgets.QHBoxLayout()
        raiz.addLayout(barra)
        barra.addWidget(QtWidgets.QLabel("Fonte:"))
        self.cb_fonte = _combo(["Simulador", "Placa", "Arquivo"])
        barra.addWidget(self.cb_fonte)
        barra.addWidget(QtWidgets.QLabel("Porta:"))
        self.ed_porta = QtWidgets.QLineEdit(placeholderText="detectar")
        self.ed_porta.setMaximumWidth(90)
        barra.addWidget(self.ed_porta)
        self.bt_conectar = QtWidgets.QPushButton("Conectar", clicked=self.conectar)
        barra.addWidget(self.bt_conectar)
        self.bt_abrir = QtWidgets.QPushButton("Abrir medidas…", clicked=self.abrir_medidas)
        barra.addWidget(self.bt_abrir)
        barra.addSpacing(20)
        self.lb_ambiente = QtWidgets.QLabel("Luz ambiente: —")
        barra.addWidget(self.lb_ambiente)
        barra.addStretch()
        self.lb_sessao = QtWidgets.QLabel("")
        barra.addWidget(self.lb_sessao)

        divisor = QtWidgets.QSplitter()
        raiz.addWidget(divisor, 1)

        # anel
        caixa_anel = QtWidgets.QWidget()
        la = QtWidgets.QVBoxLayout(caixa_anel)
        linha = QtWidgets.QHBoxLayout()
        la.addLayout(linha)
        linha.addWidget(QtWidgets.QLabel("<b>Anel</b> (clique: LED escolhe/acende, fotodíodo exclui; "
                                         "laranja: fotodíodo ignorado nesta medida)"))
        linha.addStretch()
        self.cb_raios = _combo(MODOS_RAIOS)
        self.cb_raios.currentIndexChanged.connect(lambda *_: self._desenhar_raios())
        linha.addWidget(self.cb_raios)
        self.vista_anel = VistaAnel(self.anel)
        self.vista_anel.led_clicado.connect(self.clicar_led)
        self.vista_anel.fd_clicado.connect(self.clicar_fd)
        la.addWidget(self.vista_anel, 1)
        la.addWidget(QtWidgets.QLabel("Raio verde: luz passou (T ≈ 1). Vermelho: bloqueado (T ≈ 0). "
                                      "Cinza no anel: objeto do simulador."))
        divisor.addWidget(caixa_anel)

        # reconstrucao
        caixa_rec = QtWidgets.QWidget()
        lr = QtWidgets.QVBoxLayout(caixa_rec)
        linha = QtWidgets.QHBoxLayout()
        lr.addLayout(linha)
        self.cb_metodo = _combo(METODOS)
        self.cb_res = _combo(["16", "24", "32", "48"])
        self.cb_res.setCurrentText("32")
        self.sp_iter = _spin(1, 200, 20)
        self.sp_limiar = _spin(0.1, 0.9, 0.5, 0.05, decimais=2)
        self.bt_animar = QtWidgets.QPushButton("Animar SART", clicked=self.animar_sart)
        self.bt_retro = QtWidgets.QPushButton("Retroprojeção LED a LED", clicked=self.retroprojetar_por_led)
        self.bt_retro.setToolTip("Mostra a imagem nascendo do sinograma: a sombra de cada LED é espalhada "
                                 "ao longo dos seus raios, um LED por vez.")
        self.chk_forma = QtWidgets.QCheckBox("Forma ajustada", checked=True)
        for rotulo, w in (("Método:", self.cb_metodo), ("Pixels:", self.cb_res), ("Iterações:", self.sp_iter),
                          ("Limiar da silhueta:", self.sp_limiar)):
            linha.addWidget(QtWidgets.QLabel(rotulo))
            linha.addWidget(w)
        linha.addWidget(self.bt_animar)
        linha.addWidget(self.bt_retro)
        linha.addWidget(self.chk_forma)
        linha.addStretch()
        for w in (self.cb_metodo, self.cb_res):
            w.currentIndexChanged.connect(lambda *_: self.atualizar_reconstrucao())
        for w in (self.sp_iter, self.sp_limiar):
            w.valueChanged.connect(lambda *_: self.atualizar_reconstrucao())
        self.chk_forma.toggled.connect(lambda *_: self._desenhar_ajuste())
        self.vista_img = VistaImagem(self.anel)
        lr.addWidget(self.vista_img, 1)
        self.lb_rotulo = QtWidgets.QLabel("—")
        f = self.lb_rotulo.font()
        f.setPointSize(16)
        f.setBold(True)
        self.lb_rotulo.setFont(f)
        self.lb_rotulo.setWordWrap(True)
        lr.addWidget(self.lb_rotulo)
        divisor.addWidget(caixa_rec)

        # paineis da direita
        self.abas = QtWidgets.QTabWidget()
        self.abas.setMinimumWidth(400)
        self.abas.addTab(self._aba_coleta(), "Coleta")
        self.abas.addTab(self._aba_cores(), "Cores")
        self.abas.addTab(self._aba_simulador(), "Simulador")
        self.abas.addTab(self._aba_calibracao(), "Calibração")
        self.registro = QtWidgets.QPlainTextEdit(readOnly=True)
        self.abas.addTab(self.registro, "Registro")
        divisor.addWidget(self.abas)
        divisor.setSizes([520, 560, 440])

        self.barra_progresso = QtWidgets.QProgressBar()
        self.barra_progresso.setMaximumWidth(260)
        self.statusBar().addPermanentWidget(self.barra_progresso)

    def _aba_coleta(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        form = QtWidgets.QFormLayout()
        lay.addLayout(form)
        self.ed_objeto = QtWidgets.QLineEdit("objeto")
        self.sp_n = _spin(1, 20, 3)
        self.sp_n_ref = _spin(1, 50, 8)
        self.sp_n_ref.setToolTip("Mais varreduras na calibração reduzem o ruído de todas as medidas da sessão.")
        self.sp_brilho = _spin(1, 255, 60)
        self.sel_cor = SeletorCor()
        self.sp_janela = _spin(2, 500, 20, sufixo=" ms")
        self.sp_espera = _spin(0, 1000, 30, sufixo=" ms")
        self.cb_escuro = _combo([("Uma vez por varredura", "VARREDURA"), ("A cada LED", "LED")])
        self.cb_leitura = _combo([("Rodízio entre canais", "RODIZIO"), ("Sequencial", "SEQUENCIAL")])
        self.ed_leds = QtWidgets.QLineEdit("1-16")
        self.chk_salvar = QtWidgets.QCheckBox("Gravar cada medida em dados\\sessoes")
        for rotulo, campo in (("Objeto no anel:", self.ed_objeto), ("Varreduras por objeto:", self.sp_n),
                              ("Varreduras da calibração:", self.sp_n_ref),
                              ("Brilho dos LEDs:", self.sp_brilho), ("Cor dos LEDs:", self.sel_cor),
                              ("Janela de média:", self.sp_janela), ("Espera após trocar o LED:", self.sp_espera),
                              ("Leitura do escuro:", self.cb_escuro), ("Leitura dos canais:", self.cb_leitura),
                              ("LEDs usados:", self.ed_leds)):
            form.addRow(rotulo, campo)
        form.addRow(self.chk_salvar)
        self.sel_cor.setToolTip("Cada cor tem sua calibração: ao trocar a cor, calibre de novo.")

        botoes = QtWidgets.QGridLayout()
        lay.addLayout(botoes)
        self.bt_ref = QtWidgets.QPushButton("Calibrar (anel vazio)", clicked=lambda: self.medir(True))
        self.bt_obj = QtWidgets.QPushButton("Iniciar tomografia", clicked=lambda: self.medir(False))
        self.bt_parar = QtWidgets.QPushButton("Parar", clicked=self.parar)
        self.bt_apagar = QtWidgets.QPushButton("Apagar LEDs", clicked=self.apagar_leds)
        f = self.bt_obj.font()
        f.setBold(True)
        self.bt_obj.setFont(f)
        botoes.addWidget(self.bt_ref, 0, 0)
        botoes.addWidget(self.bt_obj, 0, 1)
        botoes.addWidget(self.bt_parar, 1, 0)
        botoes.addWidget(self.bt_apagar, 1, 1)

        lay.addWidget(QtWidgets.QLabel("<b>Medidas desta sessão</b> (clique para rever; ★ = calibração)"))
        self.lista = QtWidgets.QListWidget()
        self.lista.itemClicked.connect(self.rever_medida)
        lay.addWidget(self.lista, 1)
        self.bt_usar_ref = QtWidgets.QPushButton("Usar a selecionada como calibração", clicked=self.usar_como_referencia)
        lay.addWidget(self.bt_usar_ref)
        leque = rc.sinograma(self.anel, np.ones((N, N))).ang_leque
        self.vista_sino = VistaMatriz("Sinograma: sombra 1 − T (linha = LED, cinza: fora da máscara)", "inferno",
                                      "ângulo do raio no leque (°)",
                                      [(c, f"{leque[c - 1]:+.0f}") for c in (1, 4, 7, 10, 13, 16)])
        self.vista_sino.setToolTip("Cada linha é uma projeção: a sombra vista pelos fotodíodos quando aquele "
                                   "LED acende. Um objeto fora do centro desenha uma onda (senoide) de linha a linha.")
        self.vista_sino.setMinimumHeight(230)
        lay.addWidget(self.vista_sino)
        return w

    def _aba_simulador(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        self.chk_defeitos = QtWidgets.QCheckBox("Usar os defeitos e o ruído da placa real", checked=REF_PADRAO.exists())
        self.chk_defeitos.setToolTip(f"Calibração real usada: {REF_PADRAO.name}")
        self.chk_defeitos.toggled.connect(lambda *_: self.cb_fonte.currentText() == "Simulador" and self.criar_simulador())
        lay.addWidget(self.chk_defeitos)
        form = QtWidgets.QFormLayout()
        lay.addLayout(form)
        self.cb_forma = _combo(FORMAS_SIM)
        self.sp_cx = _spin(-30, 30, 0, 1, " mm", 1)
        self.sp_cy = _spin(-30, 30, 0, 1, " mm", 1)
        self.sp_tam = _spin(2, 60, 20, 1, " mm", 1)
        self.sp_alt = _spin(2, 60, 10, 1, " mm", 1)
        self.sp_ang = _spin(-180, 180, 0, 5, "°", 0)
        self.sp_opac = _spin(0.05, 1.0, 1.0, 0.05, decimais=2)
        self.cb_filtro = _combo(FILTROS)
        self.cb_filtro.setToolTip("Material colorido: deixa passar cada cor numa fração diferente "
                                  "(a opacidade acima vale só sem filtro). Compare na aba Cores.")
        for rotulo, campo in (("Forma:", self.cb_forma), ("Centro x:", self.sp_cx), ("Centro y:", self.sp_cy),
                              ("Diâmetro / lado / largura:", self.sp_tam), ("Altura (retângulo, elipse):", self.sp_alt),
                              ("Rotação:", self.sp_ang), ("Opacidade:", self.sp_opac), ("Filtro de cor:", self.cb_filtro)):
            form.addRow(rotulo, campo)
        linha = QtWidgets.QHBoxLayout()
        linha.addWidget(QtWidgets.QPushButton("Colocar no anel", clicked=self.adicionar_forma))
        linha.addWidget(QtWidgets.QPushButton("Esvaziar o anel", clicked=self.limpar_formas))
        lay.addLayout(linha)
        self.lista_formas = QtWidgets.QListWidget()
        lay.addWidget(self.lista_formas, 1)
        lay.addWidget(QtWidgets.QLabel("Depois de montar o objeto, use “Iniciar tomografia” na aba Coleta.\n"
                                       "O brilho escolhido na coleta muda o sinal, mas não o ruído."))
        return w

    def _aba_cores(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        explica = QtWidgets.QLabel("Repete a calibração e a tomografia em várias cores de LED. O WS2812B só tem "
                                   "emissores vermelho, verde e azul: as demais cores são misturas deles.")
        explica.setWordWrap(True)
        lay.addWidget(explica)
        linha = QtWidgets.QHBoxLayout()
        lay.addLayout(linha)
        self.sel_cor_lista = SeletorCor(CORES_PRONTAS["Amarelo"])
        linha.addWidget(self.sel_cor_lista, 1)
        linha.addWidget(QtWidgets.QPushButton("Adicionar", clicked=lambda: self._adicionar_cor(self.sel_cor_lista.cor())))
        linha.addWidget(QtWidgets.QPushButton("Remover", clicked=self._remover_cor))
        self.lista_cores = QtWidgets.QListWidget()
        self.lista_cores.setMaximumHeight(110)
        lay.addWidget(self.lista_cores)
        for nome in CORES_INICIAIS:
            self._adicionar_cor(CORES_PRONTAS[nome])
        form = QtWidgets.QFormLayout()
        lay.addLayout(form)
        self.sp_n_cor = _spin(1, 20, 3)
        form.addRow("Varreduras por cor:", self.sp_n_cor)
        botoes = QtWidgets.QHBoxLayout()
        lay.addLayout(botoes)
        self.bt_cal_cores = QtWidgets.QPushButton("Calibrar nas cores", clicked=lambda: self.medir_cores(False))
        self.bt_tomo_cores = QtWidgets.QPushButton("Tomografia nas cores", clicked=lambda: self.medir_cores(True))
        botoes.addWidget(self.bt_cal_cores)
        botoes.addWidget(self.bt_tomo_cores)
        self.lb_cores = QtWidgets.QLabel("Calibre com o anel vazio nas cores da lista.")
        self.lb_cores.setWordWrap(True)
        f = self.lb_cores.font()
        f.setBold(True)
        self.lb_cores.setFont(f)
        lay.addWidget(self.lb_cores)

        self.graf_sinal = pg.PlotWidget(title="Sinal na calibração (mediana entre os LEDs)")
        self.graf_sinal.setLabel("left", "mV")
        self.graf_sinal.setLabel("bottom", "fotodíodo")
        self.graf_sinal.setMinimumHeight(170)
        self.graf_sinal.getAxis("bottom").setTicks([[(k, str(k)) for k in (1, 4, 8, 12, 16)]])
        lay.addWidget(self.graf_sinal)
        self.graf_T = pg.PlotWidget(title="Luz que atravessa o objeto (T médio nos raios bloqueados)")
        self.graf_T.setLabel("left", "T")
        self.graf_T.setYRange(0, 1)
        self.graf_T.setMinimumHeight(150)
        lay.addWidget(self.graf_T)
        caixa = QtWidgets.QWidget()
        self.grade_cores = QtWidgets.QGridLayout(caixa)
        lay.addWidget(caixa)
        lay.addStretch()
        rolagem = QtWidgets.QScrollArea()
        rolagem.setWidgetResizable(True)
        rolagem.setWidget(w)
        return rolagem

    def _aba_calibracao(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        form = QtWidgets.QFormLayout()
        lay.addLayout(form)
        self.sp_cegos = _spin(1, 4, 1)
        self.sp_limiar_mv = _spin(5, 300, 30, 5, " mV")
        self.sp_instavel = _spin(5, 100, 15, 5, " %")
        form.addRow("Fotodíodos cegos de cada lado do LED:", self.sp_cegos)
        form.addRow("Sinal mínimo na calibração:", self.sp_limiar_mv)
        form.addRow("Variação máxima entre varreduras:", self.sp_instavel)
        for s in (self.sp_cegos, self.sp_limiar_mv, self.sp_instavel):
            s.valueChanged.connect(lambda *_: self.atualizar_mascara())
        lay.addWidget(QtWidgets.QPushButton("Incluir de volta todos os fotodíodos", clicked=self.restaurar_fds))
        self.lb_mascara = QtWidgets.QLabel("Sem calibração.")
        self.lb_mascara.setWordWrap(True)
        lay.addWidget(self.lb_mascara)
        self.tabela = QtWidgets.QTableWidget(N, 4)
        self.tabela.setHorizontalHeaderLabels(["Fotodíodo", "GPIO", "Raios válidos", "Situação"])
        self.tabela.verticalHeader().setVisible(False)
        self.tabela.horizontalHeader().setStretchLastSection(True)
        self.tabela.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        lay.addWidget(self.tabela, 1)
        self.matriz_ref = VistaMatriz("Calibração: aceso − escuro (mV)", "inferno")
        self.matriz_ref.setMinimumHeight(230)
        lay.addWidget(self.matriz_ref)
        return w

    # ================================================================ utilidades
    def log(self, msg: str):
        self.registro.appendPlainText(f"{datetime.now():%H:%M:%S}  {msg}")
        self.statusBar().showMessage(msg, 8000)

    def _rodar(self, funcao, *args, pronto=None, progresso=None, falhou=None):
        t = Tarefa(funcao, *args)
        if pronto:
            t.pronto.connect(pronto)
        if progresso:
            t.progresso.connect(progresso)
        t.falhou.connect(falhou or (lambda m: self.log(f"Erro: {m}")))
        t.finished.connect(lambda: self._tarefas.discard(t))
        self._tarefas.add(t)
        t.start()
        return t

    def _atualizar_botoes(self):
        livre = self.fonte is not None and not self.ocupado
        self.bt_ref.setEnabled(livre)
        self.bt_obj.setEnabled(livre and self.ref is not None)
        self.bt_cal_cores.setEnabled(livre)
        self.bt_tomo_cores.setEnabled(livre and bool(self._cores_da_lista())
                                      and all(c in self.refs_cor for c in self._cores_da_lista()))
        self.bt_parar.setEnabled(self.ocupado)
        self.bt_apagar.setEnabled(isinstance(self.fonte, FontePlaca) and not self.ocupado)
        placa = self.cb_fonte.currentText() == "Placa"
        self.bt_conectar.setEnabled(placa and not self.ocupado)
        self.ed_porta.setEnabled(placa)

    def parametros(self) -> dict:
        return {"brilho": self.sp_brilho.value(), "cor": self.sel_cor.cor(),
                "janela": self.sp_janela.value(), "espera": self.sp_espera.value(),
                "escuro": self.cb_escuro.currentData(), "leitura": self.cb_leitura.currentData(),
                "leds": self.ed_leds.text().strip() or "1-16"}

    # ================================================================ fontes
    def trocar_fonte(self, nome: str):
        if self.fonte is not None:
            self.fonte.fechar()
            self.fonte = None
        self.vista_anel.mostrar_formas([])
        if nome == "Simulador":
            self.chk_salvar.setChecked(False)
            self.criar_simulador()
        elif nome == "Placa":
            self.chk_salvar.setChecked(True)
            self.log("Fonte: placa. Clique em Conectar (porta vazia = detectar).")
        else:
            self.log("Fonte: arquivo. Use “Abrir medidas…” (as de anel “vazio” viram calibração).")
        self._atualizar_botoes()

    def criar_simulador(self):
        real = self.chk_defeitos.isChecked() and REF_PADRAO.exists()
        self.fonte = FonteSimulador(REF_PADRAO if real else None)
        self.fonte.formas = list(self.formas_sim)
        self.vista_anel.mostrar_formas([f.contorno() for f in self.formas_sim])
        self.log("Simulador " + ("com os defeitos da placa real" if real else "com anel ideal")
                 + ": calibrando com o anel vazio.")
        self.ref = None
        self.medir(True)

    def conectar(self):
        if self.ocupado:
            return
        self.ocupado = True
        self._atualizar_botoes()
        self.log("Conectando à placa…")

        def ok(fonte):
            self.ocupado = False
            if self.cb_fonte.currentText() != "Placa":
                fonte.fechar()
                return
            self.fonte = fonte
            self.log(f"Placa em {fonte.placa.porta}, firmware {fonte.placa.versao_firmware}. "
                     "Calibre com o anel vazio.")
            self._atualizar_botoes()

        def erro(m):
            self.ocupado = False
            self.log(f"Não foi possível conectar: {m}")
            self._atualizar_botoes()

        self._rodar(FontePlaca.conectar, self.ed_porta.text().strip(), pronto=ok, falhou=erro)

    # ================================================================ medidas
    def medir(self, referencia: bool):
        if self.fonte is None or self.ocupado:
            return
        n_leds = self._n_leds()
        if n_leds is None:
            return
        cor = self.sel_cor.cor()
        if not referencia and self.cor_ref is not None and cor != self.cor_ref:
            QtWidgets.QMessageBox.warning(
                self, "Cor diferente da calibração",
                f"A calibração foi feita em {nome_cor(self.cor_ref)} e a cor escolhida é {nome_cor(cor)}. "
                f"Calibre de novo nesta cor ou volte para {nome_cor(self.cor_ref)}.")
            return
        n = self.sp_n_ref.value() if referencia else self.sp_n.value()
        self.ocupado = True
        self._atualizar_botoes()
        self._passos = 0
        self.barra_progresso.setRange(0, n * n_leds)
        self.barra_progresso.setValue(0)
        self.T_vivo = np.full((N, N), np.nan)
        self.log(("Calibração" if referencia else "Tomografia") + f": {n} varredura(s)…")

        def erro(m):
            self.ocupado = False
            self.vista_anel.acender(None)
            self.log(f"Medida interrompida: {m}")
            self._atualizar_botoes()

        self._rodar(self.fonte.medir, n, self.parametros(), not referencia, progresso=self._ao_progresso,
                    pronto=lambda v: self._ao_medir(v, referencia), falhou=erro)

    def _n_leds(self) -> int | None:
        try:
            return len(leds_da_lista(self.ed_leds.text() or "1-16"))
        except ValueError as e:
            self.log(str(e))
            return None

    def _ao_progresso(self, msg: dict):
        self._passos += 1
        self.barra_progresso.setValue(self._passos)
        i = int(msg["led"]) - 1
        self.vista_anel.acender(i)
        if self.ref is not None and self.mascara is not None:
            with np.errstate(divide="ignore", invalid="ignore"):
                self.T_vivo[i] = np.clip((np.array(msg["a"]) - np.array(msg["e"])) / self.ref.dif[i], 0, 1)
            modo = self.cb_raios.currentData()
            self.vista_anel.mostrar_raios(self.T_vivo, self.mascara.valido, "led" if modo == "nenhum" else modo, i)
            # o sinograma se preenche linha a linha, enquanto os LEDs acendem
            self.vista_sino.mostrar(rc.sinograma(self.anel, np.where(self.mascara.valido, self.T_vivo, np.nan)).sombra, 0, 1)
            self.vista_sino.destacar_linha(i)

    def _ao_medir(self, v: Varredura, referencia: bool):
        self.ocupado = False
        self.vista_anel.acender(None)
        self.vista_sino.destacar_linha(None)
        v.objeto = "vazio" if referencia else (self.ed_objeto.text().strip() or "objeto")
        if not referencia and self.formas_sim and isinstance(self.fonte, FonteSimulador):
            v.observacao = "simulado: " + ", ".join(self._descrever_forma(f) for f in self.formas_sim)
        caminho = self._gravar(v, v.objeto)
        self._adicionar_historico(v, caminho, self.fonte.nome if self.fonte else "")
        self._mostrar_ambiente(v)
        # a nova referencia e comparada com a anterior (se houver); objetos, com a atual
        avisos = verificar_leds(v, self.ref, self.mascara if self.ref is not None else None)
        if avisos:
            for a in avisos:
                self.log("Atenção: " + a)
            QtWidgets.QMessageBox.warning(self, "Problema nos LEDs", "\n\n".join(avisos))
        estado = " (interrompida)" if v.abortado else ""
        self.log(f"Medida “{v.objeto}” pronta{estado}: {v.tempo_total_ms / 1000:.1f} s"
                 + (f", gravada em {caminho.name}" if caminho else ""))
        if referencia:
            self.definir_referencia([v])
        else:
            self.atual = v
            self.processar()
        self._atualizar_botoes()

    def parar(self):
        if self.fonte is not None:
            self.fonte.parar()
            self.log("Pedido de parada enviado.")

    def apagar_leds(self):
        if isinstance(self.fonte, FontePlaca) and not self.ocupado:
            self._rodar(lambda _a: self.fonte.apagar())
        self.vista_anel.acender(None)

    def _mostrar_ambiente(self, v: Varredura):
        amb = v.ambiente
        if amb is None:
            self.lb_ambiente.setText("Luz ambiente: — (simulador)" if isinstance(self.fonte, FonteSimulador)
                                     else "Luz ambiente: —")
            self.lb_ambiente.setStyleSheet("")
            return
        if self.ref is not None and self.mascara is not None:
            base = np.nanmedian(self.ref.escuro, axis=0)
            usados = self.mascara.valido.any(axis=0)
            delta = float(np.nanmax((amb.media - base)[usados])) if usados.any() else float("nan")
            cor = "green" if delta < 20 else ("darkorange" if delta < 60 else "red")
            self.lb_ambiente.setText(f"Luz ambiente: {delta:+.0f} mV em relação à calibração")
            self.lb_ambiente.setStyleSheet(f"color: {cor}; font-weight: bold")
        else:
            self.lb_ambiente.setText(f"Luz ambiente: máx. {np.nanmax(amb.media):.0f} mV")
            self.lb_ambiente.setStyleSheet("")

    # ================================================================ historico e arquivos
    def _gravar(self, v: Varredura, nome: str) -> Path | None:
        """Grava na pasta da sessao, se a opcao estiver marcada."""
        if not self.chk_salvar.isChecked():
            return None
        if self.pasta is None:
            self.pasta = pasta_sessao(RAIZ / "dados" / "sessoes")
            self.lb_sessao.setText(f"Sessão: {self.pasta.name}")
        return v.salvar(proximo_arquivo(self.pasta, nome))

    @staticmethod
    def _cor_da_medida(v: Varredura) -> tuple | None:
        """Cor (r, g, b) gravada na medida; None se nao foi gravada."""
        cor = v.parametros.get("cor")
        if isinstance(cor, (list, tuple)) and len(cor) == 3:
            return tuple(int(round(float(c))) for c in cor)
        return None

    def _adicionar_historico(self, v: Varredura, caminho: Path | None, origem: str):
        self.historico.append({"v": v, "caminho": caminho})
        hora = v.momento[11:19] if len(v.momento) >= 19 else v.momento
        nome = caminho.name if caminho else v.objeto
        item = QtWidgets.QListWidgetItem(f"{hora}  {nome}  (n={v.n_varreduras}, {origem})")
        item.setData(QtCore.Qt.ItemDataRole.UserRole, len(self.historico) - 1)
        self.lista.addItem(item)
        self.lista.scrollToBottom()

    def _marcar_referencia(self, indices):
        for k in range(self.lista.count()):
            item = self.lista.item(k)
            texto = item.text().lstrip("★ ")
            item.setText(("★ " if item.data(QtCore.Qt.ItemDataRole.UserRole) in indices else "") + texto)

    def rever_medida(self, item):
        v = self.historico[item.data(QtCore.Qt.ItemDataRole.UserRole)]["v"]
        if v.objeto == "vazio":
            self.log("Medida do anel vazio: use “Usar a selecionada como calibração” para adotá-la.")
            return
        cor = self._cor_da_medida(v)
        if cor is not None and self.cor_ref is not None and cor != self.cor_ref:
            self.log(f"Essa medida foi feita em {nome_cor(cor)}, mas a calibração atual é em "
                     f"{nome_cor(self.cor_ref)}: use a calibração da mesma cor.")
            return
        self.atual = v
        self.processar()

    def usar_como_referencia(self):
        itens = self.lista.selectedItems()
        if itens:
            k = itens[0].data(QtCore.Qt.ItemDataRole.UserRole)
            self.definir_referencia([self.historico[k]["v"]], [k])

    def abrir_medidas(self):
        arquivos, _ = QtWidgets.QFileDialog.getOpenFileNames(self, "Abrir medidas", str(RAIZ / "dados"),
                                                             "Varreduras (*.json)")
        vazias, ultima = [], None
        for a in arquivos:
            try:
                v = Varredura.carregar(a)
            except Exception as e:
                self.log(f"{Path(a).name}: não é uma varredura ({e})")
                continue
            self._adicionar_historico(v, Path(a), "arquivo")
            if v.objeto == "vazio":
                vazias.append((v, len(self.historico) - 1))
            else:
                ultima = v
        if vazias:
            # so as calibracoes da mesma cor da ultima se juntam
            cor = self._cor_da_medida(vazias[-1][0])
            vazias = [(v, k) for v, k in vazias if self._cor_da_medida(v) == cor]
            self.definir_referencia([v for v, _ in vazias], [k for _, k in vazias])
        if ultima is not None:
            self.atual = ultima
            self.processar()

    # ================================================================ referencia e mascara
    def definir_referencia(self, varreduras, indices=None):
        nova = Referencia.de_varreduras(*varreduras)
        cor = self._cor_da_medida(varreduras[0])
        if self.ref is not None and self.mascara is not None and cor == self.cor_ref:
            c = comparar_referencias(nova, self.ref, self.mascara)
            if c["aviso"]:
                self.log(c["aviso"])
                QtWidgets.QMessageBox.warning(self, "Calibração mudou", c["aviso"])
        self.ref = nova
        self.cor_ref = cor
        if cor is not None:
            self.sel_cor.definir(cor)
        self._marcar_referencia(indices if indices is not None else [len(self.historico) - 1])
        self.atualizar_mascara()
        self._atualizar_botoes()

    def atualizar_mascara(self):
        if self.anel.vizinhos_cegos != self.sp_cegos.value():
            self.anel = Anel(vizinhos_cegos=self.sp_cegos.value())
        if self.ref is None:
            return
        self.mascara = construir_mascara(self.ref, self.anel, limiar_mv=self.sp_limiar_mv.value(),
                                         instavel_rel=self.sp_instavel.value() / 100,
                                         excluir_fd=[j + 1 for j in sorted(self.excl_fd)])
        m = self.mascara
        validos_fd = m.valido.sum(axis=0)
        self.vista_anel.definir_fotodiodos(validos_fd > 0, self.excl_fd)
        resumo = "; ".join(f"{motivo}: {n}" for motivo, n in m.resumo().items())
        self.lb_mascara.setText(f"<b>{int(m.valido.sum())} de 256 raios válidos.</b> Excluídos — {resumo}.")
        for j in range(N):
            motivos = [m.motivos[(i, j)] for i in range(N) if (i, j) in m.motivos and "ponto cego" not in m.motivos[(i, j)]]
            if j in self.excl_fd:
                situacao = "excluído pelo usuário"
            elif motivos and validos_fd[j] == 0:
                situacao = max(set(motivos), key=motivos.count)
            elif motivos:
                situacao = f"ok ({len(motivos)} raio(s) fora: {motivos[0]})"
            else:
                situacao = "ok"
            for c, texto in enumerate((str(j + 1), str(GPIO_DO_FD[j]), f"{validos_fd[j]} / {N}", situacao)):
                self.tabela.setItem(j, c, QtWidgets.QTableWidgetItem(texto))
        self.tabela.resizeColumnsToContents()
        self.matriz_ref.mostrar(self.ref.dif, 0, max(float(np.nanmax(self.ref.dif)), 1))
        self.processar()

    def restaurar_fds(self):
        self.excl_fd.clear()
        self.atualizar_mascara()

    # ================================================================ processamento
    def processar(self):
        self._parar_animacoes()
        self._definir_descartados(())
        poucos = self.mascara is not None and self.mascara.valido.sum() < MIN_RAIOS
        if self.ref is None or self.atual is None or self.mascara is None or poucos:
            self.T = None
            self._desenhar_raios()
            self.vista_sino.mostrar(None, 0, 1)
            self.vista_img.limpar()
            if poucos:
                texto = (f"Só {int(self.mascara.valido.sum())} raios válidos: calibre de novo "
                         "(verifique se os LEDs estão funcionando).")
            else:
                texto = "Calibre com o anel vazio e inicie a tomografia." if self.ref is None else "Coloque o objeto e inicie a tomografia."
            self.lb_rotulo.setText(texto)
            return
        self.T = transmissao(self.atual, self.ref, self.mascara)
        self._desenhar_raios()
        self.vista_sino.mostrar(rc.sinograma(self.anel, self.T).sombra, 0, 1)
        self.atualizar_reconstrucao()
        self.ajuste = None
        self._desenhar_ajuste()
        self.lb_rotulo.setText("Ajustando a forma…")
        self._timer_ajuste.start()

    def _valido(self) -> np.ndarray:
        """Raios validos da medida atual: a mascara da calibracao sem os fotodiodos inconsistentes."""
        v = self.mascara.valido.copy()
        v[:, list(self.descartados)] = False
        return v

    def _definir_descartados(self, descartados: tuple[int, ...]):
        self.descartados = descartados
        self.vista_anel.marcar_inconsistentes(descartados)

    def _desenhar_raios(self):
        valido = self._valido() if self.mascara is not None else None
        self.vista_anel.mostrar_raios(self.T, valido, self.cb_raios.currentData(), self.led_sel)

    def atualizar_reconstrucao(self, iteracoes: int | None = None):
        if self.T is None:
            return
        g = self.anel.grade(int(self.cb_res.currentText()))
        metodo = self.cb_metodo.currentData()
        valido = self._valido()
        if metodo == "lbp":
            img = rc.lbp(g, self.T, valido)
            sil = rc.limiarizar(img, self.sp_limiar.value())
        elif metodo == "sart":
            img = rc.sart(g, self.T, valido, iteracoes=iteracoes or self.sp_iter.value())
            sil = rc.limiarizar(img, self.sp_limiar.value())
        else:
            esc = rc.escultura(g, self.T, valido)
            img, sil = esc.imagem(), esc.ocupado
        self.vista_img.mostrar(img, g.extensao(), (0.0, max(float(img.max()), 1e-6)))
        d = descritores(sil, g.pixel_mm, g.x, g.y)
        # quantos objetos: pela escultura (a LBP limiarizada se parte nos rastros dos raios)
        sil_esc = sil if metodo == "escultura" else rc.escultura(g, self.T, valido).ocupado
        self._componentes = rc.contar_objetos(sil_esc)
        # detalhes tecnicos: vao para o Registro junto com o ajuste (a tela mostra so a frase)
        if d.componentes == 0:
            self._desc_texto = "silhueta vazia (nenhum raio bloqueado)"
        else:
            self._desc_texto = (
                f"silhueta ({self.cb_metodo.currentText().split(' (')[0]}): área {d.area_mm2:.0f} mm², "
                f"diâmetro equivalente {d.diametro_equivalente_mm:.0f} mm, circularidade {d.circularidade:.2f}, "
                f"alongamento {d.alongamento:.2f}, centro ({d.centro_mm[0]:+.0f}; {d.centro_mm[1]:+.0f}) mm, "
                f"objetos separados (escultura): {self._componentes}")

    def _parar_animacoes(self):
        if self._timer_retro.isActive():
            self._timer_retro.stop()
            self.vista_anel.acender(None)
            self.vista_sino.destacar_linha(None)
            self._desenhar_raios()
            self._desenhar_ajuste()
        self._timer_animacao.stop()

    def animar_sart(self):
        if self.T is None:
            return
        self._parar_animacoes()
        self.cb_metodo.setCurrentIndex(1)
        self._k_animacao = 0
        self._timer_animacao.start()

    def _passo_animacao(self):
        self._k_animacao += 1
        self.atualizar_reconstrucao(self._k_animacao)
        self.statusBar().showMessage(f"SART: iteração {self._k_animacao} de {self.sp_iter.value()}")
        if self._k_animacao >= self.sp_iter.value():
            self._timer_animacao.stop()

    def retroprojetar_por_led(self):
        """A imagem LBP somando um LED por vez, com a linha do sinograma correspondente."""
        if self.T is None:
            return
        self._parar_animacoes()
        self.cb_metodo.setCurrentIndex(0)
        self.vista_anel.mostrar_contorno(None)
        self.vista_img.mostrar_contorno(None)
        self._k_retro = -1
        self._timer_retro.start()
        self._passo_retro()

    def _passo_retro(self):
        self._k_retro += 1
        i = self._k_retro
        if i >= N:
            self._parar_animacoes()
            self.atualizar_reconstrucao()
            self.statusBar().showMessage("Retroprojeção completa: a imagem é a média das sombras dos 16 LEDs.", 10000)
            return
        g = self.anel.grade(int(self.cb_res.currentText()))
        ate_i = self._valido()
        ate_i[i + 1:] = False
        img = rc.lbp(g, self.T, ate_i)
        self.vista_img.mostrar(img, g.extensao(), (0.0, max(float(img.max()), 1e-6)))
        self.vista_anel.acender(i)
        self.vista_anel.mostrar_raios(self.T, self._valido(), "led", i)
        self.vista_sino.destacar_linha(i)
        n_raios = int(self._valido()[i].sum())
        self.statusBar().showMessage(f"Retroprojeção: LED {i + 1} de {N} ({n_raios} raios válidos). A sombra de "
                                     "cada raio é espalhada ao longo dele; onde as sombras se cruzam está o objeto.")

    # ---- ajuste de forma (em segundo plano) ----
    def _ajustar(self):
        if self.T is None:
            return
        self._id_ajuste += 1
        k = self._id_ajuste
        anel, T, valido = self.anel, self.T.copy(), self.mascara.valido.copy()
        sigma = incerteza(self.ref, self.atual.n_varreduras)
        self._rodar(lambda _a: ajustar(anel, T, valido, sigma=sigma), pronto=lambda r: self._ao_ajustar(k, r))

    def _ao_ajustar(self, k: int, resultados):
        if k != self._id_ajuste:
            return  # chegou um ajuste mais novo
        self.ajuste = melhor = resultados[0]
        descartados = tuple(j - 1 for j in melhor.descartados)
        if descartados != self.descartados:
            self._definir_descartados(descartados)
            self._desenhar_raios()
            self.atualizar_reconstrucao()   # imagens e contagem de objetos sem esses fotodiodos
            nomes = ", ".join(map(str, melhor.descartados))
            self.log(f"Fotodíodo(s) {nomes} não concorda(m) com os demais nesta medida (nenhuma forma explica "
                     "suas leituras) e foi(ram) ignorado(s) no ajuste e nas imagens. Sinais analógicos "
                     "são sensíveis a interferências; o anel mostra esses fotodíodos em laranja.")
        frase = descrever(melhor, self._componentes)
        self.lb_rotulo.setText(frase)
        outros = ", ".join(f"{a.modelo} {a.bic - melhor.bic:+.0f}" for a in resultados[1:])
        p = melhor.parametros
        self.log(f"Resultado: {frase} Detalhes: ajuste {melhor.rotulo}, centro ({p['cx']:+.1f}; {p['cy']:+.1f}) mm, "
                 f"opacidade {p['opacidade']:.2f}, erro médio em T {melhor.rms:.3f}; outros modelos "
                 f"(ΔBIC, maior = pior; o círculo é preferido se nenhum for melhor por mais de "
                 f"{PREFERENCIA_CIRCULO:.0f}): {outros}; {self._desc_texto}.")
        if not self._timer_retro.isActive():
            self._desenhar_ajuste()

    def _desenhar_ajuste(self):
        xy = self.ajuste.forma.contorno() if (self.ajuste is not None and self.chk_forma.isChecked()) else None
        self.vista_anel.mostrar_contorno(xy)
        self.vista_img.mostrar_contorno(xy)

    # ================================================================ comparacao de cores
    def _cores_da_lista(self) -> list[tuple]:
        return [self.lista_cores.item(k).data(QtCore.Qt.ItemDataRole.UserRole) for k in range(self.lista_cores.count())]

    def _adicionar_cor(self, cor):
        cor = tuple(int(c) for c in cor)
        if cor in self._cores_da_lista():
            return
        if self.lista_cores.count() >= MAX_CORES:
            self.log(f"A comparação aceita até {MAX_CORES} cores.")
            return
        item = QtWidgets.QListWidgetItem(SeletorCor._icone(cor), f"{nome_cor(cor)}  (R {cor[0]}, G {cor[1]}, B {cor[2]})")
        item.setData(QtCore.Qt.ItemDataRole.UserRole, cor)
        self.lista_cores.addItem(item)
        if hasattr(self, "bt_tomo_cores"):
            self._atualizar_botoes()

    def _remover_cor(self):
        for item in self.lista_cores.selectedItems():
            if self.lista_cores.count() > 2:
                self.lista_cores.takeItem(self.lista_cores.row(item))
            else:
                self.log("A comparação precisa de pelo menos 2 cores.")
        self._atualizar_botoes()

    def medir_cores(self, com_objeto: bool):
        """Calibracao (anel vazio) ou tomografia repetida em cada cor da lista."""
        if self.fonte is None or self.ocupado:
            return
        n_leds = self._n_leds()
        if n_leds is None:
            return
        cores = self._cores_da_lista()
        n = self.sp_n_cor.value()
        self.ocupado = True
        self._atualizar_botoes()
        self._passos = 0
        self.barra_progresso.setRange(0, n * n_leds * len(cores))
        self.barra_progresso.setValue(0)
        self.log(("Tomografia" if com_objeto else "Calibração") + f" em {len(cores)} cores: "
                 + ", ".join(map(nome_cor, cores)) + "…")
        fonte, base = self.fonte, self.parametros()

        def sequencia(avisar):
            feitas = []
            for cor in cores:
                v = fonte.medir(avisar, n, dict(base, cor=cor), com_objeto)
                feitas.append((cor, v))
                if v.abortado:
                    break
            return feitas

        def progresso(msg):
            self._passos += 1
            self.barra_progresso.setValue(self._passos)
            self.vista_anel.acender(int(msg["led"]) - 1)

        def erro(m):
            self.ocupado = False
            self.vista_anel.acender(None)
            self.log(f"Medida interrompida: {m}")
            self._atualizar_botoes()

        self._rodar(sequencia, progresso=progresso, pronto=lambda r: self._ao_medir_cores(r, com_objeto), falhou=erro)

    def _ao_medir_cores(self, feitas, com_objeto: bool):
        self.ocupado = False
        self.vista_anel.acender(None)
        objeto = (self.ed_objeto.text().strip() or "objeto") if com_objeto else "vazio"
        completas = {}
        for cor, v in feitas:
            v.objeto = objeto
            caminho = self._gravar(v, f"{objeto}_{nome_cor(cor)}")
            self._adicionar_historico(v, caminho, f"{self.fonte.nome if self.fonte else ''}, {nome_cor(cor)}")
            if not v.abortado:
                completas[cor] = v
        if len(completas) < len(feitas) or not completas:
            self.log("Sequência de cores interrompida: só as cores completas foram usadas.")
        if com_objeto:
            self.medidas_cor = completas
            self._mostrar_transmissao_cores()
        else:
            self.refs_cor = {c: Referencia.de_varreduras(v) for c, v in completas.items()}
            self.medidas_cor = {}
            self._mostrar_sinal_cores()
        self._atualizar_botoes()

    def _mostrar_sinal_cores(self):
        self.graf_sinal.clear()
        self.graf_sinal.addLegend(offset=(5, 5))
        self.graf_T.clear()
        self._limpar_imagens_cores()
        medias = {}
        for cor, ref in self.refs_cor.items():
            sinal = np.nanmedian(ref.dif, axis=0)
            medias[cor] = float(np.nanmedian(sinal))
            tela = cor_na_tela(cor)
            self.graf_sinal.plot(np.arange(1, N + 1), sinal, pen=pg.mkPen(tela, width=2), symbol="o", symbolSize=6,
                                 symbolBrush=tela, name=nome_cor(cor))
        if medias:
            alta, baixa = max(medias, key=medias.get), min(medias, key=medias.get)
            self.lb_cores.setText(f"Calibração: maior sinal no {nome_cor(alta)} ({medias[alta]:.0f} mV), "
                                  f"menor no {nome_cor(baixa)} ({medias[baixa]:.0f} mV). Agora coloque o objeto.")

    def _limpar_imagens_cores(self):
        while self.grade_cores.count():
            w = self.grade_cores.takeAt(0).widget()
            if w is not None:
                w.deleteLater()

    def _mostrar_transmissao_cores(self):
        self.graf_T.clear()
        self._limpar_imagens_cores()
        if not self.medidas_cor:
            return
        Ts, mascaras = {}, {}
        for cor, v in self.medidas_cor.items():
            ref = self.refs_cor[cor]
            mascaras[cor] = construir_mascara(ref, self.anel, limiar_mv=self.sp_limiar_mv.value(),
                                              instavel_rel=self.sp_instavel.value() / 100,
                                              excluir_fd=[j + 1 for j in sorted(self.excl_fd)])
            Ts[cor] = transmissao(v, ref, mascaras[cor])
        # raios bloqueados: validos em todas as cores e com sombra em pelo menos uma
        # (cada cor faz a media nos que forem validos nela: o azul, de sinal fraco, perde raios)
        pilha = np.stack(list(Ts.values()))
        validos_em_alguma = ~np.isnan(pilha).all(axis=0)
        bloqueados = validos_em_alguma & (np.nanmin(np.where(np.isnan(pilha), np.inf, pilha), axis=0) < 0.5)
        cores = list(Ts)
        medias = {c: float(np.mean(Ts[c][bloqueados & mascaras[c].valido]))
                  for c in cores if (bloqueados & mascaras[c].valido).any()}
        if not medias:
            self.lb_cores.setText("Nenhum raio bloqueado em nenhuma cor: o anel está vazio?")
        else:
            cores_T = [c for c in cores if c in medias]
            barras = pg.BarGraphItem(x=np.arange(len(cores_T)), height=[medias[c] for c in cores_T], width=0.6,
                                     brushes=[cor_na_tela(c) for c in cores_T], pen=pg.mkPen("k"))
            self.graf_T.addItem(barras)
            self.graf_T.getAxis("bottom").setTicks([[(k, nome_cor(c)) for k, c in enumerate(cores_T)]])
            self.graf_T.setYRange(0, 1)
            mais, menos = max(medias, key=medias.get), min(medias, key=medias.get)
            if medias[mais] - medias[menos] < 0.1:
                texto = f"O objeto bloqueia todas as cores por igual (T ≈ {np.mean(list(medias.values())):.2f})."
            else:
                texto = (f"O objeto deixa passar mais o {nome_cor(mais)} (T {medias[mais]:.2f}) "
                         f"e menos o {nome_cor(menos)} (T {medias[menos]:.2f}).")
            self.lb_cores.setText(texto)
            self.log("Cores: " + texto + " T médio por cor: "
                     + ", ".join(f"{nome_cor(c)} {medias[c]:.2f} ({int((bloqueados & mascaras[c].valido).sum())} raios)"
                                 for c in cores_T) + ".")
        # uma imagem SART por cor, na mesma escala
        g = self.anel.grade(int(self.cb_res.currentText()))
        imagens = {c: rc.sart(g, Ts[c], mascaras[c].valido) for c in cores if mascaras[c].valido.sum() >= MIN_RAIOS}
        topo = max([float(img.max()) for img in imagens.values()] + [1e-6])
        for k, cor in enumerate(cores):
            if cor in imagens:
                vista = VistaImagem(self.anel)
                vista.getPlotItem().hideAxis("left")
                vista.getPlotItem().hideAxis("bottom")
                vista.setTitle(nome_cor(cor), size="9pt")
                vista.mostrar(imagens[cor], g.extensao(), (0.0, topo))
            else:
                vista = QtWidgets.QLabel(f"{nome_cor(cor)}: só {int(mascaras[cor].valido.sum())} raios válidos "
                                         "(sinal fraco nesta cor)")
                vista.setWordWrap(True)
            vista.setFixedHeight(190)
            self.grade_cores.addWidget(vista, k // 2, k % 2)

    # ================================================================ cliques no anel
    def clicar_led(self, i: int):
        self.led_sel = None if self.led_sel == i else i
        if self.led_sel is not None and self.cb_raios.currentData() == "todos":
            self.cb_raios.setCurrentIndex(1)
        self._desenhar_raios()
        if isinstance(self.fonte, FontePlaca) and not self.ocupado:
            fonte = self.fonte
            if self.led_sel is None:
                self._rodar(lambda _a: fonte.apagar())
            else:
                self._rodar(lambda _a: fonte.led(i))
        self.vista_anel.acender(self.led_sel)
        if self.led_sel is not None:
            self.statusBar().showMessage(f"LED {i + 1} escolhido" + (" e aceso" if isinstance(self.fonte, FontePlaca) else ""))

    def clicar_fd(self, j: int):
        self.excl_fd ^= {j}
        self.log(f"Fotodíodo {j + 1} " + ("excluído" if j in self.excl_fd else "incluído de volta"))
        self.atualizar_mascara()

    # ================================================================ simulador
    def _forma_do_formulario(self):
        cx, cy, tam, alt = self.sp_cx.value(), self.sp_cy.value(), self.sp_tam.value(), self.sp_alt.value()
        ang, op = np.radians(self.sp_ang.value()), self.sp_opac.value()
        tipo = self.cb_forma.currentText()
        if tipo == "Círculo":
            f = Circulo(cx, cy, tam / 2, op)
        elif tipo == "Quadrado":
            f = Retangulo(cx, cy, tam, tam, ang, op)
        elif tipo == "Retângulo":
            f = Retangulo(cx, cy, tam, alt, ang, op)
        elif tipo == "Elipse":
            f = Elipse(cx, cy, tam / 2, alt / 2, ang, op)
        else:
            f = Triangulo(cx, cy, tam, ang, op)
        f.transmissao_rgb = self.cb_filtro.currentData()
        if f.transmissao_rgb is not None:
            f.filtro = self.cb_filtro.currentText().lower()
        return f

    @staticmethod
    def _descrever_forma(f) -> str:
        nome = {"circulo": "círculo", "retangulo": "retângulo", "elipse": "elipse", "triangulo": "triângulo"}.get(f.nome, f.nome)
        filtro = f", {f.filtro}" if f.transmissao_rgb is not None else ""
        return f"{nome} em ({f.cx:+.0f}; {f.cy:+.0f}) mm, área {f.area():.0f} mm²{filtro}"

    def adicionar_forma(self):
        f = self._forma_do_formulario()
        if np.max(np.hypot(*f.contorno().T)) > self.anel.raio - 1:
            self.log("A forma não cabe no anel (75 mm de diâmetro).")
            return
        self.formas_sim.append(f)
        self.lista_formas.addItem(self._descrever_forma(f))
        self._sincronizar_formas()

    def limpar_formas(self):
        self.formas_sim.clear()
        self.lista_formas.clear()
        self._sincronizar_formas()

    def _sincronizar_formas(self):
        if isinstance(self.fonte, FonteSimulador):
            self.fonte.formas = list(self.formas_sim)
            self.vista_anel.mostrar_formas([f.contorno() for f in self.formas_sim])

    # ================================================================ fechar
    def closeEvent(self, ev: QtGui.QCloseEvent):
        self._timer_animacao.stop()
        self._timer_retro.stop()
        if self.fonte is not None:
            self.fonte.parar()
        for t in list(self._tarefas):
            t.wait(3000)
        if self.fonte is not None:
            self.fonte.fechar()
        super().closeEvent(ev)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Tomógrafo óptico educacional")
    ap.add_argument("--fonte", choices=["Simulador", "Placa", "Arquivo"], default="Simulador")
    a = ap.parse_args(argv)
    pg.setConfigOptions(imageAxisOrder="row-major", antialias=True, background="w", foreground="k")
    app = QtWidgets.QApplication(sys.argv[:1])
    janela = JanelaPrincipal(a.fonte)
    janela.show()
    return app.exec()
