---
title: Show model and cue compiler
tags: [shows, timeline, compiler, model, pydantic]
module: lightshow.shows
ticket_id: DEVO-5
updated_at: '2026-12-20'
---
# Show model and cue compiler

`lightshow.shows` turns a `Show` (blocks laid out on a BPM grid) into a `Timeline`: a list of
on/off cues with millisecond offsets from the show start. Pure Python, no I/O, no side effects — the
only failure mode is `ValueError` for a layout that cannot be played. The one exception is
`store.py`, which declares the SQLModel table a show is saved in but still opens no connection.
For where this fits in the system, see [How the show works](../architecture.md).

## Public surface

Everything is re-exported by `lightshow/shows/__init__.py` and listed in `__all__`; tests and the
API import from `lightshow.shows`, so any new name must be added in both places.

- `compile_show(show: Show) -> Timeline`
- `MIN_CUE_GAP_MS = 150`
- Models: `Show`, `Block`, `Cue`, `Timeline`, `Effect`, `OnEffect`, `OffEffect`, `PulseEffect`,
  `StrobeEffect`
- Storage: `ShowRecord`, `show_of(record) -> Show`, `utc_now() -> datetime`

```python
from lightshow.shows import Block, OnEffect, PulseEffect, Show, compile_show

show = Show(
    name="demo",
    bpm=120,
    blocks=[
        Block(start_bar=1, bars=1, effect=PulseEffect(duty=0.5)),
        Block(start_bar=2, bars=1, effect=OnEffect()),
    ],
)
timeline = compile_show(show)
# duration_ms=4000, cues: (0, on), (250, off), (500, on) … (1750, off), (2000, on), (4000, off)
```

## Model (`model.py`)

Pydantic v2. `Show.model_validate({...})` accepts the raw dicts the admin API receives, and
`model_dump()` → `model_validate()` round-trips. `Show`, `Block`, `Cue` and `Timeline` are plain
`BaseModel`, so equality is by value (tests compare whole `Timeline` objects).

### Effects

`Effect` is a discriminated union on the literal field `type`, and every variant sets
`extra="forbid"`: `{"type": "on", "duty": 0.5}` or an unknown `type` is a `ValidationError`.

| `type` | Extra fields | Behaviour |
|---|---|---|
| `on` | — | Light on for the whole block. |
| `off` | — | Light off for the whole block. |
| `pulse` | `duty: float` in `0.1–0.9`, default `0.5` | On at the start of every beat, off after `duty` of the beat. |
| `strobe` | `rate_hz: float` in `1–5`, **required** | Constant-rate flashing, independent of the beat. |

To add an effect: write a new class with `type: Literal["x"] = "x"`, add it to the `Effect` union
and to `__all__`, then handle it in `_block_edges` (the fall-through there currently assumes
`on`/`off`).

### Show, Block, Cue, Timeline

- `Show`: `name` (`min_length=1`), `bpm` 40–220, `beats_per_bar` 1–12 (default 4), `blocks`
  non-empty.
- `Block`: `start_bar >= 1`, `bars >= 1`; bars are **1-based and inclusive**, so
  `start_bar=1, bars=4` covers bars 1–4.
- `Cue`: `t_ms: int`, `on: bool` — switch the light to `on`/`off` `t_ms` milliseconds after the
  show start.
- `Timeline`: `show_name`, `duration_ms`, `cues`.

Overlap and minimum-gap checks live in the compiler, not in validators, so a `Show` can always be
built and then rejected at compile time.

## Compiler (`compiler.py`)

`compile_show` works in floating-point milliseconds and rounds exactly once at the end.

### 1. Grid

- `beat_ms = 60000 / bpm`, `bar_ms = beat_ms * beats_per_bar` (bpm 120 in 4/4 → bar = 2000 ms).
- Block start `(start_bar - 1) * bar_ms`, end `start + bars * bar_ms`.

### 2. Ordering and overlap

Blocks are sorted by `start_bar` into a copy — `compile_show` never mutates `show.blocks`, so input
order is irrelevant. Neighbours after sorting must not overlap (`b.start_bar <
a.start_bar + a.bars`):

```
ValueError: overlapping blocks: block bars 1-4 (on) and block bars 4-5 (pulse)
```

### 3. Edge expansion per block

Internal on/off edges, all strictly inside `[start, end)`:

- `on` / `off`: one edge at `start`.
- `pulse`: for `k in range(bars * beats_per_bar)`, on at `start + k*beat_ms` and off at
  `+ duty*beat_ms`.
- `strobe`: `period = 1000 / rate_hz`, half period for the off edge; edges are emitted while
  `start + k*period < end - 1e-9`. The epsilon stops float noise from putting a cue exactly on the
  block end.

### 4. Dark gap

If a block's last emitted edge leaves the light **on** and there is a gap before the next block (or
it is the last block), an off edge is appended at the block's end. Adjacent blocks need nothing:
every effect emits an edge at its own start.

### 5. Dedupe

Edges are stable-sorted by time, then walked keeping only those that change the light's state,
starting from off:

- an `off` block at bar 1 emits no cue at all;
- two adjacent `on` blocks merge without a cue at the boundary (the boundary off edge and the next
  on edge cancel).

The stable sort is load-bearing for that cancellation — do not switch to an unstable sort.

### 6. Rounding and the 150 ms floor

- `t_ms = round(t)` per cue, `duration_ms = round(max(ends))`.
- Consecutive rounded cues closer than `MIN_CUE_GAP_MS` (150 ms) are rejected; a cue is never
  dropped. A gap of exactly 150 ms is allowed (bpm 200, `pulse` with default duty).

```
ValueError: cues 0 ms and 50 ms are only 50 ms apart, less than 150 ms: block bars 1-1 (pulse)
```

The floor exists because a phone torch takes 50–150 ms to toggle. The message names the block of
the later cue.

## Storage (`store.py`)

`ShowRecord` is the SQLite row a show is persisted in: `id`, unique `name`, a JSON `data` column
holding `Show.model_dump(mode="json")`, naive-UTC `created_at`/`updated_at`. `show_of(record)`
rebuilds the validated `Show`. Nothing here connects to a database — the engine, the session and
the admin routes are documented in [Database and show storage](lightshow.db.md) and
[Admin show API](lightshow.api.admin_shows.md).

## Pitfalls

- Do not round intermediate times. `bpm=90` pulse cues land on 333/667 ms, and the exact-150 ms
  case depends on the float values being rounded once.
- `_label(block)` formats `block bars A-B (type)` with an inclusive end bar. Reuse it for any new
  error message rather than inventing a second format.
- `rate_hz` is a plain float: `10/3` Hz is legal and is how the tests hit the 150 ms floor exactly.
- `tests/test_shows_compiler.py` asserts whole timelines by equality; changes to rounding, edge
  order or gap handling break many parametrised expectations at once — update them deliberately.
