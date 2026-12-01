import os
import re
import time
import tempfile
from difflib import SequenceMatcher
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


def _ensure_av_open_compat() -> None:
    """Garantisce la compatibilità tra faster-whisper e versioni recenti di PyAV prive di metadata_errors."""
    import av
    if getattr(av.open, "_compat_patched", False):
        return
    orig_open = av.open

    def _compat_open(*args, **kwargs):
        try:
            return orig_open(*args, **kwargs)
        except TypeError as exc:
            if "metadata_errors" in kwargs and "metadata_errors" in str(exc):
                kwargs.pop("metadata_errors", None)
                return orig_open(*args, **kwargs)
            raise

    _compat_open._compat_patched = True
    av.open = _compat_open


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

    _ensure_av_open_compat()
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


from audio_utils import (
    get_media_duration,
    format_seconds,
    split_audio_into_chunks,
    adjust_block_timestamps,
)

_TIMESTAMP_TOKEN_RE = re.compile(r"^\[\d{1,2}:\d{2}(?::\d{2})?\]$")
_WORD_STRIP_RE = re.compile(r"[^\wàèéìòùÀÈÉÌÒÙ]+")


def _tokenize_with_offsets(text: str) -> List[Tuple[str, int, int]]:
    """
    Estrae i token testuali normalizzati (escludendo i timestamp [HH:MM:SS]/[MM:SS])
    insieme ai relativi offset carattere (start, end) nel testo originale.
    """
    tokens: List[Tuple[str, int, int]] = []
    for match in re.finditer(r"\S+", text):
        raw_tok = match.group(0)
        if _TIMESTAMP_TOKEN_RE.match(raw_tok):
            continue
        norm = _WORD_STRIP_RE.sub("", raw_tok.lower())
        if norm:
            tokens.append((norm, match.start(), match.end()))
    return tokens


def _extract_tail_context(text: str, max_chars: int = 400) -> str:
    """Estrae gli ultimi ~max_chars caratteri della trascrizione precedente senza timestamp."""
    if not text:
        return ""
    cleaned = re.sub(r"\[\d{1,2}:\d{2}(?::\d{2})?\]\s*", "", text).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if len(cleaned) <= max_chars:
        return cleaned
    snippet = cleaned[-max_chars:]
    first_space = snippet.find(" ")
    if first_space != -1 and first_space < 40:
        snippet = snippet[first_space + 1:]
    return snippet.strip()


def merge_overlapping_transcripts(
    prev_text: str,
    next_text: str,
    overlap_sec: float = 10.0,
) -> str:
    """
    Unisce due segmenti trascritti con sovrapposizione acustica (overlap_sec),
    individuando e rimuovendo in modo fuzzy la porzione duplicata in testa a next_text.
    Se non rileva una sovrapposizione affidabile (es. silenzio al confine),
    unisce i due testi integralmente senza perdere contenuto.
    """
    prev_clean = (prev_text or "").strip()
    next_clean = (next_text or "").strip()
    if not prev_clean:
        return next_clean
    if not next_clean:
        return prev_clean
    if overlap_sec <= 0:
        return f"{prev_clean}\n\n{next_clean}"

    prev_tokens = _tokenize_with_offsets(prev_clean)
    next_tokens = _tokenize_with_offsets(next_clean)
    if not prev_tokens or not next_tokens:
        return f"{prev_clean}\n\n{next_clean}"

    window_words = max(60, int(overlap_sec * 6))
    prev_tail = prev_tokens[-window_words:]
    next_head = next_tokens[:window_words]

    prev_words = [t[0] for t in prev_tail]
    next_words = [t[0] for t in next_head]

    matcher = SequenceMatcher(None, prev_words, next_words, autojunk=False)
    blocks = [b for b in matcher.get_matching_blocks() if b.size > 0]

    # Filtra blocchi plausibili nella zona di confine (fine di prev_tail -> inizio di next_head)
    cut_next_idx: Optional[int] = None
    if blocks:
        # Cerca la migliore sequenza di blocchi che termini vicino alla fine di prev_tail
        # e inizi vicino all'inizio di next_head
        candidate_blocks = [
            b for b in blocks
            if (b.a + b.size) >= len(prev_words) - 18 and b.b <= 25
        ]
        # Prova anche a raggruppare blocchi contigui/vicini nella zona finale di prev_tail
        if candidate_blocks:
            # Ancoriamo dall'ultimo blocco che arriva vicino alla fine di prev_tail
            best_group = None
            for idx_end in range(len(blocks) - 1, -1, -1):
                end_b = blocks[idx_end]
                if (end_b.a + end_b.size) < len(prev_words) - 8:
                    continue
                # Risali i blocchi precedenti coerenti (con piccolo gap tollerato)
                group = [end_b]
                for idx_prev in range(idx_end - 1, -1, -1):
                    cur_b = blocks[idx_prev]
                    first_b = group[0]
                    gap_a = first_b.a - (cur_b.a + cur_b.size)
                    gap_b = first_b.b - (cur_b.b + cur_b.size)
                    if 0 <= gap_a <= 6 and 0 <= gap_b <= 6:
                        group.insert(0, cur_b)
                    else:
                        break
                first_b = group[0]
                if first_b.b > 15:
                    continue
                matched_words = sum(b.size for b in group)
                max_block = max(b.size for b in group)
                span_a = (end_b.a + end_b.size) - first_b.a
                span_b = (end_b.b + end_b.size) - first_b.b
                span_len = max(span_a, span_b, 1)
                ratio = matched_words / span_len

                is_valid = (
                    (matched_words >= 4 and ratio >= 0.65)
                    or (max_block >= 3 and (end_b.a + end_b.size) >= len(prev_words) - 5 and first_b.b <= 10)
                )
                if is_valid:
                    if best_group is None or matched_words > best_group[0]:
                        best_group = (matched_words, end_b.b + end_b.size)

            if best_group is not None:
                cut_next_idx = best_group[1]

    if cut_next_idx is None:
        return f"{prev_clean}\n\n{next_clean}"

    cut_char = next_head[cut_next_idx - 1][2]
    remainder = next_clean[cut_char:]
    remainder = re.sub(r"^[\s,;:–—-]+", "", remainder)
    remainder = re.sub(r"^[.!?…]+\s*", "", remainder)

    if not remainder.strip():
        return prev_clean

    # Se prev_clean termina con punteggiatura forte o remainder inizia con timestamp/a capo, separa con paragrafo
    if prev_clean[-1] in ".!?…:" or remainder.startswith("["):
        return f"{prev_clean}\n\n{remainder.lstrip()}"
    return f"{prev_clean} {remainder.lstrip()}"


def _transcribe_single_gemini_file(
    client,
    upload_path: str,
    mime_type: str,
    model_name: str,
    recording_type: str = "Generale",
    extra_context: str = "",
    chunk_info: Optional[Dict] = None,
    previous_tail_text: str = "",
    progress_callback: Optional[Callable[[float, str], None]] = None,
    prog_start: float = 0.1,
    prog_end: float = 0.9,
) -> str:
    """
    Carica un singolo file audio su Gemini File API ed esegue la trascrizione integrale verbatim.
    """
    from google.genai import types

    uploaded_file = None
    try:
        file_mb = Path(upload_path).stat().st_size / (1024 * 1024)
        c_label = ""
        if chunk_info and chunk_info.get("total_chunks", 1) > 1:
            c_label = f" [Segmento {chunk_info['chunk_index']}/{chunk_info['total_chunks']}: {chunk_info['start_time_str']} - {chunk_info['end_time_str']}]"

        if progress_callback:
            progress_callback(prog_start, f"Caricamento cloud{c_label} ({file_mb:.1f} MB, {mime_type})...")

        upload_config = types.UploadFileConfig(mime_type=mime_type)
        uploaded_file = client.files.upload(file=upload_path, config=upload_config)

        if progress_callback:
            prog_poll = prog_start + (prog_end - prog_start) * 0.25
            progress_callback(prog_poll, f"File caricato! Verifica disponibilità Gemini{c_label}...")

        retries = 0
        max_retries = 90
        while uploaded_file.state.name == "PROCESSING" and retries < max_retries:
            time.sleep(2)
            uploaded_file = client.files.get(name=uploaded_file.name)
            retries += 1
            if progress_callback:
                prog_now = min(prog_end - 0.1, prog_poll + (retries / max_retries) * 0.2)
                progress_callback(prog_now, f"Elaborazione cloud{c_label} ({retries * 2}s)...")

        if uploaded_file.state.name != "ACTIVE":
            err_details = getattr(uploaded_file, "error", None)
            raise RuntimeError(
                f"Elaborazione del file fallita su Gemini (stato: {uploaded_file.state.name}). "
                f"Dettaglio: {err_details or 'Formato non supportato o errore cloud.'}"
            )

        if progress_callback:
            prog_gen = prog_start + (prog_end - prog_start) * 0.55
            progress_callback(prog_gen, f"Generazione trascrizione integrale con {model_name}{c_label}...")

        context_str = f"Tipologia registrazione: {recording_type}."
        if extra_context and extra_context.strip():
            context_str += f" Note di contesto e termini specifici: {extra_context.strip()}."

        time_guideline = ""
        if chunk_info and chunk_info.get("total_chunks", 1) > 1:
            time_guideline = (
                f"Questa registrazione costituisce il Segmento {chunk_info['chunk_index']} di {chunk_info['total_chunks']} "
                f"della registrazione complessiva (intervallo temporale: da {chunk_info['start_time_str']} a {chunk_info['end_time_str']}).\n"
            )
            ov_sec = chunk_info.get("overlap_seconds", 0.0)
            if chunk_info.get("chunk_index", 1) > 1 and ov_sec > 0:
                time_guideline += (
                    f"NOTA CONTINUITÀ: I primi ~{int(round(ov_sec))} secondi di questo segmento si sovrappongono intenzionalmente "
                    "alla fine del segmento precedente per garantire continuità acustica ed evitare errori all'attacco. "
                    "Trascrivi comunque fedelmente tutto l'audio di questo segmento dall'inizio alla fine senza inventare parole o saltare frasi "
                    "(la deduplicazione della sovrapposizione avverrà automaticamente in seguito).\n"
                )
                if previous_tail_text:
                    time_guideline += (
                        f"Ultime frasi trascritte del segmento precedente (solo come contesto lessicale/interlocutori): "
                        f"«{previous_tail_text}»\n"
                    )

        prompt = (
            f"Ascolta con la massima attenzione questo file audio in lingua italiana ({context_str}) ed esegui una trascrizione integrale, "
            "accurata e fedele parola per parola (verbatim).\n"
            f"{time_guideline}"
            "REGOLE:\n"
            "1. Riporta ogni frase detta fedelmente, senza riassumere e senza omettere nulla.\n"
            "2. Includi i timestamp temporali orientativi nel formato [HH:MM:SS] o [MM:SS] ad ogni cambio di battuta o paragrafo.\n"
            "3. Se ci sono più interlocutori, distingui i turni di parola quando possibile (es. Interlocutore 1, Interlocutore 2)."
        )

        gen_config = types.GenerateContentConfig(
            max_output_tokens=8192,
            temperature=0.1,
        )

        raw_text = ""
        for attempt in range(3):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=[uploaded_file, prompt],
                    config=gen_config,
                )
                raw_text = response.text or ""
                if response.candidates:
                    finish_reason = getattr(response.candidates[0], "finish_reason", None)
                    if "MAX_TOKENS" in str(finish_reason).upper() and progress_callback:
                        progress_callback(prog_end, f"⚠️ Avviso: il segmento ha raggiunto il limite max_output_tokens.")
                break
            except Exception as e:
                err_s = str(e)
                if ("503" in err_s or "UNAVAILABLE" in err_s or "429" in err_s) and attempt < 2:
                    wait_s = (attempt + 1) * 3
                    if progress_callback:
                        progress_callback(prog_start, f"Server Gemini occupato (503). Nuovo tentativo tra {wait_s}s...")
                    time.sleep(wait_s)
                else:
                    raise e

        # Riallinea i timestamp al tempo globale della lezione se questo è un segmento successivo al primo
        if chunk_info and chunk_info.get("start_seconds", 0.0) > 0:
            raw_text = adjust_block_timestamps(raw_text, chunk_info["start_seconds"])

        return raw_text.strip()

    finally:
        if uploaded_file:
            try:
                client.files.delete(name=uploaded_file.name)
            except Exception:
                pass


def transcribe_gemini_audio(
    file_path: str,
    api_key: Optional[str] = None,
    model_name: str = "gemini-3.5-flash-lite",
    recording_type: str = "Generale",
    extra_context: str = "",
    max_chunk_duration_sec: float = 1200.0,
    overlap_sec: float = 10.0,
    progress_callback: Optional[Callable[[float, str], None]] = None
) -> Tuple[str, str, List[Dict]]:
    """
    Trascrive un file audio utilizzando Google Gemini Audio API (tramite File API).
    Per file di durata estesa (> 22 minuti), applica automaticamente la suddivisione in segmenti
    da ~20 minuti con PyAV, overlap configurabile (default 10s), riallineamento dei timestamp
    e deduplicazione automatica del testo sovrapposto per evitare troncamenti e allucinazioni.
    """
    from google import genai

    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"File audio non trovato: {file_path}")

    resolved_key = api_key or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not resolved_key:
        raise ValueError("Chiave API di Gemini non configurata. Inseriscila nella barra laterale o nel file .env.")

    client = genai.Client(api_key=resolved_key)

    # Prepara il file e determina il MIME type corretto
    upload_path, mime_type, temp_file_to_clean = prepare_media_for_gemini(str(path), progress_callback)

    try:
        dur_sec = get_media_duration(upload_path)

        # Se l'audio supera ~22 minuti (max_chunk_duration_sec + 120s), dividi in segmenti con overlap
        chunks = split_audio_into_chunks(
            input_path=upload_path,
            max_chunk_duration_sec=max_chunk_duration_sec,
            overlap_sec=overlap_sec,
            output_format="mp3",
            sample_rate=44100,
            bitrate=64000,
            progress_callback=progress_callback,
        )

        total_chunks = len(chunks)

        if total_chunks > 1:
            if progress_callback:
                ov_msg = f", overlap {int(round(overlap_sec))}s" if overlap_sec > 0 else ""
                progress_callback(
                    0.08,
                    f"Rilevati {total_chunks} segmenti audio ({format_seconds(dur_sec)} totali{ov_msg}). Avvio trascrizione progressiva..."
                )

            merged_text = ""
            for idx, c in enumerate(chunks, start=1):
                prog_start = 0.10 + 0.85 * ((idx - 1) / total_chunks)
                prog_end = 0.10 + 0.85 * (idx / total_chunks)

                prev_tail = _extract_tail_context(merged_text) if idx > 1 and merged_text else ""

                c_text = _transcribe_single_gemini_file(
                    client=client,
                    upload_path=c["path"],
                    mime_type="audio/mp3",
                    model_name=model_name,
                    recording_type=recording_type,
                    extra_context=extra_context,
                    chunk_info=c,
                    previous_tail_text=prev_tail,
                    progress_callback=progress_callback,
                    prog_start=prog_start,
                    prog_end=prog_end,
                )
                if c_text:
                    if not merged_text:
                        merged_text = c_text
                    else:
                        merged_text = merge_overlapping_transcripts(
                            merged_text,
                            c_text,
                            overlap_sec=c.get("overlap_seconds", overlap_sec),
                        )

                # Rimuovi file temporaneo del chunk
                if c.get("is_temp") and Path(c["path"]).exists():
                    try:
                        os.remove(c["path"])
                    except Exception:
                        pass

            raw_text = merged_text.strip()

        else:
            # File singolo <= 35 minuti
            single_chunk = chunks[0] if chunks else None
            raw_text = _transcribe_single_gemini_file(
                client=client,
                upload_path=upload_path,
                mime_type=mime_type,
                model_name=model_name,
                recording_type=recording_type,
                extra_context=extra_context,
                chunk_info=single_chunk,
                progress_callback=progress_callback,
                prog_start=0.12,
                prog_end=0.92,
            )

        # Genera versione SRT e segmenti per l'intero testo unificato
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
            progress_callback(1.0, f"Trascrizione Gemini completata con successo ({len(lines)} paragrafi)!")

        return raw_text, "\n".join(srt_lines), segments_data

    finally:
        # Rimuovi eventuale traccia audio estratta da video iniziale
        if temp_file_to_clean and os.path.exists(temp_file_to_clean):
            try:
                os.remove(temp_file_to_clean)
            except Exception:
                pass

