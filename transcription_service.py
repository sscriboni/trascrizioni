import os
import time
import tempfile
from pathlib import Path
from typing import Callable, Optional, Tuple, List, Dict
import torch
from faster_whisper import WhisperModel


def format_timestamp(seconds: float) -> str:
    """Formatta i secondi nel formato timestamp standard per SRT (HH:MM:SS,mmm)."""
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int((seconds - int(seconds)) * 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{millis:03d}"


def transcribe_whisper(
    file_path: str,
    model_size: str = "small",
    device: str = "auto",
    compute_type: str = "auto",
    language: str = "it",
    progress_callback: Optional[Callable[[float, str], None]] = None
) -> Tuple[str, str, List[Dict]]:
    """
    Trascrive un file audio con faster-whisper in locale.
    Ritorna:
        - raw_text: testo continuo
        - srt_text: testo formattato SRT con timestamp
        - segments_data: lista di dizionari con start, end, text
    """
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"File audio non trovato: {file_path}")

    # Configurazione automatica device e compute_type
    if device == "auto":
        if torch.cuda.is_available():
            device = "cuda"
            compute_type = "float16" if compute_type == "auto" else compute_type
        else:
            device = "cpu"
            compute_type = "int8" if compute_type == "auto" else compute_type

    if progress_callback:
        progress_callback(0.05, f"Caricamento modello Whisper '{model_size}' su {device}...")

    model = WhisperModel(model_size, device=device, compute_type=compute_type)

    if progress_callback:
        progress_callback(0.10, "Avvio trascrizione locale con VAD filter...")

    segments, info = model.transcribe(
        str(path),
        language=language if language else None,
        beam_size=5,
        vad_filter=True,
        vad_parameters=dict(min_silence_duration_ms=500)
    )

    total_duration = info.duration if info.duration and info.duration > 0 else 1.0

    raw_lines = []
    srt_lines = []
    segments_data = []

    for idx, seg in enumerate(segments, start=1):
        clean_text = seg.text.strip()
        raw_lines.append(clean_text)

        start_ts = format_timestamp(seg.start)
        end_ts = format_timestamp(seg.end)
        srt_lines.append(f"{idx}\n{start_ts} --> {end_ts}\n{clean_text}\n")

        segments_data.append({
            "index": idx,
            "start": seg.start,
            "end": seg.end,
            "start_ts": start_ts,
            "end_ts": end_ts,
            "text": clean_text
        })

        if progress_callback:
            progress = min(0.95, 0.10 + 0.85 * (seg.end / total_duration))
            progress_callback(progress, f"Trascritto: {start_ts} -> {clean_text[:40]}...")

    raw_text = "\n".join(raw_lines)
    srt_text = "\n".join(srt_lines)

    if progress_callback:
        progress_callback(1.0, "Trascrizione Whisper completata!")

    return raw_text, srt_text, segments_data


def prepare_media_for_gemini(file_path: str, progress_callback: Optional[Callable[[float, str], None]] = None) -> Tuple[str, str, Optional[str]]:
    """
    Analizza il file multimediale:
    - Se è un file solo audio con estensione .mp4 (tipico di WhatsApp o registratori),
      assegna il tipo MIME corretto 'audio/mp4' affinché Google non cerchi tracce video fallendo l'elaborazione.
    - Se contiene video effettivo insieme all'audio, estrae solo la traccia audio in un file .m4a temporaneo
      riducendo drasticamente il tempo di caricamento ed evitando errori sui frame video.
    - Se è già un formato audio noto (.mp3, .wav, .m4a, .ogg, .aac, .flac), assegna il mime_type corretto.

    Ritorna:
        (upload_path, mime_type, temp_file_to_cleanup)
    """
    path = Path(file_path)
    suffix = path.suffix.lower()

    mime_map = {
        ".mp3": "audio/mp3",
        ".wav": "audio/wav",
        ".m4a": "audio/mp4",
        ".aac": "audio/aac",
        ".ogg": "audio/ogg",
        ".flac": "audio/flac",
        ".aiff": "audio/aiff",
        ".mp4": "audio/mp4",
    }

    mime_type = mime_map.get(suffix, "audio/mp4")
    upload_path = str(path)
    temp_file = None

    try:
        import av
        with av.open(str(path)) as container:
            has_video = len(container.streams.video) > 0
            has_audio = len(container.streams.audio) > 0

            # Caso 1: audio all'interno di un contenitore mp4 senza traccia video
            if not has_video and has_audio:
                mime_type = "audio/mp4"

            # Caso 2: video effettivo (es. riunione registrata con schermo) -> estrai solo l'audio
            elif has_video and has_audio:
                if progress_callback:
                    progress_callback(0.05, "Estrazione rapida della traccia audio dal video...")

                temp_dir = Path(tempfile.gettempdir()) / "trascrizioni_audio_temp"
                temp_dir.mkdir(exist_ok=True)
                temp_file = str(temp_dir / f"{path.stem}_audio.m4a")

                in_stream = container.streams.audio[0]
                with av.open(temp_file, 'w', format='ipod') as out_container:
                    out_stream = out_container.add_stream('aac', rate=in_stream.rate)
                    for frame in container.decode(in_stream):
                        for packet in out_stream.encode(frame):
                            out_container.mux(packet)
                    for packet in out_stream.encode():
                        out_container.mux(packet)

                upload_path = temp_file
                mime_type = "audio/mp4"

    except Exception:
        # Se l'ispezione PyAV fallisce, manteniamo il file originale e il mime type da estensione
        pass

    return upload_path, mime_type, temp_file


def transcribe_gemini_audio(
    file_path: str,
    api_key: Optional[str] = None,
    model_name: str = "gemini-flash-lite-latest",
    recording_type: str = "Generale",
    extra_context: str = "",
    progress_callback: Optional[Callable[[float, str], None]] = None
) -> Tuple[str, str, List[Dict]]:
    """
    Trascrive un file audio utilizzando Google Gemini Audio API (tramite File API).
    Ottimo per file lunghi (~1 ora) con altissima velocità (1-2 minuti).
    """
    from google import genai
    from google.genai import types

    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"File audio non trovato: {file_path}")

    resolved_key = api_key or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not resolved_key:
        raise ValueError("Chiave API di Gemini non configurata. Inseriscila nella barra laterale o nel file .env.")

    client = genai.Client(api_key=resolved_key)

    # Prepara il file e determina il MIME type corretto
    upload_path, mime_type, temp_file_to_clean = prepare_media_for_gemini(str(path), progress_callback)

    uploaded_file = None
    try:
        if progress_callback:
            file_mb = Path(upload_path).stat().st_size / (1024 * 1024)
            progress_callback(0.12, f"Caricamento audio su Google Cloud ({file_mb:.1f} MB, {mime_type})...")

        # Specifichiamo sempre esplicitamente il mime_type in UploadFileConfig
        upload_config = types.UploadFileConfig(mime_type=mime_type)
        uploaded_file = client.files.upload(file=upload_path, config=upload_config)

        if progress_callback:
            progress_callback(0.25, "File caricato! Verifica disponibilità ed elaborazione su Gemini...")

        # Attendi che il file passi allo stato ACTIVE
        retries = 0
        max_retries = 90  # fino a 3 minuti per file molto pesanti
        while uploaded_file.state.name == "PROCESSING" and retries < max_retries:
            time.sleep(2)
            uploaded_file = client.files.get(name=uploaded_file.name)
            retries += 1
            if progress_callback:
                progress = min(0.48, 0.25 + (retries / max_retries) * 0.23)
                progress_callback(progress, f"Elaborazione sul cloud ({retries * 2}s)...")

        if uploaded_file.state.name != "ACTIVE":
            err_details = getattr(uploaded_file, "error", None)
            raise RuntimeError(
                f"Elaborazione del file audio fallita su Gemini (stato: {uploaded_file.state.name}). "
                f"Dettaglio: {err_details or 'Il file potrebbe essere corrotto o in un formato non supportato.'}"
            )

        if progress_callback:
            progress_callback(0.50, f"Generazione trascrizione integrale con {model_name}...")

        context_str = f"Tipologia registrazione: {recording_type}."
        if extra_context and extra_context.strip():
            context_str += f" Note di contesto e termini specifici della registrazione: {extra_context.strip()}."

        prompt = (
            f"Ascolta con la massima attenzione questo file audio in lingua italiana ({context_str}) ed esegui una trascrizione integrale, "
            "accurata e fedele parola per parola (verbatim).\n"
            "REGOLE:\n"
            "1. Riporta ogni frase detta fedelmente, senza riassumere e senza omettere nulla.\n"
            "2. Includi i timestamp temporali orientativi nel formato [HH:MM:SS] o [MM:SS] ad ogni cambio di battuta o paragrafo.\n"
            "3. Se ci sono più interlocutori, distingui i turni di parola quando possibile (es. Interlocutore 1, Interlocutore 2)."
        )

        # Tentativo di generazione con retry per gestire eventuali 503 temporanei
        raw_text = ""
        for attempt in range(3):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=[uploaded_file, prompt]
                )
                raw_text = response.text or ""
                break
            except Exception as e:
                err_s = str(e)
                if ("503" in err_s or "UNAVAILABLE" in err_s or "429" in err_s) and attempt < 2:
                    wait_s = (attempt + 1) * 3
                    if progress_callback:
                        progress_callback(0.52, f"Server Gemini occupato (503). Nuovo tentativo tra {wait_s}s...")
                    time.sleep(wait_s)
                else:
                    raise e

        # Genera versione SRT e segmenti
        srt_lines = []
        raw_lines = []
        segments_data = []

        lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
        for idx, line in enumerate(lines, start=1):
            raw_lines.append(line)
            srt_lines.append(f"{idx}\n00:00:00,000 --> 00:00:00,000\n{line}\n")
            segments_data.append({
                "index": idx,
                "start": 0.0,
                "end": 0.0,
                "start_ts": "00:00:00",
                "end_ts": "00:00:00",
                "text": line
            })

        if progress_callback:
            progress_callback(0.95, "Pulizia file remoti...")

        return raw_text, "\n".join(srt_lines), segments_data

    finally:
        # Pulisci sempre il file caricato su Google Cloud per non occupare storage
        if uploaded_file:
            try:
                client.files.delete(name=uploaded_file.name)
            except Exception:
                pass

        # Rimuovi eventuale file temporaneo estratto
        if temp_file_to_clean and os.path.exists(temp_file_to_clean):
            try:
                os.remove(temp_file_to_clean)
            except Exception:
                pass

        if progress_callback:
            progress_callback(1.0, "Trascrizione Gemini completata con successo!")
