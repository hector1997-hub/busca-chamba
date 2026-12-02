"""Lee la hoja de vida desde PDF, DOCX, TXT o MD y devuelve texto plano."""
import re
from pathlib import Path


def read_cv(path) -> str:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"No encuentro la hoja de vida: {path}")
    ext = path.suffix.lower()

    if ext == ".pdf":
        from pypdf import PdfReader
        text = "\n".join((page.extract_text() or "") for page in PdfReader(str(path)).pages)
        if len(text.strip()) < 100:
            raise ValueError("El PDF casi no tiene texto (¿es una imagen escaneada?). "
                             "Exporta la hoja de vida como PDF con texto o usa el .docx.")
    elif ext == ".docx":
        import docx
        d = docx.Document(str(path))
        lines = [p.text for p in d.paragraphs]
        for table in d.tables:  # muchas plantillas de CV usan tablas
            for row in table.rows:
                lines.append(" | ".join(c.text.strip() for c in row.cells if c.text.strip()))
        text = "\n".join(lines)
    elif ext in (".txt", ".md"):
        text = path.read_text(encoding="utf-8", errors="ignore")
    else:
        raise ValueError(f"Formato no soportado: {ext} (usa .pdf, .docx, .txt o .md)")

    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
