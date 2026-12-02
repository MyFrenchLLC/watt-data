#!/usr/bin/env python3
"""Compacte la base nationale des bornes de recharge (IRVE) pour l'app Watt.

Sources (Licence Ouverte, Point d'Accès National transport.data.gouv.fr) :
  - statique  : https://proxy.transport.data.gouv.fr/resource/consolidation-transport-irve-statique (≈ 130 Mo, 1 ligne / point de charge)
  - dynamique : https://proxy.transport.data.gouv.fr/resource/consolidation-nationale-irve-dynamique (≈ 10 Mo, état et occupation)

Sorties (dossier --out) :
  - stations.json.gz : une ligne par station, regroupée et compactée (≈ 2 Mo)
  - live.json.gz     : par station, nombre de points libres / occupés / hors service / inconnus + horodatage
  - meta.json        : dates, comptes, tailles

Usage : python3 build.py --static statique.csv --dynamic dynamique.csv --out public
Python 3 standard uniquement (aucune dépendance).
"""
import argparse, csv, gzip, json, math, os, sys, time
from collections import defaultdict
from datetime import datetime, timezone

# Masque des types de prise d'un point de charge.
EF, T2, CCS, CHADEMO, OTHER = 1, 2, 4, 8, 16
IMPL = {
    'Voirie': 0,
    'Parking public': 1,
    'Parking privé à usage public': 2,
    'Station dédiée à la recharge rapide': 3,
    'Parking privé réservé à la clientèle': 4,
}
# Drapeaux de station.
FREE, CB, RESA, PMR, TWO_WHEELS, OPEN24, RESERVED_ACCESS, PMR_ONLY = 1, 2, 4, 8, 16, 32, 64, 128


def true(v):
    return (v or '').strip().lower() in ('true', '1', 'vrai', 'oui', 't')


def kw(v):
    try:
        p = float((v or '0').replace(',', '.'))
    except ValueError:
        return 0
    if p > 1000:  # déclaré en W au lieu de kW
        p /= 1000
    return round(p, 1) if p < 10 else round(p)


def is_24_7(h):
    h = (h or '').strip().lower().replace(' ', '')
    if h in ('', '24/7', 'mo-su00:00-24:00', 'mo-su00:00-23:59', 'mo-su00:00-00:00', 'mo-su00:00-23:57'):
        return True
    days = ['mo', 'tu', 'we', 'th', 'fr', 'sa', 'su']
    return all(f'{d}00:00-24:00' in h or f'{d}00:00-23:59' in h for d in days)


def build_static(path):
    stations = {}
    pdc_station = {}
    ops, op_index = [], {}
    with open(path, encoding='utf-8', newline='') as f:
        for r in csv.DictReader(f):
            sid = (r.get('id_station_itinerance') or '').strip()
            if not sid or sid.lower() == 'non concerné':
                continue
            try:
                lat, lon = float(r['consolidated_latitude']), float(r['consolidated_longitude'])
            except (ValueError, KeyError):
                continue
            if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
                continue
            mask = (EF if true(r.get('prise_type_ef')) else 0) | (T2 if true(r.get('prise_type_2')) else 0) \
                | (CCS if true(r.get('prise_type_combo_ccs')) else 0) | (CHADEMO if true(r.get('prise_type_chademo')) else 0) \
                | (OTHER if true(r.get('prise_type_autre')) else 0)
            s = stations.get(sid)
            if s is None:
                op = (r.get('nom_operateur') or r.get('nom_enseigne') or r.get('nom_amenageur') or '').strip()
                if op not in op_index:
                    op_index[op] = len(ops)
                    ops.append(op)
                flags = 0
                if true(r.get('gratuit')): flags |= FREE
                if true(r.get('paiement_cb')): flags |= CB
                if true(r.get('reservation')): flags |= RESA
                pmr = r.get('accessibilite_pmr') or ''
                if pmr.startswith('Accessible'): flags |= PMR
                if pmr.startswith('Réservé'): flags |= PMR | PMR_ONLY
                if true(r.get('station_deux_roues')): flags |= TWO_WHEELS
                hours = (r.get('horaires') or '').strip()
                if is_24_7(hours):
                    flags |= OPEN24
                    hours = ''
                if (r.get('condition_acces') or '').startswith('Accès réservé'): flags |= RESERVED_ACCESS
                s = stations[sid] = {
                    'lat': lat, 'lon': lon,
                    'name': (r.get('nom_station') or '').strip(),
                    'addr': (r.get('adresse_station') or '').strip(),
                    'op': op_index[op],
                    'impl': IMPL.get((r.get('implantation_station') or '').strip(), 9),
                    'flags': flags, 'hours': hours,
                    'pts': defaultdict(int),
                    'upd': (r.get('date_maj') or '').strip(),
                }
            s['pts'][(mask, kw(r.get('puissance_nominale')))] += 1
            pid = (r.get('id_pdc_itinerance') or '').strip()
            if pid:
                pdc_station[pid] = sid
    return stations, ops, pdc_station


def build_live(path, pdc_station, now):
    live = defaultdict(lambda: [0, 0, 0, 0, 0])  # libre, occupé, hors service, inconnu, horodatage (min epoch)
    with open(path, encoding='utf-8', newline='') as f:
        for r in csv.DictReader(f):
            sid = pdc_station.get((r.get('id_pdc_itinerance') or '').strip())
            if not sid:
                continue
            try:
                ts = datetime.fromisoformat((r.get('horodatage') or '').replace('Z', '+00:00'))
            except ValueError:
                continue
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            age_h = (now - ts).total_seconds() / 3600
            if age_h > 48 or age_h < -1:  # trop ancien (ou horloge fausse) : pas d'état affiché
                continue
            etat, occ = r.get('etat_pdc') or '', r.get('occupation_pdc') or ''
            l = live[sid]
            if etat == 'hors_service':
                l[2] += 1
            elif occ == 'libre' and etat == 'en_service':
                l[0] += 1
            elif occ in ('occupe', 'reserve'):
                l[1] += 1
            else:
                l[3] += 1
            l[4] = max(l[4], int(ts.timestamp() // 60))
    return live


def write_gz(path, obj):
    raw = json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    with open(path, 'wb') as f:
        f.write(gzip.compress(raw, 9, mtime=0))
    return len(raw), os.path.getsize(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--static', required=True)
    ap.add_argument('--dynamic', required=True)
    ap.add_argument('--out', default='public')
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    now = datetime.now(timezone.utc)
    t0 = time.time()

    stations, ops, pdc_station = build_static(a.static)
    rows = []
    order = sorted(stations.items(), key=lambda kv: (round(kv[1]['lat'], 1), kv[1]['lon']))
    for sid, s in order:
        pts = sorted(([m, p, n] for (m, p), n in s['pts'].items()), key=lambda x: (-x[1], -x[0]))
        rows.append([sid, round(s['lat'] * 1e5), round(s['lon'] * 1e5), s['name'], s['addr'], s['op'], s['impl'], s['flags'], s['hours'], pts])
    stamp = now.strftime('%Y-%m-%dT%H:%M:%SZ')
    _, size_s = write_gz(os.path.join(a.out, 'stations.json.gz'), {'v': 1, 'generated': stamp, 'ops': ops, 's': rows})

    live = build_live(a.dynamic, pdc_station, now)
    _, size_l = write_gz(os.path.join(a.out, 'live.json.gz'), {'v': 1, 'generated': stamp, 's': live})

    meta = {
        'v': 1, 'generated': stamp,
        'stations': len(rows), 'points': sum(sum(p[2] for p in r[9]) for r in rows),
        'live_stations': len(live), 'operators': len(ops),
        'bytes': {'stations.json.gz': size_s, 'live.json.gz': size_l},
        'licence': 'Licence Ouverte / Open Licence 2.0 — données IRVE, Point d\'Accès National transport.data.gouv.fr',
        'build_seconds': round(time.time() - t0, 1),
    }
    with open(os.path.join(a.out, 'meta.json'), 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    print(json.dumps(meta, ensure_ascii=False))


if __name__ == '__main__':
    sys.exit(main())
