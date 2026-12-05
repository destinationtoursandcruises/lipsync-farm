# lipsync-farm — granja de lip-sync Wav2Lip (Doña Milagros)

Repo de la **Máquina 3**: GitHub Actions como granja de lip-sync en paralelo
para los capítulos 12–16 de Doña Milagros.

- Un job de Actions por encuadre (matriz generada desde `manifest.json` por
  `scripts/make_matrix.py`), hasta **20 runners CPU en paralelo**.
- Cada runner: descarga el paquete de Drive (`gdown`, checkpoints verificados
  por md5), corre `lipsync-driver-gpu.py --device cpu` sobre SU encuadre y
  sube el `*-lip.mp4` como artifact (`lip-cap<NN>-enc<M>`).
- El job `collect` fusiona todos los artifacts en `lipsync-outputs-todos`.
- Código 2 del driver = sin cara fiable → el job queda en verde con artifact
  `sin-cara-cap<NN>-enc<M>`; el montaje conserva el segmento original.

## Qué NO está en git y por qué

| Activo | Tamaño | Vía |
|---|---|---|
| `wav2lip_gan.pth` | 436 MB | Drive (gdown en cada job) — GitHub rechaza archivos >100 MB en push normal; Git LFS gratuito (1 GB de ancho de banda/mes) se agotaría con ~20 descargas por corrida |
| `s3fd.pth` | 90 MB | Drive (gdown) — misma razón, va en el mismo zip |
| `inputs/` (segmentos + voces) | ~161 MB por lote | Drive, dentro del mismo `lipsync-gpu-paquete.zip` |

El repo solo lleva código: driver, `Wav2Lip/` **con el parche `audio.py` para
librosa ≥ 0.8** (clonar Wav2Lip de GitHub NO sirve sin ese parche), el
workflow y el manifiesto.

## Uso

1. Actions → `lipsync-wav2lip` → **Run workflow**.
2. PoC primero: campo `only` = `12:5` (un encuadre). Verificar el artifact.
3. Lote completo: `only` vacío.
4. Descargar el artifact `lipsync-outputs-todos` y, ya en la VM de Muse:
   `python3 collect-outputs.py <carpeta-o-zip-descargado>` (verifica ffprobe
   1080×1920 / 30 fps / duración y coloca cada lip donde el build lo espera).

Setup completo de la cuenta y el repo: ver `SETUP.md`.
