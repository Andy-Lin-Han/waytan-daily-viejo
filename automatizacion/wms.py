"""Cliente mínimo del WMS Yicang: inicia sesión y descarga las exportaciones.

Usa los mismos endpoints que los botones de la interfaz:
  - Exportar pedidos -> "Exportar datos del pedido" (versión horizontal con SKU)
  - Consulta de inventario -> Exportar
  - Lista de productos -> Exportar
"""
import base64
import csv
import io
import time

import requests

from . import config

ENC_PEDIDOS = "/order/export/export-order-data-sku"
ENC_INVENTARIO = "/warehouse/inventory/export-excel"
ENC_PRODUCTOS_CONTEO = "/product/product/product-export"


class ErrorWMS(RuntimeError):
    pass


def leer_csv_texto(texto):
    """CSV -> lista de dict. Si un encabezado se repite, la primera columna conserva el nombre
    y las siguientes se renombran "nombre (2)", "nombre (3)"... (csv.DictReader se quedaría con la última)."""
    filas = list(csv.reader(io.StringIO(texto)))
    if not filas:
        return []
    enc, vistos = [], {}
    for h in filas[0]:
        h = h.strip()
        vistos[h] = vistos.get(h, 0) + 1
        enc.append(h if vistos[h] == 1 else "%s (%d)" % (h, vistos[h]))
    return [dict(zip(enc, f)) for f in filas[1:] if any(c.strip() for c in f)]


class WMS:
    def __init__(self, usuario, contrasena, url=config.WMS_URL):
        self.url = url.rstrip("/")
        self.s = requests.Session()
        self.s.headers["User-Agent"] = "waytan-daily-bot/1.0"
        self._login(usuario, contrasena)

    # -- sesión ---------------------------------------------------------------
    def _login(self, usuario, contrasena):
        self.s.get(self.url + "/default/index/login", timeout=60)
        r = self.s.post(
            self.url + "/login.html",
            data={
                "userName": usuario,
                # La página de login manda la contraseña en base64.
                "userPass": base64.b64encode(contrasena.strip().encode()).decode(),
                "dongle[sn]": "",
                "dongle[rand]": "",
            },
            headers={"X-Requested-With": "XMLHttpRequest"},
            timeout=60,
        )
        try:
            j = r.json()
        except ValueError:
            raise ErrorWMS("El WMS no respondió al inicio de sesión como se esperaba.")
        if not j.get("state"):
            raise ErrorWMS("No se pudo iniciar sesión en el WMS: %s" % j.get("message"))
        if j.get("jump"):
            self.s.get(self.url + j["jump"] if j["jump"].startswith("/") else j["jump"], timeout=60)
        # Fija el idioma español para que los encabezados de las exportaciones sean los esperados.
        self.s.get(self.url + "/?LANGUAGE=sp_SP", timeout=60)

    def _post(self, ruta, datos, ajax=False, intentos=3):
        for i in range(intentos):
            try:
                r = self.s.post(
                    self.url + ruta,
                    data=datos,
                    headers={"X-Requested-With": "XMLHttpRequest"} if ajax else {},
                    timeout=300,
                )
                r.raise_for_status()
                return r
            except requests.RequestException:
                if i == intentos - 1:
                    raise
                time.sleep(5 * (i + 1))

    @staticmethod
    def _texto(r):
        b = r.content
        for enc in ("utf-8-sig", "gb18030"):
            try:
                return b.decode(enc)
            except UnicodeDecodeError:
                pass
        return b.decode("utf-8", "replace")

    # -- exportaciones --------------------------------------------------------
    def cortados(self, tipo_fecha, desde, hasta):
        """Pedidos marcados como "Pedidos cortados" (cancelados / interceptados)."""
        return self.pedidos([], tipo_fecha, desde, hasta, extra=[("E13", "3")])

    def pedidos(self, estados, tipo_fecha, desde, hasta, extra=()):
        """Pedidos con una línea por pedido y la columna SKU ("SKU*cant/SKU*cant").

        desde/hasta: datetime en hora del WMS. tipo_fecha: createDate, shipTime, packTime...
        Devuelve lista de dict (encabezados en español).
        """
        base = [("order_status_arr[]", e) for e in estados] + list(extra) + [
            ("searchCodeType", "1"),
            ("searchDateType", tipo_fecha),
            ("dateFor", desde.strftime("%Y-%m-%d %H:%M:%S")),
            ("dateTo", hasta.strftime("%Y-%m-%d %H:%M:%S")),
        ]
        j = self._post(ENC_PEDIDOS, base + [("count", "1")], ajax=True).json()
        datos = j.get("data") or {}
        total = int(datos.get("count") or 0)
        if total == 0:
            return []
        if total > 10000:
            raise ErrorWMS("Más de 10,000 pedidos en el rango; reduce el rango de fechas.")
        r = self._post(
            ENC_PEDIDOS,
            base
            + [
                ("count", "0"),
                ("download", "1"),
                ("filename", datos["filename"]),
                ("page", "0"),
                ("pageSize", "0"),
                ("pageCount", "1"),
                ("_file_type", "csv"),
            ],
        )
        filas = leer_csv_texto(self._texto(r))
        if "SKU" not in (filas[0] if filas else {"SKU": 1}):
            raise ErrorWMS("La exportación de pedidos no trae la columna SKU (¿cambió el idioma de la cuenta?).")
        return filas

    def inventario(self):
        r = self._post(ENC_INVENTARIO, {})
        return leer_csv_texto(self._texto(r))

    def productos(self):
        """Catálogo con peso y medidas (archivo .xlsx)."""
        import openpyxl

        j = self._post(ENC_PRODUCTOS_CONTEO, {}, ajax=True).json()
        if not j.get("state"):
            raise ErrorWMS("No se pudo exportar el catálogo: %s" % j.get("message"))
        ids = j.get("product_id_in") or []
        if not ids:
            return []
        r = self._post(ENC_PRODUCTOS_CONTEO, {"assignSync": "1", "productId": ",".join(map(str, ids))})
        ws = openpyxl.load_workbook(io.BytesIO(r.content), read_only=True).active
        filas = list(ws.iter_rows(values_only=True))
        enc = [str(h or "") for h in filas[0]]
        return [dict(zip(enc, f)) for f in filas[1:]]
