import os
import sys
from pathlib import Path
import av


def convert_mp4_to_audio(input_path: str, output_format: str = "mp3") -> Path:
    """
    Estrae la traccia audio da un file video (MP4/MKV/MOV/AVI) e la converte
    in formato compatto (MP3 o M4A), ideale per l'upload su Cloud Run.
    """
    in_file = Path(input_path)
    if not in_file.is_file():
        raise FileNotFoundError(f"File non trovato: {input_path}")

    output_format = output_format.lower().lstrip(".")
    out_file = in_file.with_suffix(f".{output_format}")

    original_size_mb = in_file.stat().st_size / (1024 * 1024)
    print(f"\n📂 File di origine: {in_file.name} ({original_size_mb:.1f} MB)")
    print(f"⏳ Estrazione e conversione in {output_format.upper()} in corso...")

    with av.open(str(in_file)) as container:
        if not container.streams.audio:
            raise ValueError(f"Nessuna traccia audio rilevata nel file {in_file.name}")

        in_audio_stream = container.streams.audio[0]

        # Configurazione codec di output
        if output_format == "mp3":
            out_container_format = "mp3"
            codec_name = "libmp3lame"
        else:
            out_container_format = "ipod"  # standard per m4a/aac
            codec_name = "aac"

        with av.open(str(out_file), mode="w", format=out_container_format) as out_container:
            # Bitrate ottimale per parlato (64k-128k riduce drasticamente lo spazio)
            out_stream = out_container.add_stream(codec_name, rate=in_audio_stream.rate)
            out_stream.bit_rate = 64000  # 64 kbps mono/stereo: perfetto per la voce e leggerissimo

            for frame in container.decode(in_audio_stream):
                for packet in out_stream.encode(frame):
                    out_container.mux(packet)

            # Svuota i pacchetti residui
            for packet in out_stream.encode():
                out_container.mux(packet)

    new_size_mb = out_file.stat().st_size / (1024 * 1024)
    reduction = (1 - (new_size_mb / original_size_mb)) * 100

    print(f"✅ Conversione completata!")
    print(f"📁 File generato: {out_file.name}")
    print(f"📊 Dimensione finale: {new_size_mb:.1f} MB (riduzione del {reduction:.1f}%)")
    if new_size_mb < 32:
        print(f"🟢 Pronto per Google Cloud Run (inferiore al limite di 32 MB)!")
    else:
        print(f"⚠️ Il file supera ancora i 32 MB. Prova a esportare a bitrate inferiore o dividere l'audio.")

    return out_file


def pick_file_with_dialog() -> str:
    """Apre una finestra di dialogo nativa per selezionare il file."""
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        file_path = filedialog.askopenfilename(
            title="Seleziona il video MP4 da convertire in MP3",
            filetypes=[("File Video", "*.mp4 *.mkv *.mov *.avi *.webm"), ("Tutti i file", "*.*")]
        )
        return file_path
    except Exception:
        return ""


if __name__ == "__main__":
    target_file = ""

    # 1. Se passato come argomento da riga di comando o drag-and-drop
    if len(sys.argv) > 1:
        target_file = sys.argv[1]
    else:
        print("Seleziona il file video da convertire...")
        target_file = pick_file_with_dialog()

        if not target_file:
            # Fallback manuale da input console
            user_input = input("Inserisci il percorso del file MP4 (oppure premi INVIO per uscire): ").strip(' "\'')
            if user_input:
                target_file = user_input

    if target_file and Path(target_file).is_file():
        try:
            convert_mp4_to_audio(target_file, output_format="mp3")
        except Exception as e:
            print(f"\n❌ Errore durante la conversione: {e}")
    else:
        print("Nessun file valido selezionato.")

    if len(sys.argv) <= 1:
        input("\nPremi INVIO per chiudere...")
