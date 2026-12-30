# MIRA Chile

**Mapa de Instrumentos y Redes Atmosféricas de Chile.** Catálogo para explorar
qué mediciones atmosféricas existen, dónde se realizan y qué redes e
instrumentos las sustentan. La cobertura actual incluye Arica y Parinacota,
Tarapacá, Antofagasta, Atacama, Valparaíso, Metropolitana de Santiago y
Libertador General Bernardo O'Higgins.

MIRA publica metadatos de disponibilidad por estación y variable. La exportación
del dashboard contiene filas del catálogo, no series de observaciones.

## Dashboard

El sitio estático se encuentra en [`dashboard/dist`](dashboard/dist). Permite
filtrar estaciones, variables, alturas, frecuencias, redes e instituciones, y
mostrar opcionalmente comunas, regiones y red vial. También permite dibujar un
polígono para obtener el catastro de estaciones dentro de un área definida por
la persona usuaria.

Para verlo localmente:

```bash
python -m http.server 8000
```

Abrir <http://127.0.0.1:8000/dashboard/dist/index.html>.

La publicación en GitHub Pages se realiza automáticamente mediante
`.github/workflows/deploy-pages.yml` cuando se actualiza la rama `main`.

## Datos fuente

Los CSV principales están en la raíz. La evidencia reproducible se conserva
localmente en `datos_originales/` y las guías de descarga en `fuentes/`. La
carpeta `datos_originales/` está excluida de Git para no publicar descargas
brutas. La red de <https://www.agromet.cl/> tiene su propio
[`script de consulta`](scripts/descargar_agromet_cl.py) y su propia
[`guía`](fuentes/agromet_cl/README.md); es distinta de `agrometeorologia.cl`.
El catastro SACLIM original está en:

`datos_originales/dmc/CatastrodeEstacionesdelSistemaSACLIM_2026-10-31_15_25.xls`

Los insumos geoespaciales grandes permanecen fuera del repositorio, en el
proyecto FONDEF. El constructor genera para el dashboard copias web
simplificadas y livianas.
