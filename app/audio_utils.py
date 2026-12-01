import os
import re
import tempfile
from collections import deque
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


def split_audio_into_chunks(
    input_path: str,
    max_chunk_duration_sec: float = 1200.0,
    overlap_sec: float = 10.0,
    output_format: str = "mp3",
    sample_rate: int = 44100,
    bitrate: int = 64000,
    temp_dir: Optional[str] = None,
    progress_callback: Optional[Callable[[float, str], None]] = None,
) -> List[Dict]:
    """
    Divide un file audio o video lungo in segmenti (default ~20 minuti) con eventuale
    sovrapposizione iniziale (overlap_sec, default 10s) tra segmenti consecutivi,
    in un unico passaggio sequenziale (single-pass streaming) con PyAV.

    Se la durata totale è inferiore o uguale a max_chunk_duration_sec + 120s (es. <= 22 minuti),
    restituisce direttamente il file originale senza divisione.

    Ritorna una lista di dizionari con i metadati dei segmenti:
    [
        {
            "chunk_index": 1,
            "total_chunks": 3,
            "path": "/percorso/chunk_001.mp3",
            "start_seconds": 0.0,
            "logical_start_seconds": 0.0,
            "end_seconds": 1200.0,
            "duration_seconds": 1200.0,
            "overlap_seconds": 0.0,
            "start_time_str": "00:00",
            "end_time_str": "20:00",
            "is_temp": True
        },
        ...
    ]
    """
    in_p = Path(input_path)
    if not in_p.is_file():
        raise FileNotFoundError(f"File multimediale non trovato: {input_path}")

    overlap_sec = max(0.0, min(float(overlap_sec), max_chunk_duration_sec / 2.0))
    total_duration = get_media_duration(str(in_p))

    # Se rientra nel margine di sicurezza (entro 22 minuti), non suddividere
    if total_duration <= (max_chunk_duration_sec + 120.0) and total_duration > 0:
        return [{
            "chunk_index": 1,
            "total_chunks": 1,
            "path": str(in_p),
            "start_seconds": 0.0,
            "logical_start_seconds": 0.0,
            "end_seconds": total_duration,
            "duration_seconds": total_duration,
            "overlap_seconds": 0.0,
            "start_time_str": format_seconds(0.0),
            "end_time_str": format_seconds(total_duration),
            "is_temp": False,
        }]

    if temp_dir is None:
        t_dir = Path(tempfile.gettempdir()) / "trascrizioni_audio_chunks"
    else:
        t_dir = Path(temp_dir)
    t_dir.mkdir(parents=True, exist_ok=True)

    target_rate = sample_rate
    target_layout = "mono"
    target_format = "fltp"
    codec_name = "libmp3lame"
    container_format = "mp3"
    chunk_samples_target = int(max_chunk_duration_sec * target_rate)
    overlap_samples_target = int(overlap_sec * target_rate)

    if progress_callback:
        ov_note = f" con overlap di {int(round(overlap_sec))}s" if overlap_sec > 0 else ""
        progress_callback(
            0.02,
            f"Avvio suddivisione audio ({format_seconds(total_duration)}) in segmenti da ~{int(max_chunk_duration_sec // 60)} min{ov_note}...",
        )

    chunks_meta: List[Dict] = []

    with av.open(str(in_p)) as in_container:
        if not in_container.streams.audio:
            raise ValueError(f"Nessuna traccia audio rilevata in {in_p.name}")
        in_stream = in_container.streams.audio[0]

        resampler = av.AudioResampler(
            format=target_format,
            layout=target_layout,
            rate=target_rate,
        )

        current_chunk_idx = 1
        samples_in_current_chunk = 0
        new_samples_in_current_chunk = 0
        total_samples_processed = 0
        current_chunk_start_sec = 0.0
        current_chunk_logical_start_sec = 0.0
        current_chunk_overlap_sec = 0.0

        # Ring buffer dei frame ricampionati per l'overlap tra segmenti consecutivi
        overlap_buffer: deque = deque()
        overlap_buffer_samples = 0

        chunk_file_path = str(t_dir / f"{in_p.stem}_chunk_{current_chunk_idx:03d}.{output_format}")
        out_container = av.open(chunk_file_path, mode="w", format=container_format)
        out_stream = out_container.add_stream(codec_name, rate=target_rate)
        out_stream.bit_rate = bitrate

        def close_current_chunk():
            nonlocal out_container, out_stream, samples_in_current_chunk
            for packet in out_stream.encode():
                out_container.mux(packet)
            out_container.close()

            dur_sec = samples_in_current_chunk / target_rate
            end_sec = current_chunk_start_sec + dur_sec
            chunks_meta.append({
                "chunk_index": current_chunk_idx,
                "path": chunk_file_path,
                "start_seconds": current_chunk_start_sec,
                "logical_start_seconds": current_chunk_logical_start_sec,
                "end_seconds": end_sec,
                "duration_seconds": dur_sec,
                "overlap_seconds": current_chunk_overlap_sec,
                "start_time_str": format_seconds(current_chunk_start_sec),
                "end_time_str": format_seconds(end_sec),
                "is_temp": True,
            })

        def push_to_overlap_buffer(r_frame):
            nonlocal overlap_buffer_samples
            if overlap_samples_target <= 0:
                return
            arr = r_frame.to_ndarray().copy()
            n_samp = r_frame.samples
            overlap_buffer.append((arr, n_samp))
            overlap_buffer_samples += n_samp
            while len(overlap_buffer) > 1 and (overlap_buffer_samples - overlap_buffer[0][1]) >= overlap_samples_target:
                _, removed_samp = overlap_buffer.popleft()
                overlap_buffer_samples -= removed_samp

        def open_next_chunk_with_overlap():
            nonlocal current_chunk_idx, current_chunk_start_sec, current_chunk_logical_start_sec
            nonlocal current_chunk_overlap_sec, samples_in_current_chunk, new_samples_in_current_chunk
            nonlocal chunk_file_path, out_container, out_stream

            current_chunk_idx += 1
            actual_overlap_samples = overlap_buffer_samples if overlap_samples_target > 0 else 0
            current_chunk_logical_start_sec = total_samples_processed / target_rate
            current_chunk_overlap_sec = actual_overlap_samples / target_rate
            current_chunk_start_sec = max(0.0, (total_samples_processed - actual_overlap_samples) / target_rate)
            samples_in_current_chunk = 0
            new_samples_in_current_chunk = 0

            chunk_file_path = str(t_dir / f"{in_p.stem}_chunk_{current_chunk_idx:03d}.{output_format}")
            out_container = av.open(chunk_file_path, mode="w", format=container_format)
            out_stream = out_container.add_stream(codec_name, rate=target_rate)
            out_stream.bit_rate = bitrate

            if actual_overlap_samples > 0:
                for arr, _n_samp in overlap_buffer:
                    replay_frame = av.AudioFrame.from_ndarray(arr, format=target_format, layout=target_layout)
                    replay_frame.sample_rate = target_rate
                    replay_frame.pts = samples_in_current_chunk
                    samples_in_current_chunk += replay_frame.samples
                    for packet in out_stream.encode(replay_frame):
                        out_container.mux(packet)

        for frame in in_container.decode(in_stream):
            for r_frame in resampler.resample(frame):
                r_frame.pts = samples_in_current_chunk
                samples_in_current_chunk += r_frame.samples
                new_samples_in_current_chunk += r_frame.samples
                total_samples_processed += r_frame.samples
                push_to_overlap_buffer(r_frame)
                for packet in out_stream.encode(r_frame):
                    out_container.mux(packet)

                # Segmento completato: chiudi e apri il successivo con overlap iniziale
                if new_samples_in_current_chunk >= chunk_samples_target:
                    close_current_chunk()
                    open_next_chunk_with_overlap()

                    if progress_callback and total_duration > 0:
                        prog = min(0.95, (total_samples_processed / target_rate) / total_duration)
                        progress_callback(prog, f"Creato segmento {current_chunk_idx - 1} ({format_seconds(current_chunk_logical_start_sec)})...")

        # Svuota buffer finale del resampler
        for r_frame in resampler.resample(None):
            r_frame.pts = samples_in_current_chunk
            samples_in_current_chunk += r_frame.samples
            new_samples_in_current_chunk += r_frame.samples
            total_samples_processed += r_frame.samples
            for packet in out_stream.encode(r_frame):
                out_container.mux(packet)

        # Salva l'ultimo segmento solo se contiene audio nuovo (o è l'unico segmento)
        if new_samples_in_current_chunk > 0 or (current_chunk_idx == 1 and samples_in_current_chunk > 0):
            close_current_chunk()
        else:
            out_container.close()
            if Path(chunk_file_path).exists():
                Path(chunk_file_path).unlink()

    for c in chunks_meta:
        c["total_chunks"] = len(chunks_meta)

    if progress_callback:
        progress_callback(1.0, f"Audio suddiviso in {len(chunks_meta)} segmenti pronti per la trascrizione.")

    return chunks_meta


def adjust_block_timestamps(text: str, offset_seconds: float) -> str:
    """
    Riallinea i timestamp [HH:MM:SS] o [MM:SS] presenti nel testo generato da un modello
    aggiungendo l'offset temporale della traccia (in secondi).
    
    Se i timestamp nel testo sono già allineati all'orario assoluto (es. il primo timestamp è già >= offset),
    il testo viene restituito inalterato per evitare doppi scostamenti.
    """
    if offset_seconds <= 0 or not text:
        return text

    pattern = re.compile(r'\[(\d{1,2}):(\d{2})(?::(\d{2}))?\]')
    matches = list(pattern.finditer(text))
    if not matches:
        return text

    def parse_match(m) -> float:
        if m.group(3) is not None:
            # [HH:MM:SS]
            h, m_val, s = int(m.group(1)), int(m.group(2)), int(m.group(3))
            return float(h * 3600 + m_val * 60 + s)
        else:
            # [MM:SS]
            m_val, s = int(m.group(1)), int(m.group(2))
            return float(m_val * 60 + s)

    first_sec = parse_match(matches[0])

    # Se il primo timestamp è significativamente inferiore all'offset (es. < offset - 60s),
    # allora i timestamp sono relativi all'inizio del segmento e vanno traslati
    if first_sec < max(0.0, offset_seconds - 60.0):
        def repl(m):
            sec = parse_match(m) + offset_seconds
            hrs = int(sec // 3600)
            mins = int((sec % 3600) // 60)
            secs = int(sec % 60)
            if hrs > 0:
                return f"[{hrs:02d}:{mins:02d}:{secs:02d}]"
            return f"[{mins:02d}:{secs:02d}]"

        return pattern.sub(repl, text)

    return text

