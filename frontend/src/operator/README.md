# Operator screens: owned by P1

Route `/operator/*` (`Operator.tsx`): batch picker → scan screen for one batch.

- **Live checks** (`checks.ts`) every 150 ms on a 320 px copy of the preview, with the product's
  effective gate config from `GET /products/{id}/capture-settings` (the same limits the server
  gate uses): gray card, light, colour cast, sharpness, shadow, glare, steady.
- **Auto-capture**: when every check has held for 600 ms, two full-resolution JPEG frames are sent
  to `POST /scans` (`capture_source=live_camera`, a fresh `idem_key`). Busy lock: nothing else is
  captured until the verdict is handled and a **new item** is placed (the scene changes).
  "Capture now" sends the current frames anyway; the server gate still decides.
- **Verdicts**: PASS is recorded at once. FAIL → defect type buttons (the batch's pinned rule
  types first). UNSURE → good / defective + a reason (+ defect type). "Not a defect? Pass it"
  overrides a FAIL with a reason. Decisions reuse one `idem_key` per answer, so retries and
  double taps never create a second record.
- **Second-opinion mode**: the operator taps their own call before the capture; it is stored
  with the scan before the verdict is shown.
- **Languages** (`i18n.ts`): English, Hindi, Kannada, remembered per device. The Hindi and
  Kannada text needs a native speaker's review before the demo. Server gate messages are mapped
  to the chosen language.
- The camera needs HTTPS or `localhost` (browser rule for `getUserMedia`).
