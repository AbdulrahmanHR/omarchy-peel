# Tool options contract (registry ↔ `peel-tool` ↔ `peel config` ↔ Options card ↔ Panel)

Tools on the Tools wheel take options: how to split a PDF, which pages, the rotation angle, and so on.
One schema file, `registry/tool-options.json`, is read by both `bin/peel` (to store defaults) and
`bin/peel-tool` (to validate and run). Nothing else hard-codes the field list.

## Schema: `registry/tool-options.json`

```json
{
  "version": 1,
  "fields": [
    { "key": "split-pdf.every", "tool": "split-pdf", "label": "Pages per file", "type": "integer", "default": 2,
      "min": 1, "max": 500, "step": 1, "unit": "", "remember": true,
      "showWhen": { "key": "split-pdf.mode", "in": ["every"] } },
    { "key": "split-pdf.pages", "tool": "split-pdf", "label": "Pages", "type": "pages", "default": "",
      "remember": false, "placeholder": "All pages, or e.g. 1-3, 5, 8-end" }
  ]
}
```

Every field has `key` (`<tool id>.<name>`, or `ask` for the one global field), `tool` (a tool id, or `""`
for global), `label`, `type`, `default` and `remember`. Optional:

- `description`, `placeholder`
- `showWhen` (`{key, in: [values]}`): show only while that field's value is one of `in`
- `kinds` (`["pdf"]`): show only when every selected file is of one of these kinds (from
  `peel-tool info`); the backend ignores the option for other kinds
- `perFile: true`: one value per file, given as `KEY.<i>`, where `<i>` is the 1-based position in the FILE list

| type | extra keys | value |
|---|---|---|
| `integer` | `min`, `max`, `step`, `unit` | int in range |
| `enum` | `choices: [{value, label}]` | one of the values (ints stay ints) |
| `boolean` | — | `true` / `false` |
| `pages` | `placeholder` | a page selection string, grammar below; `""` means all pages |

`remember: false` fields are per run only: `peel config set` refuses them, the Panel never lists them.

### Fields

| key | type | default | choices / range | remember |
|---|---|---|---|---|
| `ask` | enum | `pdf` | `pdf` (Split and Merge PDFs), `always` (Every tool with options), `never` (use saved settings) | yes |
| `split-pdf.mode` | enum | `each` | each, every, parts, ranges, extract, remove | yes |
| `split-pdf.every` | integer | 2 | 1–500, shown when mode = every | yes |
| `split-pdf.parts` | integer | 2 | 2–100, shown when mode = parts | yes |
| `split-pdf.pages` | pages | `""` | — | **no** |
| `split-pdf.folder` | boolean | false | — | yes |
| `merge-pdf.mode` | enum | `append` | append (One after another), insert (Insert into the first PDF) | yes |
| `merge-pdf.at` | integer | 0 | 0–99999, shown when mode = insert | **no** |
| `merge-pdf.pages` | pages, per file | `""` | — | **no** |
| `rotate.angle` | enum | 90 | 90 (clockwise), 180, 270 (90° counter-clockwise) | yes |
| `rotate.pages` | pages, PDFs only | `""` | — | **no** |
| `resize-half.scale` | enum | 50 | 25, 50, 75 (percent) | yes |
| `compress.level` | enum | `medium` | light, medium, strong | yes |
| `snapshot.at` | integer | 10 | 0–100, step 5, unit `%` (position in the video) | yes |
| `trim-silence.threshold` | enum | -50 | -60, -50, -40 (dB) | yes |

A saved `ask` value of `split`, the old name of `pdf`, loads as `pdf`.

### Page selection grammar (`pages` type)

- Comma-separated items; spaces are ignored. Empty string = all pages.
- Item: `N`, `N-M`, `N-end`, `end`, `odd` or `even`. `last` is an alias of `end`. N, M are integers ≥ 1.
- `N-M` with N > M is a reversed range.
- `N-M:K` / `N-end:K` takes every K-th page of the range, K ≥ 1.
- At most 200 items and 500 characters. Anything else is a syntax error.
- Resolved against the PDF's page count at check/run time. A page past the end is an error
  (`page 14 is past the end (12 pages)`).
- A selection that matches no page is an error that writes nothing (`no page matches "even" (1 page)`),
  for split, rotate and merge alike. In `ranges` mode every single item must match a page.
- At most 10000 page references; merging counts the selections of all files together.
- The backend resolves the selection to page numbers and builds qpdf ranges from integers only.
  The user's text never reaches an argv.

## Tools

### Split PDF (pages = the resolved selection, or all pages)

| mode | outputs |
|---|---|
| `each` | one PDF per selected page |
| `every` | the selected pages in order, in groups of `split-pdf.every` |
| `parts` | the selected pages in `split-pdf.parts` near-equal chunks; earlier chunks get the extra page |
| `ranges` | one PDF per comma item of `pages` (needs a non-empty `pages`) |
| `extract` | one PDF with the selected pages in the given order (needs a non-empty `pages`) |
| `remove` | one PDF with every page except the selected ones (needs a non-empty `pages`) |

Output names: one page → `doc (page 5).pdf`; contiguous ascending → `doc (pages 1-3).pdf`; anything
else → `doc (selected pages).pdf` for extract and remove, `doc (part K).pdf` (K = 1-based output index)
otherwise. More than 2000 outputs is an error.

With `split-pdf.folder`, a run that makes more than one file puts them in a new folder `doc (split)`,
or `doc (split) (1)` when taken. On failure the partial outputs and the empty folder are removed.

### Merge PDFs

- The order is the order of the FILE arguments; no option carries it.
- `append`: file 1's selected pages, then file 2's, and so on.
- `insert`: the first file is the base. The other files' selected pages go in after the
  `merge-pdf.at`-th page of the base's selection (0 = before its first page).
- `merge-pdf.pages.<i>=SPEC` selects pages of file `<i>`; absent = all its pages.
- The output is `<first file stem> (merged).pdf`. Errors name the file:
  `b.pdf: page 9 is past the end (4 pages)`.

### The others

- `resize-half`: the output is `name (half)` at 50%, `name (25%)` or `name (75%)` otherwise. Video sides are
  rounded down to even numbers.
- `compress.level`: image `-quality` 85 / 75 / 60 with max side 3840 / 2560 / 1920; video CRF (x264)
  23 / 28 / 33, VP9 +10; lossy audio 160k / 128k / 96k (Opus and OGG 128k / 96k / 64k);
  PDF `/printer` / `/ebook` / `/screen`. Lossless audio is skipped.
- `compress`, `resize-half` and `rotate` re-encode video, and turn `.avi` and `.wmv` into `.mp4`. Every other
  format keeps its own.
- `rotate` turns all pages of a PDF, or only `rotate.pages`.
- `snapshot.at`: seconds = duration × at / 100, clamped to `duration − 0.1` so 100% still yields a frame.
- `trim-silence.threshold`: the level below which sound at either end counts as silence.

## `peel-tool`

```
peel-tool targets --json -- FILE...
  {"tools": [{"id": "split-pdf", "label": "Split pages", "options": ["split-pdf.mode", ...], "ask": true}, ...],
   "missing": []}
peel-tool info --json -- FILE...
  {"files": [{"path": "/abs/doc.pdf", "kind": "pdf", "pages": 12}]}
peel-tool check --json --tool ID [--opt KEY=VALUE]... -- FILE...
  {"ok": true, "error": "", "outputs": 4, "summary": "4 PDFs: pages 1-3, 4-6, 7-9, 10-12"}
  {"ok": false, "error": "doc.pdf: page 14 is past the end (12 pages)", "outputs": 0, "summary": ""}
peel-tool run --tool ID [--opt KEY=VALUE]... [--progress] [--notify] -- FILE...
```

- `targets`: `options` lists the field keys of that tool; `missing` names the programs whose absence rules
  tools out. `ask` is true when the card should open: `ask` is `always` and the tool has options, or `pdf` and
  the tool is `split-pdf` or `merge-pdf`. It is also true for `split-pdf` whenever the saved mode is `ranges`,
  `extract` or `remove`, since those need pages.
- `info`: `pages` is only there for PDFs; a PDF that cannot be read has `error` instead.
- `--opt` keys must belong to `--tool`; values are parsed like `peel config set`. For `run`, an unknown key
  or a bad value exits 1 with one line on stderr before any work; for `check` it gives `ok: false` (exit 0).
- An option not given falls back to the saved value (`config.tools`), then the field default.
- `check` never writes a file. With several FILEs the summary describes the first and `outputs` is the
  total. An error in a file is reported as `<name>: <message>`.
- `summary` is plain text of at most 120 characters; long lists are cut with "…".
- A missing program is an error that names it (`ffprobe is not installed`). Video and audio tools need
  both `ffmpeg` and `ffprobe`.
- SIGTERM, SIGINT and SIGHUP end `run` through the normal cleanup, with no partial outputs left. The same
  happens when the program that started it is killed.
- With `--progress`, each file gives `start`, `progress`, then `done`, `skipped` or `error`; `finished`
  comes last.

## `peel config`

- `config.json` has `"tools": {}`: a flat map of overrides keyed by field key (absent = default),
  same rules as `advanced` (bad entries warn on stderr and are dropped on load).
- `peel config --json` has `options.tools` (the schema's `fields`, unchanged) and `effectiveTools`
  (every `remember: true` field: override ?? default).
- `peel config set tools.<key> VALUE`; `default` removes the override; `remember: false` keys and
  unknown keys exit 1 with a one-line message.

## UI

- **Options card**: picking a tool whose `ask` is true opens a card at the wheel instead of running, after
  a drop too. It shows the tool, the file name or count, the page count of a PDF, one row per visible field,
  the live `check` summary or error, a "Remember these settings" checkbox (saves the `remember` fields) and
  Run / Cancel. Enums with up to 6 choices are chips, longer ones a stepper. It is prefilled from
  `effectiveTools`.
- Enter runs, or waits for a pending `check` and runs if it is ok; Esc cancels; Tab and Shift+Tab move
  between controls; arrows change the focused one.
- `pages` boxes have quick picks: All, Odd, Even. More than 50 outputs shows a warning.
- For `merge-pdf` the card lists the files, each with its page count and its own pages box. Up/Down select a
  file, Alt or Ctrl with Up/Down move it, and there are chips to sort by name and to reverse. Moving a file
  runs `check` again, since the first file is the base.
- **Wheel**: a tool whose `ask` is true has "…" after its label. In keyboard mode Shift+Enter opens the card
  for any tool that has options.
- **Panel**: "Tool options" lists the `remember` fields grouped by tool, with a reset per field and for all.
