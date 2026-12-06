"""Monitor de estabilidade dos 16 canais (procura de mau contato).

Uso:  python tools/monitor.py COM7
Requer o firmware do ambiente "teste_pinos" (comando 's').

Os primeiros ciclos (~12 s, sem mexer na placa) viram a referencia. Depois,
a cada ciclo (~2,3 s) cada canal e comparado com ela; quando um canal muda,
o computador apita (agudo = mudou, grave = voltou ao normal) e mostra qual.
Tudo fica gravado em logs/monitor_<data>.csv. Ctrl+C para parar.
"""
import csv
import os
import statistics
import sys
import time

from serial_cmd import abrir

try:
    import winsound
except ImportError:  # fora do Windows: sem som
    winsound = None

GPIO_DO_FD = [None, 7, 6, 5, 4, 2, 1, 15, 16, 17, 8, 13, 14, 12, 11, 10, 9]
CICLOS_REF = 5


def nome(fd):
    return f"fotodíodo {fd} (GPIO {GPIO_DO_FD[fd]})"


def apitar(freq):
    if winsound:
        winsound.Beep(freq, 150)


def ler_ciclo(ser):
    """Espera uma linha 'S d1..d16 | e1..e16'; devolve (sinal, escuro)."""
    while True:
        linha = ser.readline().decode(errors="replace").strip()
        if linha.startswith("S "):
            a, b = linha[2:].split("|")
            return [float(x) for x in a.split()], [float(x) for x in b.split()]


def main():
    porta = sys.argv[1] if len(sys.argv) > 1 else "COM7"
    ser = abrir(porta)
    ser.write(b"x")  # encerra um monitor anterior, se houver
    time.sleep(3)
    ser.reset_input_buffer()
    ser.write(b"s")

    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.makedirs(os.path.join(raiz, "logs"), exist_ok=True)
    caminho = os.path.join(raiz, "logs", time.strftime("monitor_%Y%m%d_%H%M%S.csv"))
    arq = open(caminho, "w", newline="")
    log = csv.writer(arq)
    log.writerow(["hora"] + [f"sinal_fd{f}" for f in range(1, 17)]
                 + [f"escuro_fd{f}" for f in range(1, 17)])

    print(f"Gravando em {caminho}")
    print(f"Medindo a referencia ({CICLOS_REF} ciclos). NAO mexa na placa...")
    ref_s, ref_e = [], []
    for _ in range(CICLOS_REF):
        s, e = ler_ciclo(ser)
        log.writerow([time.strftime("%H:%M:%S")] + s + e)
        ref_s.append(s)
        ref_e.append(e)
    base_s = [statistics.median(c) for c in zip(*ref_s)]
    base_e = [statistics.median(c) for c in zip(*ref_e)]
    ruido = [statistics.pstdev(c) for c in zip(*ref_s)]
    # Tolerancia: 40 mV, 30% do sinal ou 4x o ruido medido (o que for maior)
    tol_s = [max(40, 0.3 * abs(b), 4 * r) for b, r in zip(base_s, ruido)]
    tol_e = [max(40, 4 * statistics.pstdev(c)) for c in zip(*ref_e)]

    print("\nReferencia (sinal = soma da resposta aos LEDs 1, 5, 9 e 13):")
    for f in range(1, 17):
        print(f"  {nome(f):<26} sinal {base_s[f-1]:6.0f} mV   escuro {base_e[f-1]:5.0f} mV")
    print("\nPode comecar a mexer na placa. Ctrl+C para parar.\n")
    apitar(1000)

    em_alerta = set()
    try:
        while True:
            s, e = ler_ciclo(ser)
            hora = time.strftime("%H:%M:%S")
            log.writerow([hora] + s + e)
            arq.flush()
            alertas = {}
            for f in range(1, 17):
                i = f - 1
                if abs(s[i] - base_s[i]) > tol_s[i]:
                    alertas[f] = f"sinal {base_s[i]:.0f} -> {s[i]:.0f} mV"
                elif abs(e[i] - base_e[i]) > tol_e[i]:
                    alertas[f] = f"escuro {base_e[i]:.0f} -> {e[i]:.0f} mV"
            novos = set(alertas) - em_alerta
            voltaram = em_alerta - set(alertas)
            if novos:
                apitar(2000)
            elif voltaram:
                apitar(600)
            em_alerta = set(alertas)
            if not alertas:
                print(f"{hora}  ok")
            else:
                for f, txt in alertas.items():
                    marca = "MUDOU" if f in novos else "     "
                    print(f"{hora}  {marca} {nome(f):<26} {txt}")
            for f in voltaram:
                print(f"{hora}  voltou ao normal: {nome(f)}")
    except KeyboardInterrupt:
        pass
    finally:
        ser.write(b"x")
        time.sleep(0.5)
        ser.close()
        arq.close()
        print(f"\nMonitor parado. Log: {caminho}")


if __name__ == "__main__":
    main()
