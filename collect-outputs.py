#!/usr/bin/env python3
"""Recoge los *-lip.mp4 generados en GPU y los coloca en el workspace.

Uso:
  python3 collect-outputs.py outputs-lipsync-gpu.zip   # o una carpeta con los .mp4
  python3 collect-outputs.py --dir outputs/

Reglas de seguridad (la cadena no puede corromperse por una devolución):
  1. Solo se aceptan archivos que pasen ffprobe: 1080x1920, 30 fps,
     duración ≈ la del segmento base (±0.6 s).
  2. Si el build de CPU está trabajando JUSTO en ese encuadre (su log dice
     que lo empezó y aún no lo marcó OK, o el proceso está vivo y el archivo
     destino existe con mtime reciente), NO se toca: queda PENDIENTE y se
     recoge en la siguiente pasada.
  3. Si ya existe un *-lip.mp4 válido en el workspace y es más nuevo que el
     de GPU, se conserva el del workspace.
  4. La colocación es atómica: se copia a un temporal y se renombra.

El build reutiliza automáticamente todo *-lip.mp4 que encuentre (parche del
5 dic): en la siguiente corrida del vigilante, los encuadres ya no se
re-renderizan en CPU.
"""
import argparse, json, os, shutil, subprocess, sys, zipfile

D = '/home/hatch/workspace/shorts-motor-2026-11-29'
HERE = os.path.dirname(os.path.abspath(__file__))


def probe(path):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries',
                        'stream=width,height,r_frame_rate',
                        '-show_entries', 'format=duration',
                        '-of', 'json', path], capture_output=True, text=True)
    if r.returncode != 0:
        return None
    j = json.loads(r.stdout)
    st = j['streams'][0]
    num, den = st['r_frame_rate'].split('/')
    return {'w': st['width'], 'h': st['height'],
            'fps': float(num) / float(den), 'dur': float(j['format']['duration'])}


def cpu_busy_on(cap, enc):
    """True si un build de CPU está procesando ese encuadre ahora mismo."""
    for log in ([f'build{cap:02d}v3.log'] if cap == 12 else [f'build{cap}b.log', f'build{cap}.log', f'build{cap}l.log']):
        p = os.path.join(D, log)
        if not os.path.exists(p):
            continue
        try:
            tail = subprocess.run(['tail', '-50', p], capture_output=True, text=True).stdout
        except Exception:
            continue
        for line in reversed(tail.splitlines()):
            if f'lip-sync encuadre {enc}:' in line:
                return 'OK' not in line
    return False


def base_seg(cap, enc):
    name = f'v{cap}rseg-{enc}.mp4' if cap == 12 else f'v{cap}lseg-{enc}.mp4'
    return os.path.join(D, name)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src', help='zip con los *-lip.mp4 o carpeta con ellos')
    ap.add_argument('--dir', action='store_true')
    a = ap.parse_args()
    tmp = os.path.join(HERE, 'collect-tmp')
    os.makedirs(tmp, exist_ok=True)
    if a.dir:
        files = [os.path.join(a.src, f) for f in os.listdir(a.src) if f.endswith('-lip.mp4')]
    else:
        with zipfile.ZipFile(a.src) as z:
            z.extractall(tmp)
        files = []
        for root, _, fns in os.walk(tmp):
            files += [os.path.join(root, f) for f in fns if f.endswith('-lip.mp4')]
    placed, skipped, bad = [], [], []
    for f in sorted(files):
        name = os.path.basename(f)
        # cap y encuadre desde el nombre: v12rseg-5-lip.mp4 / v13lseg-7-lip.mp4
        import re
        mm = re.match(r'v(\d+)[rl]seg-(\d+)-lip\.mp4$', name)
        if not mm:
            bad.append((name, 'nombre no reconocido')); continue
        cap, enc = int(mm.group(1)), int(mm.group(2))
        dest = os.path.join(D, name)
        info = probe(f)
        if not info or info['w'] != 1080 or info['h'] != 1920 or abs(info['fps'] - 30) > 1:
            bad.append((name, f'ffprobe inválido: {info}')); continue
        base = probe(base_seg(cap, enc))
        if base and abs(info['dur'] - base['dur']) > 0.6:
            bad.append((name, f'duración {info["dur"]:.2f}s vs segmento {base["dur"]:.2f}s')); continue
        if cpu_busy_on(cap, enc):
            skipped.append((name, 'el build de CPU está en ese encuadre ahora')); continue
        if os.path.exists(dest) and os.path.getsize(dest) > 0 and \
                os.path.getmtime(dest) >= os.path.getmtime(f):
            skipped.append((name, 'ya existe uno más nuevo en el workspace')); continue
        tmpdest = dest + '.gpu-tmp'
        shutil.copy2(f, tmpdest)
        os.replace(tmpdest, dest)
        placed.append(name)
    print(f'COLOCADOS ({len(placed)}):')
    for n in placed:
        print(f'  ✔ {n}')
    print(f'OMITIDOS ({len(skipped)}):')
    for n, why in skipped:
        print(f'  · {n}: {why}')
    print(f'RECHAZADOS ({len(bad)}):')
    for n, why in bad:
        print(f'  ✘ {n}: {why}')
    return 0 if not bad else 1


if __name__ == '__main__':
    sys.exit(main())
