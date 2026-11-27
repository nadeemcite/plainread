"""Optional PDF output via pandoc or weasyprint, if present. Never a core dependency."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def write_pdf(html_path: Path, epub_path: Path | None, pdf_path: Path) -> tuple[Path | None, str]:
    """Returns (path or None, message)."""
    try:
        import weasyprint  # type: ignore

        weasyprint.HTML(filename=str(html_path)).write_pdf(str(pdf_path))
        return pdf_path, "PDF written with weasyprint."
    except ImportError:
        pass
    except Exception as e:  # weasyprint present but failed
        return None, f"weasyprint failed: {e}"
    pandoc = shutil.which("pandoc")
    if pandoc:
        src = epub_path if epub_path and epub_path.exists() else html_path
        try:
            subprocess.run(
                [pandoc, str(src), "-o", str(pdf_path)],
                check=True,
                capture_output=True,
                timeout=600,
            )
            return pdf_path, "PDF written with pandoc."
        except (subprocess.SubprocessError, OSError) as e:
            return (
                None,
                f"pandoc could not make a PDF ({type(e).__name__}). EPUB and Markdown are written.",
            )
    return None, (
        "PDF output skipped: install weasyprint (pip install weasyprint) or pandoc with a PDF "
        "engine. EPUB is the better format for reading on small screens anyway."
    )
