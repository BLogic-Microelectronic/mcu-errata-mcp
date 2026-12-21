"""Temporary: print what the weekly checks read from a few documents."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import source_tables as st  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent / "ti"))
import ti_freshness  # noqa: E402

m = st.sources.load_manifest(Path("sources"))
docs = {d["document_id"]: d for v in m.values() for d in v}
pdf_dir = Path(".cache/source-pdfs")
for doc_id in "ES0005 ES0189 ES0360".split():
    text = st.pdf_to_text(st.cached_pdf(docs[doc_id], pdf_dir, True))
    print(f"===== {doc_id} first lines")
    print("\n".join(l for l in text.splitlines()[:60] if l.strip()))
    print("----- lines with Rev")
    print("\n".join(l for l in text.splitlines() if re.search(r"\bRev\b", l))[:3000])
for doc_id, ids in [("SLAZ134", "ADC1 TB1 TB2"), ("SLAZ137", "TB1 TB2"), ("SLAZ279", "CPU4 PMM1 SYS1 UCS1 TB2"), ("SLAZ204", "TB2")]:
    text = st.pdf_to_text(st.cached_pdf(docs[doc_id], pdf_dir, True))
    rows = ti_freshness.ti_table.matrix(text)
    print(f"===== {doc_id} rows {sorted(rows.rows)} problems {rows.problems}")
    for i in ids.split():
        for n, l in enumerate(text.splitlines()):
            if re.match(rf"^\s*{i}\b", l):
                print(f"{n}: {l!r}")
