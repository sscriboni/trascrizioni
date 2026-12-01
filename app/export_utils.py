import io
import re
import shutil
import zipfile
import datetime
import tempfile
from pathlib import Path
from typing import Dict, Optional, List, Tuple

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


WORKSPACE_DIR = Path(__file__).resolve().parent.parent
AUDIO_INPUT_DIR = WORKSPACE_DIR / "audio"
AUDIO_PROCESSED_DIR = WORKSPACE_DIR / "audio elaborati"
OUTPUT_DIR = WORKSPACE_DIR / "output"
RIELABORATI_DIR = OUTPUT_DIR / "rielaborati"
TRASCRIZIONI_DIR = OUTPUT_DIR / "trascrizioni"
AUDIO_TTS_DIR = OUTPUT_DIR / "audio_tts"
LOGS_DIR = OUTPUT_DIR / "log"
ZIP_DIR = OUTPUT_DIR / "zip"

# Assicura che le cartelle esistano
AUDIO_INPUT_DIR.mkdir(parents=True, exist_ok=True)
AUDIO_PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
RIELABORATI_DIR.mkdir(parents=True, exist_ok=True)
TRASCRIZIONI_DIR.mkdir(parents=True, exist_ok=True)
AUDIO_TTS_DIR.mkdir(parents=True, exist_ok=True)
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
    # Sostituzioni di simboli / emoji per piena compatibilità con font standard PDF
    text = text.replace("⚠️", "[!]")
    text = text.replace("📅", "")
    text = text.replace("🕒", "")
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    # Grassetto: **testo** o __testo__
    text = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', text)
    text = re.sub(r'__(.+?)__', r'<b>\1</b>', text)

    # Corsivo: *testo* o _testo_
    text = re.sub(r'\*(.+?)\*', r'<i>\1</i>', text)
    text = re.sub(r'(?<!\w)_(.+?)_(?!\w)', r'<i>\1</i>', text)

    # Codice inline `codice`
    text = re.sub(r'`(.+?)`', r'<font face="Courier" color="#1A365D">\1</font>', text)

    return text.strip()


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

    meta_style = ParagraphStyle(
        "RielaboratoMeta",
        parent=styles["Normal"],
        fontName="Helvetica-Oblique",
        fontSize=9.5,
        leading=14,
        textColor=colors.HexColor("#4A5568"),
        spaceAfter=4,
    )

    alert_style = ParagraphStyle(
        "RielaboratoAlert",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=9.5,
        leading=14,
        textColor=colors.HexColor("#C53030"),
        spaceAfter=6,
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

        # Citazioni / Avvisi (> ...)
        if line.startswith("> "):
            quote_text = line[2:].strip()
            safe_html = markdown_to_reportlab_html(quote_text)
            is_alert = any(w in quote_text.lower() for w in ["avviso", "attenzione", "non disponibili", "non disponibile", "[!]"])
            story.append(Paragraph(safe_html, alert_style if is_alert else meta_style))
            i += 1
            continue

        # Metadati dell'intestazione (data/ora, durata, file sorgente, statistiche sorgente e prodotto)
        if (
            line.startswith("**Data e ora registrazione:**")
            or line.startswith("**Data registrazione:**")
            or line.startswith("**Data elaborazione:**")
            or line.startswith("**Durata audio:**")
            or line.startswith("**File sorgente:**")
            or line.startswith("**Statistiche file sorgente:**")
            or line.startswith("**Statistiche testo prodotto:**")
            or line.startswith("**Statistiche quanto prodotto:**")
            or line.startswith("**Statistiche")
        ):
            safe_html = markdown_to_reportlab_html(line)
            story.append(Paragraph(safe_html, meta_style))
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


def strip_existing_metrics_section(rielaborato_text: str) -> str:
    """
    Rimuove in modo affidabile qualsiasi precedente Sezione 4 (Scheda Metrica),
    compresi eventuali delimitatori '---', sia essa completa, parziale o vuota (es. segnaposto generato dall'LLM).
    Supporta ritorni a capo sia Windows (CRLF) che Unix (LF).
    """
    if not rielaborato_text:
        return ""
    # Rimuove '---' seguito da '## 4. Scheda Metrica' o varianti
    pattern_with_sep = r'(?:\r?\n)+---\s*(?:\r?\n)+##\s*(?:4\.\s*)?Scheda Metrica.*$'
    text = re.sub(pattern_with_sep, '', rielaborato_text, flags=re.DOTALL | re.IGNORECASE)
    # Rimuove direttamente '## 4. Scheda Metrica' o varianti se non preceduto da '---'
    pattern_without_sep = r'(?:\r?\n)+##\s*(?:4\.\s*)?Scheda Metrica.*$'
    text = re.sub(pattern_without_sep, '', text, flags=re.DOTALL | re.IGNORECASE)
    return text.rstrip()


def generate_rielaborato_metrics_section(
    source_text: str,
    rielaborato_text: str,
    original_filename: Optional[str] = None,
    audio_duration_str: Optional[str] = None,
    audio_parts: Optional[list] = None,
    audio_date_str: Optional[str] = None,
    has_audio_dt: bool = True,
    proc_dt_str: Optional[str] = None,
) -> str:
    """
    Genera la sezione Markdown finale con il confronto analitico tra il file/testo originale
    e il documento Rielaborato generato (pagine, paragrafi, parole, tassi di riduzione).
    """
    clean_src = strip_fluent_md_header(strip_fluent_txt_header(source_text)) if source_text else ""
    clean_rie = get_clean_rielaborato_body(rielaborato_text) if rielaborato_text else ""

    m_src = calculate_text_metrics(clean_src) if clean_src else {"words": 0, "chars": 0, "paragraphs": 0, "estimated_pages": 0.0}
    m_rie = calculate_text_metrics(clean_rie) if clean_rie else {"words": 0, "chars": 0, "paragraphs": 0, "estimated_pages": 0.0}

    # Se m_src non ha parole (es. source_text omesso), tenta di recuperare le metriche sorgente da una precedente Sezione 4 valida
    if m_src["words"] == 0 and "## 4. Scheda Metrica" in (rielaborato_text or ""):
        sec4 = rielaborato_text.split("## 4. Scheda Metrica")[-1]
        m_w = re.search(r'Parole totali pronunciate:\*\*?\s*([\d.]+)', sec4)
        m_c = re.search(r'Caratteri totali \(con spazi\):\*\*?\s*([\d.]+)', sec4)
        m_p = re.search(r'Paragrafi identificati:\*\*?\s*([\d.]+)', sec4)
        m_pg = re.search(r'Estensione stimata:\*\*?\s*~([\d,.]+)', sec4)
        m_dur = re.search(r'Durata registrazione:\*\*?\s*([^\r\n]+)', sec4)
        m_fn = re.search(r'File audio originale:\*\*?\s*`?([^`\r\n]+)`?', sec4)
        if m_w:
            w_val = int(m_w.group(1).replace(".", ""))
            c_val = int(m_c.group(1).replace(".", "")) if m_c else 0
            p_val = int(m_p.group(1).replace(".", "")) if m_p else 0
            pg_val = float(m_pg.group(1).replace(",", ".")) if m_pg else round(w_val / 350.0, 1)
            m_src = {"words": w_val, "chars": c_val, "paragraphs": p_val, "estimated_pages": pg_val}
        if not audio_duration_str and m_dur and "N/D" not in m_dur.group(1):
            audio_duration_str = m_dur.group(1).strip()
        if not original_filename and m_fn:
            original_filename = m_fn.group(1).strip()

    if m_src["words"] > 0:
        ratio_pct = (m_rie["words"] / m_src["words"]) * 100.0
        reduction_pct = 100.0 - ratio_pct
    else:
        ratio_pct = 100.0
        reduction_pct = 0.0

    if not proc_dt_str:
        proc_dt_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")

    if not audio_date_str:
        hints = [original_filename] if original_filename else []
        _, _, parsed_dt, has_dt = parse_audio_date_time(text_hints=hints)
        audio_date_str = parsed_dt
        has_audio_dt = has_dt

    audio_info_lines = []
    if original_filename:
        audio_info_lines.append(f"- **File audio originale:** `{original_filename}`")
    if audio_duration_str and audio_duration_str.strip() and "N/D" not in audio_duration_str:
        audio_info_lines.append(f"- **Durata registrazione:** {audio_duration_str.strip()}")
    if has_audio_dt and audio_date_str:
        audio_info_lines.append(f"- **Data/Ora registrazione:** {audio_date_str}")
    else:
        audio_info_lines.append("- **Data/Ora registrazione:** ⚠️ Non disponibile (non specificata)")
    if proc_dt_str:
        audio_info_lines.append(f"- **Data elaborazione:** {proc_dt_str}")
    if audio_parts and len(audio_parts) > 1:
        audio_info_lines.append(f"- **Composizione flussi:** {len(audio_parts)} parti audio unificate")

    audio_block = "\n".join(audio_info_lines) + "\n" if audio_info_lines else ""

    src_pages_str = format_decimal_it(m_src['estimated_pages'])
    rie_pages_str = format_decimal_it(m_rie['estimated_pages'])
    ratio_str = format_decimal_it(ratio_pct)
    if reduction_pct >= 0:
        variazione_line = f"- **Percentuale effettiva di riduzione:** **-{format_decimal_it(reduction_pct)}%**\n"
    else:
        variazione_line = f"- **Percentuale effettiva di variazione:** **+{format_decimal_it(abs(reduction_pct))}%** (espansione)\n"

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
        f"{variazione_line}"
        "- **Natura dell'intervento:** Eliminazione sistematica di intercalari, ripetizioni d'aula, disfluenze orali "
        "e frammentarietà del parlato, con riorganizzazione organica in prosa saggistica distesa, rigorosa e approfondita per lo studio."
    )


def append_metrics_if_missing(
    rielaborato_text: str,
    source_text: str,
    original_filename: Optional[str] = None,
    audio_duration_str: Optional[str] = None,
    audio_parts: Optional[list] = None,
    audio_date_str: Optional[str] = None,
    has_audio_dt: bool = True,
    proc_dt_str: Optional[str] = None,
) -> str:
    """
    Assicura che la Sezione 4 (Scheda Metrica) sia sempre presente, completa e calcolata con precisione.
    Rimuove qualsiasi precedente Sezione 4 vuota o parziale e vi appende la scheda metrica completa.
    """
    if not rielaborato_text:
        return rielaborato_text

    cleaned_rie = strip_existing_metrics_section(rielaborato_text)
    metrics_md = generate_rielaborato_metrics_section(
        source_text=source_text,
        rielaborato_text=cleaned_rie,
        original_filename=original_filename,
        audio_duration_str=audio_duration_str,
        audio_parts=audio_parts,
        audio_date_str=audio_date_str,
        has_audio_dt=has_audio_dt,
        proc_dt_str=proc_dt_str,
    )
    return f"{cleaned_rie}{metrics_md}"


def parse_audio_date_time(
    audio_date: Optional[datetime.date] = None,
    audio_time: Optional[datetime.time] = None,
    text_hints: Optional[List[Optional[str]]] = None,
) -> Tuple[Optional[datetime.date], Optional[datetime.time], str, bool]:
    """
    Risolve data e ora della registrazione audio:
    1. Usa audio_date e audio_time se passati esplicitamente.
    2. Altrimenti scansiona text_hints (prefissi, nomi di file sorgenti, note di log)
       alla ricerca di timestamp standard.
    Ritorna:
        (date_obj, time_obj, formatted_description, is_available)
        - Se disponibile: es. ('20/10/2026 ore 16:00:00', True) o ('20/10/2026', True)
        - Se non disponibile: ('Non disponibile', False)
    """
    if audio_date:
        dt_str = audio_date.strftime("%d/%m/%Y")
        if audio_time:
            dt_str += f" ore {audio_time.strftime('%H:%M:%S')}"
        return audio_date, audio_time, dt_str, True

    if text_hints:
        for hint in text_hints:
            if not hint:
                continue
            # Pattern 'DD/MM/YYYY [ore HH:MM[:SS]]' (es. da log.txt)
            m = re.search(r'(\d{2})/(\d{2})/(\d{4})(?:\s+(?:ore\s+)?(\d{2}):(\d{2})(?::(\d{2}))?)?', hint)
            if m:
                d = datetime.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
                t = (
                    datetime.time(int(m.group(4)), int(m.group(5)), int(m.group(6)) if m.group(6) else 0)
                    if m.group(4)
                    else None
                )
                s = d.strftime("%d/%m/%Y") + (f" ore {t.strftime('%H:%M:%S')}" if t else "")
                return d, t, s, True

            # Pattern 'YYYY-MM-DD-HH-MM-SS' (es. AUDIO-2026-11-06-17-56-08)
            m = re.search(r'(\d{4})-(\d{2})-(\d{2})-(\d{2})-(\d{2})-(\d{2})', hint)
            if m:
                d = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                t = datetime.time(int(m.group(4)), int(m.group(5)), int(m.group(6)))
                s = f"{d.strftime('%d/%m/%Y')} ore {t.strftime('%H:%M:%S')}"
                return d, t, s, True

            # Pattern 'YYYYMMDD_HHMMSS' o 'YYYYMMDD-HHMMSS' (es. letteratura_20261020_160000 o V20261019-161136)
            m = re.search(r'(\d{4})(\d{2})(\d{2})[_\-](\d{2})(\d{2})(\d{2})', hint)
            if m:
                d = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                t = datetime.time(int(m.group(4)), int(m.group(5)), int(m.group(6)))
                s = f"{d.strftime('%d/%m/%Y')} ore {t.strftime('%H:%M:%S')}"
                return d, t, s, True

            # Pattern 'YYYYMMDD-HHMM' (es. letteratura-20261031-1000)
            m = re.search(r'(\d{4})(\d{2})(\d{2})[_\-](\d{2})(\d{2})(?!\d)', hint)
            if m:
                d = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                t = datetime.time(int(m.group(4)), int(m.group(5)), 0)
                s = f"{d.strftime('%d/%m/%Y')} ore {t.strftime('%H:%M:%S')}"
                return d, t, s, True

            # Pattern solo data 'YYYYMMDD' (es. 20261020)
            m = re.search(r'(?<!\d)(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)', hint)
            if m:
                d = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                s = f"{d.strftime('%d/%m/%Y')} (ora non specificata)"
                return d, None, s, True

    return None, None, "Non disponibile", False


def get_clean_rielaborato_body(rielaborato_text: str) -> str:
    """Restituisce il corpo effettivo del rielaborato escludendo intestazione e scheda metrica finale."""
    if not rielaborato_text:
        return ""
    text = strip_existing_rielaborato_header(rielaborato_text)
    # Rimuovi eventuale titolo H1 iniziale
    text = re.sub(r'^#[^\n]+\n*', '', text).strip()
    # Rimuovi eventuale Sezione 4 finale (Scheda Metrica)
    text = strip_existing_metrics_section(text)
    return text.strip()


def strip_existing_rielaborato_header(text: str) -> str:
    """Rimuove l'eventuale blocco di metadati / intestazione precedentemente inserito in testa al rielaborato."""
    if not text:
        return ""
    m_h1 = re.match(r'^(#[^\n]+\n+)(.*)$', text, flags=re.DOTALL)
    if m_h1:
        h1 = m_h1.group(1)
        rest = m_h1.group(2).lstrip()
        rest = re.sub(
            r'^(?:(?:>\s*)?(?:\[!\]\s*|⚠️\s*)?[-*]?\s*\*\*[^\n]+\n*)+\s*(?:---\n*)?',
            '',
            rest,
            flags=re.MULTILINE
        ).lstrip()
        return f"{h1}{rest}"
    else:
        return re.sub(
            r'^(?:(?:>\s*)?(?:\[!\]\s*|⚠️\s*)?[-*]?\s*\*\*[^\n]+\n*)+\s*(?:---\n*)?',
            '',
            text,
            flags=re.MULTILINE
        ).lstrip()


def format_header_rielaborato(
    rielaborato_text: str,
    audio_date_str: str,
    has_audio_dt: bool,
    proc_dt_str: str,
    source_text: Optional[str] = None,
    original_filename: Optional[str] = None,
    audio_duration_str: Optional[str] = None,
) -> str:
    """
    Inserisce o aggiorna l'intestazione formattata nel documento Rielaborato Markdown (subito sotto al titolo H1).
    Visualizza in intestazione:
    - Data e ora di registrazione ed elaborazione
    - Durata dell'audio trascritto
    - Eventuale nome del file sorgente
    - Statistiche dettagliate sul file sorgente (parole, caratteri, paragrafi, pagine A4)
    - Statistiche dettagliate su quanto è stato prodotto (parole, caratteri, paragrafi, pagine A4, percentuale di mantenimento e riduzione/variazione)
    """
    if not rielaborato_text:
        return rielaborato_text

    cleaned = strip_existing_rielaborato_header(rielaborato_text)
    m_h1 = re.match(r'^(#[^\n]+\n+)(.*)$', cleaned, flags=re.DOTALL)
    if m_h1:
        h1 = m_h1.group(1).rstrip() + "\n\n"
        rest = m_h1.group(2).lstrip()
    else:
        h1 = ""
        rest = cleaned.lstrip()

    # Calcolo metriche per quanto è stato prodotto (corpo effettivo del rielaborato senza appendici)
    clean_rie = get_clean_rielaborato_body(rielaborato_text)
    m_rie = calculate_text_metrics(clean_rie)

    # Calcolo metriche del testo sorgente
    m_src = None
    if source_text and source_text.strip():
        clean_src = strip_fluent_md_header(strip_fluent_txt_header(source_text))
        m_src = calculate_text_metrics(clean_src)
    elif "## 4. Scheda Metrica" in rielaborato_text:
        sec4 = rielaborato_text.split("## 4. Scheda Metrica")[-1]
        m_w = re.search(r'Parole totali pronunciate:\*\*?\s*([\d.]+)', sec4)
        m_c = re.search(r'Caratteri totali \(con spazi\):\*\*?\s*([\d.]+)', sec4)
        m_p = re.search(r'Paragrafi identificati:\*\*?\s*([\d.]+)', sec4)
        m_pg = re.search(r'Estensione stimata:\*\*?\s*~([\d,.]+)', sec4)
        m_dur = re.search(r'Durata registrazione:\*\*?\s*([^\n]+)', sec4)
        m_fn = re.search(r'File audio originale:\*\*?\s*`?([^`\n]+)`?', sec4)
        if m_w:
            w_val = int(m_w.group(1).replace(".", ""))
            c_val = int(m_c.group(1).replace(".", "")) if m_c else 0
            p_val = int(m_p.group(1).replace(".", "")) if m_p else 0
            pg_val = float(m_pg.group(1).replace(",", ".")) if m_pg else round(w_val / 350.0, 1)
            m_src = {"words": w_val, "chars": c_val, "paragraphs": p_val, "estimated_pages": pg_val}
        if not audio_duration_str and m_dur:
            audio_duration_str = m_dur.group(1).strip()
        if not original_filename and m_fn:
            original_filename = m_fn.group(1).strip()

    # Calcolo ratio di riduzione / variazione
    prod_extra = ""
    if m_src and m_src["words"] > 0 and m_rie["words"] > 0:
        ratio_pct = (m_rie["words"] / m_src["words"]) * 100.0
        reduction_pct = 100.0 - ratio_pct
        ratio_str = format_decimal_it(ratio_pct)
        if reduction_pct >= 0:
            red_str = format_decimal_it(reduction_pct)
            prod_extra = f" (mantenimento: {ratio_str}%, riduzione: -{red_str}%)"
        else:
            red_str = format_decimal_it(abs(reduction_pct))
            prod_extra = f" (mantenimento: {ratio_str}%, variazione: +{red_str}%)"

    header_lines = []
    if has_audio_dt:
        header_lines.append(f"**Data e ora registrazione:** {audio_date_str}  ")
    else:
        header_lines.append("> ⚠️ **Avviso:** Data e ora della registrazione non disponibili.  ")

    header_lines.append(f"**Data elaborazione:** {proc_dt_str}  ")

    if audio_duration_str and audio_duration_str.strip() and "N/D" not in audio_duration_str:
        header_lines.append(f"**Durata audio:** {audio_duration_str.strip()}  ")

    if original_filename and original_filename.strip():
        header_lines.append(f"**File sorgente:** `{original_filename.strip()}`  ")

    if m_src and m_src["words"] > 0:
        header_lines.append(
            f"**Statistiche file sorgente:** {format_number_it(m_src['words'])} parole | "
            f"{format_number_it(m_src['chars'])} caratteri | "
            f"{format_number_it(m_src['paragraphs'])} paragrafi | "
            f"~{format_decimal_it(m_src['estimated_pages'])} pag. A4  "
        )

    if m_rie and m_rie["words"] > 0:
        header_lines.append(
            f"**Statistiche testo prodotto:** {format_number_it(m_rie['words'])} parole | "
            f"{format_number_it(m_rie['chars'])} caratteri | "
            f"{format_number_it(m_rie['paragraphs'])} paragrafi | "
            f"~{format_decimal_it(m_rie['estimated_pages'])} pag. A4{prod_extra}  "
        )

    header_str = "\n".join(header_lines) + "\n\n---\n\n"
    return f"{h1}{header_str}{rest}"


def strip_fluent_txt_header(text: str) -> str:
    """Rimuove eventuale intestazione precedente da un file di testo trascrizione fluida."""
    pattern = r'^={40,}\s*\nTRASCRIZIONE FLUIDA[^\n]*\n.*?\n={40,}\s*\n+'
    return re.sub(pattern, '', text, flags=re.DOTALL).strip()


def strip_fluent_md_header(text: str) -> str:
    """Rimuove eventuale intestazione precedente da un file markdown trascrizione fluida."""
    pattern = r'^#\s*Trascrizione Fluida:[^\n]*\n+(?:(?:>\s*)?(?:\[!\]\s*|⚠️\s*)?[-*]?\s*\*\*[^\n]+\n*)*\s*(?:---\n+)?'
    return re.sub(pattern, '', text, flags=re.MULTILINE).strip()


def format_fluent_txt(
    fluent_text: str,
    title: str,
    audio_date_str: str,
    has_audio_dt: bool,
    proc_dt_str: str,
    audio_duration_str: Optional[str] = None,
    original_filename: Optional[str] = None,
    audio_parts: Optional[list] = None,
    raw_text: Optional[str] = None,
    raw_words: Optional[int] = None,
    raw_pages: Optional[float] = None,
) -> str:
    """
    Formatta il file di testo della Trascrizione Fluida (.txt) con intestazione,
    data/ora, durata audio, statistiche sull'audio elaborato e sul testo prodotto.
    """
    clean_body = strip_fluent_md_header(strip_fluent_txt_header(fluent_text))
    m = calculate_text_metrics(clean_body)
    dur_val = audio_duration_str.strip() if (audio_duration_str and audio_duration_str.strip() and "N/D" not in audio_duration_str) else "Non specificata"

    # Statistiche audio elaborato
    audio_stats_parts = [f"Durata: {dur_val}"]
    if original_filename and original_filename.strip():
        audio_stats_parts.append(f"File: {original_filename.strip()}")
    if audio_parts and len(audio_parts) > 1:
        audio_stats_parts.append(f"{len(audio_parts)} parti unificate")
    elif audio_parts and len(audio_parts) == 1:
        audio_stats_parts.append("Flusso singolo")

    m_raw = None
    if raw_text and raw_text.strip():
        m_raw = calculate_text_metrics(raw_text)
        if m_raw["words"] > 0:
            audio_stats_parts.append(f"Parlato grezzo rilevato: {format_number_it(m_raw['words'])} parole (~{format_decimal_it(m_raw['estimated_pages'])} pag. A4)")
    elif raw_words and raw_words > 0:
        pg_str = f" (~{format_decimal_it(raw_pages)} pag. A4)" if raw_pages else ""
        audio_stats_parts.append(f"Parlato grezzo rilevato: {format_number_it(raw_words)} parole{pg_str}")

    audio_stats_line = " | ".join(audio_stats_parts)

    # Statistiche testo prodotto
    prod_extra = ""
    effective_raw_words = m_raw["words"] if (m_raw and m_raw["words"] > 0) else (raw_words or 0)
    if effective_raw_words > 0 and m["words"] > 0:
        ratio = (m["words"] / effective_raw_words) * 100.0
        red = 100.0 - ratio
        if red >= 0:
            prod_extra = f" (revisione editoriale e pulizia disfluenze: -{format_decimal_it(red)}%)"
        else:
            prod_extra = f" (espansione esplicativa: +{format_decimal_it(abs(red))}%)"

    prod_stats_line = (
        f"{format_number_it(m['words'])} parole | "
        f"{format_number_it(m['chars'])} caratteri | "
        f"{format_number_it(m['paragraphs'])} paragrafi | "
        f"~{format_decimal_it(m['estimated_pages'])} pag. A4{prod_extra}"
    )

    sep = "=" * 80
    header_lines = [
        sep,
        f"TRASCRIZIONE FLUIDA: {title}",
        f"Data e ora registrazione:   {audio_date_str}" if has_audio_dt else "AVVISO: Data e ora della registrazione non disponibili.",
        f"Data elaborazione:          {proc_dt_str}",
        f"Durata audio:               {dur_val}",
    ]
    if original_filename and original_filename.strip():
        header_lines.append(f"File audio sorgente:        {original_filename.strip()}")
    header_lines.append(f"Statistiche audio elaborato: {audio_stats_line}")
    header_lines.append(f"Statistiche testo prodotto:  {prod_stats_line}")
    header_lines.extend([sep, ""])
    return "\n".join(header_lines) + clean_body + "\n"


def format_fluent_md(
    fluent_text: str,
    title: str,
    audio_date_str: str,
    has_audio_dt: bool,
    proc_dt_str: str,
    audio_duration_str: Optional[str] = None,
    original_filename: Optional[str] = None,
    audio_parts: Optional[list] = None,
    raw_text: Optional[str] = None,
    raw_words: Optional[int] = None,
    raw_pages: Optional[float] = None,
) -> str:
    """
    Formatta il file Markdown della Trascrizione Fluida (.md) con intestazione,
    data/ora, durata audio, statistiche sull'audio elaborato e sul testo prodotto.
    """
    clean_body = strip_fluent_md_header(strip_fluent_txt_header(fluent_text))
    m = calculate_text_metrics(clean_body)
    dt_block = (
        f"**Data e ora registrazione:** {audio_date_str}  \n"
        if has_audio_dt
        else f"> ⚠️ **Avviso:** Data e ora della registrazione non disponibili.  \n"
    )
    dur_val = audio_duration_str.strip() if (audio_duration_str and audio_duration_str.strip() and "N/D" not in audio_duration_str) else "Non specificata"

    # Statistiche audio elaborato
    audio_stats_parts = [f"Durata: {dur_val}"]
    if original_filename and original_filename.strip():
        audio_stats_parts.append(f"File: `{original_filename.strip()}`")
    if audio_parts and len(audio_parts) > 1:
        audio_stats_parts.append(f"{len(audio_parts)} parti unificate")
    elif audio_parts and len(audio_parts) == 1:
        audio_stats_parts.append("Flusso singolo")

    m_raw = None
    if raw_text and raw_text.strip():
        m_raw = calculate_text_metrics(raw_text)
        if m_raw["words"] > 0:
            audio_stats_parts.append(f"Parlato grezzo rilevato: {format_number_it(m_raw['words'])} parole (~{format_decimal_it(m_raw['estimated_pages'])} pag. A4)")
    elif raw_words and raw_words > 0:
        pg_str = f" (~{format_decimal_it(raw_pages)} pag. A4)" if raw_pages else ""
        audio_stats_parts.append(f"Parlato grezzo rilevato: {format_number_it(raw_words)} parole{pg_str}")

    audio_stats_line = " | ".join(audio_stats_parts)

    # Statistiche testo prodotto
    prod_extra = ""
    effective_raw_words = m_raw["words"] if (m_raw and m_raw["words"] > 0) else (raw_words or 0)
    if effective_raw_words > 0 and m["words"] > 0:
        ratio = (m["words"] / effective_raw_words) * 100.0
        red = 100.0 - ratio
        if red >= 0:
            prod_extra = f" (revisione editoriale e pulizia disfluenze: -{format_decimal_it(red)}%)"
        else:
            prod_extra = f" (espansione esplicativa: +{format_decimal_it(abs(red))}%)"

    prod_stats_line = (
        f"{format_number_it(m['words'])} parole | "
        f"{format_number_it(m['chars'])} caratteri | "
        f"{format_number_it(m['paragraphs'])} paragrafi | "
        f"~{format_decimal_it(m['estimated_pages'])} pag. A4{prod_extra}"
    )

    header_lines = [
        f"# Trascrizione Fluida: {title}\n",
        dt_block.strip() + "  ",
        f"**Data elaborazione:** {proc_dt_str}  ",
        f"**Durata audio:** {dur_val}  ",
    ]
    if original_filename and original_filename.strip():
        header_lines.append(f"**File audio sorgente:** `{original_filename.strip()}`  ")
    header_lines.append(f"**Statistiche audio elaborato:** {audio_stats_line}  ")
    header_lines.append(f"**Statistiche testo prodotto:** {prod_stats_line}  ")

    header = "\n".join(header_lines) + "\n\n---\n\n"
    return header + clean_body + "\n"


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
    audio_duration_str: Optional[str] = None,
    creation_rules: Optional[str] = None,
    operations_log: Optional[List[str]] = None,
    tts_audio_path: Optional[str] = None,
    create_zip: bool = True,
) -> Dict[str, Path]:
    """
    Salva i file generati nelle rispettive cartelle di output:
    - Rielaborato (.md): output/rielaborati/
    - Trascrizione Fluida (.txt): output/trascrizioni/
    - Audio Sintesi Vocale (.mp3): output/audio_tts/
    - Archivio ZIP completo (incluso PDF, MD, MP3 audio, report e log): output/zip/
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

    d_obj, t_obj, audio_dt_str, has_audio_dt = parse_audio_date_time(
        audio_date=audio_date,
        audio_time=audio_time,
        text_hints=[topic, original_filename, prefix] + ([p.get("name") for p in audio_parts] if audio_parts else []),
    )
    proc_dt_str = datetime.datetime.now().strftime("%d/%m/%Y %H:%M:%S")

    # Assicura le cartelle di destinazione pulite
    if final_rielaborato:
        RIELABORATI_DIR.mkdir(parents=True, exist_ok=True)
    if fluent_text:
        TRASCRIZIONI_DIR.mkdir(parents=True, exist_ok=True)
    if create_zip:
        ZIP_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)

    saved_files: Dict[str, Path] = {}

    with tempfile.TemporaryDirectory() as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        zip_files_to_pack: Dict[str, Path] = {}

        # Calcola durata complessiva audio se disponibile
        audio_dur_str = audio_duration_str or ""
        if not audio_dur_str and audio_parts:
            tot_sec = sum(p.get("duration_seconds", 0.0) for p in audio_parts)
            if tot_sec > 0:
                hrs = int(tot_sec // 3600)
                mins = int((tot_sec % 3600) // 60)
                secs = int(tot_sec % 60)
                audio_dur_str = f"{hrs:02d}:{mins:02d}:{secs:02d}" if hrs > 0 else f"{mins:02d}:{secs:02d}"

        # 1. Trascrizione Fluida
        if fluent_text:
            formatted_fluent_txt = format_fluent_txt(
                fluent_text=fluent_text,
                title=topic or prefix,
                audio_date_str=audio_dt_str,
                has_audio_dt=has_audio_dt,
                proc_dt_str=proc_dt_str,
                audio_duration_str=audio_dur_str,
                original_filename=original_filename,
                audio_parts=audio_parts,
                raw_text=raw_text,
            )
            tmp_fluent_txt = tmp_dir / f"{prefix}_fluida.txt"
            tmp_fluent_txt.write_text(formatted_fluent_txt, encoding="utf-8")
            zip_files_to_pack[tmp_fluent_txt.name] = tmp_fluent_txt

            formatted_fluent_md = format_fluent_md(
                fluent_text=fluent_text,
                title=topic or prefix,
                audio_date_str=audio_dt_str,
                has_audio_dt=has_audio_dt,
                proc_dt_str=proc_dt_str,
                audio_duration_str=audio_dur_str,
                original_filename=original_filename,
                audio_parts=audio_parts,
                raw_text=raw_text,
            )
            tmp_fluent_md = tmp_dir / f"{prefix}_fluida.md"
            tmp_fluent_md.write_text(formatted_fluent_md, encoding="utf-8")
            zip_files_to_pack[tmp_fluent_md.name] = tmp_fluent_md

        # 2. Rielaborato (Saggio critico e scomposizione concettuale)
        if final_rielaborato:
            source_text_for_metrics = fluent_text or raw_text or ""
            final_rielaborato = format_header_rielaborato(
                rielaborato_text=final_rielaborato,
                audio_date_str=audio_dt_str,
                has_audio_dt=has_audio_dt,
                proc_dt_str=proc_dt_str,
                source_text=source_text_for_metrics,
                original_filename=original_filename,
                audio_duration_str=audio_dur_str,
            )
            final_rielaborato = append_metrics_if_missing(
                rielaborato_text=final_rielaborato,
                source_text=source_text_for_metrics,
                original_filename=original_filename,
                audio_duration_str=audio_dur_str,
                audio_parts=audio_parts,
                audio_date_str=audio_dt_str,
                has_audio_dt=has_audio_dt,
                proc_dt_str=proc_dt_str,
            )

            tmp_rielab_md = tmp_dir / f"{prefix}_rielaborato.md"
            tmp_rielab_md.write_text(final_rielaborato, encoding="utf-8")
            zip_files_to_pack[tmp_rielab_md.name] = tmp_rielab_md

            # Generazione PDF del rielaborato (destinato SOLO allo ZIP)
            if create_zip and REPORTLAB_AVAILABLE:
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

        # 3. Report Completo Unificato (incluso nello ZIP)
        if create_zip:
            tmp_report = tmp_dir / f"{prefix}_report.md"
            type_info = f"- **Tipologia Registrazione:** {recording_type}\n" if recording_type else ""
            topic_info = f"- **Argomento:** {topic}\n" if topic else ""
            date_info = (
                f"- **Data/Ora registrazione:** {audio_dt_str}\n"
                if has_audio_dt
                else "- **Data/Ora registrazione:** ⚠️ Non disponibile (non specificata nella registrazione)\n"
            )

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

            audio_tts_info = (
                f"- **Audio Trascrizione (TTS):** `{prefix}_audio.mp3`\n"
                if (tts_audio_path and Path(tts_audio_path).is_file())
                else ""
            )

            unified_content = [
                f"# Report Studio Audio: {prefix}",
                f"- **File originale / Lezione:** {original_filename}",
                f"- **Data elaborazione:** {proc_dt_str}",
                type_info,
                topic_info,
                date_info,
                audio_tts_info,
                parts_section,
                rules_section,
                "---\n",
                "## Indice dei Contenuti",
                "1. [Rielaborato](#1-rielaborato)",
                "2. [Trascrizione Fluida](#2-trascrizione-fluida)",
                "3. [Audio Trascrizione TTS](#3-audio-trascrizione-tts)\n",
                "---\n",
                "## 1. Rielaborato",
                final_rielaborato or "_Non ancora generato._",
                "\n---\n",
                "## 2. Trascrizione Fluida",
                fluent_text or "_Non ancora generata._",
                "\n---\n",
                "## 3. Audio Trascrizione TTS",
                (
                    f"File audio parlato generato con sintesi vocale neurale: `{prefix}_audio.mp3`.\n"
                    f"Il file è archiviato nella cartella `{AUDIO_TTS_DIR.name}/` e incluso in questo archivio ZIP."
                ) if (tts_audio_path and Path(tts_audio_path).is_file()) else "_Non generato per questa sessione._",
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

        # 4c. Audio Sintetizzato TTS (.mp3) in output/audio_tts/
        if tts_audio_path and Path(tts_audio_path).is_file():
            dest_tts_mp3 = AUDIO_TTS_DIR / f"{prefix}_audio.mp3"
            shutil.copy2(str(tts_audio_path), str(dest_tts_mp3))
            saved_files["audio_tts"] = dest_tts_mp3
            zip_files_to_pack[dest_tts_mp3.name] = dest_tts_mp3

        # 4d. Registro log.txt
        log_content = build_session_log_text(
            prefix=prefix,
            original_filename=original_filename,
            topic=topic,
            recording_type=recording_type,
            audio_date=d_obj or audio_date,
            audio_time=t_obj or audio_time,
            audio_parts=audio_parts,
            audio_duration_str=audio_dur_str,
            raw_text=raw_text,
            fluent_text=fluent_text,
            rielaborato_text=final_rielaborato,
            creation_rules=creation_rules,
            operations_log=operations_log,
            saved_files=saved_files,
        )

        if create_zip:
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

        # 5. Creazione archivio ZIP in output/zip/ (opzionale)
        if create_zip:
            zip_name = f"{prefix}.zip"
            zip_path = ZIP_DIR / zip_name
            with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
                for arcname, f_path in zip_files_to_pack.items():
                    if f_path and Path(f_path).is_file():
                        zf.write(f_path, arcname=arcname)
            saved_files["zip"] = zip_path

    return saved_files


def update_existing_processed_documents() -> List[Dict]:
    """
    Applica retroattivamente l'intestazione completa:
    - Durata audio e statistiche del testo trascritto per la Trascrizione Fluida (.txt e .md)
    - Statistiche su file sorgente e quanto prodotto per il Rielaborato (.md e .pdf)
    a tutti i documenti già elaborati presenti in output/:
    - output/rielaborati/*_rielaborato.md
    - output/trascrizioni/*_fluida.txt
    - output/zip/*.zip (aggiorna .md, rigenera .pdf, aggiorna .txt, .md e _report.md)
    """
    updated_items = []

    md_files = sorted(RIELABORATI_DIR.glob("*_rielaborato.md"))
    for md_file in md_files:
        prefix = md_file.stem.replace("_rielaborato", "")
        log_file = LOGS_DIR / f"{prefix}_log.txt"
        log_text = log_file.read_text(encoding="utf-8") if log_file.is_file() else ""

        exec_match = re.search(r'Data/Ora esecuzione:\s*(.+)', log_text)
        if exec_match:
            proc_dt_str = exec_match.group(1).strip()
        else:
            mod_dt = datetime.datetime.fromtimestamp(md_file.stat().st_mtime)
            proc_dt_str = mod_dt.strftime("%d/%m/%Y %H:%M:%S")

        reg_match = re.search(r'Data/Ora registrazione:\s*(.+)', log_text)
        reg_val = reg_match.group(1).strip() if reg_match else ""
        if "Non specificata" in reg_val:
            reg_val = ""

        ref_match = re.search(r'File audio di riferimento:\s*(.+)', log_text)
        ref_val = ref_match.group(1).strip() if ref_match else ""

        dur_match = re.search(r'Durata totale audio:\s*(.+)', log_text)
        dur_val = dur_match.group(1).strip() if dur_match else ""
        if "N/D" in dur_val or "Non specificata" in dur_val:
            dur_val = ""

        hints = [reg_val, prefix, ref_val]
        d_obj, t_obj, audio_dt_str, has_audio_dt = parse_audio_date_time(text_hints=hints)

        # 1. Recupera Trascrizione Fluida come testo sorgente se presente
        txt_file = TRASCRIZIONI_DIR / f"{prefix}_fluida.txt"
        clean_fluent_body = ""
        if txt_file.is_file():
            old_fluent_text = txt_file.read_text(encoding="utf-8")
            clean_fluent_body = strip_fluent_md_header(strip_fluent_txt_header(old_fluent_text))

        # Se durata audio non era in log, prova a cercarla nella sezione 4 del rielaborato esistente
        old_rielab_text = md_file.read_text(encoding="utf-8")
        if not dur_val and "Durata registrazione:" in old_rielab_text:
            m_d = re.search(r'Durata registrazione:\*\*?\s*([^\n]+)', old_rielab_text)
            if m_d and "N/D" not in m_d.group(1):
                dur_val = m_d.group(1).strip()

        # Se ancora non trovata, cerca se il file audio originale esiste in AUDIO_PROCESSED_DIR o AUDIO_INPUT_DIR
        if not dur_val:
            candidate_stems = [prefix, prefix.split("_")[0], ref_val]
            found_audio = None
            for stem in candidate_stems:
                if not stem:
                    continue
                clean_s = Path(stem).stem
                for folder in [AUDIO_PROCESSED_DIR, AUDIO_INPUT_DIR]:
                    matches = list(folder.glob(f"{clean_s}.*")) or list(folder.glob(f"*{clean_s}*"))
                    for m_f in matches:
                        if m_f.is_file() and m_f.suffix.lower() in [".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"]:
                            found_audio = m_f
                            break
                    if found_audio:
                        break
                if found_audio:
                    break

            if found_audio:
                from audio_utils import get_media_duration, format_seconds
                s_dur = get_media_duration(str(found_audio))
                if s_dur > 0:
                    dur_val = format_seconds(s_dur)
                    if not ref_val:
                        ref_val = found_audio.name

        # Estrai eventuali metriche audio grezzo e composizione parti dal log storico
        raw_w_match = re.search(r'Trascrizione Grezza:\s*([\d.]+)\s*parole', log_text)
        raw_words_val = int(raw_w_match.group(1).replace(".", "")) if raw_w_match else None
        raw_pg_match = re.search(r'Trascrizione Grezza:[^\n]*?~([\d,.]+)\s*pag', log_text)
        raw_pages_val = float(raw_pg_match.group(1).replace(",", ".")) if raw_pg_match else None
        parts_match = re.search(r'Flussi audio unificati \((\d+) parti', log_text)
        parts_val = [{"part": i + 1} for i in range(int(parts_match.group(1)))] if parts_match else None

        # 2. Aggiorna Rielaborato .md (Intestazione e Scheda Metrica completa e calcolata)
        new_rielab_text = format_header_rielaborato(
            rielaborato_text=old_rielab_text,
            audio_date_str=audio_dt_str,
            has_audio_dt=has_audio_dt,
            proc_dt_str=proc_dt_str,
            source_text=clean_fluent_body,
            original_filename=ref_val,
            audio_duration_str=dur_val,
        )

        new_rielab_text = append_metrics_if_missing(
            rielaborato_text=new_rielab_text,
            source_text=clean_fluent_body,
            original_filename=ref_val,
            audio_duration_str=dur_val,
            audio_parts=parts_val,
            audio_date_str=audio_dt_str,
            has_audio_dt=has_audio_dt,
            proc_dt_str=proc_dt_str,
        )
        # Pulisci eventuale doppio meno refuso: **--5,4%**
        new_rielab_text = new_rielab_text.replace("**--", "**-")

        md_file.write_text(new_rielab_text, encoding="utf-8")

        # 3. Aggiorna Trascrizione Fluida .txt
        if clean_fluent_body:
            new_fluent_text = format_fluent_txt(
                fluent_text=clean_fluent_body,
                title=prefix,
                audio_date_str=audio_dt_str,
                has_audio_dt=has_audio_dt,
                proc_dt_str=proc_dt_str,
                audio_duration_str=dur_val,
                original_filename=ref_val,
                audio_parts=parts_val,
                raw_words=raw_words_val,
                raw_pages=raw_pages_val,
            )
            txt_file.write_text(new_fluent_text, encoding="utf-8")

        # 4. Aggiorna archivio ZIP se presente
        zip_path = ZIP_DIR / f"{prefix}.zip"
        if zip_path.is_file():
            with tempfile.TemporaryDirectory() as tmp_zdir_str:
                tmp_zdir = Path(tmp_zdir_str)
                with zipfile.ZipFile(zip_path, "r") as z_in:
                    z_in.extractall(tmp_zdir)

                # Aggiorna rielaborato.md
                z_rielab_md = tmp_zdir / f"{prefix}_rielaborato.md"
                z_rielab_md.write_text(new_rielab_text, encoding="utf-8")

                # Rigenera rielaborato.pdf con ReportLab
                if REPORTLAB_AVAILABLE:
                    try:
                        z_rielab_pdf = tmp_zdir / f"{prefix}_rielaborato.pdf"
                        convert_rielaborato_markdown_to_pdf(
                            markdown_text=new_rielab_text,
                            output_pdf_path=str(z_rielab_pdf),
                            title=f"Rielaborato: {prefix}"
                        )
                    except Exception as e:
                        print(f"[Warning] Impossibile aggiornare PDF in {zip_path.name}: {e}")

                # Aggiorna fluida.txt e fluida.md
                if clean_fluent_body:
                    z_fluent_txt = tmp_zdir / f"{prefix}_fluida.txt"
                    z_fluent_txt.write_text(
                        format_fluent_txt(
                            clean_fluent_body,
                            prefix,
                            audio_dt_str,
                            has_audio_dt,
                            proc_dt_str,
                            audio_duration_str=dur_val,
                            original_filename=ref_val,
                            audio_parts=parts_val,
                            raw_words=raw_words_val,
                            raw_pages=raw_pages_val,
                        ),
                        encoding="utf-8"
                    )
                    z_fluent_md = tmp_zdir / f"{prefix}_fluida.md"
                    z_fluent_md.write_text(
                        format_fluent_md(
                            clean_fluent_body,
                            prefix,
                            audio_dt_str,
                            has_audio_dt,
                            proc_dt_str,
                            audio_duration_str=dur_val,
                            original_filename=ref_val,
                            audio_parts=parts_val,
                            raw_words=raw_words_val,
                            raw_pages=raw_pages_val,
                        ),
                        encoding="utf-8"
                    )

                # Aggiorna report.md se presente
                z_rep = tmp_zdir / f"{prefix}_report.md"
                if z_rep.is_file():
                    rep_txt = z_rep.read_text(encoding="utf-8")
                    if has_audio_dt:
                        rep_txt = re.sub(
                            r'-\s*\*\*Data/Ora (?:Audio|registrazione):\*\*.*',
                            f'- **Data/Ora registrazione:** {audio_dt_str}',
                            rep_txt
                        )
                    else:
                        rep_txt = re.sub(
                            r'-\s*\*\*Data/Ora (?:Audio|registrazione):\*\*.*',
                            '- **Data/Ora registrazione:** ⚠️ Non disponibile (non specificata nella registrazione)',
                            rep_txt
                        )
                    if dur_val and "- **Durata totale audio:**" not in rep_txt:
                        rep_txt = re.sub(
                            r'(-\s*\*\*File originale / Lezione:\*\*.*)',
                            r'\1' + f"\n- **Durata totale audio:** {dur_val}",
                            rep_txt
                        )
                    if "- **Data elaborazione:**" not in rep_txt:
                        rep_txt = re.sub(
                            r'(-\s*\*\*Data generazione:\*\*.*)',
                            r'\1' + f"\n- **Data elaborazione:** {proc_dt_str}",
                            rep_txt
                        )
                    # Aggiorna anche la sezione ## 1. Rielaborato dentro report.md
                    if "## 1. Rielaborato" in rep_txt and "## 2. Trascrizione Fluida" in rep_txt:
                        before_r = rep_txt.split("## 1. Rielaborato")[0]
                        after_r = rep_txt.split("## 2. Trascrizione Fluida")[1]
                        rep_txt = f"{before_r}## 1. Rielaborato\n\n{new_rielab_text}\n\n---\n\n## 2. Trascrizione Fluida{after_r}"
                    z_rep.write_text(rep_txt, encoding="utf-8")

                # Ricomprimi l'archivio ZIP
                with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as z_out:
                    for f_item in sorted(tmp_zdir.rglob("*")):
                        if f_item.is_file() and f_item.suffix.lower() != ".zip":
                            z_out.write(f_item, arcname=f_item.relative_to(tmp_zdir).as_posix())

        updated_items.append({
            "prefix": prefix,
            "has_audio_dt": has_audio_dt,
            "audio_dt_str": audio_dt_str,
            "proc_dt_str": proc_dt_str,
            "audio_duration_str": dur_val,
        })

    return updated_items
