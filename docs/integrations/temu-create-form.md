# TEMU Create Product form
- Authenticated JV exact-KID inventory availability controls local editing;
  send-mode failure or OFF only disables local-pending submission. Leaving
  the tab and coming back retains the in-memory draft; no draft is persisted
  and opening/editing does not allocate a barcode. An unauthorized/non-JV
  snapshot does not provide editing or submission authority.
- Standard visual description editor is preview-only for TEMU. Its frame
  receives HTML-escaped plain text, pastes plain text, refuses image/markup
  drag/drop, and only normalized text is sent in the existing v1.6 draft.
- Standard gallery: previews, delete, selection, order and local browser
  files. Blob previews are never sent to a marketplace. Replace local-only
  or broken images with accessible HTTPS sources; use the optional
  single-image link control. No upload/write is performed while drafting.
- Search only the seller's authenticated verified cache tree, require a
  named selectable leaf and matching schema version. Cache unavailable
  means explicit unavailable state, no guessed ID/category/attributes.
  Only required authoritative finite-option attributes with no dependency
  or unit are selectable here. Unsupported required rules visibly block.
- Remaining technically required 1.6 inputs (including VAT, origin, package
  and variant) are grouped, not removed from the server contract. VAT has
  no confirmed editor rate source yet; do not guess or silently default.
  TEMU EAN and inventory quantity remain read-only. Optionally require
  fewer fields only after provider and consumer validate the same rules.
- No default flags or runtime authorization were changed. Success is a
  local WareHub pending intent, not TEMUFLOW acceptance or publication.
