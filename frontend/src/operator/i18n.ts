// Operator screen text in English, Hindi and Kannada. Owner: P1.
// The Hindi and Kannada lines are a first draft: a native speaker must review them before the demo.
import { useCallback, useState } from "react";

export type Lang = "en" | "hi" | "kn";
export const LANGS: { id: Lang; label: string }[] = [
  { id: "en", label: "English" },
  { id: "hi", label: "हिन्दी" },
  { id: "kn", label: "ಕನ್ನಡ" },
];

const en = {
  stationMode: "Station auto mode",
  setEmpty: "Set empty station",
  resetEmpty: "Reset empty station",
  stationEmpty: "Station empty, waiting for item",
  stationPresent: "Item present, waiting for capture checks",
  difference: "Difference from empty:",
  threshold: "threshold",
  missedItems: "Items passed without inspection (session only, not recorded):",
  missedWarning: "Set missed items aside for inspection.",
  title: "Scan",
  chooseBatch: "Choose a batch",
  noBatches: "No batch is open for scanning. Ask the owner to create one.",
  lot: "Lot",
  scanned: "scanned",
  logout: "Log out",
  language: "Language",
  voice: "Spoken prompts",
  changeBatch: "Change batch",
  cameraStarting: "Starting the camera…",
  cameraBlocked: "Camera not available: allow camera access for this site, then reload.",
  ready: "Waiting for item",
  frameError: "Camera frame unavailable. Select Next item to try again.",
  holdStill: "Hold steady…",
  sending: "Checking the item…",
  capturedNext: "Captured. Finish any decision, then select Next item.",
  removeItem: "Take the item away and place the next one",
  captureNow: "Capture now",
  uploadPhoto: "Upload a photo instead",
  uploadNote: "Photo files are scored exactly like camera frames and marked \"source=file\" in the record.",
  secondOpinion: "Second-opinion mode",
  yourCallFirst: "Your call first: is this item good?",
  yourCall: "Your call",
  check_card: "Gray card",
  check_light: "Light",
  check_colour: "Colour",
  check_sharp: "Sharp",
  check_shadow: "Shadow",
  check_glare: "Glare",
  check_steady: "Steady",
  msg_card: "Gray card not visible: keep it in its corner of the frame",
  msg_clipped: "Too bright: the gray card is washed out. Lower the light or move it away",
  msg_dark: "Too dark: add light or move closer to the lamp",
  msg_bright: "Too bright: lower the light or move it away",
  msg_colour: "Colour cast: check the light (use the white lamp, not coloured light)",
  msg_sharp: "Hold still or wipe the lens: the photo is blurred",
  msg_shadow: "Shadow across the item: move your hand or the light",
  msg_glare: "Glare over the item: tilt the item or the lamp",
  msg_decode: "The photo could not be read: capture again",
  msg_steady: "Hold the camera still",
  verdict_pass: "PASS",
  verdict_fail: "FAIL",
  verdict_unsure: "UNSURE: you decide",
  verdict_rejected: "Capture again",
  score: "Score",
  chooseDefect: "What is the defect?",
  defect_stain: "Stain",
  defect_tear: "Tear",
  defect_scratch: "Scratch",
  defect_crease: "Crease",
  notADefect: "Not a defect? Pass it",
  unsureAsk: "Look closely. Is this item good?",
  good: "Good: pass",
  bad: "Defective: fail",
  reason: "Reason",
  reason_shadow: "Only light or shadow",
  reason_dust: "Dust or lint, not on the item",
  reason_real: "Real defect",
  reason_print: "Part of the print or pattern",
  save: "Save",
  saved: "Saved to the record",
  nextItem: "Next item",
  pending: "Waiting for your decision",
  ruleSays: "Buyer rule",
  rule_reject: "reject",
  rule_accept: "within limits: accept",
  rule_flag: "no rule for this type: flagged for the owner",
  batchClosed: "This batch is closed for scanning.",
  tryAgain: "Try again",
  msg_lot: "Lot card shows {code}; this batch is {lot}: check the item belongs to this lot",
  msg_dup: "The same photo was already sent for item {serial}: capture this item again",
};

export type Key = keyof typeof en;

const hi: Record<Key, string> = {
  stationMode: "स्टेशन ऑटो मोड",
  setEmpty: "खाली स्टेशन सेट करें",
  resetEmpty: "खाली स्टेशन फिर से सेट करें",
  stationEmpty: "स्टेशन खाली है, सामान की प्रतीक्षा है",
  stationPresent: "सामान मौजूद है, कैमरे की जाँच पूरी होने की प्रतीक्षा है",
  difference: "खाली स्टेशन से अंतर:",
  threshold: "सीमा",
  missedItems: "बिना जाँच गुज़रे सामान (केवल इस सत्र में, रिकॉर्ड नहीं होते):",
  missedWarning: "छूटे सामान को जाँच के लिए अलग रखें।",
  title: "स्कैन",
  chooseBatch: "बैच चुनें",
  noBatches: "स्कैन के लिए कोई बैच खुला नहीं है। मालिक से बैच बनाने को कहें।",
  lot: "लॉट",
  scanned: "स्कैन हुए",
  logout: "लॉग आउट",
  language: "भाषा",
  voice: "बोलकर निर्देश",
  changeBatch: "बैच बदलें",
  cameraStarting: "कैमरा चालू हो रहा है…",
  cameraBlocked: "कैमरा उपलब्ध नहीं: इस साइट को कैमरा की अनुमति दें, फिर पेज दोबारा खोलें।",
  ready: "तैयार: सामान को निशान के अंदर रखें",
  holdStill: "स्थिर रखें…",
  frameError: "कैमरे से तस्वीर नहीं मिली। फिर कोशिश करने के लिए अगला सामान चुनें।",
  capturedNext: "कैप्चर हुआ। निर्णय पूरा करें, फिर अगला सामान चुनें।",
  sending: "सामान की जाँच हो रही है…",
  removeItem: "सामान हटाएँ और अगला रखें",
  captureNow: "अभी फ़ोटो लें",
  // not translated yet (C-068): English until a native speaker reviews it
  uploadPhoto: "Upload a photo instead",
  uploadNote: "Photo files are scored exactly like camera frames and marked \"source=file\" in the record.",
  secondOpinion: "दूसरी राय मोड",
  yourCallFirst: "पहले आपकी राय: क्या यह सामान ठीक है?",
  yourCall: "आपकी राय",
  check_card: "ग्रे कार्ड",
  check_light: "रोशनी",
  check_colour: "रंग",
  check_sharp: "साफ़ फ़ोटो",
  check_shadow: "छाया",
  check_glare: "चमक",
  check_steady: "स्थिर",
  msg_card: "ग्रे कार्ड नहीं दिख रहा: उसे अपने कोने में रखें",
  msg_clipped: "बहुत ज़्यादा रोशनी: ग्रे कार्ड सफ़ेद दिख रहा है। रोशनी कम करें या दूर करें",
  msg_dark: "बहुत अँधेरा: रोशनी बढ़ाएँ या लैंप के पास जाएँ",
  msg_bright: "बहुत ज़्यादा रोशनी: रोशनी कम करें या दूर करें",
  msg_colour: "रंग बदला हुआ है: सफ़ेद लैंप इस्तेमाल करें, रंगीन रोशनी नहीं",
  msg_sharp: "स्थिर रखें या लेंस साफ़ करें: फ़ोटो धुँधली है",
  msg_shadow: "सामान पर छाया है: हाथ या लैंप हटाएँ",
  msg_glare: "सामान पर चमक है: सामान या लैंप को थोड़ा झुकाएँ",
  msg_decode: "फ़ोटो पढ़ी नहीं जा सकी: दोबारा फ़ोटो लें",
  msg_steady: "कैमरा स्थिर रखें",
  verdict_pass: "पास",
  verdict_fail: "फ़ेल",
  verdict_unsure: "पक्का नहीं: आप तय करें",
  verdict_rejected: "दोबारा फ़ोटो लें",
  score: "स्कोर",
  chooseDefect: "क्या ख़राबी है?",
  defect_stain: "दाग",
  defect_tear: "फटा हुआ",
  defect_scratch: "खरोंच",
  defect_crease: "सिलवट",
  notADefect: "ख़राबी नहीं है? पास करें",
  unsureAsk: "ध्यान से देखें। क्या यह सामान ठीक है?",
  good: "ठीक है: पास",
  bad: "ख़राब है: फ़ेल",
  reason: "कारण",
  reason_shadow: "सिर्फ़ रोशनी या छाया",
  reason_dust: "धूल या रेशा, सामान में नहीं",
  reason_real: "असली ख़राबी",
  reason_print: "छपाई या डिज़ाइन का हिस्सा",
  save: "सेव करें",
  saved: "रिकॉर्ड में सेव हो गया",
  nextItem: "अगला सामान",
  pending: "आपके फ़ैसले का इंतज़ार",
  ruleSays: "ख़रीदार का नियम",
  rule_reject: "अस्वीकार",
  rule_accept: "सीमा के अंदर: स्वीकार",
  rule_flag: "इस प्रकार का नियम नहीं: मालिक के लिए चिह्नित",
  batchClosed: "यह बैच स्कैन के लिए बंद है।",
  tryAgain: "फिर से कोशिश करें",
  msg_lot: "लॉट कार्ड पर {code} है; यह बैच {lot} का है: जाँचें कि सामान इसी लॉट का है",
  msg_dup: "यही फ़ोटो सामान {serial} के लिए पहले भेजी जा चुकी है: इस सामान की फ़ोटो दोबारा लें",
};

const kn: Record<Key, string> = {
  stationMode: "ಸ್ಟೇಷನ್ ಸ್ವಯಂಚಾಲಿತ ಮೋಡ್",
  setEmpty: "ಖಾಲಿ ಸ್ಟೇಷನ್ ಹೊಂದಿಸಿ",
  resetEmpty: "ಖಾಲಿ ಸ್ಟೇಷನ್ ಮತ್ತೆ ಹೊಂದಿಸಿ",
  stationEmpty: "ಸ್ಟೇಷನ್ ಖಾಲಿಯಾಗಿದೆ, ವಸ್ತುವಿಗಾಗಿ ಕಾಯಲಾಗುತ್ತಿದೆ",
  stationPresent: "ವಸ್ತು ಇದೆ, ಕ್ಯಾಮೆರಾ ತಪಾಸಣೆಗಾಗಿ ಕಾಯಲಾಗುತ್ತಿದೆ",
  difference: "ಖಾಲಿ ಸ್ಟೇಷನ್‌ನಿಂದ ವ್ಯತ್ಯಾಸ:",
  threshold: "ಮಿತಿ",
  missedItems: "ತಪಾಸಣೆ ಇಲ್ಲದೆ ಹಾದುಹೋದ ವಸ್ತುಗಳು (ಈ ಅವಧಿಗೆ ಮಾತ್ರ, ದಾಖಲಾಗುವುದಿಲ್ಲ):",
  missedWarning: "ತಪ್ಪಿಹೋದ ವಸ್ತುಗಳನ್ನು ತಪಾಸಣೆಗಾಗಿ ಪ್ರತ್ಯೇಕಿಸಿ.",
  title: "ಸ್ಕ್ಯಾನ್",
  chooseBatch: "ಬ್ಯಾಚ್ ಆಯ್ಕೆಮಾಡಿ",
  noBatches: "ಸ್ಕ್ಯಾನ್‌ಗೆ ಯಾವುದೇ ಬ್ಯಾಚ್ ತೆರೆದಿಲ್ಲ. ಮಾಲೀಕರಿಗೆ ಬ್ಯಾಚ್ ರಚಿಸಲು ಹೇಳಿ.",
  lot: "ಲಾಟ್",
  scanned: "ಸ್ಕ್ಯಾನ್ ಆಗಿದೆ",
  logout: "ಲಾಗ್ ಔಟ್",
  language: "ಭಾಷೆ",
  voice: "ಧ್ವನಿ ಸೂಚನೆಗಳು",
  changeBatch: "ಬ್ಯಾಚ್ ಬದಲಿಸಿ",
  cameraStarting: "ಕ್ಯಾಮೆರಾ ಆರಂಭವಾಗುತ್ತಿದೆ…",
  cameraBlocked: "ಕ್ಯಾಮೆರಾ ಲಭ್ಯವಿಲ್ಲ: ಈ ಸೈಟ್‌ಗೆ ಕ್ಯಾಮೆರಾ ಅನುಮತಿ ನೀಡಿ, ನಂತರ ಪುಟವನ್ನು ಮತ್ತೆ ತೆರೆಯಿರಿ.",
  ready: "ಸಿದ್ಧ: ವಸ್ತುವನ್ನು ಗುರುತಿನ ಒಳಗೆ ಇಡಿ",
  holdStill: "ಅಲುಗಾಡದೆ ಹಿಡಿಯಿರಿ…",
  frameError: "ಕ್ಯಾಮೆರಾ ಚಿತ್ರ ಸಿಗಲಿಲ್ಲ. ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಲು ಮುಂದಿನ ವಸ್ತು ಆಯ್ಕೆಮಾಡಿ.",
  capturedNext: "ಸೆರೆಹಿಡಿಯಲಾಗಿದೆ. ನಿರ್ಧಾರ ಮುಗಿಸಿ, ನಂತರ ಮುಂದಿನ ವಸ್ತು ಆಯ್ಕೆಮಾಡಿ.",
  sending: "ವಸ್ತುವನ್ನು ಪರಿಶೀಲಿಸಲಾಗುತ್ತಿದೆ…",
  removeItem: "ವಸ್ತುವನ್ನು ತೆಗೆದು ಮುಂದಿನದನ್ನು ಇಡಿ",
  captureNow: "ಈಗ ಫೋಟೋ ತೆಗೆಯಿರಿ",
  // not translated yet (C-068): English until a native speaker reviews it
  uploadPhoto: "Upload a photo instead",
  uploadNote: "Photo files are scored exactly like camera frames and marked \"source=file\" in the record.",
  secondOpinion: "ಎರಡನೇ ಅಭಿಪ್ರಾಯ ಮೋಡ್",
  yourCallFirst: "ಮೊದಲು ನಿಮ್ಮ ಅಭಿಪ್ರಾಯ: ಈ ವಸ್ತು ಸರಿಯಾಗಿದೆಯೇ?",
  yourCall: "ನಿಮ್ಮ ಅಭಿಪ್ರಾಯ",
  check_card: "ಬೂದು ಕಾರ್ಡ್",
  check_light: "ಬೆಳಕು",
  check_colour: "ಬಣ್ಣ",
  check_sharp: "ಸ್ಪಷ್ಟ ಫೋಟೋ",
  check_shadow: "ನೆರಳು",
  check_glare: "ಹೊಳಪು",
  check_steady: "ಸ್ಥಿರ",
  msg_card: "ಬೂದು ಕಾರ್ಡ್ ಕಾಣುತ್ತಿಲ್ಲ: ಅದನ್ನು ಅದರ ಮೂಲೆಯಲ್ಲಿ ಇಡಿ",
  msg_clipped: "ಬೆಳಕು ತುಂಬಾ ಹೆಚ್ಚು: ಬೂದು ಕಾರ್ಡ್ ಬಿಳಿಯಾಗಿ ಕಾಣುತ್ತಿದೆ. ಬೆಳಕು ಕಡಿಮೆ ಮಾಡಿ ಅಥವಾ ದೂರ ಸರಿಸಿ",
  msg_dark: "ತುಂಬಾ ಕತ್ತಲು: ಬೆಳಕು ಹೆಚ್ಚಿಸಿ ಅಥವಾ ದೀಪದ ಹತ್ತಿರ ಹೋಗಿ",
  msg_bright: "ಬೆಳಕು ತುಂಬಾ ಹೆಚ್ಚು: ಬೆಳಕು ಕಡಿಮೆ ಮಾಡಿ ಅಥವಾ ದೂರ ಸರಿಸಿ",
  msg_colour: "ಬಣ್ಣ ಬದಲಾಗಿದೆ: ಬಿಳಿ ದೀಪ ಬಳಸಿ, ಬಣ್ಣದ ಬೆಳಕು ಬೇಡ",
  msg_sharp: "ಅಲುಗಾಡದೆ ಹಿಡಿಯಿರಿ ಅಥವಾ ಲೆನ್ಸ್ ಒರೆಸಿ: ಫೋಟೋ ಮಸುಕಾಗಿದೆ",
  msg_shadow: "ವಸ್ತುವಿನ ಮೇಲೆ ನೆರಳು: ಕೈ ಅಥವಾ ದೀಪವನ್ನು ಸರಿಸಿ",
  msg_glare: "ವಸ್ತುವಿನ ಮೇಲೆ ಹೊಳಪು: ವಸ್ತು ಅಥವಾ ದೀಪವನ್ನು ಸ್ವಲ್ಪ ಓರೆ ಮಾಡಿ",
  msg_decode: "ಫೋಟೋ ಓದಲಾಗಲಿಲ್ಲ: ಮತ್ತೆ ಫೋಟೋ ತೆಗೆಯಿರಿ",
  msg_steady: "ಕ್ಯಾಮೆರಾವನ್ನು ಅಲುಗಾಡದೆ ಹಿಡಿಯಿರಿ",
  verdict_pass: "ಪಾಸ್",
  verdict_fail: "ಫೇಲ್",
  verdict_unsure: "ಖಚಿತವಿಲ್ಲ: ನೀವು ನಿರ್ಧರಿಸಿ",
  verdict_rejected: "ಮತ್ತೆ ಫೋಟೋ ತೆಗೆಯಿರಿ",
  score: "ಸ್ಕೋರ್",
  chooseDefect: "ದೋಷ ಯಾವುದು?",
  defect_stain: "ಕಲೆ",
  defect_tear: "ಹರಿದಿದೆ",
  defect_scratch: "ಗೀರು",
  defect_crease: "ಮಡಿಕೆ",
  notADefect: "ದೋಷವಲ್ಲವೇ? ಪಾಸ್ ಮಾಡಿ",
  unsureAsk: "ಗಮನವಿಟ್ಟು ನೋಡಿ. ಈ ವಸ್ತು ಸರಿಯಾಗಿದೆಯೇ?",
  good: "ಸರಿ: ಪಾಸ್",
  bad: "ದೋಷವಿದೆ: ಫೇಲ್",
  reason: "ಕಾರಣ",
  reason_shadow: "ಕೇವಲ ಬೆಳಕು ಅಥವಾ ನೆರಳು",
  reason_dust: "ಧೂಳು ಅಥವಾ ನಾರು, ವಸ್ತುವಿನಲ್ಲಿ ಅಲ್ಲ",
  reason_real: "ನಿಜವಾದ ದೋಷ",
  reason_print: "ಮುದ್ರಣ ಅಥವಾ ವಿನ್ಯಾಸದ ಭಾಗ",
  save: "ಉಳಿಸಿ",
  saved: "ದಾಖಲೆಯಲ್ಲಿ ಉಳಿಸಲಾಗಿದೆ",
  nextItem: "ಮುಂದಿನ ವಸ್ತು",
  pending: "ನಿಮ್ಮ ನಿರ್ಧಾರಕ್ಕಾಗಿ ಕಾಯುತ್ತಿದೆ",
  ruleSays: "ಖರೀದಿದಾರರ ನಿಯಮ",
  rule_reject: "ತಿರಸ್ಕರಿಸಿ",
  rule_accept: "ಮಿತಿಯೊಳಗೆ: ಸ್ವೀಕರಿಸಿ",
  rule_flag: "ಈ ಪ್ರಕಾರಕ್ಕೆ ನಿಯಮವಿಲ್ಲ: ಮಾಲೀಕರಿಗಾಗಿ ಗುರುತಿಸಲಾಗಿದೆ",
  batchClosed: "ಈ ಬ್ಯಾಚ್ ಸ್ಕ್ಯಾನ್‌ಗೆ ಮುಚ್ಚಲಾಗಿದೆ.",
  tryAgain: "ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ",
  msg_lot: "ಲಾಟ್ ಕಾರ್ಡ್‌ನಲ್ಲಿ {code} ಇದೆ; ಈ ಬ್ಯಾಚ್ {lot}: ವಸ್ತು ಇದೇ ಲಾಟ್‌ನದ್ದೇ ಎಂದು ಪರಿಶೀಲಿಸಿ",
  msg_dup: "ಇದೇ ಫೋಟೋವನ್ನು ವಸ್ತು {serial} ಗಾಗಿ ಈಗಾಗಲೇ ಕಳುಹಿಸಲಾಗಿದೆ: ಈ ವಸ್ತುವಿನ ಫೋಟೋವನ್ನು ಮತ್ತೆ ತೆಗೆಯಿರಿ",
};

export const TEXT: Record<Lang, Record<Key, string>> = { en, hi, kn };

// The server's quality-gate messages (backend/app/services/capture/quality_gate.py MSG), so a
// rejected frame is shown in the operator's language. Unknown messages are shown as sent.
const SERVER_MSG: Record<string, Key> = {
  "The photo could not be read: capture again": "msg_decode",
  "Gray card not visible: keep it in its corner of the frame": "msg_card",
  "Too bright: the gray card is washed out. Lower the light or move it away": "msg_clipped",
  "Hold still or wipe the lens: the photo is blurred": "msg_sharp",
  "Too dark: add light or move closer to the lamp": "msg_dark",
  "Too bright: lower the light or move it away": "msg_bright",
  "Colour cast: check the light (use the white lamp, not coloured light)": "msg_colour",
  "Shadow across the item: move your hand or the light": "msg_shadow",
  "Glare over the item: tilt the item or the lamp": "msg_glare",
};

// Warnings with values in them (backend/app/services/scans.py MSG_LOT_PREFIX / MSG_DUP_PREFIX).
const SERVER_PATTERNS: [RegExp, Key, string[]][] = [
  [/^Lot card shows (\S+); this batch is (\S+):/, "msg_lot", ["code", "lot"]],
  [/^The same photo was already sent for item (\S+):/, "msg_dup", ["serial"]],
];

/** The text key of a server quality-gate message, or null (for the spoken prompt). */
export function serverKey(message: string | undefined): Key | null {
  return message ? SERVER_MSG[message] ?? null : null;
}

export function serverMessage(lang: Lang, message: string): string {
  const key = SERVER_MSG[message];
  if (key) return TEXT[lang][key];
  for (const [re, k, names] of SERVER_PATTERNS) {
    const m = re.exec(message);
    if (m) return names.reduce((s, n, i) => s.replace(`{${n}}`, m[i + 1]), TEXT[lang][k]);
  }
  return message;
}

const STORE = "inspect-chain.operator-lang";

export function useLang() {
  const [lang, setLangState] = useState<Lang>(() => {
    try {
      const v = localStorage.getItem(STORE);
      return v === "hi" || v === "kn" ? v : "en";
    } catch {
      return "en";
    }
  });
  const setLang = useCallback((l: Lang) => {
    setLangState(l);
    try {
      localStorage.setItem(STORE, l);
    } catch {
      /* not remembered: fine */
    }
  }, []);
  const t = useCallback((k: Key) => TEXT[lang][k], [lang]);
  return { lang, setLang, t };
}
