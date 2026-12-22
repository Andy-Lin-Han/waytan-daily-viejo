"""Convierte las exportaciones del WMS en las tablas que usa el dashboard (data/*.csv)
y actualiza los datos incrustados en index.html y surtido.html.

Las tablas, columnas y nombres son los mismos que ya usa la página, para que
no haya que tocar nada del HTML aparte del bloque de datos.
"""
import csv
import json
import math
import os
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from . import config as C

TODOS = "TODOS"

# --------------------------------------------------------------------------
# utilidades
# --------------------------------------------------------------------------

def num(x, defecto=0.0):
    try:
        if x is None or x == "":
            return defecto
        return float(str(x).replace(",", "").strip())
    except ValueError:
        return defecto


def r1(x):
    return round(x + 0.0, 1)


def r2(x):
    return round(x + 0.0, 2)


def r3(x):
    return round(x + 0.0, 3)


def a_mx(texto):
    """Fecha del WMS (texto) -> datetime en hora de México. None si viene vacía."""
    if not texto or texto.startswith("0000"):
        return None
    try:
        dt = datetime.strptime(texto.strip()[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    return dt.replace(tzinfo=C.TZ_WMS).astimezone(C.TZ_MX).replace(tzinfo=None)


def fecha_picking(codigo):
    """PL22612210001 -> 2026-12-21 (los 6 dígitos después de 'PL2' son AAMMDD)."""
    m = re.match(r"PL\d(\d{2})(\d{2})(\d{2})", codigo or "")
    if not m:
        return None
    try:
        return date(2000 + int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def items(sku_texto):
    """'A*1/B*2' -> [('A',1),('B',2)]"""
    out = []
    for parte in re.split(r"[/;]", sku_texto or ""):
        parte = parte.strip()
        if not parte:
            continue
        if "*" in parte:
            s, q = parte.rsplit("*", 1)
            out.append((s.strip(), int(num(q, 1))))
        else:
            out.append((parte, 1))
    return out


def _sin_acentos(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").lower().strip()


_ESTADOS = {_sin_acentos(e): e for e in C.ESTADOS_MX}
_ESTADOS.update({
    "mexico": "Estado de México", "edo. de mexico": "Estado de México", "edomex": "Estado de México",
    "cdmx": "Ciudad de México", "distrito federal": "Ciudad de México",
    "coahuila de zaragoza": "Coahuila", "michoacan de ocampo": "Michoacán",
    "veracruz de ignacio de la llave": "Veracruz",
})


def estado_mx(s):
    s = (s or "").strip()
    return _ESTADOS.get(_sin_acentos(s), s.title() if s.isupper() else s)


def lunes(d):
    return d - timedelta(days=d.weekday())


# --------------------------------------------------------------------------
# catálogo e inventario
# --------------------------------------------------------------------------

def _col(fila, *nombres):
    for n in nombres:
        for k in fila:
            if k == n or k.endswith("/" + n) or k.startswith(n + "/"):
                return fila[k]
    return None


def tamano(cm3, kg, lado):
    g, m = C.GRANDE, C.MEDIANO
    if cm3 >= g["cm3"] or kg >= g["kg"] or lado >= g["lado_cm"]:
        return "GRANDE"
    if cm3 >= m["cm3"] or kg >= m["kg"] or lado >= m["lado_cm"]:
        return "MEDIANO"
    return "CHICO"


def leer_catalogo(filas):
    cat = {}
    for f in filas:
        cod = str(_col(f, "Product Barcode", "产品代码") or "").strip()
        if not cod:
            continue
        l, a, h = (num(_col(f, n)) for n in ("Length", "Width", "Height"))
        kg = num(_col(f, "Weight", "重量"))
        cm3 = l * a * h
        lado = max(l, a, h)
        cat[cod] = {
            "cliente": str(_col(f, "Customer Code", "客户代码") or ""),
            "producto": str(_col(f, "Product Title(EN)") or _col(f, "Product Title") or "")[:60],
            "kg": kg,
            "m3": cm3 / 1e6,
            "tam": tamano(cm3, kg, lado),
        }
    return cat


def leer_inventario(filas):
    inv = {}
    for f in filas:
        cod = (f.get("Product Code") or "").strip()
        if not cod:
            continue
        ubic = [u.strip() for u in re.split(r"[\n,]", f.get("Product Location") or "") if u.strip()]
        nombre = (f.get("Product Name ZH/EN") or "").strip()
        m = re.search(r"\[(.*)\]", nombre)
        inv[cod] = {
            "cliente": (f.get("Customer Code") or "").strip(),
            "disponible": int(num(f.get("Number available"))),
            "salida": int(num(f.get("Number for outbound"))),
            "congelado": int(num(f.get("Frozen Qty."))),
            "ubicaciones": ubic,
            "kg": num(f.get("Weight/PC")),
            "producto": (m.group(1) if m else nombre)[:60],
        }
    return inv


# --------------------------------------------------------------------------
# pedidos
# --------------------------------------------------------------------------

def leer_pedidos(filas):
    out = []
    for f in filas:
        cli = (f.get("Código del cliente") or "").strip()
        if not cli or cli in C.CLIENTES_EXCLUIDOS:
            continue
        pl = (f.get("Número de orden de picking") or "").strip()
        t_ped = a_mx(f.get("Fecha de pedido"))
        t_imp = a_mx(f.get("Hora de impresión"))
        fs = fecha_picking(pl) or (t_imp.date() if t_imp else None)
        out.append({
            "pedido": f.get("Número de pedido") or "",
            "cliente": cli,
            "metodo": (f.get("Método de entrega") or "").strip(),
            "plataforma": (f.get("Plataforma") or "").strip().upper(),
            "tipo": (f.get("Tipo de retiro") or "").strip(),
            "estado_pedido": (f.get("Estado del pedido") or "").strip(),
            "incidencia": (f.get("Circunstancias inusuales") or "Ninguno").strip() not in ("", "Ninguno", "None", "无"),
            "estado": estado_mx(f.get("州 \\ 省") or f.get("State \\ Province") or ""),
            "items": items(f.get("SKU")),
            "pl": pl,
            "fecha_surtido": fs,
            "t_pedido": t_ped,
            "t_impresion": t_imp,
            "t_empaque": a_mx(f.get("Tiempo de embalaje")),
            "t_envio": a_mx(f.get("Fecha de envío")),
            "peso_real": num(f.get("Peso real")),
            "guia": (f.get("Número de seguimiento") or "").strip(),
            "paquetes": int(num(f.get("订单内件数"), 0)) or sum(q for _, q in items(f.get("SKU"))),
        })
    return out


def canal_de(p):
    return canal_hist(p)


def paq_de(p):
    return paq_por_guia(p) if p["guia"].strip() else C.PAQ_DIARIO.get(p["metodo"], "J&T")


def paq_por_guia(p):
    # El WMS a veces exporta la guía con tabuladores, comillas o espacios alrededor.
    g = re.sub(r"[^0-9A-Z]", "", p["guia"].upper())
    for regla, nombre in C.PAQ_GUIA:
        if regla == "EST22":
            if len(g) == 22 and g[:6].isdigit():
                return nombre
        elif g.startswith(regla):
            return nombre
    return C.PAQ_GUIA_DEFAULT.get(p["metodo"], "J&T")


def canal_hist(p):
    c = C.CANAL_PLATAFORMA.get(p["plataforma"])
    return c or C.CANAL_METODO_HIST.get(p["metodo"], p["metodo"] or "Otro")


# --------------------------------------------------------------------------
# tablas diarias (un día de surtido)
# --------------------------------------------------------------------------

def _unidad(sku, cat, inv):
    c = cat.get(sku)
    if c:
        return c
    i = inv.get(sku, {})
    return {"cliente": i.get("cliente", ""), "producto": i.get("producto", sku), "kg": i.get("kg", 0.0), "m3": 0.0, "tam": "CHICO"}


def persona_de(p, cat, inv, roles):
    if p["tipo"] != C.TIPO_UNA_PIEZA or len(p["items"]) != 1 or p["items"][0][1] != 1:
        return C.ENCARGADO
    quien = {r: k for k, r in roles.items()}
    sku = p["items"][0][0]
    if _unidad(sku, cat, inv)["tam"] == "GRANDE":
        return quien["GRANDES"]
    return quien["CHICOS_MEDIANOS"]


def tablas_dia(fecha, pedidos, cat, inv, ubic_previas, pendientes_sku):
    """Devuelve dict de listas de filas para un día de surtido."""
    fs = fecha.isoformat()
    roles = C.roles(fecha)
    T = defaultdict(list)
    clientes = sorted({p["cliente"] for p in pedidos})
    grupos = [(TODOS, pedidos)] + [(c, [p for p in pedidos if p["cliente"] == c]) for c in clientes]

    def ubic(sku):
        u = inv.get(sku, {}).get("ubicaciones") or ubic_previas.get(sku, [])
        return u

    def ubic1(sku):
        u = ubic(sku)
        return u[0] if u else "SIN"

    for cli, ps in grupos:
        pz_sku = Counter()
        per = {k: {"ordenes": 0, "piezas": 0, "kg": 0.0, "m3": 0.0, "CHICO": 0, "MEDIANO": 0, "GRANDE": 0,
                   "ubic": set(), "skus": set(), "kg_max": 0.0, "o10": 0, "zonas": defaultdict(lambda: [0, set(), 0.0])}
               for k in C.PERSONAS}
        tam = Counter()
        kg_tot = m3_tot = 0.0
        canal = defaultdict(lambda: [0, 0])
        paq = Counter()
        zonas = Counter()
        antig = []
        mas2 = mas10 = 0
        multi_o = multi_p = 0
        for p in ps:
            persona = persona_de(p, cat, inv, roles)
            kg_o = m3_o = 0.0
            pz_o = 0
            for sku, q in p["items"]:
                u = _unidad(sku, cat, inv)
                pz_sku[sku] += q
                pz_o += q
                kg_o += u["kg"] * q
                m3_o += u["m3"] * q
                tam[u["tam"]] += q
                pp = per[persona]
                pp[u["tam"]] += q
                pp["skus"].add(sku)
                l1 = ubic1(sku)
                pp["ubic"].add(l1)
                z = l1[0].upper() if l1 and l1 != "SIN" else "?"
                zonas[z] += q
                zz = pp["zonas"][z]
                zz[0] += q
                zz[1].add(l1)
                zz[2] += u["kg"] * q
            pp = per[persona]
            pp["ordenes"] += 1
            pp["piezas"] += pz_o
            pp["kg"] += kg_o
            pp["m3"] += m3_o
            pp["kg_max"] = max(pp["kg_max"], kg_o)
            if kg_o > 10:
                pp["o10"] += 1
                mas10 += 1
            if persona == C.ENCARGADO:
                multi_o += 1
                multi_p += pz_o
            kg_tot += kg_o
            m3_tot += m3_o
            canal[canal_de(p)][0] += 1
            canal[canal_de(p)][1] += pz_o
            paq[paq_de(p)] += 1
            if p["t_pedido"] and p["t_impresion"]:
                d = (p["t_impresion"] - p["t_pedido"]).total_seconds() / 86400
                antig.append(max(d, 0))
                if d > 2:
                    mas2 += 1

        piezas = sum(pz_sku.values())
        top = pz_sku.most_common(5)
        # Wait Out: piezas apartadas para salida en el inventario contra lo pedido aún sin despachar.
        sin_pedido = faltan = 0
        for sku in pz_sku:
            out = inv.get(sku, {}).get("salida", 0)
            pend = pendientes_sku.get(sku, 0)
            sin_pedido += max(0, out - pend)
            faltan += max(0, min(pend, pz_sku[sku]) - out)
        ub_tot = {ubic1(s) for s in pz_sku}
        fila = {
            "fecha": fs, "cliente": cli, "ordenes": len(ps), "piezas": piezas, "skus": len(pz_sku),
            "picking_lists": len({p["pl"] for p in ps if p["pl"]}) or None,
            "ordenes_multiples": multi_o, "piezas_multiples": multi_p,
            "peso_kg": r1(kg_tot), "volumen_m3": r2(m3_tot),
            "piezas_grandes": tam["GRANDE"], "piezas_medianas": tam["MEDIANO"], "piezas_chicas": tam["CHICO"],
            "piezas_jose": per["JOSE"]["piezas"], "piezas_edgar": per["EDGAR"]["piezas"],
            "piezas_encargado": per["ENCARGADO"]["piezas"],
            "kg_jose": r1(per["JOSE"]["kg"]), "kg_edgar": r1(per["EDGAR"]["kg"]),
            "kg_encargado": r1(per["ENCARGADO"]["kg"]),
            "waitout": piezas - faltan + sin_pedido, "waitout_sin_pedido": sin_pedido, "piezas_faltantes": faltan,
            "skus_2_ubicaciones": sum(1 for s in pz_sku if len(ubic(s)) >= 2),
            "antiguedad_prom_dias": r1(sum(antig) / len(antig)) if antig else 0.0,
            "ordenes_mas_2_dias": mas2, "ordenes_mas_10kg": mas10,
            "ubicaciones_jose": len(per["JOSE"]["ubic"]), "ubicaciones_edgar": len(per["EDGAR"]["ubic"]),
            "ubicaciones_encargado": len(per["ENCARGADO"]["ubic"]), "ubicaciones_total": len(ub_tot),
            "pct_top5_skus": r1(100 * sum(q for _, q in top) / piezas) if piezas else 0.0,
            "top5_skus": ", ".join(s for s, _ in top),
            "chicos_por": C.chicos_por(fecha),
        }
        for k, nom in (("JOSE", "jose"), ("EDGAR", "edgar"), ("ENCARGADO", "encargado")):
            pp = per[k]
            fila["ordenes_" + nom] = float(pp["ordenes"])
            fila["m3_" + nom] = r2(pp["m3"])
            fila["pz_chico_" + nom] = float(pp["CHICO"])
            fila["pz_mediano_" + nom] = float(pp["MEDIANO"])
            fila["pz_grande_" + nom] = float(pp["GRANDE"])
        T["diario"].append(fila)

        for c in sorted(canal):
            T["canales"].append({"fecha": fs, "cliente": cli, "canal": c, "ordenes": canal[c][0], "piezas": canal[c][1]})
        for z in sorted(zonas):
            T["zonas"].append({"fecha": fs, "cliente": cli, "zona": z, "piezas": zonas[z]})
        for k in C.PERSONAS:
            pp = per[k]
            T["surtidores"].append({
                "fecha": fs, "cliente": cli, "persona": k, "rol": roles[k], "ordenes": pp["ordenes"],
                "piezas": pp["piezas"], "chicas": pp["CHICO"], "medianas": pp["MEDIANO"], "grandes": pp["GRANDE"],
                "kg": r1(pp["kg"]), "m3": r3(pp["m3"]), "ubicaciones": len(pp["ubic"]), "skus": len(pp["skus"]),
                "kg_orden_max": r1(pp["kg_max"]), "ordenes_10kg": pp["o10"],
            })
            for z in sorted(pp["zonas"]):
                q, us, kg = pp["zonas"][z]
                T["surtidor_zonas"].append({"fecha": fs, "cliente": cli, "persona": k, "zona": z, "piezas": q,
                                            "ubicaciones": len(us), "kg": r1(kg)})
        if cli != TODOS:
            T["clientes"].append({"fecha": fs, "cliente": cli, "ordenes": len(ps), "piezas": piezas, "peso_kg": r1(kg_tot)})
            for c in sorted(paq):
                T["paq_dia"].append({"fecha": fs, "cliente": cli, "paq": c, "ordenes": paq[c]})
        else:
            for sku in sorted(pz_sku):
                u = _unidad(sku, cat, inv)
                T["skus"].append({"fecha": fs, "sku": sku, "cliente": u["cliente"] or sku.split("-")[0],
                                  "producto": u["producto"], "piezas": pz_sku[sku], "ubicacion": ubic1(sku),
                                  "tamano": u["tam"], "peso_kg": r1(u["kg"] * pz_sku[sku])})
    # paq_dia también lleva fila TODOS
    tot = Counter()
    for r in T["paq_dia"]:
        tot[r["paq"]] += r["ordenes"]
    T["paq_dia"] = [{"fecha": fs, "cliente": TODOS, "paq": k, "ordenes": v} for k, v in sorted(tot.items())] + T["paq_dia"]
    return T


def tablas_inventario(fecha, skus_hist, inv, cat):
    """inventario (SKUs movidos ese día), almacen y sin_movimiento con la foto del inventario."""
    fs = fecha.isoformat()
    fechas = sorted({r["fecha"] for r in skus_hist if r["fecha"] <= fs})[-7:]
    base = len(fechas)
    sal = Counter()
    for r in skus_hist:
        if r["fecha"] in fechas:
            sal[r["sku"]] += int(num(r["piezas"]))
    T = defaultdict(list)
    hoy = [r for r in skus_hist if r["fecha"] == fs]
    for r in sorted(hoy, key=lambda x: x["sku"]):
        disp = inv.get(r["sku"], {}).get("disponible", 0)
        prom = sal[r["sku"]] / base if base else 0
        T["inventario"].append({"fecha": fs, "sku": r["sku"], "cliente": r["cliente"], "producto": r["producto"],
                                "disponible": disp, "salida_diaria_prom": r1(prom),
                                "dias_inventario": r1(disp / prom) if prom else 9999.0, "dias_base": base})
    alm = defaultdict(lambda: {"skus": 0, "ubic": set(), "piezas": 0, "m3": 0.0, "kg": 0.0})
    for sku, i in sorted(inv.items()):
        cli = i["cliente"]
        if cli in C.CLIENTES_EXCLUIDOS:
            continue
        total = i["disponible"] + i["salida"] + i["congelado"]
        if total <= 0:
            continue
        u = cat.get(sku, {"m3": 0.0, "kg": i["kg"], "producto": i["producto"]})
        a = alm[cli]
        a["skus"] += 1
        a["ubic"].update(i["ubicaciones"])
        a["piezas"] += total
        a["m3"] += u["m3"] * total
        a["kg"] += (u["kg"] or i["kg"]) * total
        if sal[sku] == 0:
            T["sin_movimiento"].append({"fecha": fs, "cliente": cli, "sku": sku,
                                        "producto": u.get("producto") or i["producto"],
                                        "ubicaciones": ", ".join(i["ubicaciones"]), "piezas": total,
                                        "m3": r2(u["m3"] * total), "dias_base": base})
    for cli in sorted(alm):
        a = alm[cli]
        T["almacen"].append({"fecha": fs, "cliente": cli, "skus": a["skus"], "ubicaciones": len(a["ubic"]),
                             "piezas": a["piezas"], "m3": r2(a["m3"]), "kg": r1(a["kg"])})
    return T


# --------------------------------------------------------------------------
# histórico de despachos
# --------------------------------------------------------------------------

def tablas_historico(despachados, hasta):
    ps = [p for p in despachados if p["t_envio"] and C.INICIO_HISTORICO <= p["t_envio"].date() <= hasta]
    T = defaultdict(list)
    clientes = [TODOS] + sorted({p["cliente"] for p in ps})

    def horas(p):
        if p["t_pedido"] and p["t_envio"]:
            return max((p["t_envio"] - p["t_pedido"]).total_seconds() / 3600, 0)
        return None

    for cli in clientes:
        sub = ps if cli == TODOS else [p for p in ps if p["cliente"] == cli]
        dia, sem, semmes, mes = Counter(), {}, {}, {}
        hora, paq, paqd, canal, est = Counter(), Counter(), Counter(), Counter(), Counter()
        dias_mes = defaultdict(set)
        inc = Counter()
        for p in sub:
            d = p["t_envio"].date()
            m = d.strftime("%Y-%m")
            w = lunes(d).isoformat()
            h = horas(p)
            dia[d.isoformat()] += 1
            for clave, tabla in (((w,), sem), ((w, m), semmes), ((m,), mes)):
                a = tabla.setdefault(clave, [0, 0, 0.0, 0.0, 0, 0])
                a[0] += 1
                a[1] += p["paquetes"]
                a[2] += p["peso_real"]
                if h is not None:
                    a[3] += h
                    a[4] += 1
                    a[5] += 1 if h <= 24 else 0
            dias_mes[m].add(d)
            inc[m] += 1 if p["incidencia"] else 0
            if p["t_empaque"]:
                hora[(p["t_empaque"].strftime("%Y-%m"), p["t_empaque"].hour)] += 1
            pq = paq_de(p)
            paq[(m, pq)] += 1
            paqd[(d.isoformat(), pq)] += 1
            canal[(m, canal_de(p))] += 1
            if p["estado"]:
                est[(m, p["estado"])] += 1
        for k in sorted(dia):
            T["hist_dia"].append({"fecha": k, "ordenes": dia[k], "cliente": cli})
        for (w,), a in sorted(sem.items()):
            T["hist_semana"].append({"semana": w, "ordenes": float(a[0]), "paquetes": float(a[1]), "kg": r1(a[2]),
                                     "horas_prom": r1(a[3] / a[4]) if a[4] else 0.0,
                                     "pct_24h": r1(100 * a[5] / a[4]) if a[4] else 0.0, "cliente": cli})
        for (w, m), a in sorted(semmes.items()):
            T["hist_semana_mes"].append({"semana": w, "mes": m, "ordenes": a[0], "paquetes": a[1], "kg": r1(a[2]),
                                         "horas_sum": r1(a[3]), "n_h": a[4], "n24": a[5], "cliente": cli})
        for (m,), a in sorted(mes.items()):
            T["hist_mes_detalle"].append({"mes": m, "ordenes": a[0], "paquetes": a[1], "kg": r1(a[2]),
                                          "horas_prom": r1(a[3] / a[4]) if a[4] else 0.0,
                                          "pct_24h": r1(100 * a[5] / a[4]) if a[4] else 0.0, "cliente": cli})
            # días calendario del mes dentro del rango del histórico
            ini_m = max(C.INICIO_HISTORICO, date(int(m[:4]), int(m[5:]), 1))
            fin_m = min(hasta, (date(int(m[:4]) + int(m[5:]) // 12, int(m[5:]) % 12 + 1, 1) - timedelta(days=1)))
            T["hist_mes"].append({"mes": m, "ordenes": float(a[0]), "dias": float((fin_m - ini_m).days + 1),
                                  "incidencias": float(inc[m]),
                                  "pct_24h": r1(100 * a[5] / a[4]) if a[4] else 0.0,
                                  "horas_prom": r1(a[3] / a[4]) if a[4] else 0.0, "cliente": cli})
        for (m, h), n in sorted(hora.items()):
            T["hist_hora"].append({"mes": m, "hora": h, "ordenes": n, "cliente": cli})
        for (m, k), n in sorted(paq.items()):
            T["hist_paq"].append({"mes": m, "paq": k, "ordenes": n, "cliente": cli})
        for (d, k), n in sorted(paqd.items()):
            T["hist_paq_dia"].append({"fecha": d, "paq": k, "ordenes": n, "cliente": cli})
        for (m, k), n in sorted(canal.items()):
            T["hist_canal"].append({"mes": m, "canal": k, "ordenes": n, "cliente": cli})
        for (m, e), n in sorted(est.items()):
            T["hist_estado"].append({"mes": m, "cliente": cli, "estado": e, "ordenes": n})
    T["hist_rango"] = [C.INICIO_HISTORICO.isoformat(), hasta.isoformat()]
    return T


# --------------------------------------------------------------------------
# archivos del repositorio
# --------------------------------------------------------------------------

COLUMNAS = {
    "diario": None, "canales": None, "skus": None, "zonas": None, "clientes": None, "inventario": None,
    "almacen": None, "sin_movimiento": None, "paq_dia": None, "surtidores": None, "surtidor_zonas": None,
    "hist_semana": None, "hist_dia": None, "hist_estado": None, "hist_hora": None, "hist_paq": None,
    "hist_paq_dia": None, "hist_semana_mes": None, "hist_canal": None,
}


def leer_csv(ruta):
    if not os.path.exists(ruta):
        return [], None
    with open(ruta, encoding="utf-8") as f:
        r = csv.DictReader(f)
        return list(r), r.fieldnames


def escribir_csv(ruta, filas, columnas):
    with open(ruta, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columnas, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        for fila in filas:
            w.writerow({k: ("" if fila.get(k) is None else fila.get(k)) for k in columnas})


def a_json(v):
    """Convierte texto de CSV a número cuando corresponde (igual que el DATA actual)."""
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return v
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    if re.fullmatch(r"-?\d+\.\d+", v):
        return float(v)
    return v


def tipar(filas):
    return [{k: a_json(v) for k, v in f.items()} for f in filas]


def bloque(html, nombre):
    """Texto JSON de 'const NOMBRE = {...};' tal como está en el HTML."""
    m = re.search(r"const %s = (\{.*?\});\n" % re.escape(nombre), html, re.S)
    if not m:
        raise RuntimeError("No encontré 'const %s = {...};' en el HTML." % nombre)
    return m.group(1)


def reemplazar_bloque(html, nombre, objeto):
    patron = re.compile(r"(const %s = )\{.*?\};\n" % re.escape(nombre), re.S)
    if not patron.search(html):
        raise RuntimeError("No encontré 'const %s = {...};' en el HTML." % nombre)
    js = json.dumps(objeto, ensure_ascii=False)
    return patron.sub(lambda m: m.group(1) + js + ";\n", html, count=1)


# --------------------------------------------------------------------------
# conciliación y controles de coherencia
# --------------------------------------------------------------------------

def conciliacion(dias, pedidos_todos, cortados, hasta):
    """Explica, día por día, cómo se pasa de 'pedidos creados' (lo que muestra Mi panel del WMS)
    a 'pedidos surtidos' (lo que muestra el dashboard)."""
    filas = []
    for d in dias:
        sur = [p for p in pedidos_todos if p["fecha_surtido"] == d]
        cre_mx = [p for p in pedidos_todos if p["t_pedido"] and p["t_pedido"].date() == d]
        cre_cn = [p for p in pedidos_todos + cortados
                  if p["t_pedido"] and (p["t_pedido"] + timedelta(hours=14)).date() == d]
        previos = [p for p in sur if p["t_pedido"] and p["t_pedido"].date() < d]
        para_despues = [p for p in cre_mx if not p["fecha_surtido"] or p["fecha_surtido"] > d]
        canc = [p for p in cortados if p["fecha_surtido"] == d]
        filas.append({
            "fecha": d.isoformat(),
            "creados_wms_panel": len(cre_cn),
            "creados_hora_mexico": len(cre_mx),
            "de_dias_anteriores": len(previos),
            "surtidos_despues": len(para_despues),
            "cancelados": len(canc),
            "surtidos_dashboard": len(sur),
        })
    return filas


def controles(final):
    """Devuelve una lista de incoherencias. Si hay alguna, no se publica nada."""
    err = []

    def suma(filas, llave, campo, filtro=lambda r: True):
        out = Counter()
        for r in filas:
            if filtro(r):
                out[tuple(r[k] for k in llave)] += num(r[campo])
        return out

    d = final["diario"]
    tot = {(r["fecha"]): r for r in d if r["cliente"] == TODOS}
    por_cli = suma(d, ["fecha"], "ordenes", lambda r: r["cliente"] != TODOS)
    pz_cli = suma(d, ["fecha"], "piezas", lambda r: r["cliente"] != TODOS)
    for f, r in tot.items():
        if num(r["ordenes"]) != por_cli[(f,)]:
            err.append("%s: órdenes TODOS (%s) ≠ suma de clientes (%d)" % (f, r["ordenes"], por_cli[(f,)]))
        if num(r["piezas"]) != pz_cli[(f,)]:
            err.append("%s: piezas TODOS (%s) ≠ suma de clientes (%d)" % (f, r["piezas"], pz_cli[(f,)]))
    can_o = suma(final["canales"], ["fecha", "cliente"], "ordenes")
    can_p = suma(final["canales"], ["fecha", "cliente"], "piezas")
    paq_o = suma(final["paq_dia"], ["fecha", "cliente"], "ordenes")
    sur_o = suma(final["surtidores"], ["fecha", "cliente"], "ordenes")
    sur_p = suma(final["surtidores"], ["fecha", "cliente"], "piezas")
    zon_p = suma(final["zonas"], ["fecha", "cliente"], "piezas")
    sku_p = suma(final["skus"], ["fecha"], "piezas")
    for r in d:
        k = (r["fecha"], r["cliente"])
        o, pz = num(r["ordenes"]), num(r["piezas"])
        for nombre, val in (("canales", can_o[k]), ("paqueterías", paq_o[k]), ("surtidores", sur_o[k])):
            if k in can_o and val != o:
                err.append("%s %s: órdenes del día (%d) ≠ suma por %s (%d)" % (k[0], k[1], o, nombre, val))
        for nombre, val in (("canales", can_p[k]), ("surtidores", sur_p[k]), ("zonas", zon_p[k])):
            if k in can_p and val != pz:
                err.append("%s %s: piezas del día (%d) ≠ suma por %s (%d)" % (k[0], k[1], pz, nombre, val))
        if r["cliente"] == TODOS and (r["fecha"],) in sku_p and sku_p[(r["fecha"],)] != pz:
            err.append("%s: piezas del día (%d) ≠ suma por SKU (%d)" % (r["fecha"], pz, sku_p[(r["fecha"],)]))
    # histórico: el mes cuadra con los días, las paqueterías y los canales; TODOS = suma de clientes
    hm = suma(final["hist_mes"], ["mes", "cliente"], "ordenes")
    hd = Counter()
    for r in final["hist_dia"]:
        hd[(r["fecha"][:7], r["cliente"])] += num(r["ordenes"])
    hp = suma(final["hist_paq"], ["mes", "cliente"], "ordenes")
    hc = suma(final["hist_canal"], ["mes", "cliente"], "ordenes")
    for k, v in hm.items():
        for nombre, otro in (("días", hd), ("paqueterías", hp), ("canales", hc)):
            if otro[k] != v:
                err.append("Histórico %s %s: órdenes del mes (%d) ≠ suma por %s (%d)" % (k[0], k[1], v, nombre, otro[k]))
    meses = {k[0] for k in hm}
    for m in meses:
        t = hm[(m, TODOS)]
        c = sum(v for (mm, cli), v in hm.items() if mm == m and cli != TODOS)
        if t != c:
            err.append("Histórico %s: TODOS (%d) ≠ suma de clientes (%d)" % (m, t, c))
    # una orden no puede estar a la vez en canceladas y en los conteos del día
    # (se revisa en actualizar.py con los números de pedido; aquí solo el total de canceladas por día)
    # la conciliación cuadra: creados (hora MX) - se surten después + de días anteriores = surtidos
    for r in final.get("conciliacion", []):
        a = num(r["creados_hora_mexico"]) - num(r["surtidos_despues"]) + num(r["de_dias_anteriores"])
        if a != num(r["surtidos_dashboard"]):
            err.append("%s: la conciliación no cuadra (%d ≠ %s)" % (r["fecha"], a, r["surtidos_dashboard"]))
        t = tot.get(r["fecha"])
        if t and num(t["ordenes"]) != num(r["surtidos_dashboard"]):
            err.append("%s: conciliación (%s) ≠ órdenes del día (%s)" % (r["fecha"], r["surtidos_dashboard"], t["ordenes"]))
    return err
