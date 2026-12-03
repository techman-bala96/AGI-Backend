# Template authoring

A designer does not have to encode people and subjects in layer names. Draw the photo windows in Photoshop. After upload, the admin Slot rules screen is where those rules are set. Layer names and the AGIb block are still read, and they remain the only information the file itself can carry.

This is the current reader, as implemented in `ATU-Backend/app/slot_instruction_parser.py` and `app/template_library/spread_library.py`.

## What the upload reads

For each layer, in this order:

1. If the layer has a Photoshop tagged block whose key is the four bytes `AGIb` and the payload is JSON, that JSON becomes the slot brief. The reader sets `source` to `layer_metadata`. This wins over the layer name for the fields it understands.
2. Otherwise, if the layer name is a slot name, the name is parsed and `source` is `layer_name`.
3. Otherwise, if the layer is a Photoshop shape placeholder and its shorter side is at least 200 pixels, it becomes a slot with `source` `shape_frame` and `needs_briefing` true. No people, subjects, or required flag are invented.

A layer is a slot name when it starts with `slot-` or `slot_`, or when the part before `|` or `__` is `Frame N`, `Photo N`, `Placeholder N`, or `PBDTPL-N`. Those industry names are stored as `slot-frame-01`, `slot-frame-02`, and so on.

These shape names are slots: `Rectangle N`, `Rectangle N copy M`, `Ellipse N`, `Polygon N`, `Rounded Rectangle N`, `Custom Shape N`.

Groups named like Background, Ornaments, Text & Titles, or `[02] PHOTO FRAMES` are not slots. A child layer named `instr-*`, `instruction-*`, `note-*`, or `brief-*` contributes free text only.

## Layer-name tags

Two spellings are accepted. Keys are case-insensitive.

Underscore form:

```
slot-reception-entrance__scene=entrance__roles=bride+groom__faces=2__pose=full_body__req=required__shot=portrait__chapter=entrance__exclude=photographer
```

Pipe form:

```
slot-reception-entrance | scene:entrance | roles:bride, groom | faces:2 | pose:full_body | req:required | shot:portrait | The couple at the entrance
```

The text after the last pipe, when it is not a `key:value` pair, is the free-text instruction.

| Tag | Example | Stored as |
|---|---|---|
| `scene` | `entrance`, `thaali`, `cake` | `scene_type` |
| `roles`, `role`, `include` | `bride+groom` or `bride, groom` | `must_include_roles` |
| `exclude` | `photographer` | `must_exclude_roles` |
| `faces`, `face`, `count` | `2`, `2-4`, `5+` | `min_faces`, `max_faces` |
| `pose` | `full_body`, `half_body`, `close_up` | `pose_type` |
| `req`, `requirement` | `required`, `optional` | `requirement` |
| `shot`, `shot_type` | `portrait`, `candid`, `ritual`, `detail` | `shot_type` |
| `objects`, `object`, `obj` | `vilakku+flowers` | `required_objects` |
| `chapter` | `reception` | `chapter` |
| `note`, `text` | any sentence | free text |

`slot-<chapter>-<scene>` also fills chapter and scene when those tags are omitted and the first word is a known chapter (`wedding`, `reception`, `engagement`, `birthday`, `maternity`, `baby_shower`, `valaikappu`, `annaprasanam`, `retirement`, `corporate`, `anniversary`, `housewarming`, `upanayanam`, and the aliases in `KNOWN_CHAPTERS`).

A slug that the role list does not already know is kept as a lowercase key. The Slot rules screen then reports it if it is not in that event's face registry.

## AGIb block

The block is JSON on the layer. The reader uses these keys and ignores the rest:

| JSON key | Meaning |
|---|---|
| `roles` | People who must be in the slot. Keys from the event face registry. |
| `exclude` | People who must not be in the slot. |
| `objects` | Subject tags that must all be visible, such as `vilakku` and `flowers`. |
| `min_faces`, `max_faces` | Face count. |
| `scene_type` | Scene key. |
| `chapter` | Story chapter key. |
| `pose_type` | `full_body`, `half_body`, or `close_up`. |
| `instruction` | Sentence shown to the editor. |
| `requirement` | `required` or `optional`. |
| `shot_type` | `portrait`, `candid`, `ritual`, or `detail`. |
| `slot_name` | Overrides the name taken from the layer. |

The built-in library writer also puts `crosses_gutter`, `fold_ratio`, `mask`, and `compound` (`op` of `union` or `subtract`) into the same JSON. The current ingest does **not** copy those four into the slot brief. Fold is noticed only when the word "fold" appears in the instruction text, and a compound is noticed only when the extracted slot lists `overlaps_with`. Set fold and compound in the Slot rules screen; that is the supported way.

## Worked example: wedding entrance

Layer name, nothing else required:

```
slot-wedding-entrance__roles=bride+groom__faces=2__pose=full_body__req=required__shot=portrait__exclude=photographer
```

The same facts as an AGIb block, which overrides the name if both exist:

```json
{
  "slot_name": "slot-wedding-entrance",
  "roles": ["bride", "groom"],
  "exclude": ["photographer"],
  "min_faces": 2,
  "max_faces": 2,
  "pose_type": "full_body",
  "requirement": "required",
  "shot_type": "portrait",
  "scene_type": "entrance",
  "chapter": "entrance",
  "instruction": "The couple at the entrance."
}
```

`bride` and `groom` come from the wedding face registry. The slot is required. It is not a subject-tag slot.

## Worked example: vilakku and flowers

A detail window that must show both the lamp and the flowers, the whole objects, with no people:

```
slot-wedding-vilakku__objects=vilakku+flowers__faces=0__req=required__shot=detail
```

AGIb form:

```json
{
  "slot_name": "slot-wedding-vilakku",
  "roles": [],
  "objects": ["vilakku", "flowers"],
  "min_faces": 0,
  "max_faces": 0,
  "requirement": "required",
  "shot_type": "detail",
  "instruction": "The lamp and the flowers, both fully visible."
}
```

`shot_type: detail` marks a whole-object slot. Both tags are required together. A photograph of flowers alone does not satisfy it.

A designer who would rather not type that name draws `Rectangle 3` at the right size. The upload shows an empty slot (`read_from: shape`). The Slot rules screen then sets Required, shot type Detail, and the subject tags `vilakku` and `flowers`. Those saved values override the empty shape brief.

## Slot rules screen

After upload, open the set and load `GET /api/v1/admin/template-sets/{id}/slot-rules`.

The screen is one page per PSD. Show the thumbnail. Draw each slot's `highlight` (`x_pct`, `y_pct`, `w_pct`, `h_pct`) as a rectangle on that image. Selecting a rectangle opens its rule.

For each field show the effective value, and a mark for `field_sources`:

| Source | Meaning |
|---|---|
| `layer_name` | Read from the layer name. |
| `agib` | Read from the AGIb block. |
| `geometry` | The frame itself crosses the page fold. |
| `shape` or `empty` | Nothing was authored. The admin needs to fill it. |
| `ui` | Saved from this screen. This value is the one album fill uses. |

Controls, filled from `vocabulary` so the list follows the set's event:

- People roles and excluded roles, multi-select from `vocabulary.roles`.
- Required or Optional.
- Subject tags, multi-select from `vocabulary.subject_tags`. An "add tag" box sends a new slug in `extra_subject_tags`.
- Compound op: `none`, `union`, or `subtract`.
- Shot type and pose, optional.
- Crosses fold, a checkbox. If it is on and the frame does not cross the centre, the save response explains that in a sentence.

Save with `PUT /api/v1/admin/template-sets/{id}/slot-rules`. The set `version` increases. Problems come back as `problems`, each one a sentence that names the file and the slot. A published set with new problems returns to draft.

Bulk edit: download `GET .../slot-rules.csv` or `GET .../slot-rules.json`, edit, and `POST .../slot-rules/import` as a file upload.

The frontend route to add, next to the set page on AGI-Frontend PR #7, is `/admin/template-sets/[id]/rules`. It calls only these endpoints. Designers, clients, and event owners are not given the link; the API returns 403 for anyone who is not `ADMIN`.
