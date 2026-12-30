"""Descarga los CSV publicados en Reportes Históricos de agromet.cl para MIRA.

Conserva intactos los CSV y las respuestas de listado. Consulta las estaciones
de las siete regiones actuales de MIRA y registra los años sin reporte.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import time
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
import urllib3
from bs4 import BeautifulSoup

BASE = 'https://www.agromet.cl/'
PAGE = urljoin(BASE, 'reportes-historicos')
OUTPUT = Path(__file__).resolve().parents[1] / 'datos_originales' / 'agromet_cl'
# Identificadores comprobados con getFilteredEMAS.php el 29-12-2026.
REGIONS = {1: 'arica_y_parinacota', 2: 'tarapaca', 3: 'antofagasta',
           4: 'atacama', 6: 'valparaiso', 7: 'metropolitana', 8: 'ohiggins'}
FIELDS = ('region', 'estacion_id', 'estacion', 'anio', 'inicio_reporte', 'fin_reporte',
          'archivo_original', 'url', 'archivo_raw', 'estado', 'bytes', 'sha256', 'error')
STATION_FIELDS = ('region', 'estacion_id', 'estacion', 'reportes_periodo', 'estado', 'error')
YEAR_FIELDS = ('region', 'estacion_id', 'estacion', 'anio', 'reportes_publicados',
               'csv_descargados', 'enlaces_con_error')
POSITION_FIELDS = ('region', 'estacion_id', 'estacion', 'nombre_en_mapa', 'latitud',
                   'longitud', 'comuna_id_portal', 'url_posiciones')


def atomic_bytes(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(path.name + '.part')
    try:
        pending.write_bytes(content)
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def atomic_csv(path: Path, fields: tuple[str, ...], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(path.name + '.part')
    try:
        with pending.open('w', encoding='utf-8', newline='') as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows({field: row.get(field, '') for field in fields} for row in rows)
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


class Client:
    def __init__(self, pause: float):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
                          '(KHTML, like Gecko) Chrome/124.0 Safari/537.36',
            'Referer': PAGE,
        })
        self.pause = pause
        self.last_request = 0.0
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    def request(self, method: str, url: str, **kwargs) -> requests.Response:
        last_error = None
        for attempt in range(4):
            delay = self.pause - (time.monotonic() - self.last_request)
            if delay > 0:
                time.sleep(delay)
            try:
                response = self.session.request(method, url, timeout=60, verify=False, **kwargs)
                self.last_request = time.monotonic()
                response.raise_for_status()
                if b'Web Application Firewall' in response.content[:1000]:
                    raise ValueError('Respuesta del cortafuegos en vez de datos')
                return response
            except (requests.RequestException, ValueError) as error:
                last_error = error
                if (isinstance(error, requests.HTTPError) and error.response is not None
                        and error.response.status_code == 404):
                    break
                if attempt < 3:
                    time.sleep(min(10, 2 ** attempt))
        raise RuntimeError(f'{method} {url}: {last_error}')


def parse_reports(html: bytes, first_year: int, last_year: int) -> list[dict]:
    content = html.decode('utf-8', errors='replace')
    if 'La búsqueda no ha devuelto resultados' in content:
        return []
    soup = BeautifulSoup(content, 'html.parser')
    reports = []
    for tr in soup.select('#id_tabla_reportes tbody tr'):
        cells = tr.find_all('td')
        if len(cells) != 4 or not (link := cells[3].find('a', href=True)):
            raise ValueError('Fila de reporte con estructura inesperada')
        start = datetime.strptime(cells[1].get_text(' ', strip=True), '%d/%m/%Y %H:%M')
        end = datetime.strptime(cells[2].get_text(' ', strip=True), '%d/%m/%Y %H:%M')
        if end.year < first_year or start.year > last_year:
            continue
        url = urljoin(PAGE, link['href'])
        parsed = urlparse(url)
        if parsed.hostname not in {'www.agromet.cl', 'agromet.cl'} or not parsed.path.startswith('/csv/'):
            raise ValueError(f'Enlace fuera de la carpeta CSV oficial: {url}')
        filename = Path(parsed.path).name
        if not filename.lower().endswith('.csv') or filename in {'', '.', '..'}:
            raise ValueError(f'Nombre de reporte inválido: {filename}')
        reports.append({
            'estacion': cells[0].get_text(' ', strip=True),
            'anio': start.year,
            'inicio_reporte': start.isoformat(sep=' '),
            'fin_reporte': end.isoformat(sep=' '),
            'archivo_original': filename,
            'url': url,
        })
    if not soup.select_one('#id_tabla_reportes'):
        raise ValueError('No se encontró tabla de reportes ni mensaje de ausencia')
    return reports


def validate_csv(content: bytes) -> None:
    if not content or content.lstrip()[:1] == b'<':
        raise ValueError('Respuesta vacía o HTML en lugar de CSV')
    first = next(csv.reader(StringIO(content[:4096].decode('utf-8-sig', errors='replace'))), [])
    if not first or first[0].strip() != 'Fecha Hora':
        raise ValueError(f'Cabecera CSV inesperada: {first[:3]}')


def positions_from_xml(content: bytes, region_id: int, region: str,
                       stations: list[list[str]]) -> list[dict]:
    attributes = {node.attrib['id']: node.attrib
                  for node in ET.fromstring(content).findall('estacion')}
    missing = {code for code, _ in stations} - attributes.keys()
    if missing:
        raise ValueError(f'Estaciones sin posición publicada en {region}: {sorted(missing)}')
    url = urljoin(BASE, f'ext/aux/getRegionWMS.php?reg_ia_id={region_id}&protocol=google')
    result = []
    for code, name in stations:
        point = attributes[code]
        latitude, longitude = float(point['y']), float(point['x'])
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise ValueError(f'Coordenadas fuera de rango para {code}: {point}')
        result.append({'region': region, 'estacion_id': code, 'estacion': name,
                       'nombre_en_mapa': point.get('tooltip', ''),
                       'latitud': point['y'], 'longitud': point['x'],
                       'comuna_id_portal': point.get('id_comuna', ''),
                       'url_posiciones': url})
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    parser.add_argument('--desde', type=int, default=1900)
    parser.add_argument('--hasta', type=int, default=datetime.now().year)
    parser.add_argument('--pause', type=float, default=.5, help='Segundos mínimos entre solicitudes')
    parser.add_argument('--solo-posiciones', action='store_true',
                        help='Registra las coordenadas sin volver a consultar los reportes CSV')
    parser.add_argument('--refresh-region', action='append', choices=tuple(REGIONS.values()),
                        default=[], help='Vuelve a descargar los CSV de esta región')
    args = parser.parse_args()
    if args.desde > args.hasta or args.pause < 0:
        parser.error('Período o pausa inválidos')
    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    client = Client(args.pause)
    client.request('GET', urljoin(BASE, 'node/268'))

    manifest_path = output / 'manifest.csv'
    previous = {}
    if manifest_path.is_file():
        with manifest_path.open(encoding='utf-8-sig', newline='') as handle:
            previous = {(row['region'], row['estacion_id'], row['url']): row
                        for row in csv.DictReader(handle) if row['url']}
    manifest = []
    stations_summary = []
    positions = []
    downloaded = existing = failed = 0
    for region_id, region in REGIONS.items():
        response = client.request('GET', urljoin(BASE, 'ext/aux/getFilteredEMAS.php'),
                                  params={'reg_ia_id': region_id})
        stations = response.json()
        atomic_bytes(output / 'listados' / f'estaciones_{region}.json', response.content)
        map_url = urljoin(BASE, f'ext/aux/getRegionWMS.php?reg_ia_id={region_id}&protocol=google')
        map_response = client.request('GET', map_url)
        atomic_bytes(output / 'listados' / f'posiciones_{region}.xml', map_response.content)
        positions.extend(positions_from_xml(map_response.content, region_id, region, stations))
        atomic_csv(output / 'posiciones_estaciones.csv', POSITION_FIELDS, positions)
        print(f'{region}: {len(stations)} estaciones', flush=True)
        if args.solo_posiciones:
            continue
        for position, (station_id, station_name) in enumerate(stations, 1):
            station_record = {'region': region, 'estacion_id': station_id,
                              'estacion': station_name, 'reportes_periodo': 0,
                              'estado': 'consultado', 'error': ''}
            try:
                response = client.request('POST', urljoin(BASE, 'ext/aux/getReportes.php'),
                                          data={'combo_ano_id': '', 'combo_reg_ia_id': region_id,
                                                'combo_com_ia_id': '', 'combo_ema_ia_id': station_id},
                                          headers={'X-Requested-With': 'XMLHttpRequest'})
                atomic_bytes(output / 'listados' / region / f'estacion_{station_id}.html',
                             response.content)
                reports = parse_reports(response.content, args.desde, args.hasta)
                station_record['reportes_periodo'] = len(reports)
                if not reports:
                    station_record['estado'] = 'sin_reportes_en_periodo'
                for report in reports:
                    url = report['url']
                    target = output / 'csv' / region / station_id / report['archivo_original']
                    key = region, station_id, url
                    record = {**report, 'region': region, 'estacion_id': station_id,
                              'archivo_raw': str(target.relative_to(output)),
                              'estado': '', 'bytes': '', 'sha256': '', 'error': ''}
                    try:
                        old = previous.get(key)
                        if (region not in args.refresh_region and old
                                and old['estado'] in {'descargado', 'existente'} and target.is_file()):
                            content = target.read_bytes()
                            checksum = hashlib.sha256(content).hexdigest()
                            if checksum == old['sha256']:
                                record.update({'estado': 'existente', 'bytes': len(content),
                                               'sha256': checksum})
                                existing += 1
                        if not record['estado']:
                            response_csv = client.request('GET', url)
                            validate_csv(response_csv.content)
                            atomic_bytes(target, response_csv.content)
                            record.update({'estado': 'descargado', 'bytes': len(response_csv.content),
                                           'sha256': hashlib.sha256(response_csv.content).hexdigest()})
                            downloaded += 1
                    except Exception as error:
                        record.update({'estado': 'error', 'error': f'{type(error).__name__}: {error}'})
                        failed += 1
                    manifest.append(record)
            except Exception as error:
                station_record.update({'estado': 'error', 'error': f'{type(error).__name__}: {error}'})
                failed += 1
            stations_summary.append(station_record)
            atomic_csv(manifest_path, FIELDS, manifest)
            atomic_csv(output / 'estaciones.csv', STATION_FIELDS, stations_summary)
            if position % 5 == 0 or position == len(stations):
                print(f'{region} {position}/{len(stations)} reportes={len(manifest)} '
                      f'nuevos={downloaded} existentes={existing} errores={failed}', flush=True)

    if args.solo_posiciones:
        print(f'Posiciones registradas: {len(positions)} en {output}', flush=True)
        return 0

    counts = Counter((row['region'], row['estacion_id'], int(row['anio']), row['estado'])
                     for row in manifest)
    annual = []
    for station in stations_summary:
        for year in range(args.desde, args.hasta + 1):
            key = station['region'], station['estacion_id'], year
            annual.append({
                'region': key[0], 'estacion_id': key[1], 'estacion': station['estacion'],
                'anio': year,
                'reportes_publicados': sum(count for (region, code, listed_year, _), count
                                          in counts.items() if (region, code, listed_year) == key),
                'csv_descargados': counts[(*key, 'descargado')] + counts[(*key, 'existente')],
                'enlaces_con_error': counts[(*key, 'error')],
            })
    atomic_csv(output / 'resumen_anual.csv', YEAR_FIELDS, annual)

    (output / 'LEEME.md').write_text(
        '# Reportes Históricos AGROMET\n\n'
        f'Fuente: {PAGE}. Regiones: ' + ', '.join(REGIONS.values()) + '. '
        f'Años solicitados: {args.desde}–{args.hasta}. '
        'Los CSV y los listados HTML se conservan sin modificar; no se ha inferido '
        'huso horario, unidades ni significado de las columnas. '
        '`manifest.csv` registra cada CSV publicado y su suma SHA-256; '
        '`estaciones.csv` incluye estaciones sin reportes durante el período y '
        '`resumen_anual.csv` resume los años con y sin publicación. '
        '`posiciones_estaciones.csv` conserva las coordenadas que el mapa del portal '
        'publica para cada estación (x como longitud, y como latitud). '
        'El certificado HTTPS del portal no pudo verificarse desde este equipo, '
        'por lo que se descargó con la verificación TLS desactivada.\n',
        encoding='utf-8',
    )
    print(f'Finalizado: reportes={len(manifest)} descargados={downloaded} '
          f'existentes={existing} errores={failed} salida={output}', flush=True)
    return 2 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
