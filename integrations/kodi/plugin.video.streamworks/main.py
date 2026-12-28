"""Ponto de entrada que o Kodi executa a cada pedido do addon."""

import sys

from resources.lib import kodi

if __name__ == "__main__":
    kodi.run(sys.argv)
