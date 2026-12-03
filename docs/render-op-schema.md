# Render op schema

Version 1. Preview and full export both run this list in order through `apply_ops`. An op the engine does not know is skipped and named in `problems`. It is not dropped silently.

An edit document is:

```json
{
  "version": 1,
  "ops": [],
  "history": [{"at": "2026-12-03T00:00:00Z", "ops": []}]
}
```

Each op is:

```json
{
  "id": "string, optional",
  "scope": "photo | slot | background",
  "op": "name",
  "params": {}
}
```

`scope` and `op` are required. Unknown `scope` or `op` is a problem. Parameters outside the ranges below are clamped and mentioned in `problems`.

## Photo ops

Applied to the photograph before it is masked into the slot.

| op | params | effect |
|---|---|---|
| `transform` | `rotate` degrees, `flip` `none` \| `horizontal` \| `vertical` | Rotate then flip. |
| `crop` | `x`, `y`, `w`, `h` in source pixels, all >= 0 | Crop. A box outside the image is a problem and is not applied. |
| `exposure` | `stops` from -3 to 3 | Multiply RGB by `2^stops`. |
| `contrast` | `amount` from -1 to 1 | 0 leaves pixels unchanged. |
| `highlights` | `amount` from -1 to 1 | Affects pixels above mid grey. |
| `shadows` | `amount` from -1 to 1 | Affects pixels below mid grey. |
| `white_balance` | `temperature` from -1 (cool) to 1 (warm) | Scales red and blue. |
| `saturation` | `amount` from -1 to 1 | -1 is grey. |
| `vibrance` | `amount` from -1 to 1 | Saturation that moves dull colors more than already-saturated ones. |
| `curves` | `points` list of `{ "x": 0-1, "y": 0-1 }`, at least two | Channel curve. One curve for all channels. |
| `levels` | `black` 0-1, `white` 0-1, `gamma` 0.1-3 | Levels. `white` must be greater than `black`. |
| `hsl` | `hue` -180 to 180 degrees, `saturation` -1 to 1, `lightness` -1 to 1 | HSL shift. |
| `black_and_white` | `style` `neutral` \| `matte` | Luminance. `matte` lifts the black point. |
| `tint` | `mode` `sepia` \| `duotone` \| `tint`, optional `rgb` `[r,g,b]` | Recolors a grayscale image. Default sepia is `[112, 66, 20]`. |
| `sharpen` | `amount` 0-2, `radius` pixels 0.5-5 | Unsharp mask. |
| `denoise` | `radius` pixels 0-3 | Mild median/blur. |
| `vignette` | `amount` 0-1 | Darkens corners. |
| `blur` | `radius` pixels 0-20 | Gaussian-style box blur. |
| `heal` | `from` `{x,y}`, `to` `{x,y}`, `radius` pixels | Copies the patch at `from` onto `to`. |
| `clone` | same as `heal` | Same pixel copy. Named separately so the history can tell them apart. |
| `spot` | `at` `{x,y}`, `radius` | Fills a spot with the median of the ring around it. |

## Slot ops

Applied when the photograph is placed in the frame.

| op | params | effect |
|---|---|---|
| `shape` | `kind` `rect` \| `round` \| `ellipse` | Mask. |
| `radius` | `px` | Corner radius when `kind` is `round`. |
| `border` | `px`, `rgb` `[r,g,b]` | Stroke inside the frame. |
| `shadow` | `dx`, `dy`, `blur`, `opacity` 0-1 | Drop shadow behind the frame. |
| `opacity` | `amount` 0-1 | Slot opacity. |
| `blend` | `mode` `normal` \| `multiply` \| `screen` | Blend onto the page. |

## Background ops

| op | params | effect |
|---|---|---|
| `color` | `rgb` `[r,g,b]` | Flat page color. |
| `gradient` | `start` `[r,g,b]`, `end` `[r,g,b]`, `angle` degrees | Linear gradient. |
| `texture` | `kind` `none` \| `paper` | A light noise texture. |
| `image` | not fetched by this service | Named in `problems` until a file is supplied as the base image. |
| `blur` | `radius` | Blurs the background that is already drawn. |
| `opacity` | `amount` 0-1 | Background opacity over white. |

## Treatment presets

A slot `treatment` list becomes photo ops, in this order: color, temperature, brightness, contrast, vignette, then slot border and opacity. The mapping is fixed so the Slot rules preview and the export cannot drift.

| Token | Ops |
|---|---|
| `black_and_white` | `black_and_white` style `neutral` |
| `grayscale` | `black_and_white` style `neutral` |
| `matte_bw` | `black_and_white` style `matte` |
| `sepia` | `tint` mode `sepia` |
| `duotone` | `tint` mode `duotone` |
| `tint` | `tint` mode `tint` |
| `warm` | `white_balance` temperature `0.45` |
| `cool` | `white_balance` temperature `-0.45` |
| `bright` | `exposure` stops `0.35` |
| `dark` | `exposure` stops `-0.35` |
| `high_contrast` | `contrast` amount `0.45` |
| `soft` | `contrast` amount `-0.35` |
| `vignette` | `vignette` amount `0.55` |
| `border` | slot `border` 8 px |
| `border_thin` | slot `border` 3 px |
| `border_thick` | slot `border` 18 px |
| `opacity:<n>` | slot `opacity` `n` |

`color` adds no op. Two tokens in one group, or a token with no row here, produce a problem and add no op for that token.
