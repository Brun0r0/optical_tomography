import customtkinter as ctk
from logica import LogicaApp
import serial.tools.list_ports
import numpy as np

class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("App Tomóptico")
        self.geometry("600x600")
        ctk.set_appearance_mode("dark")     # "light" ou "system"
        ctk.set_default_color_theme("blue") # pode ser "green", "dark-blue" etc.

        # Instancia a lógica
        self.logica = LogicaApp()

        self.frame_conexao = None
        self.tabs = None

        self.criar_tela_conexao()

    def criar_tela_conexao(self):
        if self.frame_conexao:
            self.frame_conexao.destroy()

        self.frame_conexao = ctk.CTkFrame(self)
        self.frame_conexao.pack(padx=20, pady=20, fill='both', expand=True)

        self.label = ctk.CTkLabel(self.frame_conexao, text="Selecione a porta do microcontrolador:").pack(pady=10)

        portas = [porta.device for porta in serial.tools.list_ports.comports()]
        porta_detectada = self.detectar_microcontrolador()

        self.porta_var = ctk.StringVar()
        self.porta_combo = ctk.CTkComboBox(self.frame_conexao, values= portas, variable=self.porta_var)
        self.porta_combo.pack(pady=5)

        if porta_detectada and porta_detectada in portas:
            self.porta_var.set(porta_detectada)
        elif portas:
            self.porta_var.set(portas[0])

        self.botaoConectar = ctk.CTkButton(self.frame_conexao, text="Conectar", command=self.conectar_a_ESP).pack(pady=10)

        self.label_status = ctk.CTkLabel(self.frame_conexao, text="", text_color="gray")
        self.label_status.pack(pady=5)

    def detectar_microcontrolador(self):
        for porta in serial.tools.list_ports.comports():
            if porta.vid in (0x1A86, 0x10C4, 0x23410):
                return porta.device
        return None

    def conectar_a_ESP(self):
        porta = self.porta_var.get()
        deuBom = self.logica.conectar_ESP(porta)

        if deuBom:
            self.label_status.configure(text=f'Conectado em {porta}', text_color='green')
            self.frame_conexao.destroy()
            self.criar_abas()
        else:
            self.label_status.configure(text=f'Falha ao tentar conectar à porta {porta}', text_color='red')

    def criar_abas(self):

        self.tabs = ctk.CTkTabview(self)
        self.tabs.pack(padx=20, pady=20, fill="both", expand=True)

        self.tab_principal = self.tabs.add("Principal")
        self.tab_configLEDS = self.tabs.add("Config LEDs")

        # Aba principal

        ctk.CTkLabel(self.tab_principal, text="Calibrar").pack(pady=10)

        self.botaoCalibrar = ctk.CTkButton(self.tab_principal, text="Calibrar", command=self.calibrarLEDS)
        self.botaoCalibrar.pack(pady=10)

        ctk.CTkLabel(self.tab_principal, text="Iniciar").pack(pady=10)

        self.botaoIniciar = ctk.CTkButton(self.tab_principal, text="Start", command=self.iniciaTomografia)
        self.botaoIniciar.pack(pady=10)

        # Aba configurar LEDS

        ctk.CTkLabel(self.tab_configLEDS, text="Cores").pack(pady=10)
        self.criar_slider_cor(self.tab_configLEDS, "R", "red")
        self.criar_slider_cor(self.tab_configLEDS, "G", "green")
        self.criar_slider_cor(self.tab_configLEDS, "B", "blue")

        ctk.CTkLabel(self.tab_configLEDS, text="Intensidade do LED").pack(pady=10)

         # Slider para intensidade
        self.slider_intense = ctk.CTkSlider(self.tab_configLEDS, from_=0, to=255, number_of_steps=255)
        self.slider_intense.set(255)
        self.slider_intense.pack(pady=5)
    
        ctk.CTkLabel(self.tab_configLEDS, text="Velocidade alternância LED MS").pack(pady=10)

        self.vel = ctk.CTkEntry(self.tab_configLEDS, placeholder_text="Velocidade em ms") 
        self.vel.pack(pady=10)

        self.botao2 = ctk.CTkButton(self.tab_configLEDS, text="Mudar", command=self.enviar_dadosLED)
        self.botao2.pack(pady=10)

        self.resultado = ctk.CTkLabel(self.tab_configLEDS, text="")
        self.resultado.pack(pady=10)

    def criar_slider_cor(self, parent, nome, cor):
        label = ctk.CTkLabel(parent, text=nome, text_color=cor)
        label.pack(pady=2)
        slider = ctk.CTkSlider(parent, from_=0, to=255, number_of_steps=255)
        slider.set(255)
        slider.pack(pady=5)
        setattr(self, f"slider_{nome.lower()}", slider)

    def enviar_dadosLED(self):
        try:
            r = int(self.slider_r.get())
            g = int(self.slider_g.get())
            b = int(self.slider_b.get())
            intensidade = int(self.slider_intense.get())
            velocidade = int(self.vel.get().strip() or "100")

            self.logica.atualizarLED(self.logica.ser, intensidade, (r, g, b), velocidade)
            self.resultado.configure(text=f"Mudanças LED: {intensidade}, {r}, {g}, {b}, {velocidade}")
        except Exception as e:
            self.resultado.configure(text=f"Erro: {e}")

    def calibrarLEDS(self):
        self.leds_low, self.leds_high = self.logica.calibrarFotoDiodos(self.logica.ser)

    def iniciaTomografia(self):
        if self.leds_high is None:
            return

        self.logica.iniciarTomografia(self.logica.ser, self.leds_low, self.leds_high)