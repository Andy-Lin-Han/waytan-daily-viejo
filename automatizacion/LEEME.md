# Actualización automática desde el WMS (Yicang)

Este flujo reemplaza la carga manual de datos. Todos los días a las **8:00 a.m. (hora del centro de México)**, GitHub Actions:

1. Inicia sesión en el WMS (`wt.wms.yunwms.com`).
2. Descarga cuatro exportaciones, las mismas que se sacan a mano desde la interfaz:

   | Exportación | Pantalla del WMS | Para qué sirve |
   |---|---|---|
   | Pedidos de los últimos 10 días (estados Presentado → Ya despachado) | Exportar pedidos → Exportar datos del pedido (horizontal, con SKU) | Resumen diario, canales, paquetería, SKUs, zonas, surtidores |
   | Pedidos despachados desde el 20/10/2026 | Exportar pedidos, filtrando por *Tiempo de envío* | Pestaña Histórico |
   | Inventario | Consulta de inventario → Exportar | Disponible, Wait Out, congelado, ubicaciones, almacenaje |
   | Catálogo | Lista de productos → Exportar | Peso y medidas → chico / mediano / grande, kg, m³ |

3. Recalcula los **últimos 14 días de surtido** (así entran solas las cancelaciones y las órdenes manuales, y todo lo visible sale de la misma fuente) y todo el histórico.
4. Reescribe `data/*.csv` y el bloque de datos de `index.html` (`const DATA = …`) y de `surtido.html` (`const D = …`), con **las mismas tablas, columnas y nombres** que ya usa la página. El resto del HTML no se toca.
5. Hace commit y push. GitHub Pages publica la página actualizada.

Los archivos crudos del WMS (que traen nombres, direcciones y teléfonos de los destinatarios) **no se guardan en el repositorio**. Solo se publican los totales.

## Instalación (una sola vez)

1. Copia a la raíz del repositorio la carpeta `automatizacion/` y el archivo `.github/workflows/actualizar-datos.yml`.
2. En el WMS, crea un usuario solo para el bot (*Configuración del sistema → Gestión de usuarios*). Dale permisos de consulta y exportación de pedidos, inventario y productos. Así no se usa la cuenta personal de nadie y se puede revocar en cualquier momento.
3. En GitHub, abre **Settings → Secrets and variables → Actions → New repository secret** y crea:
   - `WMS_USUARIO`: el usuario del bot.
   - `WMS_CONTRASENA` (o `WMS_PASSWORD`): su contraseña.
4. En **Settings → Actions → General → Workflow permissions**, elige *Read and write permissions*.
5. Prueba la primera vez a mano: pestaña **Actions → Actualizar datos del WMS → Run workflow**. Si termina en verde y aparece un commit "Datos DD/MM (automático)", ya quedó.

Desde ese momento corre solo todos los días. GitHub a veces retrasa las tareas programadas entre 5 y 30 minutos.

## Probar en una computadora

```bash
pip install -r automatizacion/requirements.txt
export WMS_USUARIO=... WMS_CONTRASENA=...
python -m automatizacion.actualizar                    # reporta hasta ayer
python -m automatizacion.actualizar --hasta 2026-12-21 # un día específico
```

Sin conexión al WMS, con exportaciones descargadas a mano en una carpeta (`pedidos.csv`, `despachados.csv`, `inventario.csv`, `catalogo.xlsx`):

```bash
python -m automatizacion.actualizar --hasta 2026-12-21 --archivos carpeta/
```

## Reglas que puedes ajustar (`automatizacion/config.py`)

- **Rotación de surtidores** (`ROTACION_CHICOS`): quién surte chicas y medianas desde qué fecha. La otra persona surte las grandes y el encargado surte las órdenes de varios artículos. **Cuando roten, agrega una línea con la fecha.**
- **Tamaños** (`GRANDE`, `MEDIANO`): grande si mide ≥17,000 cm³, pesa ≥5 kg o tiene un lado ≥80 cm; mediano desde 3,000 cm³, 1 kg o 35 cm.
- **Canales y paqueterías**: tablas de equivalencia por método de entrega, plataforma y prefijo de guía (JMX → J&T, IM → iMile, MEL → Mercado Libre, 22 dígitos → Estafeta).
- **Clientes excluidos** (`CLIENTES_EXCLUIDOS`): por ahora `TESTWT`.
- **Días que se recalculan** (`DIAS_RECALCULO`) e **inicio del histórico** (`INICIO_HISTORICO`).

## Cómo se calcula (para revisar cifras)

- **Día de surtido** = fecha que viene en el número de picking list (`PL2AAMMDD…`). Por eso los pedidos que entran el domingo y se surten el lunes cuentan el lunes, igual que en el dashboard actual.
- **Fechas** del WMS (vienen en hora de China, GMT+8) se pasan a hora de México (GMT-6).
- **Inventario, almacenaje y sin movimiento** usan la foto del inventario al momento de la corrida (8:00 a.m.) y se guardan con la fecha del último día de surtido. Los días anteriores conservan su foto.
- **Wait Out**: se compara lo apartado para salida en el inventario contra lo pedido que aún no se despacha. Solo se mide el último día; los anteriores conservan su valor.
- **Zona** = primera letra de la primera ubicación del SKU en el inventario.
- **Días de inventario** = disponible ÷ salida diaria promedio de los últimos (hasta) 7 días de surtido.

Al probar con los datos reales del 21/12/2026, las cifras salieron iguales o con diferencias de 1 a 3 unidades contra la carga manual. Esas diferencias vienen de correcciones manuales y de pesos del catálogo contra pesos de la batch. El histórico mensual (órdenes, % en 24 h, horas promedio y días) coincidió exacto.

## Coherencia de los datos

Cada corrida revisa, antes de publicar, que los números cuadren entre sí. Si algo no cuadra, **no publica nada** y la corrida sale en rojo con la lista de incoherencias.

- Total del día = suma de clientes = suma por canal = suma por paquetería = suma por surtidor (órdenes y piezas); piezas = suma por SKU y por zona.
- Histórico: órdenes del mes = suma de los días = suma por paquetería = suma por canal; TODOS = suma de clientes.
- Canal y paquetería se calculan igual en la vista diaria y en el histórico (canal por plataforma de venta, paquetería por guía).
- **Conciliación con el WMS** (`data/conciliacion.csv`, también impresa en el registro de cada corrida):

  | columna | qué es |
  |---|---|
  | `creados_wms_panel` | pedidos creados ese día según *Mi panel* del WMS (que usa la hora de China) |
  | `creados_hora_mexico` | los mismos, contados con la hora de México |
  | `de_dias_anteriores` | pedidos creados antes y surtidos ese día (p. ej. los del domingo que se surten el lunes) |
  | `surtidos_despues` | pedidos creados ese día que se surten otro día |
  | `cancelados` | pedidos cortados (cancelados), que no cuentan |
  | `surtidos_dashboard` | lo que muestra la página: creados (hora MX) + de días anteriores − se surten después |

  Ejemplo 21/12/2026: *Mi panel* 267 → dashboard 278 (16 pedidos del fin de semana surtidos el lunes, 3 cancelados, y la diferencia de horario China/México).

## Si algo falla

- **"No se pudo iniciar sesión"**: revisa el usuario y la contraseña de los secrets, o si el WMS pide cambiar una contraseña débil (entra una vez a mano con ese usuario).
- **"no trae la columna SKU"**: la cuenta del bot debe estar en idioma Español en el WMS.
- **Si el WMS bloquea conexiones desde fuera de México o China**: GitHub Actions corre en servidores de EE. UU. En ese caso, el mismo comando puede correr en una computadora de la oficina con el Programador de tareas de Windows o `cron` a las 8:00, seguido de `git commit` y `git push`.
- La página no cambió aunque hubo commit: revisa en **Settings → Pages** que se publique desde la rama principal.
