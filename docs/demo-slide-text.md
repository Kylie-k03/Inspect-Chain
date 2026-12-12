# Paper cup development results

**development test, not independent: same 2 physical cups**

Counts are by photo. Both cups appear in calibration and test.

- 11 of 14 crushed cups stopped (5 FAIL + 6 sent to human review).
- The other 3 defect photos passed. All showed upright cups with milder damage than anything in calibration.
- Of 13 good photos, 10 passed, 2 failed and 1 was not inspected because the cup was not found. Both false rejects showed cups lying on their side.
- Median 162 ms per image on CPU (no GPU), including the gate, crop, network and heatmap file.
- Calibration covered heavy crush. Each photo showed one view, so damage on the far side or base could be out of sight.

[Development test report](../eval/patchcore/test_report.md) · [Calibration report](../eval/patchcore/calibration_report.md)
