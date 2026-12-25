# Prompt: collect the tool catalogue (run on any system with web access)

Paste everything below the line into a Claude session that can browse the web or read files you give it.
Nothing from this task goes into the repository except the finished CSV.

---

Build a tool catalogue CSV for a CNC milling shop's quoting system. The columns, in this order, are:

`tool_id,supplier,series,kind,diameter_mm,thread,flutes,coating,iso_groups,price_inr,life_min,source,status`

Rules for every row:
- `kind` is exactly one of: `end mill`, `drill`, `spot drill`, `tap`, `reamer`, `boring bar`.
- `diameter_mm` is a number. For taps use the nominal diameter and put the thread in `thread` (for example `M6`).
- `iso_groups` lists the ISO material groups the tool is rated for, separated by `;`, from N (aluminium, brass,
  plastics), P (steel), M (stainless), S (titanium and superalloys).
- `price_inr` is the price of one tool in rupees. Use the shop's own purchase price if I give you invoices or a price
  list. Otherwise use a published list price and say so in `source`; convert currency and state the rate used.
- `life_min` is tool life in minutes of cutting for that tool in that material group, from the manufacturer's
  recommendation or my shop's records. If you cannot find a life, leave the row out and list it under "missing";
  do NOT invent one.
- `source` is required: catalogue name and edition, page, or invoice date. A row with no source is not allowed.
- `status` is `verified` only if I confirmed price and life from my own records; otherwise `unverified`.

Cover, as far as sources allow, for aluminium, steel, stainless and titanium:
- solid carbide end mills at 3, 4, 6, 8, 10, 12, 16, 20 mm;
- carbide drills at every size from 3 to 20 mm in 0.5 mm steps that I list below, plus the standard tap-drill sizes;
- spot drills, reamers and boring bars for the hole sizes I list;
- taps M3 to M16 coarse, with separate rows for stainless and titanium if the manufacturer does.

Things I will give you: my most used hole sizes, my supplier names, any price list or invoice PDFs.
Things to tell me at the end: rows you could not source, any price you converted, anything you assumed.
Output the CSV in a code block and nothing else inside it.

## What the quoting system does with it
Tool cost = cutting minutes / `life_min` x `price_inr`. Cheapest per minute among tools of the right kind, size and
material group wins. A tool the catalogue lacks is costed at a flat per-hour wear rate instead, so gaps cost accuracy,
not correctness. A short, honest catalogue is better than a long guessed one.

Save the result as a CSV outside the repo and load it with `python -m app.manage import-tools <file.csv>`; do not commit supplier data
only if the prices are not confidential.
