"""Write the 12-page VAT guide used by the `document_question` eval task.

    python scripts/make_eval_pdf.py
"""

from __future__ import annotations

import random
from pathlib import Path

import fitz

OUT = Path(__file__).resolve().parents[1] / "nova/code/eval/tasks/document_question/repo/docs/vat-guide.pdf"
TOPICS = ["Scope", "Registration", "Invoices", "Credit notes", "Exemptions", "Reduced rates", "Standard rate",
          "Imports", "Exports", "Records", "Returns", "Penalties"]
WORDS = ("goods services supplier customer invoice period return record value tax amount business registered "
         "threshold payment refund evidence quarter accounting scheme digital margin agent warehouse").split()


def main() -> None:
    rng = random.Random(7)  # the same bytes every time
    doc = fitz.open()
    for number, topic in enumerate(TOPICS, start=1):
        sentences = [" ".join(rng.choice(WORDS) for _ in range(12)).capitalize() + "." for _ in range(50)]
        if topic == "Standard rate":
            sentences.insert(3, "The standard VAT rate is 20%.")
        page = doc.new_page()
        page.insert_textbox(fitz.Rect(54, 54, 560, 800), f"{number} {topic}\n" + " ".join(sentences), fontsize=8)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(doc.tobytes(garbage=3, deflate=True, no_new_id=True))
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
