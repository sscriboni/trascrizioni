import io
import re
import zipfile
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


def generate_base_prefix(
    original_filename: str,
    topic: Optional[str] = None,
    audio_date: Optional[datetime.date] = None,
    audio_time: Optional[datetime.time] = None,
) -> str:
    """
    Costruisce il prefisso base comune per il file ZIP e per tutti i singoli file:
    - Se specificati argomento e data: <argomento>_<yyyymmdd>[_<hhmmss>] (senza spazi).
    - Se omessi: <nome_audio_senza_estensione> (senza spazi).
    """
    clean_topic = re.sub(r'[^a-zA-Z0-9_\-]', '', topic.strip()) if topic else ""

    if clean_topic and audio_date:
        date_str = audio_date.strftime("%Y%m%d")
        time_str = f"_{audio_time.strftime('%H%M%S')}" if audio_time else ""
        raw_name = f"{clean_topic}_{date_str}{time_str}"
        return re.sub(r'\s+', '', raw_name)

    return sanitize_filename(original_filename)


def generate_zip_name(
    original_filename: str,
    topic: Optional[str] = None,
    audio_date: Optional[datetime.date] = None,
    audio_time: Optional[datetime.time] = None,
) -> str:
    """Costruisce il nome completo del file ZIP."""
    prefix = generate_base_prefix(original_filename, topic, audio_date, audio_time)
    return f"{prefix}.zip"


def create_zip_archive_bytes(saved_files: Dict[str, Path]) -> bytes:
    """Genera in memoria il file .zip contenente tutti i file prodotti nella sessione."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for key, file_path in saved_files.items():
            if file_path:
                p = Path(file_path)
                if p.is_file() and p.suffix.lower() != ".zip":
                    zf.write(p, arcname=p.name)
    return buffer.getvalue()


def save_transcription_session(
    original_filename: str,
    raw_text: str,
    srt_text: str,
    corrected_text: Optional[str] = None,
    breakdown_text: Optional[str] = None,
    recording_type: Optional[str] = None,
    topic: Optional[str] = None,
    audio_date: Optional[datetime.date] = None,
    audio_time: Optional[datetime.time] = None,
    audio_parts: Optional[list] = None,
) -> Dict[str, Path]:
    """
    Salva tutti i file generati in una sottocartella dedicata di output,
    utilizzando lo stesso prefisso identificativo dello zip concatenato al tipo di file.
    Ritorna un dizionario con i percorsi dei file salvati.
    """
    prefix = generate_base_prefix(
        original_filename=original_filename,
        topic=topic,
        audio_date=audio_date,
        audio_time=audio_time,
    )
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    session_dir = OUTPUT_DIR / f"{prefix}_{timestamp}"
    session_dir.mkdir(parents=True, exist_ok=True)

    saved_files = {}

    # 1. Trascrizione Grezza
    raw_path = session_dir / f"{prefix}_grezzo.txt"
    raw_path.write_text(raw_text, encoding="utf-8")
    saved_files["raw_txt"] = raw_path

    # Sottotitoli SRT (Grezzo)
    if srt_text:
        srt_path = session_dir / f"{prefix}_grezzo.srt"
        srt_path.write_text(srt_text, encoding="utf-8")
        saved_files["srt"] = srt_path

    # 2. Trascrizione Corretta
    if corrected_text:
        corr_txt_path = session_dir / f"{prefix}_corretto.txt"
        corr_txt_path.write_text(corrected_text, encoding="utf-8")
        saved_files["corrected_txt"] = corr_txt_path

        corr_md_path = session_dir / f"{prefix}_corretto.md"
        corr_md_path.write_text(f"# Trascrizione Corretta: {prefix}\n\n{corrected_text}\n", encoding="utf-8")
        saved_files["corrected_md"] = corr_md_path

    # 3. Dettaglio Argomenti & Riassunto
    if breakdown_text:
        breakdown_path = session_dir / f"{prefix}_riassunto.md"
        breakdown_path.write_text(breakdown_text, encoding="utf-8")
        saved_files["breakdown_md"] = breakdown_path

    # 4. Report Completo Unificato
    report_path = session_dir / f"{prefix}_report.md"
    type_info = f"- **Tipologia Registrazione:** {recording_type}\n" if recording_type else ""
    topic_info = f"- **Argomento:** {topic}\n" if topic else ""
    dt_str = ""
    if audio_date:
        dt_str = audio_date.strftime("%d/%m/%Y")
        if audio_time:
            dt_str += f" ore {audio_time.strftime('%H:%M:%S')}"
    date_info = f"- **Data/Ora Audio:** {dt_str}\n" if dt_str else ""

    parts_section = ""
    if audio_parts and len(audio_parts) > 1:
        parts_rows = []
        for p in audio_parts:
            parts_rows.append(
                f"| {p.get('part', '')} | `{p.get('name', '')}` | {p.get('start_time_str', '')} | {p.get('end_time_str', '')} | {p.get('duration_str', '')} |"
            )
        parts_section = (
            f"\n### 🧩 Parti Audio Concatenate ({len(audio_parts)} parti unificate):\n"
            "| Parte | File sorgente | Inizio | Fine | Durata |\n"
            "| :---: | :--- | :---: | :---: | :---: |\n"
            + "\n".join(parts_rows)
            + "\n"
        )

    unified_content = [
        f"# 🎙️ Report Analisi Audio: {prefix}",
        f"- **File originale / Lezione:** {original_filename}",
        f"- **Data generazione:** {datetime.datetime.now().strftime('%d/%m/%Y %H:%M:%S')}",
        type_info,
        topic_info,
        date_info,
        parts_section,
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

    # 5. Archivio ZIP della sessione
    zip_name = f"{prefix}.zip"
    zip_path = session_dir / zip_name
    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_key, f_path in list(saved_files.items()):
            if f_path and f_path.is_file():
                zf.write(f_path, arcname=f_path.name)
    saved_files["zip"] = zip_path

    return saved_files
