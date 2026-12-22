"""Corrida diaria: descarga del WMS, recalcula y actualiza data/*.csv, index.html y surtido.html.

Uso:
    python -m automatizacion.actualizar                # en vivo (usa WMS_USUARIO / WMS_CONTRASENA)
    python -m automatizacion.actualizar --hasta 2026-12-21
    python -m automatizacion.actualizar --archivos carpeta/   # prueba sin conectarse (pedidos.csv,
                                                              # despachados.csv, inventario.csv, catalogo.xlsx)
"""
import argparse
import csv
import hashlib
import io
import json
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


def descargar(hasta, archivos=None, modo="completo"):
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
        desp = csvf("despachados.csv") if modo == "completo" else None
        return csvf("pedidos.csv"), desp, cortados, csvf("inventario.csv"), cat

    from .wms import WMS
    usuario, clave = os.environ.get("WMS_USUARIO"), os.environ.get("WMS_CONTRASENA")
    if not usuario or not clave:
        sys.exit("Faltan las variables WMS_USUARIO y WMS_CONTRASENA.")
    w = WMS(usuario, clave)
    log("sesión iniciada")
    ahora_wms = datetime.now(C.TZ_WMS).replace(tzinfo=None)

    def wms(dt_mx):
        return dt_mx.replace(tzinfo=C.TZ_MX).astimezone(C.TZ_WMS).replace(tzinfo=None)

    ventana = C.DIAS_VENTANA_PEDIDOS if modo == "completo" else C.DIAS_VENTANA_RAPIDO
    ini_ped = wms(datetime.combine(hasta - timedelta(days=ventana), time(0)))
    pedidos = w.pedidos(C.ESTADOS_PEDIDO, "createDate", ini_ped, ahora_wms)
    log("pedidos:", len(pedidos))
    cortados = w.cortados("createDate", ini_ped, ahora_wms)
    log("cortados (cancelados):", len(cortados))
    despachados = None
    if modo == "completo":
        despachados = w.pedidos(C.ESTADO_DESPACHADO, "shipTime", wms(datetime.combine(C.INICIO_HISTORICO, time(0))),
                                ahora_wms)
        log("despachados:", len(despachados))
    if despachados:
        cols = [k for k in despachados[0] if "seguimiento" in k.lower()]
        con_guia = {k: sum(1 for p in despachados if (p.get(k) or "").strip()) for k in cols}
        log("columnas de guía:", con_guia)
    inventario = w.inventario()
    log("inventario:", len(inventario))
    catalogo = w.productos()
    log("catálogo:", len(catalogo))
    return pedidos, despachados, cortados, inventario, catalogo


def validar_descarga(modo, crudo_ped, crudo_desp, crudo_cort, crudo_inv, crudo_cat, viejo):
    """Etapa 1: la descarga trae lo que debe traer. Devuelve (errores, resumen)."""
    err = []
    res = {"pedidos": len(crudo_ped), "cancelados": len(crudo_cort), "inventario": len(crudo_inv),
           "catalogo": len(crudo_cat)}
    if crudo_desp is not None:
        res["despachados"] = len(crudo_desp)

    def faltan(filas, cols, nombre):
        if filas:
            f = [c for c in cols if not any(c == k or k.endswith("/" + c) or k.startswith(c + "/") for k in filas[0])]
            if f:
                err.append("%s: faltan columnas %s" % (nombre, ", ".join(f)))

    faltan(crudo_ped, C.COLUMNAS_PEDIDOS, "pedidos")
    faltan(crudo_desp or [], C.COLUMNAS_PEDIDOS, "despachados")
    faltan(crudo_inv, C.COLUMNAS_INVENTARIO, "inventario")
    faltan(crudo_cat, C.COLUMNAS_CATALOGO, "catálogo")
    if not crudo_inv:
        err.append("el inventario vino vacío")
    if not crudo_cat:
        err.append("el catálogo vino vacío")
    # comparación contra la última foto publicada
    alm = viejo.get("almacen", [])
    if alm and crudo_inv:
        ult = max(r["fecha"] for r in alm)
        antes = sum(int(B.num(r["skus"])) for r in alm if r["fecha"] == ult)
        con_stock = sum(1 for f in crudo_inv
                        if B.num(f.get("Number available")) + B.num(f.get("Number for outbound"))
                        + B.num(f.get("Frozen Qty.")) > 0)
        if antes and con_stock < C.MIN_PROPORCION_INVENTARIO * antes:
            err.append("el inventario trae %d SKUs con stock y la última foto tenía %d" % (con_stock, antes))
    if crudo_desp is not None:
        antes = sum(B.num(r["ordenes"]) for r in viejo.get("hist_dia", []) if r.get("cliente") == "TODOS")
        ahora = len([f for f in crudo_desp if (f.get("Código del cliente") or "") not in C.CLIENTES_EXCLUIDOS])
        if antes and ahora < C.MIN_PROPORCION_HISTORICO * antes:
            err.append("el histórico de despachos trae %d pedidos y antes había %d" % (ahora, antes))
    if not crudo_ped:
        log("AVISO: no hay pedidos en la ventana descargada (normal solo en días sin operación)")
    return err, res


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--hasta", help="último día de surtido a reportar (AAAA-MM-DD). Por omisión: ayer, hora de México.")
    ap.add_argument("--archivos", help="carpeta con exportaciones para probar sin conectarse al WMS")
    ap.add_argument("--repo", default=RAIZ, help="carpeta del repositorio (donde están data/ e index.html)")
    ap.add_argument("--modo", choices=["completo", "rapido"], default="completo",
                    help="completo: 14 días + histórico (diario). rapido: hoy y ayer (cada 15 min).")
    a = ap.parse_args(argv)
    modo = a.modo

    ahora_mx = datetime.now(C.TZ_MX).replace(tzinfo=None)
    hoy_mx = ahora_mx.date()
    if a.hasta:
        hasta = datetime.strptime(a.hasta, "%Y-%m-%d").date()
    else:
        hasta = hoy_mx if modo == "rapido" else hoy_mx - timedelta(days=1)
    data_dir = os.path.join(a.repo, "data")
    log("modo", modo, "| reportando hasta", hasta)
    estado = {"generado": ahora_mx.strftime("%Y-%m-%d %H:%M:%S"), "modo": modo, "hasta": hasta.isoformat(),
              "commit": os.environ.get("GITHUB_SHA", ""), "etapas": {}}

    def fallar(etapa, errores):
        for e in errores:
            log("ERROR [%s]:" % etapa, e)
        estado["etapas"][etapa] = {"ok": False, "errores": errores}
        sys.exit("Etapa '%s' con %d problema(s); no se publicó nada." % (etapa, len(errores)))

    # Tablas existentes
    viejo = {n: B.leer_csv(os.path.join(data_dir, n + ".csv"))[0] for n in COLS}

    # ---- Etapa 1: descarga ----
    try:
        crudo_ped, crudo_desp, crudo_cort, crudo_inv, crudo_cat = descargar(hasta, a.archivos, modo)
    except Exception as e:  # sesión, red, formato
        fallar("descarga", ["%s: %s" % (type(e).__name__, e)])
    errores, resumen = validar_descarga(modo, crudo_ped, crudo_desp, crudo_cort, crudo_inv, crudo_cat, viejo)
    if errores:
        fallar("descarga", errores)
    estado["etapas"]["descarga"] = {"ok": True, **resumen}
    log("etapa descarga: OK", resumen)
    cat = B.leer_catalogo(crudo_cat)
    inv = B.leer_inventario(crudo_inv)
    cortados = B.leer_pedidos(crudo_cort)
    ids_cortados = {p["pedido"] for p in cortados}
    pedidos_todos = B.leer_pedidos(crudo_ped)
    pedidos = [p for p in pedidos_todos if p["pedido"] not in ids_cortados]
    despachados = None
    if crudo_desp is not None:
        despachados = [p for p in B.leer_pedidos(crudo_desp) if p["pedido"] not in ids_cortados]

    # ---- Etapa 2: procesamiento ----
    dias_rec = C.DIAS_RECALCULO if modo == "completo" else C.DIAS_RECALCULO_RAPIDO
    desde = max(hasta - timedelta(days=dias_rec - 1), C.INICIO_DIARIO)
    por_dia = {}
    for p in pedidos:
        if p["fecha_surtido"] and desde <= p["fecha_surtido"] <= hasta:
            por_dia.setdefault(p["fecha_surtido"], []).append(p)
    if not por_dia:
        log("sin pedidos surtidos entre", desde, "y", hasta)
    dias = sorted(por_dia)
    ultimo = dias[-1] if dias else None
    log("días recalculados:", [d.isoformat() for d in dias])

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
    # Si una orden que estaba cortada ya no lo está en el WMS (vuelve a contarse como pedido), sale de la lista.
    vigentes = {p["pedido"] for p in pedidos}
    cancel = {r["orden"]: r for r in viejo["canceladas"] if r["orden"] not in vigentes}
    quitadas = [r["orden"] for r in viejo["canceladas"] if r["orden"] in vigentes]
    if quitadas:
        log("órdenes que ya no están canceladas en el WMS:", ", ".join(quitadas))
    for p in cortados:
        f = p["fecha_surtido"] or (p["t_pedido"].date() if p["t_pedido"] else None)
        if not f or f > hasta:
            continue
        cancel[p["pedido"]] = {"fecha": f.isoformat(), "cliente": p["cliente"], "orden": p["pedido"],
                               "piezas": str(sum(q for _, q in p["items"])),
                               "paqueteria": B.paq_de(p)}
    final["canceladas"] = sorted(cancel.values(), key=lambda r: (r["fecha"], r["cliente"], r["orden"]))

    # Histórico completo desde INICIO_HISTORICO hasta 'hasta' (solo en la corrida completa;
    # la rápida conserva el histórico guardado y la página suma los días posteriores como "por despachar").
    HIST = ["hist_dia", "hist_semana", "hist_semana_mes", "hist_estado", "hist_hora", "hist_paq", "hist_paq_dia",
            "hist_canal"]
    if despachados is not None:
        H = B.tablas_historico(despachados, hasta)
        for n in HIST:
            final[n] = H[n]
        final["hist_mes"] = H["hist_mes_detalle"]
        final["hist_mes_pub"] = H["hist_mes"]
        rango = H["hist_rango"]
    else:
        for n in HIST + ["hist_mes", "hist_mes_pub"]:
            final[n] = viejo[n]
        ruta_r = os.path.join(data_dir, "hist_rango.txt")
        rango = open(ruta_r).read().split() if os.path.exists(ruta_r) else [C.INICIO_HISTORICO.isoformat(),
                                                                            hasta.isoformat()]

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
        fallar("procesamiento", ["INCOHERENCIA: " + e for e in errores])
    estado["etapas"]["procesamiento"] = {"ok": True, "dias": sorted(fechas_nuevas),
                                         "conciliacion": [r for r in final["conciliacion"] if r["fecha"] in fechas_nuevas]}
    log("etapa procesamiento: OK (controles de coherencia y conciliación)")

    # Escribir CSV
    os.makedirs(data_dir, exist_ok=True)
    for n, cols in COLS.items():
        B.escribir_csv(os.path.join(data_dir, n + ".csv"), final[n], cols)
    with open(os.path.join(data_dir, "hist_rango.txt"), "w") as f:
        f.write(" ".join(rango))

    # Datos incrustados en las páginas
    def tip(n):
        rows = B.tipar([{k: r.get(k) for k in COLS[n]} for r in final[n]])
        return rows

    datos = {}
    for k in ORDEN_DATA:
        if k == "hist_rango":
            datos[k] = rango
        elif k == "hist_mes":
            datos[k] = tip("hist_mes_pub")
        else:
            datos[k] = tip(k)
    ruta = os.path.join(a.repo, "index.html")
    html = open(ruta, encoding="utf-8").read()
    html = B.reemplazar_bloque(html, "DATA", datos)
    open(ruta, "w", encoding="utf-8").write(html)
    # Huella de los datos publicados: la etapa de publicación la compara con lo que sirve la página.
    estado["huella_datos"] = hashlib.sha256(B.bloque(html, "DATA").encode("utf-8")).hexdigest()

    ruta = os.path.join(a.repo, "surtido.html")
    if os.path.exists(ruta):
        todos = lambda n: [r for r in tip(n) if r["cliente"] == "TODOS"]
        dia = [{k: r[k] for k in ("fecha", "ordenes", "piezas", "peso_kg", "volumen_m3")} for r in todos("diario")]
        D = {"sz": todos("surtidor_zonas"), "fechas": [r["fecha"] for r in dia], "su": todos("surtidores"), "dia": dia}
        html = open(ruta, encoding="utf-8").read()
        open(ruta, "w", encoding="utf-8").write(B.reemplazar_bloque(html, "D", D))
    with open(os.path.join(data_dir, "estado.json"), "w", encoding="utf-8") as f:
        json.dump(estado, f, ensure_ascii=False, indent=1)
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a") as f:
            f.write("huella=%s\ngenerado=%s\n" % (estado["huella_datos"], estado["generado"]))
    log("listo | generado", estado["generado"], "| huella", estado["huella_datos"][:12])


if __name__ == "__main__":
    main()
