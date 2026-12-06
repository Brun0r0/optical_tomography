import os
AQUI = os.path.dirname(os.path.abspath(__file__)) + os.sep
import re, numpy as np
txt = open(AQUI + r"ordem.txt", encoding="utf-8", errors="ignore").read()
partes = txt.split("(ordem de leitura")[1:]
fds = [1,2,3,4,5,6,7,8,9,10,11,13,14,15,16]
g = {1:7,2:6,3:5,4:4,5:2,6:1,7:15,8:16,9:17,10:8,11:13,13:12,14:11,15:10,16:9}
def mapa(p):
    rows=[]
    for ln in p.splitlines():
        m = re.match(r"\s*L(\d+)\s+(.*)", ln)
        if m: rows.append([float(x) for x in re.findall(r"-?\d+", m.group(2))])
    return np.array(rows)
for nome, p in zip(["NORMAL","REVERSA"], partes):
    M = mapa(p); col = lambda f: M[:, fds.index(f)]
    print(f"\n{nome}  mediana por canal: " + " ".join(f"FD{f}={np.median(col(f)):.0f}" for f in fds))
    for a,b in [(9,8),(9,10),(11,13),(13,14),(11,14),(9,7)]:
        va, vb = col(a), col(b)
        print(f"  FD{b}(G{g[b]}) vs FD{a}(G{g[a]}): r={np.corrcoef(va,vb)[0,1]:+.2f}  razao={np.dot(va,vb)/np.dot(va,va):.3f}")
