import os
import re
import tempfile
from pathlib import Path
from typing import List, Dict, Tuple, Optional, Callable
import av


def format_seconds(seconds: float) -> str:
    """Formatta i secondi nel formato leggibile HH:MM:SS."""
    if seconds < 0:
        seconds = 0
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    if hrs > 0:
        return f"{hrs:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def get_media_duration(file_path: str) -> float:
    """
    Calcola la durata in secondi di un file multimediale (audio o video).
    Ritorna 0.0 se non determinabile.
    """
    path = Path(file_path)
    if not path.is_file():
        return 0.0

    try:
        with av.open(str(path)) as container:
            if container.duration:
                return float(container.duration) / av.time_base
            for s in container.streams.audio:
                if s.duration and s.time_base:
                    return float(s.duration * s.time_base)
    except Exception:
        pass
    return 0.0


def get_media_info(file_path: str) -> Dict:
    """
    Estrae metadati utili su un file audio/video.
    """
    path = Path(file_path)
    dur = get_media_duration(str(path))
    size_mb = path.stat().st_size / (1024 * 1024) if path.is_file() else 0.0
    return {
        "path": str(path),
        "name": path.name,
        "duration_seconds": dur,
        "duration_str": format_seconds(dur),
        "size_mb": size_mb,
    }


def concatenate_audio_files(
    input_paths: List[str],
    output_path: Optional[str] = None,
    output_format: str = "mp3",
    sample_rate: int = 44100,
    bitrate: int = 64000,
    progress_callback: Optional[Callable[[float, str], None]] = None,
) -> Tuple[str, List[Dict]]:
    """
    Concatena più file audio o video in un unico file audio standardizzato.
    Supporta qualsiasi formato multimediale leggibile da PyAV (MP3, WAV, M4A, AAC, OGG, MP4, MKV).
    
    Parametri:
        - input_paths: lista di percorsi dei file audio in sequenza temporale (Parte 1, Parte 2, ...)
        - output_path: percorso del file di output (opzionale; se None viene creato un file temporaneo)
        - output_format: "mp3" o "m4a"
        - sample_rate: frequenza di campionamento comune (default 44100 Hz)
        - bitrate: bitrate di output in bps (default 64000 = 64 kbps, ideale per parlato)
        - progress_callback: funzione opzionale callback(progress: float, message: str)
        
    Ritorna:
        (percorso_file_output, lista_informazioni_parti)
        dove ogni elemento di lista_informazioni_parti contiene:
        {
            "part": 1,
            "name": "nome_file.mp3",
            "path": "/percorso/file.mp3",
            "start_seconds": 0.0,
            "end_seconds": 1820.5,
            "start_time_str": "00:00:00",
            "end_time_str": "30:20",
            "duration_seconds": 1820.5,
            "duration_str": "30:20"
        }
    """
    if not input_paths:
        raise ValueError("Nessun file fornito per la concatenazione.")

    valid_paths = [Path(p) for p in input_paths if Path(p).is_file()]
    if not valid_paths:
        raise FileNotFoundError("Nessuno dei file specificati è stato trovato sul disco.")

    output_format = output_format.lower().lstrip(".")
    if output_path is None:
        temp_dir = Path(tempfile.gettempdir()) / "trascrizioni_concatenated"
        temp_dir.mkdir(parents=True, exist_ok=True)
        # Costruisci un nome base dal primo file
        first_stem = valid_paths[0].stem
        output_path = str(temp_dir / f"{first_stem}_lezione_completa.{output_format}")

    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)

    target_rate = sample_rate
    target_layout = "mono"

    if output_format == "mp3":
        container_format = "mp3"
        codec_name = "libmp3lame"
        target_format = "fltp"
    elif output_format in ("m4a", "aac"):
        container_format = "ipod"
        codec_name = "aac"
        target_format = "fltp"
    elif output_format == "wav":
        container_format = "wav"
        codec_name = "pcm_s16le"
        target_format = "s16"
    else:
        container_format = output_format
        codec_name = "libmp3lame"
        target_format = "fltp"

    if progress_callback:
        progress_callback(0.02, f"Inizializzazione concatenazione di {len(valid_paths)} audio...")

    parts_info: List[Dict] = []
    total_samples = 0

    out_container = av.open(str(out_file), mode="w", format=container_format)
    try:
        out_stream = out_container.add_stream(codec_name, rate=target_rate)
        if codec_name != "pcm_s16le":
            out_stream.bit_rate = bitrate

        num_files = len(valid_paths)
        for idx, in_path in enumerate(valid_paths, start=1):
            if progress_callback:
                prog = 0.05 + 0.85 * ((idx - 1) / num_files)
                progress_callback(prog, f"Elaborazione e unione Parte {idx}/{num_files}: {in_path.name}...")

            with av.open(str(in_path)) as in_container:
                if not in_container.streams.audio:
                    continue
                in_audio_stream = in_container.streams.audio[0]

                start_samples = total_samples
                start_sec = start_samples / target_rate

                resampler = av.AudioResampler(
                    format=target_format,
                    layout=target_layout,
                    rate=target_rate,
                )

                samples_this_file = 0
                for frame in in_container.decode(in_audio_stream):
                    for r_frame in resampler.resample(frame):
                        r_frame.pts = total_samples
                        total_samples += r_frame.samples
                        samples_this_file += r_frame.samples
                        for packet in out_stream.encode(r_frame):
                            out_container.mux(packet)

                # Svuota buffer del resampler per questo file
                for r_frame in resampler.resample(None):
                    r_frame.pts = total_samples
                    total_samples += r_frame.samples
                    samples_this_file += r_frame.samples
                    for packet in out_stream.encode(r_frame):
                        out_container.mux(packet)

                end_sec = total_samples / target_rate
                dur_sec = samples_this_file / target_rate

                parts_info.append({
                    "part": idx,
                    "name": in_path.name,
                    "path": str(in_path),
                    "start_seconds": start_sec,
                    "end_seconds": end_sec,
                    "start_time_str": format_seconds(start_sec),
                    "end_time_str": format_seconds(end_sec),
                    "duration_seconds": dur_sec,
                    "duration_str": format_seconds(dur_sec),
                })

        # Svuota i pacchetti residui del codec
        for packet in out_stream.encode():
            out_container.mux(packet)

    finally:
        out_container.close()

    if progress_callback:
        total_dur_str = format_seconds(total_samples / target_rate)
        progress_callback(1.0, f"Concatenazione completata! Durata totale lezione: {total_dur_str}")

    return str(out_file), parts_info
