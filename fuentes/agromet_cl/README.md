# AGROMET.CL — Red Agroclimática Nacional

Fuente oficial: <https://www.agromet.cl/reportes-historicos> y
<https://www.agromet.cl/datos-historicos>. Consulta: 29 de diciembre de 2026.
Es una red y un portal distintos de `agrometeorologia.cl`, que figura en MIRA
como `AGROMET`.

El listado consultado contiene 179 estaciones y 1.256 enlaces a reportes de
2008–2025. Se obtuvieron 1.252 CSV; cuatro enlaces de Chorrillos (2022–2025)
respondieron HTTP 404. Hay 38 estaciones sin reportes anuales listados; 32
presentaron valores durante el sondeo del 22–28 de diciembre de 2026 y se
incorporan con inicio `No informado`. Las otras seis no se incorporan sólo
por figurar en el inventario. Los CSV de las siete
regiones actuales de MIRA se conservan sin
modificar en `datos_originales/agromet_cl/csv/`. `manifest.csv` contiene URL,
estado y SHA-256; `listados/` conserva las respuestas del portal;
`posiciones_estaciones.csv` contiene las coordenadas de su mapa.

## Reproducir la consulta

Desde la raíz de MIRA, con `requests`, `beautifulsoup4` y `geopandas` instalados:

```bash
python scripts/descargar_agromet_cl.py --desde 1900 --pause 0.35
python scripts/sondear_agromet_cl_actual.py --pause 0.35
python scripts/construir_catalogo_agromet_cl.py
python scripts/construir_catalogo_general.py
python dashboard/scripts/build_dashboard.py
```

El descargador usa `requests.Session`, abre `/node/268` antes de consultar los
listados, reintenta errores temporales, valida la cabecera CSV y reutiliza
archivos cuyo SHA-256 coincide con el manifiesto. El certificado HTTPS del
portal no se pudo verificar desde este servidor y el script desactiva la
verificación TLS. No se requiere cuenta ni token.

## Criterio del catálogo

Se crea una fila sólo cuando una columna del CSV contiene un valor numérico
con fecha válida. `primera_fecha_disponible` es la primera de esas marcas
horarias para cada estación y variable. El huso horario no está especificado.
Los CSV presentan registros de 15 y 60 minutos según estación y período. Se
calcula el intervalo predominante entre marcas de tiempo consecutivas en cada
reporte y se catalogan por separado ambas resoluciones; si el reporte es
demasiado escaso o mezcla intervalos sin predominio, se escribe
`No informado`. Esto describe la resolución publicada, no una especificación
del instrumento. Los valores fuera de límites físicos básicos se descartan al
calcular las fechas.

| Columna original | Variable MIRA |
|---|---|
| Temp. promedio aire; Temp. Mínima; Temp. Máxima | Temperatura |
| Precipitación horaria | Precipitación |
| Humed. rel. promedio | Humedad |
| Presión atmosférica | Presión |
| Radiación solar máx. | Radiación solar |
| Veloc. máx. viento | Ráfaga del viento |
| Dirección del viento | Dirección del viento |

Las columnas derivadas (grados día y horas frío) y `Temp. superficial`
quedan fuera: esta última no se equipara con temperatura del aire. La altura
del sensor y la altitud no figuran en los metadatos
consultados y se marcan `No informado`. El XML de `getGraphData.php` publica
las unidades °C, mm, %, mbar, W/m², m/s y grados, respectivamente. El viento
corresponde a la **velocidad máxima horaria publicada**, cuya equivalencia
instrumental exacta con una ráfaga no se documenta en el portal.

El sondeo reciente consulta `getGraphData.php` para cada estación durante los
últimos siete días completos anteriores a la fecha de consulta y guarda sólo
un resumen de presencia de valores en `actual_7d.csv`. `Sí` exige al menos un
valor numérico válido de la variable en la misma frecuencia de la fila; `No`
requiere una respuesta XML válida sin valores de la variable. Si el XML
publica valores a otra resolución, se escribe `No determinado` para la fila
histórica, pues el portal puede ofrecer sólo el producto agregado. También
se usa `No determinado` ante errores o frecuencia/variable indeterminada. El
constructor usa este resumen sólo si su `fecha_consulta` es hoy;
de otro modo marca `No determinado` para evitar un estado «actual» obsoleto.
Un reporte anual ausente no demuestra inactividad.

Los enlaces fallidos quedan registrados en `manifest.csv`; una falla de
descarga no se interpreta como ausencia de observaciones.
