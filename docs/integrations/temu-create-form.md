# TEMU Create Product form
- Authenticated JV exact-KID inventory availability controls local editing;
  send-mode failure or OFF only disables local-pending submission. Leaving
  the tab and coming back retains the in-memory draft; no draft is persisted
  and opening/editing does not allocate a barcode. An unauthorized/non-JV
  snapshot does not provide editing or submission authority.
- Standard visual description editor is preview-only for TEMU. Its frame
  receives HTML-escaped plain text, pastes plain text, refuses image/markup
  drag/drop, and only normalized text is sent in the existing v1.6 draft.
- Standard gallery: previews, delete, selection and order. Explicitly
  selecting image files uploads through the existing authenticated WareHub
  image service; merely opening or editing the draft uploads nothing. Only
  confirmed HTTPS links enter the draft, and the form never retries a
  failed upload automatically. Broken photos must be removed or replaced.
- Search only the seller's authenticated verified cache tree, require a
  named selectable leaf and matching schema version. Cache unavailable
  means explicit unavailable state, no guessed ID/category/attributes.
  Tree and schema observations expire after seven days. Only required
  attributes normalized by the server as verified single-select with no
  dependency or unit are editable. Unknown controls or constraint shapes
  visibly block submission. Both entry points bind the exact current
  category schema version for server admission.
- Remaining technically required 1.6 inputs (including VAT, origin, package
  and variant) are grouped, not removed from the server contract. VAT has
  no confirmed editor rate source yet; do not guess or silently default.
  TEMU EAN and inventory quantity remain read-only. Optionally require
  fewer fields only after provider and consumer validate the same rules.
- No default flags or runtime authorization were changed. Success is a
  local WareHub pending intent, not TEMUFLOW acceptance or publication.
