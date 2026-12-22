"""Configuración del flujo automático WMS (Yicang) -> dashboard waytan-daily.

Todo lo que es una regla de negocio está aquí para poder ajustarlo sin tocar el código.
"""
from datetime import date, timedelta, timezone

# --- Conexión al WMS -------------------------------------------------------
WMS_URL = "https://wt.wms.yunwms.com"
# Zona horaria en la que el WMS entrega las fechas de las exportaciones.
# La cuenta trabaja en GMT+08:00 (Asia/Shanghai); México centro es GMT-06:00 todo el año.
TZ_WMS = timezone(timedelta(hours=8))
TZ_MX = timezone(timedelta(hours=-6))

# Estados de pedido que cuentan como "pedido real" (excluye Borrador, Confirmar, Anormal y Eliminar).
# 4 Presentado, 5 Retirado del estante, 6 Retirada completada, 7 Etiquetado, 78 Revisado, 8 Ya despachado
ESTADOS_PEDIDO = ["4", "5", "6", "7", "78", "8"]
ESTADO_DESPACHADO = ["8"]
# Los pedidos cancelados/interceptados no cambian de estado: el WMS los marca como "Pedidos cortados"
# (casilla E13 en Exportar pedidos). Se quitan de los conteos y se listan en la tabla "canceladas".

# Primer día de surtido que muestra el dashboard (antes de esa fecha no hay vista diaria).
INICIO_DIARIO = date(2026, 12, 16)

# Inicio del histórico de despachos (pestaña Histórico del dashboard).
INICIO_HISTORICO = date(2026, 10, 20)

# Días hacia atrás que se recalculan en cada corrida desde el WMS (captura cancelaciones y correcciones,
# y garantiza que todos los días visibles vengan de la misma fuente).
DIAS_RECALCULO = 14
# Ventana de creación de pedidos que se descarga para cubrir esos días de surtido.
DIAS_VENTANA_PEDIDOS = 21

# Corrida rápida (cada 15 min): solo hoy y ayer, sin volver a bajar el histórico.
DIAS_RECALCULO_RAPIDO = 2
DIAS_VENTANA_RAPIDO = 5

# Chequeos de la descarga: si una exportación trae mucho menos que la vez anterior, algo anda mal.
MIN_PROPORCION_INVENTARIO = 0.5   # SKUs en inventario vs. la última foto
MIN_PROPORCION_HISTORICO = 0.95   # el histórico de despachos no puede encogerse

COLUMNAS_PEDIDOS = ["Número de pedido", "Código del cliente", "SKU", "Número de orden de picking", "Fecha de pedido",
                    "Método de entrega", "Plataforma", "Estado del pedido", "Número de seguimiento", "Tipo de retiro"]
COLUMNAS_INVENTARIO = ["Customer Code", "Product Code", "Number available", "Number for outbound", "Frozen Qty.",
                       "Product Location"]
COLUMNAS_CATALOGO = ["Length", "Width", "Height", "Weight"]

# Clientes de prueba que no deben aparecer en el dashboard.
CLIENTES_EXCLUIDOS = {"TESTWT"}

# --- Reglas de tamaño (por pieza, con medidas del catálogo) ------------------
GRANDE = {"cm3": 17000, "kg": 5, "lado_cm": 80}
MEDIANO = {"cm3": 3000, "kg": 1, "lado_cm": 35}

# --- Reparto de surtido ------------------------------------------------------
# Órdenes de varios artículos -> encargado. Órdenes de una pieza: una persona surte chicas y medianas
# y la otra surte grandes. Los surtidores rotan: cada vez que cambien, agrega una línea con la fecha
# desde la que aplica y quién surte chicas y medianas. Se usa la última fecha <= al día de surtido.
ROTACION_CHICOS = {
    date(2026, 12, 16): "JOSE",
    date(2026, 12, 21): "EDGAR",
}
SURTIDORES_PIEZA = ["JOSE", "EDGAR"]   # los dos que se reparten las órdenes de una pieza
ENCARGADO = "ENCARGADO"
TIPO_UNA_PIEZA = "Una orden, un producto"
PERSONAS = ["JOSE", "EDGAR", "ENCARGADO"]


def chicos_por(dia):
    vigentes = [d for d in ROTACION_CHICOS if d <= dia]
    return ROTACION_CHICOS[max(vigentes)] if vigentes else SURTIDORES_PIEZA[0]


def roles(dia):
    ch = chicos_por(dia)
    gr = [p for p in SURTIDORES_PIEZA if p != ch][0]
    return {ch: "CHICOS_MEDIANOS", gr: "GRANDES", ENCARGADO: "MULTI"}

# --- Nombres de canal y paquetería ------------------------------------------
# El canal y la paquetería se calculan IGUAL en la vista diaria y en el histórico:
#   canal = plataforma de venta (si es OTHER, por método de entrega)
#   paquetería = prefijo de la guía (si aún no hay guía, por método de entrega)
# Las tablas CANAL_DIARIO / PAQ_DIARIO solo se usan como respaldo cuando falta la guía.
CANAL_DIARIO = {
    "TEMU_DROP_SHIPPING": "TEMU",
    "TK_DROP_SHIPPING": "TikTok",
    "JT_EXPRESS01": "JT Express",
    "MERCADO_DROP_SHIPPING": "Mercado Libre",
    "SHEIN_DROP_SHIPPING": "SHEIN",
}
PAQ_DIARIO = {
    "TEMU_DROP_SHIPPING": "J&T",
    "TK_DROP_SHIPPING": "J&T",
    "JT_EXPRESS01": "J&T",
    "MERCADO_DROP_SHIPPING": "Mercado Libre",
    "SHEIN_DROP_SHIPPING": "J&T",
}
# Histórico: canal por plataforma de venta; si es OTHER, por método de entrega.
CANAL_PLATAFORMA = {
    "SEMITEMU": "TEMU",
    "TEMU": "TEMU",
    "TIKTOK": "TikTok",
    "SHOPIFY": "Shopify",
    "ALIEXPRESS": "AliExpress",
    "MERCADO": "Mercado Libre",
    "SHEIN": "SHEIN",
}
CANAL_METODO_HIST = {
    "TK_DROP_SHIPPING": "TikTok",
    "TEMU_DROP_SHIPPING": "TEMU",
    "MERCADO_DROP_SHIPPING": "Mercado Libre",
    "SHEIN_DROP_SHIPPING": "SHEIN",
    "JT_EXPRESS01": "Shopify",
}
# Histórico: paquetería por el número de guía.
PAQ_GUIA = [  # (prefijo o regla, nombre)
    ("JMX", "J&T"),
    ("IM", "iMile"),
    ("MEL", "Mercado Libre"),
    ("EST22", "Estafeta"),  # guía de 22 caracteres que empieza con números (p. ej. 9999…AAA)
]
PAQ_GUIA_DEFAULT = {"MERCADO_DROP_SHIPPING": "Mercado Libre"}

ESTADOS_MX = [
    "Aguascalientes", "Baja California", "Baja California Sur", "Campeche", "Chiapas", "Chihuahua",
    "Ciudad de México", "Coahuila", "Colima", "Durango", "Estado de México", "Guanajuato", "Guerrero",
    "Hidalgo", "Jalisco", "Michoacán", "Morelos", "Nayarit", "Nuevo León", "Oaxaca", "Puebla",
    "Querétaro", "Quintana Roo", "San Luis Potosí", "Sinaloa", "Sonora", "Tabasco", "Tamaulipas",
    "Tlaxcala", "Veracruz", "Yucatán", "Zacatecas",
]
