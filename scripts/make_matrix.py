#!/usr/bin/env python3
"""Genera la matriz de GitHub Actions desde manifest.json.

Uso (en el job `prepare` del workflow y en local para probar):
  python3 scripts/make_matrix.py --manifest manifest.json >> $GITHUB_OUTPUT
  # imprime: matrix={"include":[ {...}, ... ]}

Cada entrada de la matriz lleva TODO lo que un runner necesita para correr
UN encuadre sin hablar con los demás runners:
  key         "12:5"            (identificador humano)
  cap, enc    capítulo y encuadre
  video       ruta del segmento base dentro del paquete de Drive (inputs/...)
  out         ruta de salida esperada (outputs/...-lip.mp4)
  out_name    nombre del artifact: lip-cap12-enc5
  wav         rebanada de voz ya cortada, o "" si hay que cortarla
  voicetrack  voicetrack completo (solo si wav == "")
  start, dur  intervalo a cortar del voicetrack (solo si wav == "")

Límite de GitHub Actions: 256 trabajos por matriz — el lote completo de
caps 12-16 (~70) cabe de sobra. Si un manifiesto futuro superara 256,
este script falla en voz alta en vez de truncar en silencio.
"""
import argparse, json, os, sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', default='manifest.json')
    ap.add_argument('--only', default='',
                    help='solo estos trabajos, "cap:enc" separados por coma')
    a = ap.parse_args()

    man = json.load(open(a.manifest))
    only = set(x.strip() for x in a.only.split(',') if x.strip()) or None
    include = []
    for job in man.get('jobs', []):
        key = f"{job['cap']}:{job['enc']}"
        if only and key not in only:
            continue
        out = job['out']
        include.append({
            'key': key,
            'cap': job['cap'],
            'enc': job['enc'],
            'video': job['video'],
            'out': out,
            'out_name': f"lip-cap{job['cap']}-enc{job['enc']}",
            'wav': job.get('wav') or '',
            'voicetrack': job.get('voicetrack') or '',
            'start': job.get('start', 0),
            'dur': job.get('dur', 0),
        })
    if not include:
        print('ERROR: matriz vacía (¿manifiesto sin jobs o --only sin match?)',
              file=sys.stderr)
        return 1
    if len(include) > 256:
        print(f'ERROR: {len(include)} trabajos > 256 (límite de matriz de '
              'GitHub Actions). Parte el manifiesto en dos corridas.',
              file=sys.stderr)
        return 1
    print(f'matrix={json.dumps({"include": include})}')
    print(f'# {len(include)} trabajos en la matriz', file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())
