import os
import re
import tempfile
from pathlib import Path
from typing import Optional, Tuple, List, Callable
import gdown


def extract_gdrive_file_id(url: str) -> Optional[str]:
    """Estrae l'ID univoco del file da qualsiasi formato di link di condivisione di Google Drive."""
    url = url.strip()
    match = re.search(r'/file/d/([a-zA-Z0-9_-]+)', url)
    if match:
        return match.group(1)
    match = re.search(r'[?&]id=([a-zA-Z0-9_-]+)', url)
    if match:
        return match.group(1)
    if re.fullmatch(r'[a-zA-Z0-9_-]{20,}', url):
        return url
    return None


def download_file_from_google_drive(
    drive_url_or_id: str,
    target_dir: Optional[Path] = None,
) -> Tuple[str, str]:
    """
    Scarica un file multimediale da Google Drive tramite link di condivisione o ID.
    Ritorna:
        (file_path_locale, nome_file)
    """
    file_id = extract_gdrive_file_id(drive_url_or_id)
    if not file_id:
        raise ValueError(
            "Link di Google Drive non valido. "
            "Incolla un link del tipo 'https://drive.google.com/file/d/.../view?usp=sharing' oppure l'ID del file."
        )

    if target_dir is None:
        target_dir = Path(tempfile.gettempdir()) / "trascrizioni_gdrive"
    target_dir.mkdir(parents=True, exist_ok=True)

    download_url = f"https://drive.google.com/uc?id={file_id}"
    dest_prefix = str(target_dir) + os.sep

    try:
        output_path = gdown.download(
            id=file_id,
            output=dest_prefix,
            quiet=False,
        )
    except Exception as e:
        raise RuntimeError(
            f"Errore durante il download da Google Drive: {e}. "
            "Assicurati che il file sia impostato con accesso 'Chiunque abbia il link può visualizzare'."
        )

    if not output_path or not Path(output_path).is_file():
        raise RuntimeError(
            "Impossibile accedere al file su Google Drive. "
            "Verifica che il link sia corretto e che i permessi siano impostati su 'Chiunque abbia il link'."
        )

    out_file = Path(output_path)
    return str(out_file), out_file.name


def download_multiple_files_from_google_drive(
    drive_urls: list,
    target_dir: Optional[Path] = None,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
) -> list:
    """
    Scarica una lista di file da Google Drive in sequenza.
    Ritorna una lista di tuple (file_path_locale, nome_file).
    """
    results = []
    total = len(drive_urls)
    for idx, url in enumerate(drive_urls, start=1):
        if not url or not url.strip():
            continue
        cleaned_url = url.strip()
        if progress_callback:
            progress_callback(idx, total, f"Download file {idx}/{total} da Google Drive...")
        f_path, f_name = download_file_from_google_drive(cleaned_url, target_dir=target_dir)
        results.append((f_path, f_name))
    return results

