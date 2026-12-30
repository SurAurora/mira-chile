#!/usr/bin/env python3
"""Verifica valores recientes de agromet.cl sin guardar las observaciones."""

from __future__ import annotations

import argparse
import csv
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date, datetime, timedelta

from construir_catalogo_agromet_cl import RAW, VARIABLES, valid
from descargar_agromet_cl import BASE, Client, atomic_csv


FIELDS = ('region', 'estacion_id', 'variable', 'ventana_inicio', 'ventana_fin',
          'fecha_consulta', 'valores', 'ultimo_valor', 'frecuencia_observada',
          'estado', 'error')


def probe(content: bytes, station_id: str, start: datetime, end: datetime):
    root = ET.fromstring(content)
    if root.tag != 'estacion' or root.get('id') != station_id:
        raise ValueError('XML de estación inesperado')
    code_variables = {}
    for graph in root.findall('gra'):
        parts = (graph.text or '').split('|')
        if len(parts) < 2:
            continue
        for name, variable in VARIABLES.items():
            if parts[1].startswith(name):
                code_variables[parts[0]] = variable
                break
    counts = Counter()
    latest = {}
    intervals = Counter()
    previous = None
    for datum in root.findall('dato'):
        fields = (datum.text or '').split('|')
        if len(fields) < 3 or fields[0] != 'fecha':
            continue
        stamp = datetime.fromisoformat(fields[1])
        if not start <= stamp <= end:
            continue
        if previous and stamp > previous:
            minutes = int((stamp - previous).total_seconds() / 60)
            if minutes in (1, 5, 10, 15, 30, 60):
                intervals[minutes] += 1
        previous = stamp
        for code, value in zip(fields[2::2], fields[3::2]):
            variable = code_variables.get(code)
            if variable and valid(value, variable):
                counts[variable] += 1
                if variable not in latest or stamp > latest[variable]:
                    latest[variable] = stamp
    available = set(code_variables.values())
    if not code_variables and not root.findall('dato'):
        available = set(VARIABLES.values())
    frequency = ''
    if intervals and intervals.most_common(1)[0][1] >= 3:
        frequency = f'{intervals.most_common(1)[0][0]} min'
    return available, counts, latest, frequency


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--as-of', type=date.fromisoformat, default=date.today(),
                        help='Fecha local de consulta, AAAA-MM-DD')
    parser.add_argument('--pause', type=float, default=.35)
    args = parser.parse_args()
    end_day = args.as_of - timedelta(days=1)
    start_day = end_day - timedelta(days=6)
    start = datetime.combine(start_day, datetime.min.time())
    end = datetime.combine(end_day, datetime.max.time().replace(microsecond=0))
    with (RAW / 'posiciones_estaciones.csv').open(encoding='utf-8-sig', newline='') as handle:
        stations = list(csv.DictReader(handle))
    client = Client(args.pause)
    client.request('GET', BASE + 'node/268')
    result = []
    variables = sorted(set(VARIABLES.values()))
    for index, station in enumerate(stations, 1):
        region, code = station['region'], station['estacion_id']
        try:
            response = client.request('GET', BASE + 'ext/aux/getGraphData.php', params={
                'ema_ia_id': code, 'dateFrom': start.strftime('%Y-%m-%d %H:%M'),
                'dateTo': end.strftime('%Y-%m-%d %H:%M'), 'portada': 'false',
            })
            available, counts, latest, frequency = probe(response.content, code, start, end)
            for variable in variables:
                state = ('Sí' if counts[variable] and frequency else
                         'No' if not counts[variable] else 'No determinado') if variable in available else 'No determinado'
                result.append({'region': region, 'estacion_id': code, 'variable': variable,
                               'ventana_inicio': start_day.isoformat(),
                               'ventana_fin': end_day.isoformat(),
                               'fecha_consulta': args.as_of.isoformat(),
                               'valores': counts[variable],
                               'ultimo_valor': latest[variable].isoformat(timespec='minutes')
                               if variable in latest else '', 'frecuencia_observada': frequency,
                               'estado': state, 'error': ''})
        except Exception as error:
            for variable in variables:
                result.append({'region': region, 'estacion_id': code, 'variable': variable,
                               'ventana_inicio': start_day.isoformat(),
                               'ventana_fin': end_day.isoformat(),
                               'fecha_consulta': args.as_of.isoformat(), 'valores': 0,
                               'ultimo_valor': '', 'frecuencia_observada': '',
                               'estado': 'No determinado',
                               'error': f'{type(error).__name__}: {error}'})
        if index % 20 == 0 or index == len(stations):
            print(f'{index}/{len(stations)} {dict(Counter(r["estado"] for r in result))}', flush=True)
            atomic_csv(RAW / 'actual_7d.csv', FIELDS, result)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
