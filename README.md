# Ridgeline Quote Desk

Turns incoming RFQs (email text, PDF, Excel, photos) into structured, validated line items matched to Ridgeline part numbers, so a quote specialist reviews a draft instead of re-typing it. Every draft is reviewed by a person; nothing is sent to a customer, and no prices are produced.

## Repository

https://github.com/tmartin914/ridgeline-quote-desk

## How to Run

Requires Python 3.9+.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

.venv/bin/python run_pipeline.py            # every file in rfqs/ -> outputs/<rfq>.json
.venv/bin/python run_pipeline.py rfqs/rfq_01_email.txt   # one RFQ
.venv/bin/python evaluate.py                # compare outputs/ with answer_key/ -> evaluation/results.json
.venv/bin/python -m pytest -q               # 70 tests
python check_submission.py                  # format checks + submission zip
```

No API keys are needed: the pipeline is rules only (see `.env.example`).

## Approach

The pipeline has four stages. Each source format has its own reader, and every reader produces the same `ParsedLine`, so matching and review never depend on the file format.

1. **Read** (`quote_desk/sources/`)
   - **Email** (`email.py`): reads headers, splits forwarded chains (`---------- Forwarded/Original message ----------`) newest first, cuts sign-offs ("Thanks,", "sent from my phone"). Item lines are the bulleted lines, or the block after a line ending in a colon.
   - **PDF** (`pdf.py`, pdfplumber) and **Excel** (`xlsx.py`, openpyxl) feed one table reader (`table.py`). It finds the header row by column *names* (part, description, qty, UOM, notes) wherever it sits, so reordered or extra columns don't break it. An "Item #" column is read as part numbers or line numbers depending on its values. Rows with neither a part number nor a quantity (delivery notes) go to `non_item_rows`.
   - **Everything else** (photos, CSV, `.xls`, Word, scanned PDFs, unreadable files) becomes a one-line `stub` draft with the reason in `note`, so no RFQ is silently dropped.
2. **Parse each line** (`lines.py`): quantity and unit from the forms customers actually use (`20 ea …`, `… x 3`, `qty 24`, `- 300`, `, 2 boxes`), without reading sizes like `1/2-13 x 2"` or `18x7-8` as quantities. Vague amounts ("a few boxes") give `quantity: null` and a flag.
3. **Resolve context** before matching:
   - "same as above but 1/2"" / "same spec as line 2" is rewritten as the referenced line with the size swapped (`pipeline.resolve_line_references`).
   - Changes in later replies of a thread ("make the motor 5HP not 3", "bump the gaskets to 40", "grease is fine as is") are applied to the original list (`amendments.py`). Changed lines keep their original `as_written`, get `amended_in_thread`, and always go to review.
   - "Same … as last order" is never guessed: flagged `needs_human_review`, with the plausible products listed in the note.
4. **Match** (`matching.py`), in this order:
   1. A Ridgeline part number written on the line (`ridgeline_part_number`, 0.99).
   2. The competitor cross-reference sheet (`cross_reference`, 0.97). Discontinued targets are replaced by `replaced_by` (`discontinued_replaced`). Duplicate rows (`NF-610338`), "close sub", "pkg qty differs" and unverified rows lower confidence and add flags. The result is checked against the customer's own description: agreement clears an unverified-row flag, a disagreement is flagged.
   3. Description match (`description`). Specs are pulled from both the RFQ text and the catalog descriptions with the same extractor: bearing size and seal (2RS/ZZ, "sealed"/"shielded"), V-belt section, screw diameter/pitch/length/grade, O-ring dash size, glove type and size, motor HP, gasket and valve size and material, filter micron and media, JIC fitting size and shape, food-grade grease. A product whose spec disagrees is excluded. The score is 0.7 × spec agreement + 0.3 × IDF-weighted word overlap. A near tie is `ambiguous_match` unless exactly one tied product is sold in the customer's unit. A best score under 0.35 is `not_carried`.

**Review policy.** A line has `needs_review: true` when it has any flag, no part number, no quantity, or confidence below **0.8**. Units default to the product's selling unit. Loose counts convert to boxes when the pack size divides evenly (300 bolts → 3 BX of 100, flagged `unit_conversion`). Container units convert when the product is sold as that container (PAIL → EA).

**Key decisions**
- **Rules, no LLM.** The brief requires that nothing is invented and data stays in the US. Deterministic rules are auditable, cost nothing per RFQ, and every decision is explained in `note`. The RPA bot failed on format changes because it relied on fixed positions. This pipeline relies on column names and line-level patterns, and anything it can't parse is flagged rather than dropped.
- **Flag, don't guess.** Ambiguity becomes a flag plus a note naming the candidates, so the specialist decides in seconds.
- **`as_written` follows the answer keys**: the part number for the PDF, part number plus description for the spreadsheet (a per-source setting in `table.py`).
- Validated output: `schema.py` (pydantic) enforces types, units, `RL######` part numbers, confidence in [0, 1] and allowed `match_method` values before anything is written.

## Evaluation

`evaluate.py` pairs output lines with answer-key lines by line number and writes `evaluation/results.json`:

| Metric | Value | Definition |
|---|---|---|
| `extraction_accuracy` | 1.0 | answer-key lines whose quantity **and** unit we reproduced (19 lines, 3 RFQs) |
| `match_precision` | 1.0 | of lines where we proposed a part number, share that is correct |
| `match_recall` | 1.0 | of lines with an expected part number, share we found |
| `match_method_accuracy` | 1.0 | `match_method` equals the key's |
| `flagged_lines_sent_to_review` | 1.0 | key lines with flags that we sent to review |
| `clean_lines_passed_without_review` | 1.0 | key lines without flags that we did **not** send to review |
| `threshold` | 0.8 | confidence below which a line goes to review |

Honest limits:
- The answer key is small (19 lines) and the rules were developed while looking at it, so these numbers measure fit, not generalization.
- `rfq_05` and `rfq_06` have no key. Their drafts were reviewed by hand and pinned with tests (`tests/test_amendments.py`, `tests/test_rfq_06_messy.py`).
- The real test is a held-out sample of production RFQs: measure the review rate, how often specialists override a line, and the time per RFQ.

Unit tests (`tests/`) cover every quantity pattern, the email and table readers, spec extraction, cross-reference edge cases (duplicates, discontinued parts, unverified rows, description conflicts), line references, thread changes and stubs.

## Production

```mermaid
flowchart LR
    A[Quote inbox<br/>email + attachments] --> B[Intake service<br/>store raw RFQ, US region]
    B --> C{Format router}
    C -->|text / PDF / XLSX| D[Readers]
    C -->|photo / scan| E[OCR or vision model<br/>US-hosted]
    E --> D
    C -->|unknown| S[Stub: needs manual entry]
    D --> F[Line parser + context<br/>references, thread changes]
    F --> G[Matcher<br/>RL number, cross-ref, description]
    G --> H[(Catalog + cross-reference<br/>synced nightly)]
    G --> I[Draft quote<br/>confidence + flags]
    S --> I
    I --> J[Specialist review UI<br/>flagged lines first]
    J --> K[Pricing + stock<br/>existing systems]
    K --> L[Specialist approves<br/>and sends]
    J -->|corrections| M[Feedback store]
    M -->|new cross-refs, synonyms,<br/>threshold tuning| H
```

- **Human in the loop:** drafts land in a review queue sorted by flagged lines. Approval and sending stay manual. Prices and stock come only from the existing pricing and inventory systems, after matching.
- **Data residency:** everything runs in a US region; raw RFQs and drafts are stored there. The current pipeline makes no external calls. If OCR or an LLM fallback is added, use a US-region endpoint with no data retention.
- **Learning from corrections:** when a specialist fixes a match, the competitor number → Ridgeline number pair is proposed for the cross-reference sheet, with a `last_verified` date. This turns the half-maintained sheet into one that improves with use. Recurring wording becomes new synonyms or spec rules.
- **Monitoring:** per-RFQ review rate, override rate per match method, unparsed or stub rate per source format, and time to quote. A rise in stubs or unparsed lines for one sender is the early warning that broke the RPA bot.
- **Next steps:** OCR or a vision model for photos and scans (`rfq_04`); a CSV reader that reuses the table reader; an optional LLM fallback only for low-confidence lines and thread changes, with its output still flagged for review; a regression suite of real RFQs added as specialists approve drafts.
- **Scale:** about 400 RFQs a week is a few per minute at peak. A single worker processes an RFQ in well under a second, so the cost is dominated by review time, which is the number to drive down.
