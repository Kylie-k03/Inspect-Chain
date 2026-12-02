# Capture rig and photo protocol (P1 Task 1)

This is the part of the project that needs people and real items. Everything else measures
against these photos, so follow the checklist exactly. Photos live in `data/` (gitignored):
back them up separately.

## 1. Choose the product

- Matte and uniform: plain cloth squares or plain/printed cardboard. Avoid glossy or transparent items.
- At least 60 identical items you can damage in controlled ways.

## 2. Build the rig (one fixed setup for every photo)

- [ ] Phone or laptop camera on a **fixed mount** at one height. Use the phone's rear camera if possible.
- [ ] **Diffuse light**: a lamp with white cloth or tracing paper over it. Tilt it to avoid shiny spots.
- [ ] **Matte coloured mat** under the item (not gray, so the gray card stands out).
- [ ] **Neutral gray card** always in the **same corner** of the frame, never covered.
- [ ] **Tape outline** marking where the item sits.
- [ ] **Lot card** next to the item, outside the outline: print it with
      `python scripts/lot_card.py LOT-77` (QR code + code); each scan records whether it matches the batch.
- [ ] Lock **exposure, white balance and focus** if the camera app allows it (turn off HDR and auto-enhance).

## 3. Photograph

| Set | What | How many | File names |
|---|---|---|---|
| setup | good items, lighting A | 20-30 | `P01-G-A-001.jpg` ... |
| test | other good items | at least 30 | `P01-G-A-031.jpg` ... |
| test | defective items | 20-40 | `P01-D-A-061.jpg` ... |
| test (optional) | same test items under lighting B | as many as possible | `P01-G-B-031.jpg`, `P01-D-B-061.jpg` |
| limit | worst acceptable + least unacceptable per defect type | 2 per type | `P01-D-A-091.jpg` ... |

- **Never reuse an item** between setup and test (the checker reports this as LEAKAGE).
- Defects: 3-4 types (stain, tear, scratch, crease), each at small / medium / large sizes, plus a few
  borderline ones near the buyer's limit. Write down each defect's area as a **percentage of the item**.
- Use one camera and one resolution for setup and for test.

## 4. Record and check

- [ ] Fill `data/samples/metadata.csv` (start from `docs/metadata_template.csv`).
- [ ] Two people agree each test label (`annotator1`, `annotator2`); disagreements are discussed and noted.
- [ ] Open five photos at full zoom: they must be sharp.
- [ ] `python scripts/check_split.py` passes.
- [ ] Write `docs/data_card.md` (template below) and back up the `data/` folder.

## Data card template (`docs/data_card.md`)

```
Product:            (name, material, size)
Counts:             setup good N, test good N, test defective N, limit N
Capture:            camera, resolution, mount height, light, lighting conditions A/B
Defect types/sizes: stain (small/medium/large, % of item), ...
Splits:             setup = memory bank + calibration only; test = touched once for final numbers
Annotation:         who labelled, how disagreements were resolved
Known limits:       e.g. glare on the printed area, only one product colour
Origin:             self-collected (no people in photos); public data used only for benchmarking
```
