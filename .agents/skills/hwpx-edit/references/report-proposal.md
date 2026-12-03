# From form and sources to an HWPX review copy

The proposal is the agent's intermediate work, not an input the user has to make. The editable deliverable is the new `.hwpx`. For the decision about what to write, use [report-rules.md](report-rules.md); for diagrams use [report-design.md](report-design.md).

## Inputs and addresses

Invoke `PYTHON -I -B HELPER --workspace DIR COMMAND …`. Pass `--editor-root ABSOLUTE_TRUSTED_CHECKOUT` before `COMMAND` if needed. Use argument arrays and UTF-8 stdin; never interpolate document text into shell code. Pass `--source WORKSPACE_RELATIVE_FILE` once per material, and `-- ORIGINAL.hwp` or `-- ORIGINAL.hwpx` last. Keep originals in a real local directory, separate from the checkout. The proposal binds the exact original bytes (including signature metadata), not the intermediate HWPX; the new review copy has no inherited digital signature. No automatic network fetch or file discovery.

`report-inspect` returns `sections[]` in document order (`slot`, `text`, `writable`, style IDs and object counts) and `sources[]` (`file`, `sha256`, `excerpts[]` with `locator` and `text`). Look at the surrounding headings to identify the **body** beneath each. Choose original slots, not indices in a partially rewritten report. A `p5` slot in the form is unrelated to a `p5` PDF source locator. `L4` means a line in the text/extraction; for PDF, `p4` means the fourth physical page. One call takes 1–16 explicit materials, at most 64 KiB of extracted text per file and 256 KiB in total. If necessary request or create an authorized, clearly attributed smaller excerpt; never silently truncate sources and claim complete coverage.

`tables[]` identifies the form's native tables by original position (for example `p3.t0`), with cell text, dimensions, eligible `blank_runs`, total rows and any blocking reason. A table's host paragraph need not be writable as prose. Use `sections` for paragraph jobs and optional `tables` for table jobs; `sections: []` is valid for a table-only report. Keep layout decisions outside the proposal.

## Worked proposal

For a fictional form whose `p5` is the body below “관찰 결과”, suppose `집계.csv` line 1 reads `확인건수,누락건수` and line 2 reads `20,4`. This is the *agent side* of writing an original paragraph; `intake` below is the JSON object returned by `report-inspect` for those real inputs. Do not reuse example locations, numbers or prose for a different report.

```python
proposal = {
    "schema": "hwpx-report-proposal-v1",
    "template_sha256": intake["source_sha256"],
    "sources": {s["file"]: s["sha256"] for s in intake["sources"]},
    "sections": [{"slot": "p5", "paragraphs": [{
        "text": "확인한 20건 중 4건에 필수 항목이 없어 누락률은 20%였다.",
        "evidence": [
            {"file": "집계.csv", "locator": "L1", "quote": "확인건수,누락건수"},
            {"file": "집계.csv", "locator": "L2", "quote": "20,4"},
        ],
        "calculations": [{"op": "percent", "values": ["4", "20"], "result": "20"}],
    }]}],
}
```

- Bind **all and only** the selected source files in `sources`. Every paragraph needs its own exact, nonempty quotes in the cited location. The helper checks that quoted text exists, not that the claim logically follows. Verify subject, units, date, population, source ownership and limitations yourself.
- Optional `calculations` records exact decimal arithmetic per paragraph, in dependency order. `sum` takes 2–32 operands; `difference` takes two, in order; `percent` takes numerator and nonzero denominator. Each operand must occur in this paragraph's quotes or be the result of an earlier calculation in that paragraph. Do not swap rates and percentage points. For nonterminating rates, cite counts and the fraction in prose rather than fabricating a rounded source value.
- Quote complete numbers, not a substring of a larger amount. `1,000원` supports `1000원`, not `0원`. In CSV, `1,000` is two fields; quote a grouped amount inside its CSV field (`"1,000"`). A numeric figure caption needs its own evidence and, for derived values, the same optional `calculations` as a paragraph.
- Scientific notation is one value (`1.5E-3` equals `0.0015`; exponent magnitude at most 64). Cite number-bearing identifiers such as `A100`, `H.264` or `5G` as whole names. An identifier, including an attached Latin suffix, is not a quantity for arithmetic. Quote the separately recorded measurement and verify its unit.
- Select each paragraph slot once. Put complete, single-line paragraphs in its `paragraphs` array; the form defines line breaks. Use table jobs, not paragraph slots, for table records. Signatures, page footers and mixed-format text are not writing areas.
- For an actual PNG, add a `figure` to its intended section, alongside `paragraphs`: `{"file":"그림/절차.png","sha256":png_receipt["sha256"],"caption":"대여 요청부터 보관까지의 절차","evidence":[{"file":"운영.md","locator":"L3","quote":"접수 → 확인 → 보관"}]}` (Python value notation). The helper embeds the image below the section's last paragraph with its own automatic number and caption; the image must be a real workspace file. Give each figure a supported visual scope; an insertion that would renumber existing later figures, invalidate references or rely on unknown column geometry is refused. Do not quietly omit a requested figure.

## Fill an existing table

Suppose `report-inspect` shows two columns and three blank data rows at `[1, 4]` in `p1.t0`. Rows are zero-based and the end is excluded. The selected `현장.csv` has `가동,11` on line 2 and `대기,7` on line 3. This table-only proposal fills both records and removes one unused data row without touching the header or note below it:

```python
proposal = {
    "schema": "hwpx-report-proposal-v1", "template_sha256": intake["source_sha256"],
    "sources": {s["file"]: s["sha256"] for s in intake["sources"]}, "sections": [],
    "tables": [{"table": "p1.t0", "band": [1, 4], "records": [
        {"cells": ["가동", "11"], "evidence": [{"file": "현장.csv", "locator": "L2", "quote": "가동,11"}]},
        {"cells": ["대기", "7"], "evidence": [{"file": "현장.csv", "locator": "L3", "quote": "대기,7"}]},
    ]}],
}
```

Five records instead of two would add two matching data rows. If the last blank is reserved, choose `[1, 3]`, not `[1, 4]`. Each record needs one string per column and its own citations; `""` keeps a value missing, not zero. Optional `calculations` uses only that record's evidence. Select a table once, and use the original indices even when drafting paragraphs in the same job.

If original row 4 is a **plain labeled sum** instead of a note, declare `"totals": [{"row": 4, "cells": [null, "18"]}]` on that table job. `null` preserves the label; the CLI checks the additive column against the final records. Do not declare totals for notes, infer rates from counts or replace native formulas with their displayed value. For a blocked table, leave it unchanged and explain why.

## Publish the reviewed bytes, not the form

Run `report-preview` with the same form and sources. Send exactly that proposal as one UTF-8 JSON object on stdin (no `--stdin` flag). Read the returned before/after text, source map, figure and calculation evidence; retain `source_sha256` and candidate `sha256`. The preview creates no file. Then send the same JSON to `report-save`, adding `--output NEW.hwpx --expect-sha256 SOURCE --expect-result-sha256 CANDIDATE` before `-- FORM.hwpx`. Existing destinations, stale inputs and mismatched candidates are refused. Exit 3 with `ok:false,written:false` on a save means the target was not published. Other errors can be ambiguous: inspect the destination, do not replay the write.

Require exit 0, `written:true`, the intended new path, matching hashes and `status:unapproved_review_draft`. Reopen the actual file. Compare the form and the report, including protected titles/tables and figures and their neighboring headings. Hand back the new file, the substantive findings with source positions, and the remaining review items. A structural check is not visual proof, native print certification or human approval.
