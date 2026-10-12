import re
import datetime
from pathlib import Path
from typing import Dict, Optional


OUTPUT_DIR = Path(__file__).parent / "output"
OUTPUT_DIR.mkdir(exist_ok=True)


def sanitize_filename(name: str) -> str:
    """Rimuove caratteri speciali e spazi per un nome file pulito."""
    name = Path(name).stem
    clean = re.sub(r'[^a-zA-Z0-9_\-]', '_', name)
    return clean[:50].strip('_') or "audio"


def save_transcription_session(
    original_filename: str,
    raw_text: str,
    srt_text: str,
    corrected_text: Optional[str] = None,
    breakdown_text: Optional[str] = None,
    recording_type: Optional[str] = None,
) -> Dict[str, Path]:
    """
    Salva tutti i file generati in una sottocartella dedicata di output.
    Ritorna un dizionario con i percorsi dei file salvati.
    """
    slug = sanitize_filename(original_filename)
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    session_dir = OUTPUT_DIR / f"{slug}_{timestamp}"
    session_dir.mkdir(parents=True, exist_ok=True)

    saved_files = {}

    # 1. Trascrizione Grezza
    raw_path = session_dir / "01_trascrizione_grezza.txt"
    raw_path.write_text(raw_text, encoding="utf-8")
    saved_files["raw_txt"] = raw_path

    # Sottotitoli SRT
    if srt_text:
        srt_path = session_dir / "01_sottotitoli.srt"
        srt_path.write_text(srt_text, encoding="utf-8")
        saved_files["srt"] = srt_path

    # 2. Trascrizione Corretta
    if corrected_text:
        corr_txt_path = session_dir / "02_trascrizione_corretta.txt"
        corr_txt_path.write_text(corrected_text, encoding="utf-8")
        saved_files["corrected_txt"] = corr_txt_path

        corr_md_path = session_dir / "02_trascrizione_corretta.md"
        corr_md_path.write_text(f"# Trascrizione Corretta: {original_filename}\n\n{corrected_text}\n", encoding="utf-8")
        saved_files["corrected_md"] = corr_md_path

    # 3. Dettaglio Argomenti & Riassunto
    if breakdown_text:
        breakdown_path = session_dir / "03_dettaglio_argomenti_riassunto.md"
        breakdown_path.write_text(breakdown_text, encoding="utf-8")
        saved_files["breakdown_md"] = breakdown_path

    # 4. Report Completo Unificato
    report_path = session_dir / "REPORT_COMPLETO.md"
    type_info = f"- **Tipologia Registrazione:** {recording_type}\n" if recording_type else ""
    unified_content = [
        f"# 🎙️ Report Analisi Audio: {original_filename}",
        f"- **Data generazione:** {datetime.datetime.now().strftime('%d/%m/%Y %H:%M:%S')}",
        type_info,
        "---\n",
        "## 📑 Indice dei Contenuti",
        "1. [Analisi & Dettaglio per Argomenti Trattati](#1-dettaglio-per-argomenti-trattati)",
        "2. [Trascrizione Corretta & Revisionata](#2-trascrizione-corretta--revisionata)",
        "3. [Trascrizione Grezza Originale](#3-trascrizione-grezza-originale)\n",
        "---\n",
        "## 1. Dettaglio per Argomenti Trattati",
        breakdown_text or "_Non ancora generato._",
        "\n---\n",
        "## 2. Trascrizione Corretta & Revisionata",
        corrected_text or "_Non ancora generata._",
        "\n---\n",
        "## 3. Trascrizione Grezza Originale",
        raw_text or "_Nessun testo grezzo._",
        "\n"
    ]
    report_path.write_text("\n".join(unified_content), encoding="utf-8")
    saved_files["report_md"] = report_path

    return saved_files
