"""Etapa 3: comprueba que la página pública ya sirve exactamente los datos que se acaban de generar.

Uso: python -m automatizacion.verificar --url https://usuario.github.io/waytan-daily/ --huella <sha256>
"""
import argparse
import hashlib
import json
import re
import sys
import time

import requests


def log(*a):
    print("[verificar]", *a, flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--huella", required=True, help="huella de los datos que deben estar publicados")
    ap.add_argument("--minutos", type=float, default=8)
    a = ap.parse_args(argv)
    base = a.url if a.url.endswith("/") else a.url + "/"
    limite = time.time() + a.minutos * 60
    ultimo = "sin respuesta"
    while time.time() < limite:
        t = int(time.time())
        try:
            r = requests.get(base + "index.html?v=%d" % t, timeout=30, headers={"Cache-Control": "no-cache"})
            m = re.search(r"const DATA = (\{.*?\});\n", r.text, re.S)
            if r.status_code != 200 or not m:
                ultimo = "la página respondió %s sin datos" % r.status_code
            else:
                huella = hashlib.sha256(m.group(1).encode("utf-8")).hexdigest()
                datos = json.loads(m.group(1))
                if huella == a.huella:
                    est = requests.get(base + "data/estado.json?v=%d" % t, timeout=30).json()
                    dias = sorted({x["fecha"] for x in datos.get("diario", [])})
                    log("etapa publicación: OK | la página sirve los datos nuevos | último día:",
                        dias[-1] if dias else "-", "| generado:", est.get("generado"))
                    return 0
                ultimo = "la página aún muestra datos anteriores"
        except (requests.RequestException, ValueError) as e:
            ultimo = "%s: %s" % (type(e).__name__, e)
        log("esperando publicación…", ultimo)
        time.sleep(20)
    log("ERROR [publicación]:", ultimo)
    return 1


if __name__ == "__main__":
    sys.exit(main())
