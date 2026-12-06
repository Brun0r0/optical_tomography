import os
AQUI = os.path.dirname(os.path.abspath(__file__)) + os.sep
import re, numpy as np
txt = open(AQUI + r"mapa.txt", encoding="utf-8", errors="ignore").read()
blocos = re.split(r"=== Mapa LED x canal \(mV, branco, brilho (\d+)", txt)[1:]
cols = [1,2,4,5,6,7,8,9,10,11,12,13,18,15,16,17]
fd = {1:6,2:5,4:4,5:3,6:2,7:1,15:7,16:8,17:9,8:10,9:16,10:15,11:14,12:13,13:11,14:12}
ci = {1:3,2:3,4:3,5:3,6:2,7:2,9:2,10:2,15:4,16:4,17:4,8:4,11:1,12:1,13:1,14:1}
for b, corpo in zip(blocos[0::2], blocos[1::2]):
    M = {}
    for ln in corpo.splitlines():
        m = re.match(r"\s*(L\d+|escuro)\s+(.*)", ln)
        if m: M[m.group(1)] = [float(v) for v in re.findall(r"\d+", m.group(2))][:16]
    L = np.array([M[f"L{i}"] for i in range(1,17)]); esc = np.array(M["escuro"])
    print(f"\n--- brilho {b} ---")
    # G18 como mistura de G17 e G8
    g18, g17, g8 = L[:,12], L[:,15], L[:,6]
    A = np.c_[g17, g8]; coef, *_ = np.linalg.lstsq(A, g18, rcond=None)
    print(f"G18 ~ {coef[0]:.2f}*G17 + {coef[1]:.2f}*G8  erro rms={np.sqrt(np.mean((A@coef-g18)**2)):.0f} mV")
    for c, g in enumerate(cols):
        if g == 18: continue
        v = L[:,c] - esc[c]; med = np.median(L[:,c])
        k = fd[g]; viz = {k, k % 16 + 1}  # LEDs ao lado do FD_k
        opo = {(k+7) % 16 + 1, (k+8) % 16 + 1}  # LEDs em frente
        baixos = [i+1 for i in range(16) if L[i,c] < 0.5*med and med > 15]
        altos = sorted(range(16), key=lambda i: -L[i,c])[:2]
        print(f"G{g:<2} FD{k:<2} CI{ci[g]} vizinhos=L{sorted(viz)} frente=L{sorted(opo)} | max em L{[i+1 for i in altos]} | quedas(<50% mediana) em L{baixos}")
