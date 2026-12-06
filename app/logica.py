import serial
import numpy as np
from skimage.transform import iradon, resize
from scipy.ndimage import rotate
import matplotlib.pyplot as plt


class LogicaApp:
    def __init__(self):
        pass

    def conectar_ESP(self, porta: str):
        try:
            self.ser = serial.Serial(porta, 115200, timeout=1)
            self.ser.reset_input_buffer()

            print("Conexão bem-sucedida!")
            return True
        
        except Exception as e:
            print("Erro ao conectar:", e)
            self.ser = None
            return False

    def atualizarLED(self, ser, intensidade, cor: tuple[int, int, int], velocidade: int):
        if ser is None:
            print("Erro: sem conexão serial.")
            return
        try:
            cmd = f"LED:{intensidade},{cor[0]},{cor[1]},{cor[2]},{velocidade}\n"
            ser.write(cmd.encode())
            print("Comando enviado:", cmd.strip())
        except Exception as e:
            print("Erro ao enviar comando:", e)


    def calibrarFotoDiodos(self, ser):
        if ser is None:
            print("Erro: sem conexão serial")
            return
        try:
            cmd = "CALIB_DES\n"
            ser.write(cmd.encode())
            print("comando Enviado:", cmd.strip())
    

            dados_desligado = []

            while len(dados_desligado) < 20:
                linha = ser.readline().decode().strip()

                if linha:
                    try:
                        dados_desligado.append([int(x) for x in linha.split(",")])
                    except:
                        continue

            cmd = "CALIB_LIG\n"
            ser.write(cmd.encode())
            print("comando enviado:", cmd.strip())

            dados_ligado = []

            while len(dados_ligado) < 20:
                linha = ser.readline().decode().strip()

                if linha:
                    try:
                        dados_ligado.append([int(x) for x in linha.split(",")])
                    except:
                        continue

            dados_desligado = np.array(dados_desligado)
            dados_ligado = np.array(dados_ligado)

            dados_media_off = np.mean(dados_desligado[10:], axis=0).tolist()
            dados_media_on = np.mean(dados_ligado[10:], axis=0).tolist()

            print(f"desligados: {dados_media_off}")
            print(f"ligados: {dados_media_on}")

            cmd = "DESLIGAR\n"
            ser.write(cmd.encode())
            print("comando enviado:", cmd.strip())

            return dados_media_off, dados_media_on

        except Exception as e:
            print("Erro durante calibração:", e)
            return None, None

    def iniciarTomografia(self, ser, L, H):
        if ser is None:
            print("Erro: sem conexão serial.")
            return

        try:
            cmd = "NORMAL\n"
            ser.write(cmd.encode())
            print("comando Enviado:", cmd.strip())

            subframes = []
            L = np.array(L)
            H = np.array(H)

            plt.ion()
            fig, ax = plt.subplots(figsize=(4, 4))
            imagem = ax.imshow(np.zeros((8, 8)), cmap='inferno', vmin=0, vmax=1)
            ax.set_title("Leituras em tempo real")
            plt.show(block=False)

            while True:
                linha = ser.readline().decode().strip()
                if not linha:
                    continue

                try:
                    dados = [int(x) for x in linha.split(',')]
                    subframes.append(dados)
                except:
                    continue

                # Atualiza imagem a cada 8 linhas (bem leve)
                if len(subframes) >= 8:
                    frame = np.array(subframes[-8:])  # usa as últimas 8 linhas
                    M = np.mean(frame, axis=0)

                    D = (M - L) / np.maximum(H - L, 1e-6)
                    D = np.clip(1 - D, 0, 1)

                    Ds = np.tile(D, (8, 1))
                    imagem.set_array(Ds)
                    fig.canvas.draw_idle()
                    fig.canvas.flush_events()

        except Exception as e:
            print("Erro:", e)