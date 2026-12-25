# Prompt and plan: reading drawings (split between both systems)

Decision first. Reading drawings never prices anything by itself: it proposes requirements, a person confirms them,
and only confirmed ones reach `backend/app/services/requirements.py`. Do the logic and schema on the main system,
and the installs and accuracy testing on the other system, because the other system can install libraries.

## What can be extracted, and how
| Content | Vector PDF / DXF | Scanned PDF or image |
|---|---|---|
| Title block, material, notes ("anodise black", "break all edges") | text extraction | OCR or a vision model |
| General tolerance block (ISO 2768, +/-0.1) | text extraction | OCR or a vision model |
| Dimensions with tolerances (Ø8 H7, 12 +/-0.02) | text positions near arrows | vision model |
| Threads (M6x1 - 6H, depth) | text | OCR or a vision model |
| Surface finish symbols (Ra 1.6) | text, symbol shapes | vision model |
| GD&T frames (position, flatness) | text in boxes | vision model |
| Which feature a callout points to | needs leader-line geometry | vision model |

The last row is the hard one. A callout that cannot be tied to a hole or face on the 3D model must be shown to the
person as "unmatched", never guessed.

## Output contract (what the extractor must return)
A list of requirement objects exactly as documented at the top of `backend/app/services/requirements.py`, each with
`confirmed: false`, `source: "drawing"`, `confidence` (0 to 1), and `evidence` (page number, a bounding box, and the
text read). Anything the extractor is unsure of gets `confidence` below 0.5 and is shown last.

## Work on the other system (installs and measurement)
1. Libraries, in a venv: `pdfplumber` or `pymupdf` (vector PDF text and positions), `ezdxf` (DXF), `pytesseract` with the
   Tesseract binary, or `paddleocr` (OCR). Report licences: PyMuPDF is AGPL, which matters for a hosted product; prefer
   `pdfplumber` (MIT) unless there is a reason.
2. Collect 30 to 50 real drawings (strip customer names or use ones you may share), with a spreadsheet of the correct
   answer for each: material, general tolerance, every toleranced dimension, threads, Ra, finish notes.
3. Build `backend/app/services/drawing_extract.py` returning the contract above. Score it: per field type, precision,
   recall, and how often a wrong value had high confidence. Save the scores in `docs/DRAWING_EXTRACTION_RESULTS.md`.
4. If a vision model is used (for example the Claude API with image input), put the API key in the environment, never in
   the repo, record cost per drawing, and ask the owner before any customer drawing is sent to an outside service.

## Work on the main system
- A review screen listing proposed requirements with the evidence, accept/edit/reject per row, then writing
  `feature_requirements` with `confirmed: true`.
- Upload handling for PDF/DXF/PNG with the same size and type gates as STEP uploads.
- A rule that an unmatched callout cannot be confirmed until it is tied to a feature or the person types the size.

## Honest limits
Accuracy is unknown until step 3 is scored. Hand-drawn or low-resolution scans will be poor. Tolerances in title-block
tables and general-tolerance classes need a lookup table (ISO 2768 fine/medium/coarse by size range) that must be
typed from the standard and checked.
