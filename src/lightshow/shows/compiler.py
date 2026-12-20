"""Compile a show (blocks on a BPM grid) into a cue timeline in milliseconds.

Everything here works in floating point milliseconds until the very end, where the cue times and
the duration are rounded to whole milliseconds. That keeps rounding errors from accumulating over
long shows.
"""

from lightshow.shows.model import Block, Cue, PulseEffect, Show, StrobeEffect, Timeline

MIN_CUE_GAP_MS = 150

_EPS = 1e-9


def _label(block: Block) -> str:
    """Human-readable block reference used in error messages."""
    return f"block bars {block.start_bar}-{block.start_bar + block.bars - 1} ({block.effect.type})"


def _block_edges(
    block: Block, start: float, end: float, beat_ms: float, beats_per_bar: int
) -> list[tuple[float, bool]]:
    """Internal on/off edges of one block, sorted by time, all strictly inside [start, end)."""
    effect = block.effect

    if isinstance(effect, PulseEffect):
        edges: list[tuple[float, bool]] = []
        for k in range(block.bars * beats_per_bar):
            on_t = start + k * beat_ms
            edges.append((on_t, True))
            edges.append((on_t + effect.duty * beat_ms, False))
        return edges

    if isinstance(effect, StrobeEffect):
        edges = []
        period = 1000.0 / effect.rate_hz
        half = 1000.0 / (2 * effect.rate_hz)
        k = 0
        while (on_t := start + k * period) < end - _EPS:
            edges.append((on_t, True))
            off_t = on_t + half
            if off_t < end - _EPS:
                edges.append((off_t, False))
            k += 1
        return edges

    return [(start, effect.type == "on")]


def compile_show(show: Show) -> Timeline:
    """Turn ``show`` into a timeline of cues, raising ``ValueError`` on invalid block layouts."""
    ordered = sorted(show.blocks, key=lambda block: block.start_bar)

    for a, b in zip(ordered, ordered[1:], strict=False):
        if b.start_bar < a.start_bar + a.bars:
            raise ValueError(f"overlapping blocks: {_label(a)} and {_label(b)}")

    beat_ms = 60000.0 / show.bpm
    bar_ms = beat_ms * show.beats_per_bar

    edges: list[tuple[float, bool, Block]] = []
    ends: list[float] = []

    for index, block in enumerate(ordered):
        start = (block.start_bar - 1) * bar_ms
        end = start + block.bars * bar_ms
        ends.append(end)

        block_edges = _block_edges(block, start, end, beat_ms, show.beats_per_bar)
        edges.extend((t, on, block) for t, on in block_edges)

        ends_on = block_edges[-1][1] if block_edges else False
        if ends_on:
            is_last = index == len(ordered) - 1
            next_start = (
                (ordered[index + 1].start_bar - 1) * bar_ms if not is_last else float("inf")
            )
            if next_start - end > _EPS:
                edges.append((end, False, block))

    edges.sort(key=lambda edge: edge[0])

    cues: list[Cue] = []
    cue_blocks: list[Block] = []
    light_on = False
    for t, on, block in edges:
        if on == light_on:
            continue
        light_on = on
        cues.append(Cue(t_ms=round(t), on=on))
        cue_blocks.append(block)

    for index in range(1, len(cues)):
        previous, current = cues[index - 1], cues[index]
        gap = current.t_ms - previous.t_ms
        if gap < MIN_CUE_GAP_MS:
            raise ValueError(
                f"cues {previous.t_ms} ms and {current.t_ms} ms are only {gap} ms apart, "
                f"less than {MIN_CUE_GAP_MS} ms: {_label(cue_blocks[index])}"
            )

    return Timeline(show_name=show.name, duration_ms=round(max(ends)), cues=cues)
