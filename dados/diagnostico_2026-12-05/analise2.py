import os
AQUI = os.path.dirname(os.path.abspath(__file__)) + os.sep
import re, numpy as np
txt = open(AQUI + r"mapadif.txt", encoding="utf-8", errors="ignore").read()
bloco = txt.split("brilho 60")[1]
rows = []
for ln in bloco.splitlines():
    m = re.match(r"\s*L(\d+)\s+(.*)", ln)
    if m: rows.append([float(x) for x in re.findall(r"-?\d+", m.group(2).replace("--", "nan"))])
M = np.array(rows)  # 16 LED x 15 canais (FD12 ausente)
fds = [1,2,3,4,5,6,7,8,9,10,11,13,14,15,16]
g = {1:7,2:6,3:5,4:4,5:2,6:1,7:15,8:16,9:17,10:8,11:13,13:12,14:11,15:10,16:9}
print("Ponto cego (LEDs com <35% da mediana) e centro esperado (FD_k entre L_k e L_k+1):")
for j, f in enumerate(fds):
    v = M[:, j]; med = np.median(v)
    if med < 3: print(f"FD{f:<2} G{g[f]:<2} sem sinal"); continue
    cegos = [i+1 for i in range(16) if v[i] < 0.35*med]
    print(f"FD{f:<2} G{g[f]:<2} mediana={med:5.0f} cegos=L{cegos}  esperado ~L{f}-L{f%16+1}")
print("\nSemelhanca de forma (correlacao) entre canais do mesmo CI:")
ci = {3:[3,4,5,6], 2:[1,2], 4:[7,8,9,10], 1:[11,13,14]}
for c, lst in ci.items():
    for a in lst:
        for b in lst:
            if a < b:
                va, vb = M[:, fds.index(a)], M[:, fds.index(b)]
                r = np.corrcoef(va, vb)[0,1]; k = np.dot(va, vb)/np.dot(va, va)
                print(f"CI{c}: FD{a}(G{g[a]}) x FD{b}(G{g[b]})  r={r:+.2f}  FD{b}~{k:.3f}*FD{a}")
