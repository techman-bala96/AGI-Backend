# Slot treatment and review editor

Plan for image treatment on a slot, fast handling of large originals, and a review editor whose preview and export use one renderer. The op list the UI agent codes against is `docs/render-op-schema.md`.

## Architecture

Two different facts live on a slot.

- Content is who or what the photograph must show: roles, Required or Optional, subject tags, compound op, fold. That is already read from the layer name or the AGIb block and can be overridden in Slot rules.
- Treatment is how the placed photograph must look: black and white, sepia, warm, vignette, and the rest. It is a separate field, `treatment`. It is not mixed into roles or subject tags.

Pipeline order is fixed.

1. Read slot content.
2. Pick a photograph.
3. Place it and run the quality gate (subject match, no head cut, no duplicate, whole object visible, dpi).
4. Only then read `treatment`, turn it into an ordered list of render ops, and store those ops on the placement. The original file is not rewritten.

Preview and final export both call `apply_ops`. Preview passes a proxy whose long side is 1600 pixels. Export passes the original pixels. Color treatments are per pixel, so a downscaled export matches the preview. Sharpen and blur radii are in pixels, so those two are not claimed to be pixel-identical between proxy and full resolution. The op list and the parameters are the same list.

Unknown treatment tokens and two tokens from the same group (sepia together with black and white, warm together with cool) are returned as sentences. They are stored so the admin can see them, and they are not applied.

## Data model

On the PSD, `treatment` is its own AGIb key, a list of tokens. The layer-name tag is `treatment=sepia+vignette`. The slot-rules override key is `treatment`, a list, separate from `roles` and `subject_tags`.

Built-in groups, one token each:

| Group | Tokens |
|---|---|
| color | `color`, `black_and_white`, `matte_bw`, `grayscale`, `sepia`, `duotone`, `tint` |
| temperature | `warm`, `cool` |
| contrast | `high_contrast`, `soft` |
| brightness | `bright`, `dark` |
| vignette | `vignette` |
| border | `border`, `border_thin`, `border_thick` |
| opacity | `opacity:<0-1>` |

An admin may add a slug. It is saved on the set as an extra treatment token. If it is not in the groups above, the sentence says it has no renderer yet.

A placement stores:

```json
{
  "crop": {"x": 0, "y": 0, "w": 100, "h": 100},
  "treatment": ["sepia", "vignette"],
  "ops": [{"id": "treatment-sepia", "scope": "photo", "op": "tint", "params": {"mode": "sepia"}}],
  "source_sha256": "…",
  "original_untouched": true
}
```

Album review edits are one document, stored at `storage/edit-documents/{album_id}.json` and returned by the edits API:

```json
{
  "version": 1,
  "ops": [],
  "history": [{"at": "ISO-8601", "ops": []}]
}
```

Derivatives are files named by the SHA-256 of the original bytes. A second upload of the same bytes reuses the proxy, the hash, and any cached tags. Faces and embeddings already stored against that hash are not recomputed by this cache; the cache records that the derivative exists.

## API

Slot rules stay at `GET` and `PUT /api/v1/admin/template-sets/{id}/slot-rules`. `treatment` is one more key on each slot. CSV and JSON export include that column.

Render, no album required, so the UI and the tests can call the engine directly:

- `GET /api/v1/render/ops` returns the op schema.
- `POST /api/v1/render` is multipart: `image` plus `ops` (JSON array) and query `target=preview|full`. The response is an image. `problems` is a response header `X-Render-Problems` when a token or op is unknown.

Album history:

- `GET /api/v1/albums/{album_id}/edits`
- `PUT /api/v1/albums/{album_id}/edits` body `{ "ops": [ ... ] }`

Uploads of large originals:

- `POST /api/v1/albums/{album_id}/uploads` body `{ "filename", "size", "sha256" }` returns `{ "upload_id", "chunk_size" }`. If the hash is already cached, `already_processed` is true and no bytes are required.
- `PUT /api/v1/albums/{album_id}/uploads/{upload_id}` raw body, header `X-Chunk-Index`.
- `POST /api/v1/albums/{album_id}/uploads/{upload_id}/complete` writes the proxy and returns `{ "sha256", "proxy_path", "cached" }`.

## Performance budget

These are targets, not measurements. Measured numbers come only from `python -m scripts.benchmark_derivatives`.

- Matching, tagging, face detection, and the UI read a proxy of long side 1600. The UI thumbnail is long side 800.
- Full resolution is used only when `target=full`.
- Unchanged bytes (same SHA-256) do not rebuild the proxy.
- Chunk size is 5 MiB.
- RAW is attempted only when `rawpy` imports. If it does not, the report says RAW is unavailable. It is not claimed.

## Test plan

- A treatment list is parsed from a layer-name token, an AGIb list, and a slot-rules override. The override wins. Content fields are unchanged.
- Sepia plus black and white, and an unknown token, produce sentences and do not produce ops.
- Applying sepia returns a new image. The source array is unchanged.
- Preview and a downscaled full render of a color treatment match within a small per-channel error.
- The same bytes hashed twice hit the derivative cache.
- A chunked upload reassembles the original bytes.
- The benchmark script prints photos per second, wall time for 100 and for 500, and peak traced memory. Those printed numbers are the only ones cited.

## Accuracy

The placement gate is unchanged: subject match, no head cut, no duplicate, whole object, dpi. Treatment is a later step and has its own pass/fail counts. This plan does not claim that the photo quality gate is 100 percent. A count is claimed only when a test or the gate function returns it.
