"""Corrida diaria: descarga del WMS, recalcula y actualiza data/*.csv, index.html y surtido.html.

Uso:
    python -m automatizacion.actualizar                # en vivo (usa WMS_USUARIO / WMS_CONTRASENA)
    python -m automatizacion.actualizar --hasta 2026-12-21
    python -m automatizacion.actualizar --archivos carpeta/   # prueba sin conectarse (pedidos.csv,
                                                              # despachados.csv, inventario.csv, catalogo.xlsx)
"""
import argparse
import csv
import io
import os
import sys
from collections import Counter
from datetime import datetime, time, timedelta

from . import config as C
from . import construir as B

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(RAIZ, "data")

# Columnas exactas de cada CSV (mismo orden que el repositorio actual).
COLS = {
    "diario": ["fecha", "cliente", "ordenes", "piezas", "skus", "picking_lists", "ordenes_multiples", "piezas_multiples",
               "peso_kg", "volumen_m3", "piezas_grandes", "piezas_medianas", "piezas_chicas", "piezas_jose",
               "piezas_edgar", "piezas_encargado", "kg_jose", "kg_edgar", "kg_encargado", "waitout",
               "waitout_sin_pedido", "piezas_faltantes", "skus_2_ubicaciones", "antiguedad_prom_dias",
               "ordenes_mas_2_dias", "ordenes_mas_10kg", "ubicaciones_jose", "ubicaciones_edgar",
               "ubicaciones_encargado", "ubicaciones_total", "pct_top5_skus", "top5_skus", "chicos_por",
               "ordenes_jose", "m3_jose", "pz_chico_jose", "pz_mediano_jose", "pz_grande_jose", "ordenes_edgar",
               "m3_edgar", "pz_chico_edgar", "pz_mediano_edgar", "pz_grande_edgar", "ordenes_encargado",
               "m3_encargado", "pz_chico_encargado", "pz_mediano_encargado", "pz_grande_encargado"],
    "canales": ["fecha", "cliente", "canal", "ordenes", "piezas"],
    "clientes": ["fecha", "cliente", "ordenes", "piezas", "peso_kg"],
    "skus": ["fecha", "sku", "cliente", "producto", "piezas", "ubicacion", "tamano", "peso_kg"],
    "zonas": ["fecha", "cliente", "zona", "piezas"],
    "paq_dia": ["fecha", "cliente", "paq", "ordenes"],
    "surtidores": ["fecha", "cliente", "persona", "rol", "ordenes", "piezas", "chicas", "medianas", "grandes", "kg",
                   "m3", "ubicaciones", "skus", "kg_orden_max", "ordenes_10kg"],
    "surtidor_zonas": ["fecha", "cliente", "persona", "zona", "piezas", "ubicaciones", "kg"],
    "inventario": ["fecha", "sku", "cliente", "producto", "disponible", "salida_diaria_prom", "dias_inventario",
                   "dias_base"],
    "almacen": ["fecha", "cliente", "skus", "ubicaciones", "piezas", "m3", "kg"],
    "sin_movimiento": ["fecha", "cliente", "sku", "producto", "ubicaciones", "piezas", "m3", "dias_base"],
    "hist_dia": ["fecha", "ordenes", "cliente"],
    "hist_semana": ["semana", "ordenes", "paquetes", "kg", "horas_prom", "pct_24h", "cliente"],
    "hist_semana_mes": ["semana", "mes", "ordenes", "paquetes", "kg", "horas_sum", "n_h", "n24", "cliente"],
    "hist_mes": ["mes", "ordenes", "paquetes", "kg", "horas_prom", "pct_24h", "cliente"],
    "hist_mes_pub": ["mes", "ordenes", "dias", "incidencias", "pct_24h", "horas_prom", "cliente"],
    "hist_estado": ["mes", "cliente", "estado", "ordenes"],
    "hist_hora": ["mes", "hora", "ordenes", "cliente"],
    "hist_paq": ["mes", "paq", "ordenes", "cliente"],
    "hist_paq_dia": ["fecha", "paq", "ordenes", "cliente"],
    "hist_canal": ["mes", "canal", "ordenes", "cliente"],
    "canceladas": ["fecha", "cliente", "orden", "piezas", "paqueteria"],
    "conciliacion": ["fecha", "creados_wms_panel", "creados_hora_mexico", "de_dias_anteriores",
                     "surtidos_despues", "cancelados", "surtidos_dashboard"],
}
DIARIAS = ["diario", "canales", "clientes", "skus", "zonas", "paq_dia", "surtidores", "surtidor_zonas"]
FOTO = ["inventario", "almacen", "sin_movimiento"]  # dependen de la foto del inventario: solo el último día
WAITOUT = ["waitout", "waitout_sin_pedido", "piezas_faltantes"]
# Orden de las llaves en const DATA (index.html) y de dónde sale cada una.
ORDEN_DATA = ["diario", "canales", "skus", "zonas", "clientes", "inventario", "almacen", "sin_movimiento",
              "hist_semana", "hist_dia", "hist_mes", "hist_estado", "hist_hora", "hist_paq", "hist_paq_dia",
              "hist_semana_mes", "hist_canal", "paq_dia", "canceladas", "hist_rango"]


def log(*a):
    print("[actualizar]", *a, flush=True)


def descargar(hasta, archivos=None):
    """Devuelve (pedidos, despachados, cortados, inventario, catalogo) como listas de dict crudas."""
    if archivos:
        from .wms import leer_csv_texto

        def csvf(n):
            with open(os.path.join(archivos, n), encoding="utf-8-sig") as f:
                return leer_csv_texto(f.read())
        import openpyxl
        ws = openpyxl.load_workbook(os.path.join(archivos, "catalogo.xlsx"), read_only=True).active
        filas = list(ws.iter_rows(values_only=True))
        cat = [dict(zip([str(h or "") for h in filas[0]], f)) for f in filas[1:]]
        cortados = csvf("cortados.csv") if os.path.exists(os.path.join(archivos, "cortados.csv")) else []
        return csvf("pedidos.csv"), csvf("despachados.csv"), cortados, csvf("inventario.csv"), cat

    from .wms import WMS
    usuario, clave = os.environ.get("WMS_USUARIO"), os.environ.get("WMS_CONTRASENA")
    if not usuario or not clave:
        sys.exit("Faltan las variables WMS_USUARIO y WMS_CONTRASENA.")
    w = WMS(usuario, clave)
    log("sesión iniciada")
    ahora_wms = datetime.now(C.TZ_WMS).replace(tzinfo=None)

    def wms(dt_mx):
        return dt_mx.replace(tzinfo=C.TZ_MX).astimezone(C.TZ_WMS).replace(tzinfo=None)

    ini_ped = wms(datetime.combine(hasta - timedelta(days=C.DIAS_VENTANA_PEDIDOS), time(0)))
    pedidos = w.pedidos(C.ESTADOS_PEDIDO, "createDate", ini_ped, ahora_wms)
    log("pedidos:", len(pedidos))
    cortados = w.cortados("createDate", ini_ped, ahora_wms)
    log("cortados (cancelados):", len(cortados))
    despachados = w.pedidos(C.ESTADO_DESPACHADO, "shipTime", wms(datetime.combine(C.INICIO_HISTORICO, time(0))),
                            ahora_wms)
    log("despachados:", len(despachados))
    if despachados:
        cols = [k for k in despachados[0] if "seguimiento" in k.lower()]
        con_guia = {k: sum(1 for p in despachados if (p.get(k) or "").strip()) for k in cols}
        log("columnas de guía:", con_guia)
        import re as _re
        formas = Counter()
        for p in despachados:
            g = p.get("Número de seguimiento") or ""
            forma = _re.sub(r"[0-9]", "9", _re.sub(r"[A-Za-z]", "A", g))
            formas[(p.get("Código del cliente"), p.get("Plataforma"), repr(forma[:3]) + "…" + repr(forma[-3:]), len(g))] += 1
        for k, n in formas.most_common(8):
            log("forma de guía:", k, n)
    inventario = w.inventario()
    log("inventario:", len(inventario))
    catalogo = w.productos()
    log("catálogo:", len(catalogo))
    return pedidos, despachados, cortados, inventario, catalogo


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--hasta", help="último día de surtido a reportar (AAAA-MM-DD). Por omisión: ayer, hora de México.")
    ap.add_argument("--archivos", help="carpeta con exportaciones para probar sin conectarse al WMS")
    ap.add_argument("--repo", default=RAIZ, help="carpeta del repositorio (donde están data/ e index.html)")
    a = ap.parse_args(argv)

    hoy_mx = datetime.now(C.TZ_MX).date()
    hasta = datetime.strptime(a.hasta, "%Y-%m-%d").date() if a.hasta else hoy_mx - timedelta(days=1)
    data_dir = os.path.join(a.repo, "data")
    log("reportando hasta", hasta)

    crudo_ped, crudo_desp, crudo_cort, crudo_inv, crudo_cat = descargar(hasta, a.archivos)
    cat = B.leer_catalogo(crudo_cat)
    inv = B.leer_inventario(crudo_inv)
    cortados = B.leer_pedidos(crudo_cort)
    ids_cortados = {p["pedido"] for p in cortados}
    pedidos_todos = B.leer_pedidos(crudo_ped)
    pedidos = [p for p in pedidos_todos if p["pedido"] not in ids_cortados]
    despachados = [p for p in B.leer_pedidos(crudo_desp) if p["pedido"] not in ids_cortados]
    if not inv or not cat:
        sys.exit("El inventario o el catálogo vinieron vacíos; no actualizo nada.")

    # Días de surtido a recalcular
    desde = max(hasta - timedelta(days=C.DIAS_RECALCULO - 1), C.INICIO_DIARIO)
    por_dia = {}
    for p in pedidos:
        if p["fecha_surtido"] and desde <= p["fecha_surtido"] <= hasta:
            por_dia.setdefault(p["fecha_surtido"], []).append(p)
    if not por_dia:
        log("sin pedidos surtidos entre", desde, "y", hasta)
    dias = sorted(por_dia)
    ultimo = dias[-1] if dias else None
    log("días recalculados:", [d.isoformat() for d in dias])

    # Tablas existentes
    viejo = {n: B.leer_csv(os.path.join(data_dir, n + ".csv"))[0] for n in COLS}
    ubic_previas = {}
    for r in viejo["skus"]:
        if r.get("ubicacion") and r["ubicacion"] != "SIN":
            ubic_previas[r["sku"]] = [r["ubicacion"]]
    pendientes = Counter()
    for p in pedidos:
        if p["estado_pedido"] != "Ya despachado":
            for s, q in p["items"]:
                pendientes[s] += q

    nuevo = {n: [] for n in DIARIAS}
    for d in dias:
        T = B.tablas_dia(d, por_dia[d], cat, inv, ubic_previas, pendientes)
        for n in DIARIAS:
            nuevo[n].extend(T[n])
    fechas_nuevas = {d.isoformat() for d in dias}

    # El Wait Out solo se puede medir con la foto actual: en días anteriores se conserva lo que ya había.
    previo_wo = {(r["fecha"], r["cliente"]): r for r in viejo["diario"]}
    for f in nuevo["diario"]:
        if ultimo and f["fecha"] != ultimo.isoformat() and (f["fecha"], f["cliente"]) in previo_wo:
            for k in WAITOUT:
                f[k] = previo_wo[(f["fecha"], f["cliente"])].get(k, f[k])

    final = {}
    for n in DIARIAS:
        conservar = [r for r in viejo[n] if r.get("fecha") not in fechas_nuevas]
        final[n] = sorted(conservar + [{k: str(v) if v is not None else "" for k, v in r.items()} for r in nuevo[n]],
                          key=lambda r: (r["fecha"], r.get("cliente") != "TODOS", r.get("cliente", "")))

    # Inventario, almacén y sin movimiento: foto de hoy, con fecha del último día de surtido.
    if ultimo:
        T = B.tablas_inventario(ultimo, final["skus"], inv, cat)
        for n in FOTO:
            conservar = [r for r in viejo[n] if r.get("fecha") != ultimo.isoformat()]
            final[n] = conservar + [{k: str(v) for k, v in r.items()} for r in T[n]]
    else:
        for n in FOTO:
            final[n] = viejo[n]

    # Órdenes canceladas (pedidos cortados): se agregan a las ya registradas, una fila por orden.
    cancel = {r["orden"]: r for r in viejo["canceladas"]}
    for p in cortados:
        f = p["fecha_surtido"] or (p["t_pedido"].date() if p["t_pedido"] else None)
        if not f or f > hasta:
            continue
        cancel[p["pedido"]] = {"fecha": f.isoformat(), "cliente": p["cliente"], "orden": p["pedido"],
                               "piezas": str(sum(q for _, q in p["items"])),
                               "paqueteria": B.paq_de(p)}
    final["canceladas"] = sorted(cancel.values(), key=lambda r: (r["fecha"], r["cliente"], r["orden"]))

    # Histórico completo desde INICIO_HISTORICO hasta 'hasta'
    H = B.tablas_historico(despachados, hasta)
    for n in ["hist_dia", "hist_semana", "hist_semana_mes", "hist_estado", "hist_hora", "hist_paq", "hist_paq_dia",
              "hist_canal"]:
        final[n] = H[n]
    final["hist_mes"] = H["hist_mes_detalle"]
    final["hist_mes_pub"] = H["hist_mes"]

    # Conciliación WMS (Mi panel) -> dashboard, y controles de coherencia
    final["conciliacion"] = [{k: str(v) for k, v in r.items()} for r in B.conciliacion(dias, pedidos, cortados, hasta)]
    conc_previa = [r for r in viejo.get("conciliacion", []) if r.get("fecha") not in fechas_nuevas]
    final["conciliacion"] = sorted(conc_previa + final["conciliacion"], key=lambda r: r["fecha"])
    for r in final["conciliacion"]:
        if r["fecha"] in fechas_nuevas:
            log("conciliación %s: WMS Mi panel %s | creados hora MX %s | + de días anteriores %s | "
                "- se surten después %s | - cancelados %s | = dashboard %s" % (
                    r["fecha"], r["creados_wms_panel"], r["creados_hora_mexico"], r["de_dias_anteriores"],
                    r["surtidos_despues"], r["cancelados"], r["surtidos_dashboard"]))
    errores = B.controles({k: v for k, v in final.items()})
    if errores:
        for e in errores:
            log("INCOHERENCIA:", e)
        sys.exit("Se encontraron %d incoherencias; no se publicó nada." % len(errores))
    log("controles de coherencia: OK")

    # Escribir CSV
    os.makedirs(data_dir, exist_ok=True)
    for n, cols in COLS.items():
        B.escribir_csv(os.path.join(data_dir, n + ".csv"), final[n], cols)
    with open(os.path.join(data_dir, "hist_rango.txt"), "w") as f:
        f.write(" ".join(H["hist_rango"]))

    # Datos incrustados en las páginas
    def tip(n):
        rows = B.tipar([{k: r.get(k) for k in COLS[n]} for r in final[n]])
        return rows

    datos = {}
    for k in ORDEN_DATA:
        if k == "hist_rango":
            datos[k] = H["hist_rango"]
        elif k == "hist_mes":
            datos[k] = tip("hist_mes_pub")
        else:
            datos[k] = tip(k)
    ruta = os.path.join(a.repo, "index.html")
    html = open(ruta, encoding="utf-8").read()
    open(ruta, "w", encoding="utf-8").write(B.reemplazar_bloque(html, "DATA", datos))

    ruta = os.path.join(a.repo, "surtido.html")
    if os.path.exists(ruta):
        todos = lambda n: [r for r in tip(n) if r["cliente"] == "TODOS"]
        dia = [{k: r[k] for k in ("fecha", "ordenes", "piezas", "peso_kg", "volumen_m3")} for r in todos("diario")]
        D = {"sz": todos("surtidor_zonas"), "fechas": [r["fecha"] for r in dia], "su": todos("surtidores"), "dia": dia}
        html = open(ruta, encoding="utf-8").read()
        open(ruta, "w", encoding="utf-8").write(B.reemplazar_bloque(html, "D", D))
    log("listo")


if __name__ == "__main__":
    main()
