import pytest
from pydantic import ValidationError

from lightshow.shows import (
    MIN_CUE_GAP_MS,
    Block,
    Cue,
    OffEffect,
    OnEffect,
    PulseEffect,
    Show,
    StrobeEffect,
    Timeline,
    compile_show,
)

ON_BLOCK: dict[str, object] = {"start_bar": 1, "bars": 1, "effect": {"type": "on"}}


def make_show(*blocks: Block, bpm: float = 120, beats_per_bar: int = 4) -> Show:
    return Show(name="test", bpm=bpm, beats_per_bar=beats_per_bar, blocks=list(blocks))


def cues_of(*pairs: tuple[int, bool]) -> list[Cue]:
    return [Cue(t_ms=t_ms, on=on) for t_ms, on in pairs]


# --- model -------------------------------------------------------------------


def test_show_parses_raw_dicts_through_the_discriminated_union() -> None:
    show = Show.model_validate(
        {
            "name": "demo",
            "bpm": 120,
            "blocks": [
                {"start_bar": 1, "bars": 2, "effect": {"type": "on"}},
                {"start_bar": 3, "bars": 2, "effect": {"type": "pulse", "duty": 0.25}},
                {"start_bar": 5, "bars": 2, "effect": {"type": "strobe", "rate_hz": 3}},
                {"start_bar": 7, "bars": 2, "effect": {"type": "off"}},
            ],
        }
    )

    assert show.beats_per_bar == 4
    assert [block.effect.type for block in show.blocks] == ["on", "pulse", "strobe", "off"]
    pulse = show.blocks[1].effect
    assert isinstance(pulse, PulseEffect)
    assert pulse.duty == 0.25
    strobe = show.blocks[2].effect
    assert isinstance(strobe, StrobeEffect)
    assert strobe.rate_hz == 3


@pytest.mark.parametrize(
    "effect",
    [
        {"type": "on", "duty": 0.5},
        {"type": "off", "rate_hz": 2},
        {"type": "pulse", "duty": 0.5, "rate_hz": 2},
        {"type": "strobe", "rate_hz": 2, "duty": 0.5},
        {"type": "blink"},
        {},
    ],
)
def test_effect_variants_forbid_extra_fields_and_unknown_types(
    effect: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        Block.model_validate({"start_bar": 1, "bars": 1, "effect": effect})


@pytest.mark.parametrize(
    "show_kwargs",
    [
        {"name": "", "bpm": 120, "blocks": [ON_BLOCK]},
        {"name": "s", "bpm": 39, "blocks": [ON_BLOCK]},
        {"name": "s", "bpm": 221, "blocks": [ON_BLOCK]},
        {"name": "s", "bpm": 120, "beats_per_bar": 0, "blocks": [ON_BLOCK]},
        {"name": "s", "bpm": 120, "beats_per_bar": 13, "blocks": [ON_BLOCK]},
        {"name": "s", "bpm": 120, "blocks": []},
    ],
)
def test_show_rejects_out_of_range_values(show_kwargs: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Show.model_validate(show_kwargs)


@pytest.mark.parametrize(
    "block",
    [
        {"start_bar": 0, "bars": 1, "effect": {"type": "on"}},
        {"start_bar": 1, "bars": 0, "effect": {"type": "on"}},
    ],
)
def test_block_rejects_out_of_range_bars(block: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Block.model_validate(block)


@pytest.mark.parametrize(
    "effect",
    [
        {"type": "pulse", "duty": 0.09},
        {"type": "pulse", "duty": 0.91},
        {"type": "strobe"},
        {"type": "strobe", "rate_hz": 0.9},
        {"type": "strobe", "rate_hz": 5.1},
    ],
)
def test_effect_rejects_out_of_range_parameters(effect: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Block.model_validate({"start_bar": 1, "bars": 1, "effect": effect})


def test_pulse_defaults_to_half_duty() -> None:
    show = Show.model_validate(
        {
            "name": "s",
            "bpm": 120,
            "blocks": [{"start_bar": 1, "bars": 1, "effect": {"type": "pulse"}}],
        }
    )
    effect = show.blocks[0].effect
    assert isinstance(effect, PulseEffect)
    assert effect.duty == 0.5


def test_boundary_values_are_accepted() -> None:
    show = Show.model_validate(
        {
            "name": "s",
            "bpm": 220,
            "beats_per_bar": 12,
            "blocks": [
                {"start_bar": 1, "bars": 1, "effect": {"type": "pulse", "duty": 0.1}},
                {"start_bar": 2, "bars": 1, "effect": {"type": "pulse", "duty": 0.9}},
                {"start_bar": 3, "bars": 1, "effect": {"type": "strobe", "rate_hz": 1}},
                {"start_bar": 4, "bars": 1, "effect": {"type": "strobe", "rate_hz": 5}},
            ],
        }
    )

    assert show.bpm == 220
    assert show.beats_per_bar == 12


def test_show_round_trips_through_dump_and_validate() -> None:
    show = Show(
        name="demo",
        bpm=120,
        blocks=[Block(start_bar=1, bars=1, effect=PulseEffect(duty=0.25))],
    )

    assert Show.model_validate(show.model_dump()) == show


# --- compiler: on / off ------------------------------------------------------


def test_on_block_is_on_from_the_start_and_off_at_the_end() -> None:
    show = make_show(Block(start_bar=1, bars=1, effect=OnEffect()))

    assert compile_show(show) == Timeline(
        show_name="test",
        duration_ms=2000,
        cues=cues_of((0, True), (2000, False)),
    )


def test_off_block_emits_no_cues() -> None:
    show = make_show(Block(start_bar=1, bars=2, effect=OffEffect()))

    assert compile_show(show) == Timeline(show_name="test", duration_ms=4000, cues=[])


def test_leading_off_block_emits_nothing_and_on_starts_later() -> None:
    show = make_show(
        Block(start_bar=1, bars=1, effect=OffEffect()),
        Block(start_bar=2, bars=1, effect=OnEffect()),
    )

    assert compile_show(show) == Timeline(
        show_name="test",
        duration_ms=4000,
        cues=cues_of((2000, True), (4000, False)),
    )


def test_adjacent_on_blocks_merge_without_a_cue_at_the_boundary() -> None:
    show = make_show(
        Block(start_bar=1, bars=1, effect=OnEffect()),
        Block(start_bar=2, bars=1, effect=OnEffect()),
    )

    assert compile_show(show) == Timeline(
        show_name="test",
        duration_ms=4000,
        cues=cues_of((0, True), (4000, False)),
    )


def test_adjacent_off_block_turns_the_light_off_at_the_boundary() -> None:
    show = make_show(
        Block(start_bar=1, bars=1, effect=OnEffect()),
        Block(start_bar=2, bars=1, effect=OffEffect()),
    )

    assert compile_show(show) == Timeline(
        show_name="test",
        duration_ms=4000,
        cues=cues_of((0, True), (2000, False)),
    )


def test_dark_gap_between_blocks_turns_the_light_off() -> None:
    show = make_show(
        Block(start_bar=1, bars=1, effect=OnEffect()),
        Block(start_bar=3, bars=1, effect=OnEffect()),
    )

    assert compile_show(show) == Timeline(
        show_name="test",
        duration_ms=6000,
        cues=cues_of((0, True), (2000, False), (4000, True), (6000, False)),
    )


def test_on_block_that_starts_later_waits_for_its_bar() -> None:
    show = make_show(Block(start_bar=3, bars=2, effect=OnEffect()))

    assert compile_show(show) == Timeline(
        show_name="test",
        duration_ms=8000,
        cues=cues_of((4000, True), (8000, False)),
    )


def test_adjacent_off_block_after_a_strobe_that_ends_on_turns_off_at_the_boundary() -> None:
    show = make_show(
        Block(start_bar=1, bars=1, effect=StrobeEffect(rate_hz=2.5)),
        Block(start_bar=2, bars=1, effect=OffEffect()),
        bpm=110,
    )

    assert compile_show(show) == Timeline(
        show_name="test",
        duration_ms=4364,
        cues=cues_of(
            (0, True),
            (200, False),
            (400, True),
            (600, False),
            (800, True),
            (1000, False),
            (1200, True),
            (1400, False),
            (1600, True),
            (1800, False),
            (2000, True),
            (2182, False),
        ),
    )


def test_adjacent_on_block_after_a_strobe_that_ends_on_stays_lit() -> None:
    show = make_show(
        Block(start_bar=1, bars=1, effect=StrobeEffect(rate_hz=2.5)),
        Block(start_bar=2, bars=1, effect=OnEffect()),
        bpm=110,
    )

    assert compile_show(show) == Timeline(
        show_name="test",
        duration_ms=4364,
        cues=cues_of(
            (0, True),
            (200, False),
            (400, True),
            (600, False),
            (800, True),
            (1000, False),
            (1200, True),
            (1400, False),
            (1600, True),
            (1800, False),
            (2000, True),
            (4364, False),
        ),
    )


def test_boundary_values_compile_with_exact_min_gap() -> None:
    show = make_show(
        Block(start_bar=1, bars=1, effect=PulseEffect(duty=0.9)),
        Block(start_bar=2, bars=1, effect=StrobeEffect(rate_hz=10 / 3)),
        Block(start_bar=3, bars=1, effect=OnEffect()),
        bpm=40,
        beats_per_bar=1,
    )

    assert compile_show(show) == Timeline(
        show_name="test",
        duration_ms=4500,
        cues=cues_of(
            (0, True),
            (1350, False),
            (1500, True),
            (1650, False),
            (1800, True),
            (1950, False),
            (2100, True),
            (2250, False),
            (2400, True),
            (2550, False),
            (2700, True),
            (2850, False),
            (3000, True),
            (4500, False),
        ),
    )


# --- compiler: pulse ---------------------------------------------------------


def test_pulse_block_alternates_every_beat() -> None:
    show = make_show(Block(start_bar=1, bars=1, effect=PulseEffect(duty=0.5)))

    assert compile_show(show) == Timeline(
        show_name="test",
        duration_ms=2000,
        cues=cues_of(
            (0, True),
            (250, False),
            (500, True),
            (750, False),
            (1000, True),
            (1250, False),
            (1500, True),
            (1750, False),
        ),
    )


def test_pulse_respects_start_bar_and_duty() -> None:
    show = make_show(
        Block(start_bar=1, bars=1, effect=OffEffect()),
        Block(start_bar=2, bars=1, effect=PulseEffect(duty=0.4)),
    )

    assert compile_show(show) == Timeline(
        show_name="test",
        duration_ms=4000,
        cues=cues_of(
            (2000, True),
            (2200, False),
            (2500, True),
            (2700, False),
            (3000, True),
            (3200, False),
            (3500, True),
            (3700, False),
        ),
    )


def test_pulse_uses_beats_per_bar() -> None:
    show = make_show(
        Block(start_bar=1, bars=2, effect=PulseEffect(duty=0.5)),
        bpm=120,
        beats_per_bar=3,
    )

    result = compile_show(show)

    assert result.duration_ms == 3000
    assert result.cues == cues_of(
        (0, True),
        (250, False),
        (500, True),
        (750, False),
        (1000, True),
        (1250, False),
        (1500, True),
        (1750, False),
        (2000, True),
        (2250, False),
        (2500, True),
        (2750, False),
    )


def test_pulse_rounding_happens_once_at_the_end() -> None:
    show = make_show(Block(start_bar=1, bars=1, effect=PulseEffect(duty=0.5)), bpm=90)

    assert compile_show(show) == Timeline(
        show_name="test",
        duration_ms=2667,
        cues=cues_of(
            (0, True),
            (333, False),
            (667, True),
            (1000, False),
            (1333, True),
            (1667, False),
            (2000, True),
            (2333, False),
        ),
    )


def test_cues_exactly_min_gap_apart_are_allowed() -> None:
    show = make_show(Block(start_bar=1, bars=1, effect=PulseEffect(duty=0.5)), bpm=200)

    assert compile_show(show) == Timeline(
        show_name="test",
        duration_ms=1200,
        cues=cues_of(
            (0, True),
            (150, False),
            (300, True),
            (450, False),
            (600, True),
            (750, False),
            (900, True),
            (1050, False),
        ),
    )


def test_pulse_duty_below_min_cue_gap_is_rejected() -> None:
    show = make_show(Block(start_bar=1, bars=1, effect=PulseEffect(duty=0.1)))

    with pytest.raises(ValueError) as excinfo:
        compile_show(show)

    assert str(excinfo.value) == (
        "cues 0 ms and 50 ms are only 50 ms apart, less than 150 ms: block bars 1-1 (pulse)"
    )


def test_min_cue_gap_error_names_the_later_block() -> None:
    show = make_show(
        Block(start_bar=1, bars=1, effect=OnEffect()),
        Block(start_bar=2, bars=1, effect=PulseEffect(duty=0.1)),
    )

    with pytest.raises(ValueError) as excinfo:
        compile_show(show)

    assert str(excinfo.value) == (
        "cues 2500 ms and 2550 ms are only 50 ms apart, less than 150 ms: block bars 2-2 (pulse)"
    )


# --- compiler: strobe --------------------------------------------------------


def test_strobe_block_flashes_at_a_constant_rate() -> None:
    show = make_show(Block(start_bar=1, bars=1, effect=StrobeEffect(rate_hz=2.5)))

    assert compile_show(show) == Timeline(
        show_name="test",
        duration_ms=2000,
        cues=cues_of(
            (0, True),
            (200, False),
            (400, True),
            (600, False),
            (800, True),
            (1000, False),
            (1200, True),
            (1400, False),
            (1600, True),
            (1800, False),
        ),
    )


def test_strobe_does_not_emit_a_cue_at_the_block_end() -> None:
    show = make_show(Block(start_bar=1, bars=1, effect=StrobeEffect(rate_hz=2)))

    assert compile_show(show) == Timeline(
        show_name="test",
        duration_ms=2000,
        cues=cues_of(
            (0, True),
            (250, False),
            (500, True),
            (750, False),
            (1000, True),
            (1250, False),
            (1500, True),
            (1750, False),
        ),
    )


def test_strobe_that_ends_on_gets_a_dark_gap_at_the_block_end() -> None:
    show = make_show(Block(start_bar=1, bars=1, effect=StrobeEffect(rate_hz=2.5)), bpm=110)

    assert compile_show(show) == Timeline(
        show_name="test",
        duration_ms=2182,
        cues=cues_of(
            (0, True),
            (200, False),
            (400, True),
            (600, False),
            (800, True),
            (1000, False),
            (1200, True),
            (1400, False),
            (1600, True),
            (1800, False),
            (2000, True),
            (2182, False),
        ),
    )


def test_strobe_starting_later_is_offset() -> None:
    show = make_show(
        Block(start_bar=1, bars=1, effect=OffEffect()),
        Block(start_bar=2, bars=1, effect=StrobeEffect(rate_hz=2.5)),
    )

    assert compile_show(show) == Timeline(
        show_name="test",
        duration_ms=4000,
        cues=cues_of(
            (2000, True),
            (2200, False),
            (2400, True),
            (2600, False),
            (2800, True),
            (3000, False),
            (3200, True),
            (3400, False),
            (3600, True),
            (3800, False),
        ),
    )


# --- compiler: layout errors and ordering ------------------------------------


def test_constant_is_150_ms() -> None:
    assert MIN_CUE_GAP_MS == 150


def test_overlapping_blocks_are_rejected() -> None:
    show = make_show(
        Block(start_bar=1, bars=4, effect=OnEffect()),
        Block(start_bar=4, bars=2, effect=PulseEffect()),
    )

    with pytest.raises(ValueError) as excinfo:
        compile_show(show)

    assert str(excinfo.value) == (
        "overlapping blocks: block bars 1-4 (on) and block bars 4-5 (pulse)"
    )


def test_overlapping_blocks_are_rejected_regardless_of_input_order() -> None:
    show = make_show(
        Block(start_bar=4, bars=2, effect=PulseEffect()),
        Block(start_bar=1, bars=4, effect=OnEffect()),
    )

    with pytest.raises(ValueError) as excinfo:
        compile_show(show)

    assert str(excinfo.value) == (
        "overlapping blocks: block bars 1-4 (on) and block bars 4-5 (pulse)"
    )


def test_blocks_are_sorted_without_mutating_the_show() -> None:
    late = Block(start_bar=3, bars=1, effect=OnEffect())
    early = Block(start_bar=1, bars=1, effect=OnEffect())
    show = make_show(late, early)

    result = compile_show(show)

    assert show.blocks == [late, early]
    assert result == compile_show(make_show(early, late))
    assert result.cues == cues_of((0, True), (2000, False), (4000, True), (6000, False))


def test_fractional_bar_length_is_rounded_at_the_end() -> None:
    show = make_show(Block(start_bar=1, bars=1, effect=OnEffect()), bpm=110)

    assert compile_show(show) == Timeline(
        show_name="test",
        duration_ms=2182,
        cues=cues_of((0, True), (2182, False)),
    )


def test_show_name_is_carried_into_the_timeline() -> None:
    show = Show(
        name="stadium",
        bpm=120,
        blocks=[Block(start_bar=1, bars=1, effect=OnEffect())],
    )

    assert compile_show(show).show_name == "stadium"
