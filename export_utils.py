import io
import re
import shutil
import zipfile
import datetime
import tempfile
from pathlib import Path
from typing import Dict, Optional, List

try:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.platypus import (
        SimpleDocTemplate, Paragraph, Spacer, HRFlowable
    )
    from reportlab.pdfgen import canvas
    REPORTLAB_AVAILABLE = True
except ImportError:
    REPORTLAB_AVAILABLE = False


WORKSPACE_DIR = Path(__file__).parent
AUDIO_INPUT_DIR = WORKSPACE_DIR / "audio"
AUDIO_PROCESSED_DIR = WORKSPACE_DIR / "audio elaborati"
OUTPUT_DIR = WORKSPACE_DIR / "output"
RIELABORATI_DIR = OUTPUT_DIR / "rielaborati"
TRASCRIZIONI_DIR = OUTPUT_DIR / "trascrizioni"
LOGS_DIR = OUTPUT_DIR / "log"
ZIP_DIR = OUTPUT_DIR / "zip"

# Assicura che le cartelle esistano
AUDIO_INPUT_DIR.mkdir(parents=True, exist_ok=True)
AUDIO_PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
RIELABORATI_DIR.mkdir(parents=True, exist_ok=True)
TRASCRIZIONI_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)
ZIP_DIR.mkdir(parents=True, exist_ok=True)


if REPORTLAB_AVAILABLE:
    class NumberedCanvas(canvas.Canvas):
        """Canvas che calcola il numero totale di pagine e inserisce intestazione e piè di pagina eleganti."""
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved_page_states = []

        def showPage(self):
            self._saved_page_states.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            num_pages = len(self._saved_page_states)
            for state in self._saved_page_states:
                self.__dict__.update(state)
                self.draw_page_decorations(num_pages)
                super().showPage()
            super().save()

        def draw_page_decorations(self, page_count):
            self.saveState()
            self.setFont("Helvetica", 8)
            self.setFillColor(colors.HexColor("#718096"))

            page_w, page_h = A4
            left_m = 54
            right_m = page_w - 54

            # Intestazione su tutte le pagine tranne la prima
            if self._pageNumber > 1:
                header_text = getattr(self, "doc_title", "Studio Trascrizioni — Rielaborato Didattico")
                self.drawString(left_m, page_h - 36, header_text[:85])
                self.setStrokeColor(colors.HexColor("#E2E8F0"))
                self.setLineWidth(0.5)
                self.line(left_m, page_h - 42, right_m, page_h - 42)

            # Piè di pagina su tutte le pagine
            page_str = f"Pagina {self._pageNumber} di {page_count}"
            self.drawRightString(right_m, 36, page_str)
            self.drawString(left_m, 36, "Documento generato automaticamente — Riservato per lo studio")
            self.setStrokeColor(colors.HexColor("#E2E8F0"))
            self.setLineWidth(0.5)
            self.line(left_m, 46, right_m, 46)

            self.restoreState()


def markdown_to_reportlab_html(text: str) -> str:
    """Converte markup markdown di base in tag supportati da ReportLab Paragraph."""
    # Escape caratteri XML speciali
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    # Grassetto: **testo** o __testo__
    text = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', text)
    text = re.sub(r'__(.+?)__', r'<b>\1</b>', text)

    # Corsivo: *testo* o _testo_
    text = re.sub(r'\*(.+?)\*', r'<i>\1</i>', text)
    text = re.sub(r'(?<!\w)_(.+?)_(?!\w)', r'<i>\1</i>', text)

    # Codice inline `codice`
    text = re.sub(r'`(.+?)`', r'<font face="Courier" color="#1A365D">\1</font>', text)

    return text


def build_rielaborato_story(markdown_text: str, default_title: str = "Rielaborato Didattico") -> tuple:
    """Costruisce la sequenza di Flowables ReportLab per il Rielaborato."""
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "RielaboratoTitle",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=18,
        leading=23,
        textColor=colors.HexColor("#1A365D"),
        spaceAfter=12,
        alignment=0,
    )

    h1_style = ParagraphStyle(
        "RielaboratoH1",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=13,
        leading=17,
        textColor=colors.HexColor("#2B6CB0"),
        spaceBefore=14,
        spaceAfter=8,
        keepWithNext=True,
    )

    h2_style = ParagraphStyle(
        "RielaboratoH2",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=11,
        leading=15,
        textColor=colors.HexColor("#2D3748"),
        spaceBefore=12,
        spaceAfter=6,
        keepWithNext=True,
    )

    body_style = ParagraphStyle(
        "RielaboratoBody",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=10,
        leading=15,
        textColor=colors.HexColor("#2D3748"),
        alignment=4,  # Justified
        spaceAfter=10,
    )

    bullet_style = ParagraphStyle(
        "RielaboratoBullet",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=10,
        leading=15,
        textColor=colors.HexColor("#2D3748"),
        leftIndent=18,
        firstLineIndent=-10,
        spaceAfter=6,
    )

    qa_question_style = ParagraphStyle(
        "RielaboratoQuestion",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=10.5,
        leading=15,
        textColor=colors.HexColor("#1A202C"),
        spaceBefore=8,
        spaceAfter=3,
        keepWithNext=True,
    )

    story = []
    lines = markdown_text.splitlines()
    doc_header_title = default_title
    first_h1_found = False

    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if not line:
            i += 1
            continue

        # Titolo H1 (# Titolo)
        if line.startswith("# "):
            raw_t = line[2:].strip()
            if not first_h1_found:
                doc_header_title = raw_t
                first_h1_found = True
            safe_html = markdown_to_reportlab_html(raw_t)
            story.append(Paragraph(safe_html, title_style))
            story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#2B6CB0"), spaceAfter=14, spaceBefore=4))
            i += 1
            continue

        # Sottotitolo H2 (## Titolo)
        if line.startswith("## "):
            raw_t = line[3:].strip()
            safe_html = markdown_to_reportlab_html(raw_t)
            story.append(Spacer(1, 8))
            story.append(Paragraph(safe_html, h1_style))
            story.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#CBD5E0"), spaceAfter=8, spaceBefore=2))
            i += 1
            continue

        # Sottotitolo H3 (### Titolo)
        if line.startswith("### "):
            raw_t = line[4:].strip()
            safe_html = markdown_to_reportlab_html(raw_t)
            story.append(Spacer(1, 6))
            story.append(Paragraph(safe_html, h2_style))
            i += 1
            continue

        # Linea orizzontale (---)
        if re.match(r'^-{3,}$', line):
            story.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#E2E8F0"), spaceAfter=10, spaceBefore=10))
            i += 1
            continue

        # Domande numerate (es. 1. Domanda...)
        num_match = re.match(r'^(\d+)\.\s+(.*)$', line)
        if num_match:
            q_num = num_match.group(1)
            q_text = num_match.group(2)
            safe_html = markdown_to_reportlab_html(f"{q_num}. {q_text}")
            story.append(Paragraph(safe_html, qa_question_style))
            i += 1
            continue

        # Elenchi puntati (- o *)
        if line.startswith("- ") or line.startswith("* "):
            bullet_text = line[2:].strip()
            safe_html = markdown_to_reportlab_html(f"• {bullet_text}")
            story.append(Paragraph(safe_html, bullet_style))
            i += 1
            continue

        # Paragrafo normale o Risposta-guida
        safe_html = markdown_to_reportlab_html(line)
        story.append(Paragraph(safe_html, body_style))
        i += 1

    return story, doc_header_title


def convert_rielaborato_markdown_to_pdf(markdown_text: str, output_pdf_path: str, title: str = "") -> str:
    """
    Converte un documento Markdown di un Rielaborato in un file PDF editoriale formattato ad alta qualità.
    """
    if not REPORTLAB_AVAILABLE:
        raise ImportError("Il pacchetto 'reportlab' non è installato. Impossibile generare il PDF.")

    out_p = Path(output_pdf_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    doc = SimpleDocTemplate(
        str(out_p),
        pagesize=A4,
        leftMargin=54,
        rightMargin=54,
        topMargin=54,
        bottomMargin=54,
    )

    story, header_title = build_rielaborato_story(markdown_text, default_title=title or "Rielaborato Didattico")

    def add_meta(canvas_obj, document):
        canvas_obj.doc_title = header_title

    doc.build(story, canvasmaker=NumberedCanvas, onFirstPage=add_meta, onLaterPages=add_meta)
    return str(out_p)


def create_rielaborato_pdf_bytes(markdown_text: str, title: str = "") -> bytes:
    """
    Genera in memoria il file PDF del Rielaborato restituendo i bytes,
    utile per download diretti da interfaccia Streamlit o API web.
    """
    if not REPORTLAB_AVAILABLE:
        raise ImportError("Il pacchetto 'reportlab' non è installato. Impossibile generare il PDF.")

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=54,
        rightMargin=54,
        topMargin=54,
        bottomMargin=54,
    )

    story, header_title = build_rielaborato_story(markdown_text, default_title=title or "Rielaborato Didattico")

    def add_meta(canvas_obj, document):
        canvas_obj.doc_title = header_title

    doc.build(story, canvasmaker=NumberedCanvas, onFirstPage=add_meta, onLaterPages=add_meta)
    return buffer.getvalue()


def calculate_text_metrics(text: str) -> dict:
    """Calcola metriche dettagliate su un testo (parole, caratteri, paragrafi, pagine stimate)."""
    if not text:
        return {"words": 0, "chars": 0, "paragraphs": 0, "estimated_pages": 0.0}

    words = len(text.split())
    chars = len(text)
    # Conta i paragrafi escludendo le sole intestazioni e righe vuote
    paragraphs = len([p for p in text.splitlines() if p.strip() and not p.strip().startswith("#") and not p.strip().startswith("---")])
    if paragraphs == 0:
        paragraphs = len([p for p in text.split("\n\n") if p.strip()])

    # Cartella editoriale / pagina standard A4: convenzione italiana di ~350 parole a pagina
    estimated_pages = max(1.0 if words > 0 else 0.0, round(words / 350.0, 1))
    return {
        "words": words,
        "chars": chars,
        "paragraphs": paragraphs,
        "estimated_pages": estimated_pages,
    }


def format_number_it(val: int) -> str:
    """Formatta un intero con punto per le migliaia (es. 12.450)."""
    return f"{val:,}".replace(",", ".")


def format_decimal_it(val: float, decimals: int = 1) -> str:
    """Formatta un float con virgola decimale (es. 22,5)."""
    fmt = f"{{:.{decimals}f}}"
    return fmt.format(val).replace(".", ",")


def generate_rielaborato_metrics_section(
    source_text: str,
    rielaborato_text: str,
    original_filename: Optional[str] = None,
    audio_duration_str: Optional[str] = None,
    audio_parts: Optional[list] = None,
) -> str:
    """
    Genera la sezione Markdown finale con il confronto analitico tra il file/testo originale
    e il documento Rielaborato generato (pagine, paragrafi, parole, tassi di riduzione).
    """
    m_src = calculate_text_metrics(source_text)
    m_rie = calculate_text_metrics(rielaborato_text)

    if m_src["words"] > 0:
        ratio_pct = (m_rie["words"] / m_src["words"]) * 100.0
        reduction_pct = 100.0 - ratio_pct
    else:
        ratio_pct = 100.0
        reduction_pct = 0.0

    audio_info_lines = []
    if original_filename:
        audio_info_lines.append(f"- **File audio originale:** `{original_filename}`")
    if audio_duration_str:
        audio_info_lines.append(f"- **Durata registrazione:** {audio_duration_str}")
    if audio_parts and len(audio_parts) > 1:
        audio_info_lines.append(f"- **Composizione flussi:** {len(audio_parts)} parti audio unificate")

    audio_block = "\n".join(audio_info_lines) + "\n" if audio_info_lines else ""

    src_pages_str = format_decimal_it(m_src['estimated_pages'])
    rie_pages_str = format_decimal_it(m_rie['estimated_pages'])
    ratio_str = format_decimal_it(ratio_pct)
    red_str = format_decimal_it(reduction_pct)

    return (
        "\n\n---\n\n"
        "## 4. Scheda Metrica ed Elaborazione del Testo\n\n"
        "### Informazioni sul Testo Originale (Trascrizione di Partenza)\n"
        f"{audio_block}"
        f"- **Parole totali pronunciate:** {format_number_it(m_src['words'])} parole\n"
        f"- **Paragrafi identificati:** {format_number_it(m_src['paragraphs'])} paragrafi\n"
        f"- **Caratteri totali (con spazi):** {format_number_it(m_src['chars'])} caratteri\n"
        f"- **Estensione stimata:** ~{src_pages_str} pagine A4 standard (cartelle editoriali da ~350 parole)\n\n"
        "### Informazioni sul Rielaborato Didattico\n"
        f"- **Parole del saggio elaborato:** {format_number_it(m_rie['words'])} parole\n"
        f"- **Paragrafi espositivi organici:** {format_number_it(m_rie['paragraphs'])} paragrafi\n"
        f"- **Caratteri totali (con spazi):** {format_number_it(m_rie['chars'])} caratteri\n"
        f"- **Estensione stimata:** ~{rie_pages_str} pagine A4 standard\n\n"
        "### Sintesi dell'Elaborazione e Riduzione Applicata\n"
        f"- **Tasso di mantenimento concettuale:** **{ratio_str}%** del volume originario\n"
        f"- **Percentuale effettiva di riduzione:** **-{red_str}%**\n"
        "- **Natura dell'intervento:** Eliminazione sistematica di intercalari, ripetizioni d'aula, disfluenze orali "
        "e frammentarietà del parlato, con riorganizzazione organica in prosa saggistica distesa, rigorosa e approfondita per lo studio."
    )


def append_metrics_if_missing(
    rielaborato_text: str,
    source_text: str,
    original_filename: Optional[str] = None,
    audio_duration_str: Optional[str] = None,
    audio_parts: Optional[list] = None,
) -> str:
    """Aggiunge la sezione delle metriche se non è già presente nel testo del Rielaborato."""
    if not rielaborato_text:
        return rielaborato_text
    if "## 4. Scheda Metrica ed Elaborazione del Testo" in rielaborato_text:
        return rielaborato_text
    metrics_md = generate_rielaborato_metrics_section(
        source_text=source_text,
        rielaborato_text=rielaborato_text,
        original_filename=original_filename,
        audio_duration_str=audio_duration_str,
        audio_parts=audio_parts,
    )
    return rielaborato_text.strip() + metrics_md


def build_session_log_text(
    prefix: str,
    original_filename: str,
    topic: Optional[str] = None,
    recording_type: Optional[str] = None,
    audio_date: Optional[datetime.date] = None,
    audio_time: Optional[datetime.time] = None,
    audio_parts: Optional[list] = None,
    audio_duration_str: Optional[str] = None,
    raw_text: Optional[str] = None,
    fluent_text: Optional[str] = None,
    rielaborato_text: Optional[str] = None,
    creation_rules: Optional[str] = None,
    operations_log: Optional[List[str]] = None,
    saved_files: Optional[Dict[str, Path]] = None,
) -> str:
    """Costruisce il contenuto formattato del file log.txt riepilogativo di tutte le operazioni svolte."""
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    dt_str = ""
    if audio_date:
        dt_str = audio_date.strftime("%d/%m/%Y")
        if audio_time:
            dt_str += f" ore {audio_time.strftime('%H:%M:%S')}"

    m_raw = calculate_text_metrics(raw_text or "")
    m_flu = calculate_text_metrics(fluent_text or "")
    m_rie = calculate_text_metrics(rielaborato_text or "")

    source_words = m_flu["words"] or m_raw["words"]
    ratio_pct = (m_rie["words"] / source_words * 100.0) if source_words > 0 else 100.0
    reduction_pct = 100.0 - ratio_pct

    lines = [
        "=" * 80,
        "REGISTRO DELLE OPERAZIONI SVOLTE (LOG.TXT)",
        f"Sessione / Prefisso:  {prefix}",
        f"Data/Ora esecuzione:  {now_str}",
        "=" * 80,
        "",
        "--- 1. METADATI E CONFIGURAZIONE AUDIO ---",
        f"Argomento / Titolo:        {topic or 'Non specificato'}",
        f"Tipologia registrazione:   {recording_type or 'Generale'}",
        f"File audio di riferimento: {original_filename}",
        f"Data/Ora registrazione:    {dt_str or 'Non specificata'}",
        f"Durata totale audio:       {audio_duration_str or 'N/D'}",
    ]

    if audio_parts and len(audio_parts) > 1:
        lines.append(f"Flussi audio unificati ({len(audio_parts)} parti concatenate in PyAV):")
        for p in audio_parts:
            lines.append(
                f"  - Parte {p.get('part', '')}: '{p.get('name', '')}' | "
                f"Inizio: {p.get('start_time_str', '')} | Fine: {p.get('end_time_str', '')} | "
                f"Durata: {p.get('duration_str', '')}"
            )
    elif audio_parts and len(audio_parts) == 1:
        lines.append(f"Flusso audio singolo: '{audio_parts[0].get('name', '')}'")

    lines.append("")
    lines.append("--- 2. CRONOLOGIA OPERAZIONI E CHIAMATE ---")
    if operations_log:
        for op in operations_log:
            lines.append(f"• {op}")
    else:
        lines.append("• Elaborazione e pipeline di trascrizione avviata.")

    lines.append("")
    lines.append("--- 3. METRICHE DEI TESTI E RIDUZIONE EFFETTUATA ---")
    if m_raw["words"] > 0:
        lines.append(f"Trascrizione Grezza:      {format_number_it(m_raw['words'])} parole | {format_number_it(m_raw['chars'])} caratteri | {format_number_it(m_raw['paragraphs'])} paragrafi | ~{format_decimal_it(m_raw['estimated_pages'])} pag. A4")
    if m_flu["words"] > 0:
        lines.append(f"Trascrizione Fluida:      {format_number_it(m_flu['words'])} parole | {format_number_it(m_flu['chars'])} caratteri | {format_number_it(m_flu['paragraphs'])} paragrafi | ~{format_decimal_it(m_flu['estimated_pages'])} pag. A4")
    if m_rie["words"] > 0:
        lines.append(f"Rielaborato Didattico:    {format_number_it(m_rie['words'])} parole | {format_number_it(m_rie['chars'])} caratteri | {format_number_it(m_rie['paragraphs'])} paragrafi | ~{format_decimal_it(m_rie['estimated_pages'])} pag. A4")
        lines.append(f"Rapporto di Volume:       {format_decimal_it(ratio_pct)}% del testo di partenza (riduzione effettiva: -{format_decimal_it(reduction_pct)}%)")

    lines.append("")
    lines.append("--- 4. FILE GENERATI ED ESPORTATI ---")
    if saved_files:
        for k, p in saved_files.items():
            if p and Path(p).is_file():
                p_obj = Path(p)
                sz_kb = p_obj.stat().st_size / 1024.0
                lines.append(f"  [{k:22s}] {p_obj.name:45s} ({sz_kb:7.1f} KB) -> {p_obj.parent}")
    else:
        lines.append("  Salvataggio file completato.")

    lines.append("")
    lines.append("=" * 80)
    lines.append("ESITO: Tutte le operazioni sono state completate con successo.")
    lines.append("=" * 80)
    lines.append("")

    return "\n".join(lines)



def move_to_processed_audio(
    source_paths: list,
    destination_dir: Optional[Path] = None,
) -> List[str]:
    """
    Sposta uno o più file audio elaborati nella cartella 'audio elaborati'.
    Se un file con lo stesso nome esiste già nella cartella di destinazione,
    aggiunge un timestamp progressivo per preservare la cronologia.
    Ritorna la lista dei nuovi percorsi dei file spostati.
    """
    if destination_dir is None:
        destination_dir = AUDIO_PROCESSED_DIR
    destination_dir.mkdir(parents=True, exist_ok=True)

    moved_paths = []
    for src in source_paths:
        if not src:
            continue
        p = Path(src)
        if not p.is_file():
            continue

        target_file = destination_dir / p.name
        if target_file.exists():
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            target_file = destination_dir / f"{p.stem}_{timestamp}{p.suffix}"

        try:
            shutil.move(str(p), str(target_file))
            moved_paths.append(str(target_file))
        except Exception as e:
            print(f"[Warning] Impossibile spostare il file {p} in {destination_dir}: {e}")
            moved_paths.append(str(p))

    return moved_paths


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
    zip_p = saved_files.get("zip")
    if zip_p and Path(zip_p).is_file():
        return Path(zip_p).read_bytes()

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for key, file_path in saved_files.items():
            if file_path and not str(key).startswith("root_"):
                p = Path(file_path)
                if p.is_file() and p.suffix.lower() != ".zip":
                    zf.write(p, arcname=p.name)
    return buffer.getvalue()


def create_batch_zip_archive_bytes(batch_results: list) -> bytes:
    """
    Crea in memoria un archivio ZIP cumulativo contenente i risultati di tutte le lezioni del lotto.
    Ogni lezione viene organizzata in una propria sottocartella all'interno dello ZIP.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for res in batch_results:
            if not res.get("success"):
                continue
            folder_name = res.get("prefix") or sanitize_filename(res.get("topic") or "lezione")
            saved_paths = res.get("saved_paths", {})
            zip_p = saved_paths.get("zip")
            if zip_p and Path(zip_p).is_file():
                with zipfile.ZipFile(zip_p, "r") as single_zf:
                    for member in single_zf.infolist():
                        zf.writestr(f"{folder_name}/{member.filename}", single_zf.read(member.filename))
            else:
                for key, p_str in saved_paths.items():
                    if p_str and not str(key).startswith("root_"):
                        p = Path(p_str)
                        if p.is_file() and p.suffix.lower() != ".zip":
                            arcname = f"{folder_name}/{p.name}"
                            zf.write(p, arcname=arcname)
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
    operations_log: Optional[List[str]] = None,
) -> Dict[str, Path]:
    """
    Salva i file generati nelle rispettive cartelle di output:
    - Rielaborato (.md): output/rielaborati/
    - Trascrizione Fluida (.txt): output/trascrizioni/
    - Archivio ZIP completo (incluso PDF, MD, report e log): output/zip/
    - Registro log: output/log/
    Nessun PDF sfuso viene lasciato nella cartella output o rielaborati (rimane esclusivamente nello ZIP).
    """
    final_rielaborato = rielaborato_text or breakdown_text
    final_faithful = faithful_text or corrected_text

    prefix = generate_base_prefix(
        original_filename=original_filename,
        topic=topic,
        audio_date=audio_date,
        audio_time=audio_time,
    )

    # Assicura le cartelle di destinazione pulite
    RIELABORATI_DIR.mkdir(parents=True, exist_ok=True)
    TRASCRIZIONI_DIR.mkdir(parents=True, exist_ok=True)
    ZIP_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)

    saved_files: Dict[str, Path] = {}

    with tempfile.TemporaryDirectory() as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        zip_files_to_pack: Dict[str, Path] = {}

        # 1. Trascrizione Fluida
        if fluent_text:
            tmp_fluent_txt = tmp_dir / f"{prefix}_fluida.txt"
            tmp_fluent_txt.write_text(fluent_text, encoding="utf-8")
            zip_files_to_pack[tmp_fluent_txt.name] = tmp_fluent_txt

            tmp_fluent_md = tmp_dir / f"{prefix}_fluida.md"
            tmp_fluent_md.write_text(f"# Trascrizione Fluida: {prefix}\n\n{fluent_text}\n", encoding="utf-8")
            zip_files_to_pack[tmp_fluent_md.name] = tmp_fluent_md

        # Calcola durata complessiva audio se disponibile
        audio_dur_str = ""
        if audio_parts:
            tot_sec = sum(p.get("duration_seconds", 0.0) for p in audio_parts)
            if tot_sec > 0:
                hrs = int(tot_sec // 3600)
                mins = int((tot_sec % 3600) // 60)
                secs = int(tot_sec % 60)
                audio_dur_str = f"{hrs:02d}:{mins:02d}:{secs:02d}" if hrs > 0 else f"{mins:02d}:{secs:02d}"

        # 2. Rielaborato (Saggio critico e scomposizione concettuale)
        if final_rielaborato:
            source_text_for_metrics = fluent_text or raw_text or ""
            final_rielaborato = append_metrics_if_missing(
                rielaborato_text=final_rielaborato,
                source_text=source_text_for_metrics,
                original_filename=original_filename,
                audio_duration_str=audio_dur_str,
                audio_parts=audio_parts,
            )

            tmp_rielab_md = tmp_dir / f"{prefix}_rielaborato.md"
            tmp_rielab_md.write_text(final_rielaborato, encoding="utf-8")
            zip_files_to_pack[tmp_rielab_md.name] = tmp_rielab_md

            # Generazione PDF del rielaborato (destinato SOLO allo ZIP)
            if REPORTLAB_AVAILABLE:
                try:
                    tmp_rielab_pdf = tmp_dir / f"{prefix}_rielaborato.pdf"
                    convert_rielaborato_markdown_to_pdf(
                        markdown_text=final_rielaborato,
                        output_pdf_path=str(tmp_rielab_pdf),
                        title=f"Rielaborato: {prefix}"
                    )
                    if tmp_rielab_pdf.is_file():
                        zip_files_to_pack[tmp_rielab_pdf.name] = tmp_rielab_pdf
                except Exception as e:
                    print(f"[Warning] Impossibile generare il PDF del rielaborato per lo ZIP: {e}")

        # Testo grezzo, SRT e fedele per recupero/archiviazione se presenti
        if raw_text:
            tmp_raw_txt = tmp_dir / f"{prefix}_grezzo.txt"
            tmp_raw_txt.write_text(raw_text, encoding="utf-8")
        if srt_text:
            tmp_srt = tmp_dir / f"{prefix}_grezzo.srt"
            tmp_srt.write_text(srt_text, encoding="utf-8")
        if final_faithful:
            tmp_faith = tmp_dir / f"{prefix}_fedele.txt"
            tmp_faith.write_text(final_faithful, encoding="utf-8")

        # 3. Report Completo Unificato
        tmp_report = tmp_dir / f"{prefix}_report.md"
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
        tmp_report.write_text("\n".join(unified_content), encoding="utf-8")
        zip_files_to_pack[tmp_report.name] = tmp_report

        # 4. Spostamento / Salvataggio file finali nelle cartelle tematiche
        # 4a. Rielaborato (.md) in output/rielaborati/
        if final_rielaborato:
            dest_rielab_md = RIELABORATI_DIR / f"{prefix}_rielaborato.md"
            shutil.copy2(str(tmp_rielab_md), str(dest_rielab_md))
            saved_files["rielaborato_md"] = dest_rielab_md
            saved_files["breakdown_md"] = dest_rielab_md

        # 4b. Trascrizione fluida (.txt) in output/trascrizioni/
        if fluent_text:
            dest_fluent_txt = TRASCRIZIONI_DIR / f"{prefix}_fluida.txt"
            shutil.copy2(str(tmp_fluent_txt), str(dest_fluent_txt))
            saved_files["fluent_txt"] = dest_fluent_txt

        # 4c. Registro log.txt
        log_content = build_session_log_text(
            prefix=prefix,
            original_filename=original_filename,
            topic=topic,
            recording_type=recording_type,
            audio_date=audio_date,
            audio_time=audio_time,
            audio_parts=audio_parts,
            audio_duration_str=audio_dur_str,
            raw_text=raw_text,
            fluent_text=fluent_text,
            rielaborato_text=final_rielaborato,
            creation_rules=creation_rules,
            operations_log=operations_log,
            saved_files=saved_files,
        )

        tmp_log = tmp_dir / "log.txt"
        tmp_log.write_text(log_content, encoding="utf-8")
        zip_files_to_pack[tmp_log.name] = tmp_log

        dest_log_txt = LOGS_DIR / f"{prefix}_log.txt"
        dest_log_txt.write_text(log_content, encoding="utf-8")
        saved_files["log_txt"] = dest_log_txt
        saved_files["root_log_txt"] = dest_log_txt

        # Appende al log cumulativo
        try:
            global_log_path = LOGS_DIR / "log.txt"
            with open(global_log_path, "a", encoding="utf-8") as f_glob:
                f_glob.write(f"\n{'=' * 80}\nSESSIONE REGISTRATA: {prefix} ({datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')})\n{'=' * 80}\n")
                f_glob.write(log_content.strip() + "\n")
        except Exception as e:
            print(f"[Warning] Impossibile scrivere log.txt cumulativo: {e}")

        # 5. Creazione archivio ZIP in output/zip/
        zip_name = f"{prefix}.zip"
        zip_path = ZIP_DIR / zip_name
        with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            for arcname, f_path in zip_files_to_pack.items():
                if f_path and Path(f_path).is_file():
                    zf.write(f_path, arcname=arcname)
        saved_files["zip"] = zip_path

    return saved_files
