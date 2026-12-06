"""Programa do tomografo optico. Na pasta Codigo:

    .venv\\Scripts\\python.exe app\\tomografo.py                  (comeca no simulador)
    .venv\\Scripts\\python.exe app\\tomografo.py --fonte Placa
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gui.principal import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
