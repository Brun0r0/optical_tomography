"""Envia comandos ao ESP32 pela serial e imprime as respostas.

Uso: python serial_cmd.py COM7 "b 10" "n 1" "sleep 3" "n 0"
"sleep N" espera N segundos lendo a serial (para observar resets/mensagens).
Reconecta sozinho se a porta USB cair (ex.: reset por brownout).
"""
import sys
import time

import serial


def abrir(porta, prazo=8.0):
    fim = time.time() + prazo
    while True:
        try:
            # DTR/RTS desligados ANTES de abrir: no USB nativo do ESP32-S3 o
            # chaveamento dessas linhas e interpretado como pedido de reset.
            ser = serial.Serial(None, 115200, timeout=0.1)
            ser.port = porta
            ser.dtr = False
            ser.rts = False
            ser.open()
            return ser
        except serial.SerialException:
            if time.time() > fim:
                raise
            time.sleep(0.3)


def drenar(estado, porta, segundos):
    fim = time.time() + segundos
    while time.time() < fim:
        try:
            linha = estado["ser"].readline()
        except serial.SerialException:
            print("!! porta caiu (reset da placa?) - reconectando")
            estado["ser"].close()
            estado["ser"] = abrir(porta)
            continue
        if linha:
            print(time.strftime("%H:%M:%S"), linha.decode(errors="replace").rstrip())


def main():
    porta, comandos = sys.argv[1], sys.argv[2:]
    estado = {"ser": abrir(porta)}
    drenar(estado, porta, 1.0)
    for cmd in comandos:
        if cmd.startswith("sleep "):
            drenar(estado, porta, float(cmd.split()[1]))
            continue
        print(">>", cmd)
        estado["ser"].write((cmd + "\n").encode())
        drenar(estado, porta, 0.6)
    estado["ser"].close()


if __name__ == "__main__":
    main()
