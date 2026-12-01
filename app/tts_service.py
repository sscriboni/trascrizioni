import asyncio
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional, Callable

try:
    import nest_asyncio
    nest_asyncio.apply()
except Exception:
    pass

import edge_tts

AVAILABLE_VOICES: Dict[str, str] = {
    "it-IT-DiegoNeural": "Diego (Maschile, Naturale e Chiaro)",
    "it-IT-ElsaNeural": "Elsa (Femminile, Naturale ed Espressiva)",
    "it-IT-GiuseppeMultilingualNeural": "Giuseppe (Maschile, Poliglotta)",
    "it-IT-IsabellaNeural": "Isabella (Femminile, Calma)",
}

DEFAULT_VOICE = "it-IT-DiegoNeural"


def clean_text_for_tts(text: str) -> str:
    """
    Prepara e ripulisce il testo trascritto per una sintesi vocale fluida e naturale:
    - Rimuove intestazioni di servizio, log o timestamp
    - Rimuove sintassi Markdown (titoli #, grassetti, corsivi, elenchi)
    - Normalizza le pause e rimuove caratteri speciali indesiderati
    """
    if not text:
        return ""

    clean = text

    # Rimuove header di esportazione standard
    clean = re.sub(r'={3,}\s*TRASCRIZIONE[\s\S]*?={3,}\n?', '', clean, flags=re.IGNORECASE)
    clean = re.sub(r'={3,}\s*RIELABORATO[\s\S]*?={3,}\n?', '', clean, flags=re.IGNORECASE)
    clean = re.sub(r'#+\s*(?:Trascrizione|Rielaborato|Studio).*?\n', '', clean, flags=re.IGNORECASE)

    # Rimuove righe di metadati tipiche ("File originale:", "Data elaborazione:", ecc.)
    clean = re.sub(r'^(?:-|\*|•)?\s*\*\*?(?:File originale|Data|Durata|Tipologia|Argomento|Flusso|Parte)[\s\S]*?$', '', clean, flags=re.MULTILINE | re.IGNORECASE)

    # Rimuove timestamp del tipo [00:12.34 -> 00:15.00] o [00:12:34]
    clean = re.sub(r'\[\s*\d+[:.]\d+.*?\]', '', clean)

    # Rimuove blocchi di codice e testo inline verbatim
    clean = re.sub(r'```[\s\S]*?```', '', clean)
    clean = re.sub(r'`([^`]+)`', r'\1', clean)

    # Rimuove tabelle markdown
    clean = re.sub(r'\|.*?\|', '', clean)

    # Converte titoli Markdown in frasi conclusive con pausa
    clean = re.sub(r'^\s*#{1,6}\s*(.+?)\s*$', r'\1.\n', clean, flags=re.MULTILINE)

    # Rimuove grassetto e corsivo Markdown (**testo**, __testo__, *testo*, _testo_)
    clean = re.sub(r'\*\*(.+?)\*\*', r'\1', clean)
    clean = re.sub(r'__(.+?)__', r'\1', clean)
    clean = re.sub(r'\*(.+?)\*', r'\1', clean)
    clean = re.sub(r'_(.+?)_', r'\1', clean)

    # Rimuove simboli di elenchi puntati all'inizio riga
    clean = re.sub(r'^\s*[-*•\d\.\)]\s+', '', clean, flags=re.MULTILINE)

    # Rimuove linee divisorie Markdown (---, ===, ___)
    clean = re.sub(r'^[=\-_]{3,}\s*$', '', clean, flags=re.MULTILINE)

    # Sostituisce emoji comuni o simboli decorativi
    clean = re.sub(r'[🎙️📑✍️📦💡⚠️📅🕒🎉🗜️🚀]', '', clean)

    # Normalizza gli a capo e gli spazi multipli
    paragraphs = []
    for p in clean.splitlines():
        p_strip = p.strip()
        if p_strip:
            paragraphs.append(p_strip)

    result = "\n\n".join(paragraphs)
    return result.strip()


def split_text_for_tts(text: str, max_chars: int = 2500) -> List[str]:
    """
    Suddivide testi lunghi in blocchi ottimali per la sintesi vocale (evita timeout websocket).
    Privilegia lo split su paragrafi e, per paragrafi lunghi, sulle frasi (.!?).
    """
    if not text:
        return []

    paragraphs = [p.strip() for p in text.split('\n\n') if p.strip()]
    chunks: List[str] = []
    current_chunk: List[str] = []
    current_len = 0

    for p in paragraphs:
        if len(p) > max_chars:
            sentences = re.split(r'(?<=[.!?])\s+', p)
            for s in sentences:
                s_strip = s.strip()
                if not s_strip:
                    continue
                if current_len + len(s_strip) > max_chars and current_chunk:
                    chunks.append(" ".join(current_chunk))
                    current_chunk = []
                    current_len = 0
                current_chunk.append(s_strip)
                current_len += len(s_strip) + 1
        else:
            if current_len + len(p) > max_chars and current_chunk:
                chunks.append("\n\n".join(current_chunk))
                current_chunk = []
                current_len = 0
            current_chunk.append(p)
            current_len += len(p) + 2

    if current_chunk:
        chunks.append("\n\n".join(current_chunk))

    return chunks


async def _synthesize_chunk_async(
    text: str,
    output_path: str,
    voice: str = DEFAULT_VOICE,
    rate: str = "+0%",
    pitch: str = "+0Hz",
    max_retries: int = 3
) -> None:
    """Sintetizza un singolo blocco di testo con retry automatico."""
    last_err = None
    for attempt in range(1, max_retries + 1):
        try:
            communicate = edge_tts.Communicate(
                text=text,
                voice=voice,
                rate=rate,
                pitch=pitch
            )
            await communicate.save(output_path)
            if os.path.isfile(output_path) and os.path.getsize(output_path) > 0:
                return
        except Exception as e:
            last_err = e
            await asyncio.sleep(1.0 * attempt)
    raise RuntimeError(f"Errore durante la sintesi vocale del blocco ({voice}): {last_err}")


def generate_tts_audio(
    text: str,
    output_path: str,
    voice: str = DEFAULT_VOICE,
    rate: str = "+0%",
    pitch: str = "+0Hz",
    progress_callback: Optional[Callable[[float, str], None]] = None
) -> str:
    """
    Converte il testo in parlato (MP3) in modo sincrono/thread-safe per Streamlit.
    Supporta trascrizioni di qualsiasi lunghezza grazie al chunking automatico.
    """
    clean_text = clean_text_for_tts(text)
    if not clean_text:
        raise ValueError("Il testo fornito per la sintesi vocale è vuoto o non contiene caratteri validi.")

    chunks = split_text_for_tts(clean_text, max_chars=2500)
    total_chunks = len(chunks)

    if progress_callback:
        progress_callback(0.05, f"Avvio sintesi vocale ({total_chunks} blocchi previsti, voce: {AVAILABLE_VOICES.get(voice, voice)})...")

    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        chunk_files: List[Path] = []

        async def _run_all_chunks():
            for idx, chunk in enumerate(chunks, start=1):
                chunk_path = tmp_dir / f"chunk_{idx:04d}.mp3"
                if progress_callback:
                    prog = 0.05 + (0.90 * (idx - 1) / total_chunks)
                    progress_callback(prog, f"Sintesi vocale: elaborazione blocco {idx}/{total_chunks}...")
                await _synthesize_chunk_async(
                    text=chunk,
                    output_path=str(chunk_path),
                    voice=voice,
                    rate=rate,
                    pitch=pitch
                )
                chunk_files.append(chunk_path)

        # Gestione loop asyncio compatibile con thread Streamlit
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

        if loop.is_running():
            # In presenza di nest_asyncio o loop attivo
            loop.run_until_complete(_run_all_chunks())
        else:
            asyncio.run(_run_all_chunks())

        if progress_callback:
            progress_callback(0.95, "Unione tracce audio generate...")

        # Concatena i frame MP3 nel file finale
        with open(out_file, "wb") as f_out:
            for ch_path in chunk_files:
                if ch_path.is_file():
                    with open(ch_path, "rb") as f_in:
                        f_out.write(f_in.read())

    if progress_callback:
        progress_callback(1.0, f"File audio creato con successo: {out_file.name}")

    return str(out_file)
