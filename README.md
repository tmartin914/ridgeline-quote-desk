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
.venv/bin/python -m pytest -q               # 73 tests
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
   2. The competitor cross-reference sheet (`cross_reference`, 0.97). Discontinued targets are replaced by `replaced_by` (`discontinued_replaced`). Duplicate rows (`NF-610338`), "close sub", "pkg qty differs" and unverified rows lower confidence and add flags; rows last verified more than 3 years ago lose a little confidence. The result is checked against the customer's own description: agreement clears an unverified-row flag, a disagreement is flagged.
   3. Description match (`description`). Specs are pulled from both the RFQ text and the catalog descriptions with the same extractor: bearing size and seal (2RS/ZZ, "sealed"/"shielded"), V-belt section, screw diameter/pitch/length/grade, O-ring dash size, glove type and size, motor HP, gasket and valve size and material, filter micron and media, JIC fitting size and shape, food-grade grease. A product whose spec disagrees is excluded. The score is 0.7 × spec agreement + 0.3 × IDF-weighted word overlap. A near tie is `ambiguous_match` unless exactly one tied product is sold in the customer's unit. A best score under 0.35 is `not_carried`. A match on words alone (no specs to confirm it) is capped at 0.7, so it always goes to review: nothing would contradict "hydraulic oil AW68" matching the only AW46 we carry. Discontinued products are never proposed from a description.

**Review policy.** A line has `needs_review: true` when it has any flag, no part number, no quantity, or confidence below **0.8**. Units default to the product's selling unit. Loose counts convert to boxes when the pack size divides evenly (300 bolts → 3 BX of 100, flagged `unit_conversion`). Container units convert when the product is sold as that container (PAIL → EA).

**Key decisions**
- **Rules, no LLM.** The brief requires that nothing is invented and data stays in the US. Deterministic rules are auditable, cost nothing per RFQ, and every decision is explained in `note`. The RPA bot failed on format changes because it relied on fixed positions. This pipeline relies on column names and line-level patterns, and anything it can't parse is flagged rather than dropped.
- **Flag, don't guess.** Ambiguity becomes a flag plus a note naming the candidates, so the specialist decides in seconds.
- **`as_written` follows the answer keys**: the part number for the PDF, part number plus description for the spreadsheet (a per-source setting in `table.py`).
- Validated output: `schema.py` (pydantic) enforces types, units, `RL######` part numbers, confidence in [0, 1] and allowed `match_method` values before anything is written.

## Evaluation

`.venv/bin/python evaluate.py` scores `outputs/` against the three answer keys only (19 lines), prints the metrics and writes `evaluation/results.json`. Lines are paired by line number.

### Metrics and why these

| Metric | Value | Why it matters |
|---|---|---|
| `extraction_accuracy` | 1.00 | Quantity **and** unit both right. A wrong quantity is as costly as a wrong part, so they are scored together. |
| `match_precision` | 1.00 | Of the part numbers we proposed, the share that is right. A wrong proposal that looks confident is the expensive error: the specialist may approve it. |
| `match_recall` | 1.00 | Of the lines that have a correct part, the share we found. Misses only cost typing time, because they arrive flagged. |
| `flagged_lines_sent_to_review` | 1.00 | Every line the key flags (previous order, discontinued, not carried) reached a human. |
| `clean_lines_passed_without_review` | 1.00 | Lines that needed no human weren't sent to one; this is the time saved. |
| `match_method_accuracy`, `as_written_exact` | 1.00 | Agreement with the key's field values. |

Precision matters more than recall here. A person approves every quote, so the failure that matters is a confident, wrong line that a busy specialist passes. A miss just costs the typing the pipeline was meant to save. That's why the pipeline flags instead of guessing, and why the threshold is judged by **wrong lines that skip review**.

### Stress test: description only

All 19 lines are right, so a sweep over the real outputs can't tell thresholds apart. `evaluate.py` therefore also re-runs the 16 key lines that have a correct part **with part numbers removed**, forcing every line through the description fallback. That is the path the pipeline will depend on whenever the half-maintained cross-reference sheet lacks a competitor number.

Result: top-1 accuracy is 15/16. The one wrong line (pleated air filter `20x20x2 MERV 8`) and the one weak line (`AW46 hyd oil 5 gal`, 0.51) both come out flagged at about 0.5. Every other line scores 0.89–0.95. The test also exposed a real bug, now fixed: discontinued products were candidates in the description match. I deliberately did **not** add air-filter or oil spec rules to fix those two lines. That would tune the rules to the key and make this test uninformative.

### Choosing the review threshold: 0.8

A line skips review only if it has a part number, a quantity, **no flags**, and confidence ≥ threshold. Flags handle the known risk cases (discontinued, ambiguous, previous order, unit conversion, thread change) at any confidence. The threshold decides the remaining, unflagged lines. Lines skipping review, by threshold:

| Threshold | Real outputs (19): auto / wrong | Description only (16): auto / wrong |
|---|---|---|
| 0.50 – 0.85 | 16 / 0 | 14 / 0 |
| 0.90 | 16 / 0 | 13 / 0 |
| 0.95 | 12 / 0 | 13 / 0 |

- **Confidence separates well.** Correct, unflagged lines sit at 0.89–0.99. Errors and doubtful lines sit at ≤ 0.51, and they are flagged as well. Any threshold in that gap catches every error in this data.
- **Higher thresholds only add review work.** At 0.9 the correct glove match (0.89) goes to review. At 0.95, four correct cross-reference matches last verified more than 3 years ago (0.92) go to review, raising the review rate from 16% to 37% while catching nothing.
- **0.8 sits below every clean confident match**, with headroom for real-world wording.
- **It stays above the pipeline's own inferences.** The unit tie-break ("a few boxes" → disposable gloves) is set to 0.75, word-only matches are capped at 0.7, and description matches with only partial spec agreement land around 0.6–0.8, so all of them go to review.
- **0.8 is a starting point, not a final answer.** With 19 labeled lines the right cutoff is somewhere between 0.52 and 0.88. Re-tune it on the larger labeled set below, targeting something like "at most 1 wrong auto-accepted line per 500".

### Growing the labeled set from past RFQs and quotes

Ridgeline already has the labels: every past quote is a human-made answer key for the RFQ it replied to.

1. **Pair RFQs with quotes.** Join the quote inbox to the quoting system using the email thread ID, the customer's RFQ number (e.g. `CB-RFQ-2026-0418`, `TCWD-26-117`), or customer plus a date window.
2. **Align lines.** Run the pipeline on the old RFQ, then align its lines to the quote's lines by quantity, part-number tokens and description similarity. Each aligned pair gives `as_written` → quantity, unit, Ridgeline part number. Quote lines with no RFQ line, and RFQ lines that weren't quoted, are labeled too (`not_carried`, cancelled, substitution).
3. **Have a specialist adjudicate the doubtful pairs.** Accept confident alignments as labels (spot-check about 10%), and send low-confidence ones to a specialist. A quote shows what was **sold**, which may be a substitute, so label "exact match" vs "accepted substitute" separately.
4. **Sample for coverage, not volume.** Stratify by source format (email, PDF, Excel, photo, forwarded chain), customer, product category and match path (RL number / cross-reference / description). Over-sample the hard cases: the formats that broke the RPA bot, and lines the pipeline flags. About 200 RFQs (roughly 2,000 lines) puts precision within about ±2%.
5. **Keep it honest.** Split by time and customer so the test set is never used to write rules, and freeze a held-out set. Have a second specialist label a subset to measure agreement; that agreement is the realistic ceiling.
6. **Keep growing it in production.** Every approved draft is a new labeled example, and every specialist edit is a labeled correction. Corrections to competitor numbers become new cross-reference rows with a `last_verified` date. Track override rate per match method and confidence band each week, and re-tune the threshold from those numbers.

Unit tests (`tests/`, 73) cover every quantity pattern, the email and table readers, spec extraction, cross-reference edge cases, line references, thread changes and stubs. `rfq_05` and `rfq_06` have no key; their drafts were checked by hand and pinned with tests.

## Production

Everything runs in one US region. A specialist approves every quote, and prices and stock come only from Ridgeline's existing systems, after matching.

```mermaid
flowchart TD
    A["Quote inbox: email + attachments"] --> B["Intake: store raw RFQ, US region"]
    B --> C{"Format router"}
    C -->|"email text, PDF, XLSX"| D["Readers: email, table"]
    C -->|"photo or scanned PDF"| E["OCR or vision model, US-hosted"]
    E --> D
    C -->|"unknown format"| S["Stub: needs manual entry"]
    D -->|"reader error"| S
    D --> F["Parse lines, resolve references and thread changes"]
    F --> G["Match: RL number, cross-reference, description specs"]
    H[("Catalog + cross-reference, synced nightly")] --> G
    G --> I["Draft: confidence + flags per line"]
    S --> I
    I --> J["Review queue: stubs and flagged lines first"]
    J --> K["Pricing + stock from existing systems"]
    K --> L["Specialist approves and sends"]
    J -->|"edits: part, qty, unit, reason"| M[("Corrections store")]
    M --> N["Proposed cross-ref rows, synonyms, spec rules"]
    M --> O["Labeled set grows"]
    N --> P{"Regression gate on labeled set"}
    O --> P
    P -->|"precision holds"| H
    P -->|"precision holds"| G
    B -.-> Q["Monitoring + alerts"]
    I -.-> Q
    J -.-> Q
```

### When extraction fails or a new format appears

- **Nothing is dropped.** Every file becomes a draft. An unknown format, a scanned page or a reader crash becomes a `stub` with the reason in `note`. The reader error is logged and the raw RFQ is kept, so the file can be re-run once a fix ships.
- **Failures are contained to the line.** One line that won't parse is flagged; the rest of the RFQ is still drafted. Stubs and flagged lines go to the top of the review queue, where the specialist types them as they do today. The service gets slower, never wrong.
- **Format changes are less likely to break it.** Table columns are found by header name, not position, and email lines by pattern, not layout. This is the failure that killed the RPA bot.
- **New formats are detected per sender.** Track each sender's source type, the columns found and the share of lines parsed. A sender whose RFQs suddenly parse worse triggers an alert (below).
- **The fix path:** add the new sample to the regression set, add a column alias, pattern or reader, re-run the stored RFQs, and deploy only if regression precision holds.

### Monitoring and alerts

| Watch | Alert when |
|---|---|
| **Wrong lines that skipped review** (a specialist changes the part or quantity on an unflagged line) | more than 1% of auto-accepted lines in a week, or any one in the first two weeks after launch. This is the metric that protects customers. |
| Parse rate and stub rate per sender and format | a sender's parse rate falls below half its 4-week average, or 2 RFQs in a row from one sender become stubs. This catches format changes. |
| Reader errors (logged exceptions) | any spike above baseline; every one is a bug or a new format |
| Review rate (lines sent to review) | above 40% for a day. The pipeline is saving less time than expected. |
| Override rate per match method and confidence band | a band's error rate rises above the threshold assumption, so the threshold needs re-tuning |
| Time from RFQ arriving to draft ready | above 5 minutes at the 95th percentile, or the queue keeps growing |
| Catalog and cross-reference sync | data more than 24 hours old, or a discontinued part being matched directly |
| Data residency | any outbound call outside the US region (enforced by egress rules, alerted on denial) |

Business outcome to track weekly: specialist minutes per RFQ (about 75 today, from re-typing plus matching) and time to quote.

### Cost and latency per RFQ

- **Latency (measured):** 1–20 ms per RFQ on the sample files (the PDF is slowest, at 19 ms), plus 145 ms startup. At 40,000 catalog products the index builds in 0.3 s and one description match takes about 54 ms, so a 10-line RFQ takes about 0.5 s. A draft is ready seconds after the email arrives.
- **Compute:** about 1,700 RFQs a month fit on one small always-on container. That's roughly $50–100 a month, or about **$0.03–0.06 per RFQ**, almost all fixed cost.
- **OCR, when added (estimate):** managed US-region OCR costs about $0.0015 per page for plain text and $0.015–0.05 per page with tables or forms. Only photos and scans need it, so this is cents per affected RFQ.
- **Optional LLM fallback (estimate):** used only for unparsed or low-confidence lines and thread changes, around 2,000 tokens per call. That's about $0.01–0.02 per RFQ that needs it. It runs in a US region with no data retention, and its output is always flagged for review.
- **What actually matters:** about 400 RFQs × 75 minutes is roughly 500 specialist hours a week today. Machine cost is noise next to that. The number to drive down is review minutes per RFQ.

These dollar figures are planning estimates; confirm them against the chosen vendor's US-region pricing.

### How reviewer corrections improve the system

- **Capture structured edits, not free text.** The review UI records the changed part, quantity or unit and a reason: wrong part, accepted substitute, not carried, or customer clarified.
- **The cross-reference sheet maintains itself.** A competitor number confirmed or corrected by a specialist becomes a proposed cross-reference row with a `last_verified` date. A reference-data owner approves it, or it's added automatically after two consistent confirmations. A correction that contradicts an existing row flags that row, which settles notes like "dup? Maria to confirm".
- **Wording becomes rules.** Corrections are mined weekly for abbreviations and synonyms ("FP" for full port, "gal" for gallon, "hyd" for hydraulic). Spec rules are added for the product categories with the most overrides, such as the air filter and oil lines the Part 3 stress test missed.
- **Every approved draft is a labeled example.** The labeled set grows as described in Evaluation. The review threshold is re-tuned monthly from error rates per confidence band.
- **Customer memory.** Linking each customer's past orders resolves "same grease as last order" instead of flagging it.
- **Regression gate.** A rule, synonym or cross-reference change ships only if precision on the labeled set doesn't drop. The system improves without silently getting worse.

### With two more weeks

- **Week 1, real data and coverage:**
  - Pull about 200 past RFQs with their quotes and build the labeled set and a baseline.
  - Add OCR or a vision model (US region) for photos and scanned PDFs, with the output flagged.
  - Parse prose emails and HTML emails, and read attachments inside `.eml` files.
  - Add a CSV reader on top of the table reader.
- **Week 2, the loop and the launch:**
  - Hook into the review UI or quoting system and capture corrections.
  - Turn on cross-reference proposals and add customer order history.
  - Try the LLM fallback on unparsed lines and thread changes, enabled only if it beats the rules on the labeled set.
  - Build monitoring dashboards and alerts.
  - Run a week in **shadow mode**: specialists quote as usual while the pipeline drafts in parallel, so precision, review rate and minutes saved are measured before anyone depends on it.
