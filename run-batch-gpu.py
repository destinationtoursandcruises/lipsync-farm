#!/usr/bin/env python3
"""Lote de lip-sync en GPU para Doña Milagros.

Lee un manifiesto (manifest.json) con los trabajos pendientes y corre
lipsync-driver-gpu.py sobre cada uno, midiendo el tiempo real por encuadre.

Manifiesto (lo genera make-manifest.py desde el estado del disco):
  {"jobs": [
     {"cap": 13, "enc": 7,
      "video": "inputs/v13lseg-7.mp4",          # segmento base (1080x1920)
      "wav": "inputs/v13llip-7.wav",            # rebanada de voz (o null)
      "voicetrack": "inputs/cap13-largo-voicetrack.wav",  # si wav es null
      "start": 12.345, "dur": 5.678,           # rebanada a cortar del voicetrack
      "out": "outputs/v13lseg-7-lip.mp4"}, ...]}

Reglas:
  · Si la salida ya existe con tamaño > 0 y es más nueva que sus entradas,
    el trabajo se salta (reutilización: un reinicio de la sesión no cuesta
    re-render; igual que el parche de los builds en la VM).
  · Si el driver devuelve 2 (sin cara fiable) el trabajo queda marcado
    SIN_CARA: el build conserva el segmento original, no es un error.
  · Todo queda registrado en timings.json / timings.csv (por encuadre:
    segundos totales, segundos de video, ratio). Es la medición del PoC.

Uso:
  python3 run-batch-gpu.py --manifest manifest.json [--only 13:7,13:8]
                            [--driver ./lipsync-driver-gpu.py]
                            [--wav2lip-dir ./Wav2Lip] [--device auto]
"""
import argparse, csv, json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))


def ffprobe_dur(path):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries',
                        'format=duration', '-of', 'csv=p=0', path],
                       capture_output=True, text=True)
    return float(r.stdout.strip())


def slice_wav(voicetrack, start, dur, out):
    r = subprocess.run(['ffmpeg', '-y', '-v', 'error', '-ss', f'{start:.3f}',
                        '-i', voicetrack, '-t', f'{dur:.3f}', out],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f'falló rebanada de voz: {r.stderr[-500:]}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', default=os.path.join(HERE, 'manifest.json'))
    ap.add_argument('--only', default='',
                    help='solo estos trabajos, "cap:enc" separados por coma')
    ap.add_argument('--driver', default=os.path.join(HERE, 'lipsync-driver-gpu.py'))
    ap.add_argument('--wav2lip-dir', default=os.path.join(HERE, 'Wav2Lip'))
    ap.add_argument('--device', default='auto')
    a = ap.parse_args()

    only = set(a.only.split(',')) if a.only else None
    man = json.load(open(a.manifest))
    jobs = man['jobs']
    print(f'manifiesto: {len(jobs)} trabajos')
    rows = []
    t_batch = time.time()
    for job in jobs:
        key = f"{job['cap']}:{job['enc']}"
        if only and key not in only:
            continue
        video = os.path.join(HERE, job['video'])
        out = os.path.join(HERE, job['out'])
        wav = os.path.join(HERE, job['wav']) if job.get('wav') else None
        # --- reutilización: salida válida y más nueva que las entradas ---
        inputs = [video] + ([wav] if wav else [os.path.join(HERE, job['voicetrack'])])
        if os.path.exists(out) and os.path.getsize(out) > 0:
            if os.path.getmtime(out) >= max(os.path.getmtime(p) for p in inputs if os.path.exists(p)):
                print(f'[{key}] ya existe, se reutiliza')
                rows.append({**job, 'status': 'REUTILIZADO', 'seconds': None})
                continue
        if not os.path.exists(video):
            print(f'[{key}] FALTA video {job["video"]}'); rows.append({**job, 'status': 'FALTA_VIDEO', 'seconds': None}); continue
        # --- rebanada de voz (si el manifiesto no trae wav ya cortado) ---
        tmpwav = None
        if wav is None:
            vt = os.path.join(HERE, job['voicetrack'])
            if not os.path.exists(vt):
                print(f'[{key}] FALTA voicetrack {job["voicetrack"]}'); rows.append({**job, 'status': 'FALTA_VOICETRACK', 'seconds': None}); continue
            tmpwav = os.path.join(HERE, 'temp-driver', f'lip-{job["cap"]}-{job["enc"]}.wav')
            os.makedirs(os.path.dirname(tmpwav), exist_ok=True)
            try:
                slice_wav(vt, job['start'], job['dur'], tmpwav)
            except RuntimeError as e:
                print(f'[{key}] {e}'); rows.append({**job, 'status': 'FALLO_REBANADA', 'seconds': None}); continue
            wav = tmpwav
        vdur = ffprobe_dur(video)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        print(f'[{key}] video {vdur:.2f}s -> {job["out"]}', flush=True)
        t0 = time.time()
        r = subprocess.run([sys.executable, a.driver, '--video', video,
                            '--audio', wav, '--out', out, '--device', a.device,
                            '--wav2lip-dir', a.wav2lip_dir,
                            '--tmpdir', os.path.join(HERE, 'temp-driver')],
                           capture_output=True, text=True)
        dt = time.time() - t0
        print('   ' + (r.stdout.strip().splitlines() or [''])[-1] if r.stdout.strip() else '')
        if r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 0:
            status = 'OK'
        elif r.returncode == 2:
            status = 'SIN_CARA'
        else:
            status = f'FALLO_RC{r.returncode}'
            print('   ' + (r.stdout or '')[-400:] + (r.stderr or '')[-400:])
        print(f'[{key}] {status} en {dt:.1f}s ({dt / max(vdur, 0.01):.1f}s por segundo de video)')
        rows.append({**job, 'status': status, 'seconds': round(dt, 1),
                     'video_seconds': round(vdur, 2)})
        with open(os.path.join(HERE, 'timings.json'), 'w') as f:
            json.dump({'jobs': rows, 'elapsed': round(time.time() - t_batch, 1)}, f, indent=1)
    # --- resumen ---
    ok = [r for r in rows if r['status'] == 'OK']
    tot = sum(r['seconds'] for r in ok if r['seconds'])
    print(f'\nRESUMEN: {len(ok)}/{len(rows)} OK en {time.time() - t_batch:.1f}s '
          f'(media por encuadre: {tot / max(1, len(ok)):.1f}s)')
    with open(os.path.join(HERE, 'timings.csv'), 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=['cap', 'enc', 'status', 'seconds', 'video_seconds'])
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k) for k in ['cap', 'enc', 'status', 'seconds', 'video_seconds']})
    return 0 if all(r['status'] in ('OK', 'SIN_CARA', 'REUTILIZADO') for r in rows) else 1


if __name__ == '__main__':
    sys.exit(main())
