import os
AQUI = os.path.dirname(os.path.abspath(__file__)) + os.sep
import re, numpy as np
d = AQUI + r""
def mapa(f):
    t = open(d+f, encoding="utf-8", errors="ignore").read()
    return np.array([[float(x) for x in re.findall(r"-?\d+", m.group(1))] for m in re.finditer(r"^\s*L\d+\s+(.*)$", t, re.M)])
A, B = mapa("mapa_fd12.txt"), mapa("mapa_c.txt")
print("FD   med1  med2  max|dif|  cegos(run2)")
for j in range(16):
    v = B[:, j]; med = np.median(v)
    cegos = [i+1 for i in range(16) if v[i] < 0.35*med] if med > 15 else "-"
    print(f"FD{j+1:<2} {np.median(A[:,j]):5.0f} {med:5.0f} {np.max(np.abs(A[:,j]-v)):6.0f}   {cegos}")
