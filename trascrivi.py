import sys
from pathlib import Path
from faster_whisper import WhisperModel

def format_timestamp(seconds: float) -> str:
    """Formatta i secondi nel formato timestamp standard per SRT (HH:MM:SS,mmm)."""
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int((seconds - int(seconds)) * 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{millis:03d}"

def transcribe_media(
    file_path: str,
    model_size: str = "medium",  # Scelte tipiche: "tiny", "base", "small", "medium", "large-v3"
    device: str = "auto",       # "cuda", "cpu" oppure "auto"
    compute_type: str = "default",  # "float16" o "int8_float16" per GPU; "int8" o "float32" per CPU
    language: str = "it"        # "it" per italiano, o None per auto-detection
):
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"File non trovato: {file_path}")

    # Configurazione automatica di device e precisione se impostati su auto
    if device == "auto":
        import torch
        if torch.cuda.is_available():
            device = "cuda"
            compute_type = "float16"
        else:
            device = "cpu"
            compute_type = "int8"  # int8 ottimizza l'uso della CPU senza perdita sensibile di qualità

    print(f"Caricamento modello '{model_size}' su device='{device}' (quantizzazione: {compute_type})...")
    model = WhisperModel(model_size, device=device, compute_type=compute_type)

    print(f"Avvio trascrizione di: {path.name}")
    # vad_filter=True rimuove i silenzi lunghi ed evita allucinazioni su audio vuoto
    segments, info = model.transcribe(
        str(path),
        language=language,
        beam_size=5,
        vad_filter=True,
        vad_parameters=dict(min_silence_duration_ms=500)
    )

    print(f"Lingua rilevata: {info.language} (probabilità: {info.language_probability:.2f})")
    print(f"Durata audio: {info.duration:.1f} secondi\n")

    txt_lines = []
    srt_lines = []

    for idx, seg in enumerate(segments, start=1):
        # Stampa a video in tempo reale
        time_range = f"[{seg.start:06.2f}s -> {seg.end:06.2f}s]"
        print(f"{time_range} {seg.text.strip()}")

        # Accumulo testo semplice
        txt_lines.append(seg.text.strip())

        # Accumulo formato SRT
        start_ts = format_timestamp(seg.start)
        end_ts = format_timestamp(seg.end)
        srt_lines.append(f"{idx}\n{start_ts} --> {end_ts}\n{seg.text.strip()}\n")

    # Salvataggio file TXT
    txt_out = path.with_suffix(".txt")
    txt_out.write_text("\n".join(txt_lines), encoding="utf-8")
    print(f"\nSalvataggio testo completato: {txt_out.name}")

    # Salvataggio file SRT
    srt_out = path.with_suffix(".srt")
    srt_out.write_text("\n".join(srt_lines), encoding="utf-8")
    print(f"Salvataggio sottotitoli completato: {srt_out.name}")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Uso: python transcribe.py percorso_file.mp4")
        sys.exit(1)

    target_file = sys.argv[1]
    transcribe_media(target_file)