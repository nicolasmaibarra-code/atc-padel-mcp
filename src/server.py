"""Lanzador para la extensión de Claude Desktop (.mcpb con server.type = "uv").

Claude Desktop ejecuta este archivo con uv desde la carpeta de la extensión.
El código del servidor está en el paquete ``atc_padel``.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from atc_padel.server import main

if __name__ == "__main__":
    main()
