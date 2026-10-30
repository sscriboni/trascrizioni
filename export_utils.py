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
    raw_text: Optional[str] = None,
    srt_text: Optional[str] = None,
    fluent_text: Optional[str] = None,
    rielaborato_text: Optional[str] = None,
    faithful_text: Optional[str] = None,
    corrected_text: Optional[str] = None,
    breakdown_text: Optional[str] = None,
    recording_type: Optional[str] = None,
    topic: Optional[str] = None,
    audio_date: Optional[datetime.date] = None,
    audio_time: Optional[datetime.time] = None,
    audio_parts: Optional[list] = None,
    creation_rules: Optional[str] = None,
) -> Dict[str, Path]:
    """
    Salva i file generati (Rielaborato, Trascrizione Fluida e Report Completo)
    in una sottocartella dedicata di output e crea l'archivio ZIP con i risultati.
    """
    final_rielaborato = rielaborato_text or breakdown_text
    final_faithful = faithful_text or corrected_text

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

    # 1. Trascrizione Fluida
    if fluent_text:
        fluent_txt_path = session_dir / f"{prefix}_fluida.txt"
        fluent_txt_path.write_text(fluent_text, encoding="utf-8")
        saved_files["fluent_txt"] = fluent_txt_path

        fluent_md_path = session_dir / f"{prefix}_fluida.md"
        fluent_md_path.write_text(f"# Trascrizione Fluida: {prefix}\n\n{fluent_text}\n", encoding="utf-8")
        saved_files["fluent_md"] = fluent_md_path

    # 2. Rielaborato (Saggio critico e scomposizione concettuale)
    if final_rielaborato:
        rielaborato_path = session_dir / f"{prefix}_rielaborato.md"
        rielaborato_path.write_text(final_rielaborato, encoding="utf-8")
        saved_files["rielaborato_md"] = rielaborato_path
        saved_files["breakdown_md"] = rielaborato_path

    # Salvataggio su disco del testo grezzo e SRT (per eventuale recupero interno)
    if raw_text:
        raw_path = session_dir / f"{prefix}_grezzo.txt"
        raw_path.write_text(raw_text, encoding="utf-8")
        # Non aggiunto a saved_files per non includerlo nello zip dei risultati finali
    if srt_text:
        srt_path = session_dir / f"{prefix}_grezzo.srt"
        srt_path.write_text(srt_text, encoding="utf-8")
    if final_faithful:
        faith_txt_path = session_dir / f"{prefix}_fedele.txt"
        faith_txt_path.write_text(final_faithful, encoding="utf-8")

    # 3. Report Completo Unificato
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
            f"\n### Parti Audio Concatenate ({len(audio_parts)} parti unificate):\n"
            "| Parte | File sorgente | Inizio | Fine | Durata |\n"
            "| :---: | :--- | :---: | :---: | :---: |\n"
            + "\n".join(parts_rows)
            + "\n"
        )

    rules_section = ""
    if creation_rules and creation_rules.strip():
        rules_section = (
            "\n<details>\n<summary><b>Regole di creazione applicate al Rielaborato</b></summary>\n\n"
            f"```text\n{creation_rules.strip()}\n```\n</details>\n"
        )

    unified_content = [
        f"# Report Studio Audio: {prefix}",
        f"- **File originale / Lezione:** {original_filename}",
        f"- **Data generazione:** {datetime.datetime.now().strftime('%d/%m/%Y %H:%M:%S')}",
        type_info,
        topic_info,
        date_info,
        parts_section,
        rules_section,
        "---\n",
        "## Indice dei Contenuti",
        "1. [Rielaborato](#1-rielaborato)",
        "2. [Trascrizione Fluida](#2-trascrizione-fluida)\n",
        "---\n",
        "## 1. Rielaborato",
        final_rielaborato or "_Non ancora generato._",
        "\n---\n",
        "## 2. Trascrizione Fluida",
        fluent_text or "_Non ancora generata._",
        "\n"
    ]
    report_path.write_text("\n".join(unified_content), encoding="utf-8")
    saved_files["report_md"] = report_path

    # 4. Archivio ZIP della sessione
    zip_name = f"{prefix}.zip"
    zip_path = session_dir / zip_name
    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_key, f_path in list(saved_files.items()):
            if f_path and f_path.is_file():
                zf.write(f_path, arcname=f_path.name)
    saved_files["zip"] = zip_path

    return saved_files
