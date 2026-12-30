#!/usr/bin/env python3
"""Cataloga observaciones horarias verificadas de los reportes de agromet.cl."""

from __future__ import annotations

import csv
import math
from collections import Counter
from datetime import date, datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "datos_originales" / "agromet_cl"
OUT = ROOT / "catalogo_agromet_cl.csv"
README = "fuentes/agromet_cl/README.md"
FIELDS = [
    "nombre_estacion", "id", "fuente_institucion", "latitud", "longitud",
    "altitud_snm_m", "variable", "tipo_variable", "altura_sensor_suelo_m",
    "frecuencia_muestreo", "primera_fecha_disponible",
    "datos_disponibles_actualmente", "readme_descarga",
]
# Varias columnas de temperatura y viento representan estadísticas del mismo
# instrumento. Una fila por estación-variable evita contar cada estadístico
# como un sensor independiente cuando no se publica su altura.
VARIABLES = {
    "Temp. promedio aire": "Temperatura",
    "Temp. Mínima": "Temperatura",
    "Temp. Máxima": "Temperatura",
    "Precipitación horaria": "Precipitación",
    "Humed. rel. promedio": "Humedad",
    "Presión atmosférica": "Presión",
    "Radiación solar máx.": "Radiación solar",
    "Veloc. máx. viento": "Ráfaga del viento",
    "Dirección del viento": "Dirección del viento",
}


def timestamp(text: str) -> datetime | None:
    try:
        return datetime.strptime(text.strip(), "%d/%m/%Y %H:%M")
    except ValueError:
        return None


LIMITS = {
    "Temperatura": (-60, 60), "Precipitación": (0, 1000),
    "Humedad": (0, 100), "Presión": (200, 1100),
    "Radiación solar": (0, 2000), "Ráfaga del viento": (0, 100),
    "Dirección del viento": (0, 360),
}


def valid(text: str, variable: str) -> bool:
    try:
        value = float(text.strip().replace(",", "."))
        lower, upper = LIMITS[variable]
        return math.isfinite(value) and lower <= value <= upper
    except ValueError:
        return False


def main() -> int:
    with (RAW / "posiciones_estaciones.csv").open(encoding="utf-8-sig", newline="") as handle:
        positions = {(r["region"], r["estacion_id"]): r for r in csv.DictReader(handle)}
    first: dict[tuple[str, str, str, str], datetime | None] = {}
    processed = 0
    with (RAW / "manifest.csv").open(encoding="utf-8-sig", newline="") as handle:
        manifest = list(csv.DictReader(handle))
    current = {}
    observed_recently = {}
    actual_path = RAW / "actual_7d.csv"
    if actual_path.is_file():
        with actual_path.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                key = (row["region"], row["estacion_id"], row["variable"])
                if row["estado"] == "Sí" and row["frecuencia_observada"]:
                    observed_recently[key] = row
                if row["fecha_consulta"] == date.today().isoformat():
                    current[key] = row
    for report in manifest:
        if report["estado"] not in {"descargado", "existente"}:
            continue
        path = RAW / report["archivo_raw"]
        if not path.is_file():
            raise FileNotFoundError(path)
        station = (report["region"], report["estacion_id"])
        if station not in positions:
            raise ValueError(f"Sin coordenadas: {station}")
        local_first: dict[str, datetime] = {}
        intervals: Counter[int] = Counter()
        previous: datetime | None = None
        with path.open(encoding="utf-8-sig", errors="replace", newline="") as source:
            reader = csv.reader(source)
            headers = next(reader)
            columns = [(i, VARIABLES[h]) for i, h in enumerate(headers) if h in VARIABLES]
            for row in reader:
                if not row:
                    continue
                stamp = timestamp(row[0])
                if stamp is None:
                    continue
                if previous and stamp > previous:
                    minutes = int((stamp - previous).total_seconds() / 60)
                    if minutes in (1, 5, 10, 15, 30, 60):
                        intervals[minutes] += 1
                previous = stamp
                for column, variable in columns:
                    if column >= len(row) or not valid(row[column], variable):
                        continue
                    if variable not in local_first or stamp < local_first[variable]:
                        local_first[variable] = stamp
        frequency = "No informado"
        if intervals:
            mode, count = intervals.most_common(1)[0]
            if count >= 3 and count / sum(intervals.values()) >= 0.75:
                frequency = f"{mode} min"
        for variable, stamp in local_first.items():
            key = (*station, variable, frequency)
            if key not in first or first[key] is None or stamp < first[key]:
                first[key] = stamp
        processed += 1
    # Algunas estaciones nuevas sólo aparecen en Datos Históricos. Conservar
    # las series comprobadas sin inventar un inicio anterior a la consulta.
    for (region, station_id, variable), recent in observed_recently.items():
        frequency = recent.get("frecuencia_observada", "")
        if recent.get("estado") == "Sí" and frequency and (region, station_id) in positions:
            first.setdefault((region, station_id, variable, frequency), None)
    rows = []
    for (region, station_id, variable, frequency), earliest in sorted(first.items()):
        position = positions[(region, station_id)]
        recent = current.get((region, station_id, variable), {})
        state = recent.get("estado", "No determinado")
        if state == "Sí" and frequency == "No informado":
            state = "No determinado"
        elif state == "Sí" and recent.get("frecuencia_observada") != frequency:
            # La página reciente puede publicar sólo datos agregados por hora;
            # esto no prueba que la resolución histórica haya cesado.
            state = "No determinado"
        rows.append({
            "nombre_estacion": position["estacion"], "id": station_id,
            "fuente_institucion": "AGROMET.CL / Ministerio de Agricultura",
            "latitud": position["latitud"], "longitud": position["longitud"],
            "altitud_snm_m": "No informado", "variable": variable,
            "tipo_variable": "Meteorológica", "altura_sensor_suelo_m": "No informado",
            "frecuencia_muestreo": frequency,
            "primera_fecha_disponible": earliest.isoformat(timespec="minutes")
            if earliest is not None else "No informado",
            "datos_disponibles_actualmente": state,
            "readme_descarga": README,
        })
    with OUT.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"archivos={processed} estaciones={len(set(r['id'] for r in rows))} series={len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
