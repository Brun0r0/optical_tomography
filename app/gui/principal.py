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
from nucleo.formas import Circulo, Elipse, Retangulo, Triangulo, ajustar, descritores

from .fontes import FontePlaca, FonteSimulador, Tarefa
from .vistas import VistaAnel, VistaImagem, VistaMatriz

RAIZ = Path(__file__).resolve().parents[2]
REF_PADRAO = RAIZ / "dados" / "validacao_firmware" / "rodizio_j20_escuro_varredura_n3.json"
GPIO_DO_FD = [7, 6, 5, 4, 2, 1, 15, 16, 17, 8, 13, 14, 12, 11, 10, 9]
CORES = {"Branco": (255, 255, 255), "Vermelho": (255, 0, 0), "Verde": (0, 255, 0), "Azul": (0, 0, 255)}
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

        self._montar()
        self._timer_ajuste = QtCore.QTimer(self, singleShot=True, interval=250, timeout=self._ajustar)
        self._timer_animacao = QtCore.QTimer(self, interval=180, timeout=self._passo_animacao)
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
        linha.addWidget(QtWidgets.QLabel("<b>Anel</b> (clique: LED escolhe/acende, fotodíodo exclui)"))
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
        self.chk_forma = QtWidgets.QCheckBox("Forma ajustada", checked=True)
        for rotulo, w in (("Método:", self.cb_metodo), ("Pixels:", self.cb_res), ("Iterações:", self.sp_iter),
                          ("Limiar da silhueta:", self.sp_limiar)):
            linha.addWidget(QtWidgets.QLabel(rotulo))
            linha.addWidget(w)
        linha.addWidget(self.bt_animar)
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
        lr.addWidget(self.lb_rotulo)
        self.lb_modelos = QtWidgets.QLabel("")
        self.lb_desc = QtWidgets.QLabel("")
        for lb in (self.lb_modelos, self.lb_desc):
            lb.setWordWrap(True)
            lr.addWidget(lb)
        divisor.addWidget(caixa_rec)

        # paineis da direita
        self.abas = QtWidgets.QTabWidget()
        self.abas.setMinimumWidth(400)
        self.abas.addTab(self._aba_coleta(), "Coleta")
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
        self.sp_n_ref.setToolTip("Mais varreduras na referência reduzem o ruído de todas as medidas da sessão.")
        self.sp_brilho = _spin(1, 255, 60)
        self.cb_cor = _combo(list(CORES))
        self.sp_janela = _spin(2, 500, 20, sufixo=" ms")
        self.sp_espera = _spin(0, 1000, 30, sufixo=" ms")
        self.cb_escuro = _combo([("Uma vez por varredura", "VARREDURA"), ("A cada LED", "LED")])
        self.cb_leitura = _combo([("Rodízio entre canais", "RODIZIO"), ("Sequencial", "SEQUENCIAL")])
        self.ed_leds = QtWidgets.QLineEdit("1-16")
        self.chk_salvar = QtWidgets.QCheckBox("Gravar cada medida em dados\\sessoes")
        for rotulo, campo in (("Objeto no anel:", self.ed_objeto), ("Varreduras por objeto:", self.sp_n),
                              ("Varreduras da referência:", self.sp_n_ref),
                              ("Brilho dos LEDs:", self.sp_brilho), ("Cor:", self.cb_cor),
                              ("Janela de média:", self.sp_janela), ("Espera após trocar o LED:", self.sp_espera),
                              ("Leitura do escuro:", self.cb_escuro), ("Leitura dos canais:", self.cb_leitura),
                              ("LEDs usados:", self.ed_leds)):
            form.addRow(rotulo, campo)
        form.addRow(self.chk_salvar)
        self.cb_cor.setToolTip("O anel foi calibrado com luz branca.")

        botoes = QtWidgets.QGridLayout()
        lay.addLayout(botoes)
        self.bt_ref = QtWidgets.QPushButton("Medir referência (anel vazio)", clicked=lambda: self.medir(True))
        self.bt_obj = QtWidgets.QPushButton("Medir objeto", clicked=lambda: self.medir(False))
        self.bt_parar = QtWidgets.QPushButton("Parar", clicked=self.parar)
        self.bt_apagar = QtWidgets.QPushButton("Apagar LEDs", clicked=self.apagar_leds)
        f = self.bt_obj.font()
        f.setBold(True)
        self.bt_obj.setFont(f)
        botoes.addWidget(self.bt_ref, 0, 0)
        botoes.addWidget(self.bt_obj, 0, 1)
        botoes.addWidget(self.bt_parar, 1, 0)
        botoes.addWidget(self.bt_apagar, 1, 1)

        lay.addWidget(QtWidgets.QLabel("<b>Medidas desta sessão</b> (clique para rever; ★ = referência)"))
        self.lista = QtWidgets.QListWidget()
        self.lista.itemClicked.connect(self.rever_medida)
        lay.addWidget(self.lista, 1)
        self.bt_usar_ref = QtWidgets.QPushButton("Usar a selecionada como referência", clicked=self.usar_como_referencia)
        lay.addWidget(self.bt_usar_ref)
        self.matriz_T = VistaMatriz("Transmissão T por raio (cinza: fora da máscara)", "viridis")
        self.matriz_T.setMinimumHeight(230)
        lay.addWidget(self.matriz_T)
        return w

    def _aba_simulador(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        self.chk_defeitos = QtWidgets.QCheckBox("Usar os defeitos e o ruído da placa real", checked=REF_PADRAO.exists())
        self.chk_defeitos.setToolTip(f"Referência: {REF_PADRAO.name}")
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
        for rotulo, campo in (("Forma:", self.cb_forma), ("Centro x:", self.sp_cx), ("Centro y:", self.sp_cy),
                              ("Diâmetro / lado / largura:", self.sp_tam), ("Altura (retângulo, elipse):", self.sp_alt),
                              ("Rotação:", self.sp_ang), ("Opacidade:", self.sp_opac)):
            form.addRow(rotulo, campo)
        linha = QtWidgets.QHBoxLayout()
        linha.addWidget(QtWidgets.QPushButton("Colocar no anel", clicked=self.adicionar_forma))
        linha.addWidget(QtWidgets.QPushButton("Esvaziar o anel", clicked=self.limpar_formas))
        lay.addLayout(linha)
        self.lista_formas = QtWidgets.QListWidget()
        lay.addWidget(self.lista_formas, 1)
        lay.addWidget(QtWidgets.QLabel("Depois de montar o objeto, use “Medir objeto” na aba Coleta.\n"
                                       "O brilho escolhido na coleta muda o sinal, mas não o ruído."))
        return w

    def _aba_calibracao(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        form = QtWidgets.QFormLayout()
        lay.addLayout(form)
        self.sp_cegos = _spin(1, 4, 1)
        self.sp_limiar_mv = _spin(5, 300, 30, 5, " mV")
        self.sp_instavel = _spin(5, 100, 15, 5, " %")
        form.addRow("Fotodíodos cegos de cada lado do LED:", self.sp_cegos)
        form.addRow("Sinal mínimo na referência:", self.sp_limiar_mv)
        form.addRow("Variação máxima entre varreduras:", self.sp_instavel)
        for s in (self.sp_cegos, self.sp_limiar_mv, self.sp_instavel):
            s.valueChanged.connect(lambda *_: self.atualizar_mascara())
        lay.addWidget(QtWidgets.QPushButton("Incluir de volta todos os fotodíodos", clicked=self.restaurar_fds))
        self.lb_mascara = QtWidgets.QLabel("Sem referência.")
        self.lb_mascara.setWordWrap(True)
        lay.addWidget(self.lb_mascara)
        self.tabela = QtWidgets.QTableWidget(N, 4)
        self.tabela.setHorizontalHeaderLabels(["Fotodíodo", "GPIO", "Raios válidos", "Situação"])
        self.tabela.verticalHeader().setVisible(False)
        self.tabela.horizontalHeader().setStretchLastSection(True)
        self.tabela.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        lay.addWidget(self.tabela, 1)
        self.matriz_ref = VistaMatriz("Referência: aceso − escuro (mV)", "inferno")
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
        self.bt_parar.setEnabled(self.ocupado)
        self.bt_apagar.setEnabled(isinstance(self.fonte, FontePlaca) and not self.ocupado)
        placa = self.cb_fonte.currentText() == "Placa"
        self.bt_conectar.setEnabled(placa and not self.ocupado)
        self.ed_porta.setEnabled(placa)

    def parametros(self) -> dict:
        return {"brilho": self.sp_brilho.value(), "cor": CORES[self.cb_cor.currentText()],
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
            self.log("Fonte: arquivo. Use “Abrir medidas…” (as de objeto “vazio” viram referência).")
        self._atualizar_botoes()

    def criar_simulador(self):
        real = self.chk_defeitos.isChecked() and REF_PADRAO.exists()
        self.fonte = FonteSimulador(REF_PADRAO if real else None)
        self.fonte.formas = list(self.formas_sim)
        self.vista_anel.mostrar_formas([f.contorno() for f in self.formas_sim])
        self.log("Simulador " + ("com os defeitos da placa real" if real else "com anel ideal")
                 + ": medindo a referência com o anel vazio.")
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
                     "Meça a referência com o anel vazio.")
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
        try:
            from .fontes import leds_da_lista
            n_leds = len(leds_da_lista(self.ed_leds.text() or "1-16"))
        except ValueError as e:
            self.log(str(e))
            return
        n = self.sp_n_ref.value() if referencia else self.sp_n.value()
        self.ocupado = True
        self._atualizar_botoes()
        self._passos = 0
        self.barra_progresso.setRange(0, n * n_leds)
        self.barra_progresso.setValue(0)
        self.T_vivo = np.full((N, N), np.nan)
        self.log(("Referência" if referencia else "Objeto") + f": {n} varredura(s)…")

        def erro(m):
            self.ocupado = False
            self.vista_anel.acender(None)
            self.log(f"Medida interrompida: {m}")
            self._atualizar_botoes()

        self._rodar(self.fonte.medir, n, self.parametros(), not referencia, progresso=self._ao_progresso,
                    pronto=lambda v: self._ao_medir(v, referencia), falhou=erro)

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

    def _ao_medir(self, v: Varredura, referencia: bool):
        self.ocupado = False
        self.vista_anel.acender(None)
        v.objeto = "vazio" if referencia else (self.ed_objeto.text().strip() or "objeto")
        if not referencia and self.formas_sim and isinstance(self.fonte, FonteSimulador):
            v.observacao = "simulado: " + ", ".join(self._descrever_forma(f) for f in self.formas_sim)
        caminho = None
        if self.chk_salvar.isChecked():
            if self.pasta is None:
                self.pasta = pasta_sessao(RAIZ / "dados" / "sessoes")
                self.lb_sessao.setText(f"Sessão: {self.pasta.name}")
            caminho = v.salvar(proximo_arquivo(self.pasta, v.objeto))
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
            self.lb_ambiente.setText(f"Luz ambiente: {delta:+.0f} mV em relação à referência")
            self.lb_ambiente.setStyleSheet(f"color: {cor}; font-weight: bold")
        else:
            self.lb_ambiente.setText(f"Luz ambiente: máx. {np.nanmax(amb.media):.0f} mV")
            self.lb_ambiente.setStyleSheet("")

    # ================================================================ historico e arquivos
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
            self.log("Medida do anel vazio: use “Usar a selecionada como referência” para adotá-la.")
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
            self.definir_referencia([v for v, _ in vazias], [k for _, k in vazias])
        if ultima is not None:
            self.atual = ultima
            self.processar()

    # ================================================================ referencia e mascara
    def definir_referencia(self, varreduras, indices=None):
        nova = Referencia.de_varreduras(*varreduras)
        if self.ref is not None and self.mascara is not None:
            c = comparar_referencias(nova, self.ref, self.mascara)
            if c["aviso"]:
                self.log(c["aviso"])
                QtWidgets.QMessageBox.warning(self, "Referência mudou", c["aviso"])
        self.ref = nova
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
        poucos = self.mascara is not None and self.mascara.valido.sum() < MIN_RAIOS
        if self.ref is None or self.atual is None or self.mascara is None or poucos:
            self.T = None
            self._desenhar_raios()
            self.matriz_T.mostrar(None, 0, 1)
            self.vista_img.limpar()
            if poucos:
                texto = (f"Só {int(self.mascara.valido.sum())} raios válidos: meça a referência de novo "
                         "(verifique se os LEDs estão funcionando).")
            else:
                texto = "Meça a referência e depois o objeto." if self.ref is None else "Meça um objeto."
            self.lb_rotulo.setText(texto)
            self.lb_modelos.setText("")
            self.lb_desc.setText("")
            return
        self.T = transmissao(self.atual, self.ref, self.mascara)
        self._desenhar_raios()
        self.matriz_T.mostrar(self.T, 0, 1)
        self.atualizar_reconstrucao()
        self.ajuste = None
        self._desenhar_ajuste()
        self.lb_rotulo.setText("Ajustando a forma…")
        self._timer_ajuste.start()

    def _desenhar_raios(self):
        valido = self.mascara.valido if self.mascara is not None else None
        self.vista_anel.mostrar_raios(self.T, valido, self.cb_raios.currentData(), self.led_sel)

    def atualizar_reconstrucao(self, iteracoes: int | None = None):
        if self.T is None:
            return
        g = self.anel.grade(int(self.cb_res.currentText()))
        metodo = self.cb_metodo.currentData()
        valido = self.mascara.valido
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
        self._componentes = d.componentes if metodo == "escultura" else descritores(sil_esc, g.pixel_mm, g.x, g.y).componentes
        if d.componentes == 0:
            self.lb_desc.setText("Silhueta vazia: nenhum raio bloqueado.")
        else:
            self.lb_desc.setText(
                f"Silhueta ({self.cb_metodo.currentText().split(' (')[0]}): área {d.area_mm2:.0f} mm², "
                f"diâmetro equivalente {d.diametro_equivalente_mm:.0f} mm, circularidade {d.circularidade:.2f}, "
                f"alongamento {d.alongamento:.2f}, centro ({d.centro_mm[0]:+.0f}; {d.centro_mm[1]:+.0f}) mm, "
                f"objetos separados (escultura): {self._componentes}")

    def animar_sart(self):
        if self.T is None:
            return
        self.cb_metodo.setCurrentIndex(1)
        self._k_animacao = 0
        self._timer_animacao.start()

    def _passo_animacao(self):
        self._k_animacao += 1
        self.atualizar_reconstrucao(self._k_animacao)
        self.statusBar().showMessage(f"SART: iteração {self._k_animacao} de {self.sp_iter.value()}")
        if self._k_animacao >= self.sp_iter.value():
            self._timer_animacao.stop()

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
        texto = melhor.rotulo
        if getattr(self, "_componentes", 1) > 1:
            texto += f"  (a silhueta mostra {self._componentes} objetos; o ajuste supõe um)"
        self.lb_rotulo.setText(texto)
        outros = ", ".join(f"{a.modelo} +{a.bic - melhor.bic:.0f}" for a in resultados[1:])
        p = melhor.parametros
        self.lb_modelos.setText(f"Centro ({p['cx']:+.1f}; {p['cy']:+.1f}) mm, opacidade {p['opacidade']:.2f}, "
                                f"erro médio em T {melhor.rms:.3f}. Outros modelos (ΔBIC, maior = pior): {outros}")
        self._desenhar_ajuste()

    def _desenhar_ajuste(self):
        xy = self.ajuste.forma.contorno() if (self.ajuste is not None and self.chk_forma.isChecked()) else None
        self.vista_anel.mostrar_contorno(xy)
        self.vista_img.mostrar_contorno(xy)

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
            return Circulo(cx, cy, tam / 2, op)
        if tipo == "Quadrado":
            return Retangulo(cx, cy, tam, tam, ang, op)
        if tipo == "Retângulo":
            return Retangulo(cx, cy, tam, alt, ang, op)
        if tipo == "Elipse":
            return Elipse(cx, cy, tam / 2, alt / 2, ang, op)
        return Triangulo(cx, cy, tam, ang, op)

    @staticmethod
    def _descrever_forma(f) -> str:
        nome = {"circulo": "círculo", "retangulo": "retângulo", "elipse": "elipse", "triangulo": "triângulo"}.get(f.nome, f.nome)
        return f"{nome} em ({f.cx:+.0f}; {f.cy:+.0f}) mm, área {f.area():.0f} mm²"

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
