---
name: show-compiler
description: Use when changing lightshow.shows (show model, cue timeline compiler) or tests/test_shows_compiler.py.
metadata:
  tracked_globs: "src/lightshow/shows/model.py src/lightshow/shows/compiler.py src/lightshow/shows/__init__.py tests/test_shows_compiler.py"
---
# Show model and cue compiler

`model.py` and `compiler.py` are pure Python with no I/O; `store.py` in the same package declares
the SQLite row a show is saved in (see the `lightshow-show-storage` skill) and opens no
connection either. Everything is re-exported by `lightshow/shows/__init__.py`: anything new — in
either group — must be added to the imports there and to `__all__` (callers and tests import from
`lightshow.shows`). Importing `lightshow.shows` therefore also imports SQLModel and registers the
`shows` table in `SQLModel.metadata` (which is why `db.py` imports `ShowRecord`).

Persistence goes through the model: a show is stored as `Show.model_dump(mode="json")` and read
back with `Show.model_validate`, so every field and effect must stay JSON round-trippable, and
renaming or removing a field or an effect `type` breaks already-stored rows (`show_of` raises).

## Model (`model.py`, Pydantic v2)

- Effects: `OnEffect`, `OffEffect`, `PulseEffect` (`duty` 0.1–0.9, default 0.5),
  `StrobeEffect` (`rate_hz` 1–5, required). Every variant has `extra="forbid"`;
  `Effect = Annotated[On | Off | Pulse | Strobe, Field(discriminator="type")]`.
- Adding an effect: new class with `type: Literal["x"] = "x"`, add it to the `Effect` union and
  `__all__`, then handle it in `_block_edges` (the fall-through currently assumes `on`/`off`).
- `Show`: `name` (min_length 1), `bpm` 40–220, `beats_per_bar` 1–12 default 4, `blocks` non-empty.
  `Block`: `start_bar >= 1`, `bars >= 1` (bars are 1-based). `Timeline`: `show_name`,
  `duration_ms`, `cues: list[Cue]` with `Cue(t_ms: int, on: bool)`.

## Compiler (`compiler.py`)

- `compile_show(show)` never mutates `show.blocks` (sorts a copy) and raises `ValueError` for bad
  layouts. `_label(block)` formats `block bars A-B (type)` with inclusive bar numbers; reuse it in
  any new error message.
- Overlap check: adjacent blocks after sorting, `b.start_bar < a.start_bar + a.bars` →
  `overlapping blocks: block bars 1-4 (on) and block bars 4-5 (pulse)`.
- Times: `beat_ms = 60000 / bpm`, `bar_ms = beat_ms * beats_per_bar`, block start
  `(start_bar - 1) * bar_ms`, end `start + bars * bar_ms`. Stay in float ms and round exactly once
  at the end (`round(t)` per cue, `round(max(ends))` for duration) — do not round intermediates,
  the exact-150 ms-gap behaviour depends on it.
- Edge expansion: `pulse` emits on at `start + k * beat_ms` and off at `+ duty * beat_ms` for
  `k in range(bars * beats_per_bar)`; `strobe` loops while `start + k * period < end - 1e-9`
  (`period = 1000 / rate_hz`), adding the off edge at `+ 1000 / (2 * rate_hz)` only if it also
  stays inside `end - _EPS` (no cue at the block end); `on`/`off` emit a single edge at `start`.
- Dark gap: if a block's last edge leaves the light on and there is a gap before the next block
  (or it is the last block), append `(end, False)`.
- Cue dedupe: stable sort of edges by time, then walk them skipping any edge that does not change
  the light state, starting from off. The stable sort is load-bearing: an off edge at `end` and the
  next block's on edge at the same time cancel, so adjacent `on` blocks merge.
- `MIN_CUE_GAP_MS = 150` is enforced on the *rounded* cue times after dedupe, never by dropping
  cues; the message names the later block, e.g.
  `cues 0 ms and 50 ms are only 50 ms apart, less than 150 ms: block bars 1-1 (pulse)`.

## Tests

`tests/test_shows_compiler.py` asserts whole timelines by exact equality (`Timeline(...)` compared
with `cues_of((t_ms, on), ...)`), and validates raw dicts for the `ValidationError` cases
(discrimination, extra fields, range bounds). Any change to rounding, edge order or gap handling
will break many parametrised expectations at once — update them deliberately.
