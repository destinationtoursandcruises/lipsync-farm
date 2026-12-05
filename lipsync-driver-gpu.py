#!/usr/bin/env python3
"""Driver de lip-sync Wav2Lip — versión GPU (receta v2 SIN GFPGAN).

Adaptación mínima y verificable de ~/workspace/lipsync-lab/lipsync-driver.py
(que corre en CPU en la VM de Muse, 12-17 min por encuadre) para correr en
una GPU gratuita (Kaggle 2x Tesla T4 / Colab Tesla T4):

  · --device auto (por defecto): 'cuda' si hay GPU, si no 'cpu'.
  · El detector S3FD y el modelo Wav2Lip se mueven al dispositivo elegido.
  · --wav2lip-dir apunta al repo Wav2Lip (checkpoints/wav2lip_gan.pth y
    face_detection/detection/sfd/s3fd.pth dentro de él).
  · --tmpdir local (por defecto ./temp-driver) en vez de la ruta fija del lab.

Contrato idéntico al driver CPU (lo que los builds esperan):
  Uso: python3 lipsync-driver-gpu.py --video ENTRADA.mp4 --audio LINEA.wav --out SALIDA.mp4
  Salida: mp4 SOLO VIDEO (sin audio), misma resolución y fps que la entrada,
  duración ≈ la del audio. Código 2 si no se detecta ninguna cara utilizable:
  el build que lo llama conserva el segmento original.
  Imprime los mismos tiempos ('inferencia: X s', 'OK ... total Y s') para medir.
"""
import argparse, os, subprocess, sys, time

import numpy as np
import cv2
import torch

IMG_SIZE = 96
MEL_STEP = 16
PADS = (5, 15, 10, 10)  # top, bottom, left, right — los de la v2
EVERY = 4               # medir anclas cada N fotogramas
BATCH = 128             # fotogramas por tanda de inferencia


def measure_anchors(frames, det):
    """S3FD cada EVERY fotogramas; ancla = cara de mayor área."""
    anchors = {}
    for i in range(0, len(frames), EVERY):
        rgb = cv2.cvtColor(frames[i], cv2.COLOR_BGR2RGB)
        dets = det.detect_from_image(rgb)
        cand = [d for d in dets if d[2] > d[0] and d[3] > d[1]]
        if cand:
            d = max(cand, key=lambda d: (d[2] - d[0]) * (d[3] - d[1]))
            anchors[i] = tuple(float(v) for v in d[:4])  # x1,y1,x2,y2
    return anchors


def build_boxes(anchors, n_frames, H, W):
    """Interpolación lineal de anclas + suavizado T=5 + pads (receta v2)."""
    xs = sorted(anchors)
    arr = np.array([anchors[k] for k in xs], dtype=np.float64)
    boxes = np.zeros((n_frames, 4), dtype=np.float64)
    for c in range(4):
        boxes[:, c] = np.interp(np.arange(n_frames), xs, arr[:, c])
    sm = boxes.copy()
    T = 5
    for i in range(n_frames):
        window = boxes[len(boxes) - T:] if i + T > len(boxes) else boxes[i:i + T]
        sm[i] = np.mean(window, axis=0)
    pady1, pady2, padx1, padx2 = PADS
    out = []
    for (x1, y1, x2, y2) in sm:
        X1 = int(max(0, round(x1 - padx1))); X2 = int(min(W, round(x2 + padx2)))
        Y1 = int(max(0, round(y1 - pady1))); Y2 = int(min(H, round(y2 + pady2)))
        out.append((Y1, Y2, X1, X2))  # formato del repo: y1,y2,x1,x2
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--video', required=True)
    ap.add_argument('--audio', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--device', default='auto',
                    help="'cuda', 'cpu' o 'auto' (por defecto: cuda si hay GPU)")
    ap.add_argument('--wav2lip-dir', default='./Wav2Lip',
                    help='carpeta del repo Wav2Lip (con checkpoints/ y face_detection/)')
    ap.add_argument('--tmpdir', default='./temp-driver')
    a = ap.parse_args()

    if a.device == 'auto':
        device = 'cuda' if torch.cuda.is_available() else 'cpu'
    else:
        device = a.device
    print(f'dispositivo: {device}' +
          (f' ({torch.cuda.get_device_name(0)})' if device == 'cuda' else ''))
    t0 = time.time()

    W2L = a.wav2lip_dir
    sys.path.insert(0, os.path.abspath(W2L))
    import audio as w2l_audio
    from models import Wav2Lip
    from face_detection.detection.sfd.sfd_detector import SFDDetector

    cap = cv2.VideoCapture(a.video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    frames = []
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        frames.append(fr)
    cap.release()
    if not frames:
        print('ERROR: video sin fotogramas'); return 2
    H, W = frames[0].shape[:2]
    print(f'video: {len(frames)} frames {W}x{H} @ {fps:.2f} fps')

    os.makedirs(a.tmpdir, exist_ok=True)
    wav_path = os.path.join(a.tmpdir, 'linea.wav')
    r = subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', a.audio,
                        '-ar', '16000', '-ac', '1', wav_path])
    if r.returncode != 0:
        print('ERROR: ffmpeg no pudo convertir el audio'); return 2
    wav = w2l_audio.load_wav(wav_path, 16000)
    mel = w2l_audio.melspectrogram(wav)
    mel_chunks = []
    i = 0
    mult = 80. / fps
    while True:
        s = int(i * mult)
        if s + MEL_STEP > len(mel[0]):
            mel_chunks.append(mel[:, len(mel[0]) - MEL_STEP:])
            break
        mel_chunks.append(mel[:, s:s + MEL_STEP])
        i += 1
    frames = frames[:len(mel_chunks)]
    print(f'mel chunks: {len(mel_chunks)} (salida ~{len(frames) / fps:.2f} s)')

    t_det = time.time()
    det = SFDDetector(device=device, path_to_detector=os.path.join(
        W2L, 'face_detection/detection/sfd/s3fd.pth'))
    anchors = measure_anchors(frames, det)
    print(f'anclas S3FD: {len(anchors)} de {(len(frames) + EVERY - 1) // EVERY} '
          f'mediciones ({time.time() - t_det:.1f} s)')
    if len(anchors) < 3:
        print('ERROR: cara no detectable de forma fiable; se conserva el original')
        return 2
    boxes = build_boxes(anchors, len(frames), H, W)
    areas = [(y2 - y1) * (x2 - x1) for (y1, y2, x1, x2) in boxes]
    print(f'caja ajustada: área media {np.mean(areas):.0f} px')

    ckpt = os.path.join(W2L, 'checkpoints/wav2lip_gan.pth')
    ck = torch.load(ckpt, map_location='cpu')
    s = {k.replace('module.', ''): v for k, v in ck['state_dict'].items()}
    model = Wav2Lip(); model.load_state_dict(s); model = model.eval().to(device)

    tmp_avi = os.path.join(a.tmpdir, 'salida.avi')
    out_v = cv2.VideoWriter(tmp_avi, cv2.VideoWriter_fourcc(*'DIVX'), fps, (W, H))
    t_inf = time.time()
    for b0 in range(0, len(frames), BATCH):
        idxs = range(b0, min(b0 + BATCH, len(frames)))
        img_batch, mel_batch = [], []
        for idx in idxs:
            y1, y2, x1, x2 = boxes[idx]
            face = cv2.resize(frames[idx][y1:y2, x1:x2], (IMG_SIZE, IMG_SIZE))
            img_batch.append(face)
            mel_batch.append(mel_chunks[idx])
        img_batch = np.asarray(img_batch); mel_batch = np.asarray(mel_batch)
        img_masked = img_batch.copy(); img_masked[:, IMG_SIZE // 2:] = 0
        img_in = np.concatenate((img_masked, img_batch), axis=3) / 255.
        mel_in = np.reshape(mel_batch, [len(mel_batch), mel_batch.shape[1],
                                        mel_batch.shape[2], 1])
        with torch.no_grad():
            pred = model(torch.FloatTensor(np.transpose(mel_in, (0, 3, 1, 2))).to(device),
                         torch.FloatTensor(np.transpose(img_in, (0, 3, 1, 2))).to(device))
        pred = pred.cpu().numpy().transpose(0, 2, 3, 1) * 255.
        for j, idx in enumerate(idxs):
            y1, y2, x1, x2 = boxes[idx]
            f = frames[idx].copy()
            f[y1:y2, x1:x2] = cv2.resize(pred[j].astype(np.uint8), (x2 - x1, y2 - y1))
            out_v.write(f)
    out_v.release()
    print(f'inferencia: {time.time() - t_inf:.1f} s')

    r = subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', tmp_avi, '-an',
                        '-c:v', 'libx264', '-preset', 'medium', '-crf', '17',
                        '-pix_fmt', 'yuv420p', '-r', str(fps), a.out])
    if r.returncode != 0:
        print('ERROR: ffmpeg no pudo escribir la salida'); return 2
    print(f'OK {a.out}  total {time.time() - t0:.1f} s '
          f'(~{(time.time() - t0) / max(1e-9, len(frames) / fps):.1f} s por segundo de video)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
