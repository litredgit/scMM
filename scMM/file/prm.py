"""Thermo PRM target-list export adapted from SCMM-GUI 0.4.0."""
# ruff: noqa: RUF001

import csv
import json
from dataclasses import asdict, dataclass
from io import BytesIO, StringIO
from zipfile import ZIP_DEFLATED, ZipFile


@dataclass(frozen=True)
class PRMInstrument:
    label: str
    resolutions: tuple[int, ...]
    precursor_range: tuple[float, float]
    isolation_max: float | None
    fragment_range: tuple[float, float]
    manual: str
    agc_targets: tuple[int, ...] = ()
    normalized_agc_range: tuple[float, float] | None = None

    @property
    def exploris(self):
        return self.isolation_max is not None

    @property
    def time_max(self):
        return 999.0 if self.exploris else 10000.0

    @property
    def max_it(self):
        return 1000 if self.exploris else 3000

    @property
    def hcd_range(self):
        return (1.0, 200.0, 5) if self.exploris else (10.0, 200.0, 3)

    @property
    def offset_max(self):
        return 200.0 if self.exploris else 50.0

    def isolation_limit(self, first_mass):
        # With an automatic first mass, use the lower end of the Q Exactive first-mass range.
        return self.isolation_max if self.exploris else 15 * (first_mass or self.fragment_range[0])


_HF_RESOLUTION = (15000, 30000, 45000, 60000, 120000, 240000)
_EXPLORIS_120_RESOLUTION = (15000, 22500, 30000, 45000, 60000, 90000, 120000)
_EXPLORIS_240_RESOLUTION = (11250, *_EXPLORIS_120_RESOLUTION, 180000, 240000)
_EXPLORIS_480_RESOLUTION = (
    7500,
    11250,
    15000,
    22500,
    30000,
    45000,
    60000,
    75000,
    90000,
    120000,
    180000,
    240000,
    480000,
)
_Q_EXACTIVE_PRM_AGC = (20000, 50000, 100000, 200000, 500000, 1000000, 3000000, 5000000)
_EXPLORIS_TMS2_AGC_RANGE = (0.001, 3000.0)
INSTRUMENTS = {
    "q_exactive": PRMInstrument(
        "Q Exactive",
        (17500, 35000, 70000, 140000),
        (50.0, 6000.0),
        None,
        (50.0, 2000.0),
        "https://docs.thermofisher.com/api/khub/documents/QtmEmu~HQyoXXB5ydG83pQ/content#page=70",
        agc_targets=_Q_EXACTIVE_PRM_AGC,
    ),
    "q_exactive_hf": PRMInstrument(
        "Q Exactive HF",
        _HF_RESOLUTION,
        (50.0, 6000.0),
        None,
        (50.0, 2000.0),
        "https://docs.thermofisher.com/api/khub/documents/LLccC1BK0nYcUelYycMFYw/content#page=71",
        agc_targets=_Q_EXACTIVE_PRM_AGC,
    ),
    "q_exactive_hfx": PRMInstrument(
        "Q Exactive HF-X",
        _HF_RESOLUTION,
        (50.0, 6000.0),
        None,
        (50.0, 2000.0),
        "https://documents.thermofisher.com/TFS-Assets/CMD/manuals/man-bre0012262-q-exactive-hf-x-soft-manbre0012262-en.pdf#page=71",
        agc_targets=_Q_EXACTIVE_PRM_AGC,
    ),
    "exploris_120": PRMInstrument(
        "Orbitrap Exploris 120",
        _EXPLORIS_120_RESOLUTION,
        (40.0, 2000.0),
        20.0,
        (40.0, 3000.0),
        "https://docs.thermofisher.com/r/Orbitrap-Exploris-120-Software-Manual/2075558155v3en-US?contentId=w6wbSkTrMQkx0wSOG5aA~Q",
        normalized_agc_range=_EXPLORIS_TMS2_AGC_RANGE,
    ),
    "exploris_240": PRMInstrument(
        "Orbitrap Exploris 240",
        _EXPLORIS_240_RESOLUTION,
        (40.0, 6000.0),
        2000.0,
        (40.0, 6000.0),
        "https://docs.thermofisher.com/r/Orbitrap-Exploris-240-Software-Manual/2075558155v3en-US?contentId=X11Gj4fFG2qqDJUF3Tk1JQ",
        normalized_agc_range=_EXPLORIS_TMS2_AGC_RANGE,
    ),
    "exploris_480": PRMInstrument(
        "Orbitrap Exploris 480",
        _EXPLORIS_480_RESOLUTION,
        (40.0, 6000.0),
        2000.0,
        (40.0, 6000.0),
        "https://docs.thermofisher.com/r/Orbitrap-Exploris-480-Software-Manual/2075558155v3en-US",
        normalized_agc_range=_EXPLORIS_TMS2_AGC_RANGE,
    ),
}


@dataclass(frozen=True)
class PRMSettings:
    model: str
    polarity: str
    resolution: int
    agc: float | None
    max_it: int
    isolation: float
    isolation_offset: float
    hcd_mode: str
    hcd: tuple[float, ...]
    microscans: int
    spectrum_type: str
    runtime: float
    scheduled: bool
    first_mass: float | None = None
    last_mass: float | None = None

    @property
    def agc_mode(self):
        if INSTRUMENTS[self.model].normalized_agc_range is None:
            return "Absolute"
        return "Standard" if self.agc is None else "Custom"


def parse_collision_energy(text, instrument):
    low, high, count = instrument.hcd_range
    try:
        values = tuple(float(part.strip()) for part in text.replace("，", ",").split(","))
    except ValueError:
        values = ()
    if not 1 <= len(values) <= count or not all(low <= value <= high for value in values):
        raise ValueError(f"HCD 能量需在 {low:g}–{high:g} 之间，最多 {count} 级。")
    return values


def validate_method(settings, targets):
    if settings.model not in INSTRUMENTS:
        raise ValueError("未知的质谱机型。")
    if settings.polarity not in {"Positive", "Negative"}:
        raise ValueError("极性须为 Positive 或 Negative。")
    if settings.hcd_mode not in {"Normalized", "Absolute"}:
        raise ValueError("HCD 模式须为 Normalized 或 Absolute。")
    if settings.spectrum_type not in {"Profile", "Centroid"}:
        raise ValueError("谱图类型须为 Profile 或 Centroid。")
    instrument = INSTRUMENTS[settings.model]
    agc_range = instrument.normalized_agc_range
    if agc_range is None:
        agc_valid = settings.agc in instrument.agc_targets
    else:
        agc_valid = settings.agc is None or agc_range[0] <= settings.agc <= agc_range[1]
    rules = [
        (settings.resolution in instrument.resolutions, "分辨率超出此机型的可选范围。"),
        (1 <= settings.max_it <= instrument.max_it, "最大注入时间超出此机型的可选范围。"),
        (
            0.4 <= settings.isolation <= instrument.isolation_limit(settings.first_mass),
            "隔离窗口超出此机型的可选范围。",
        ),
        (abs(settings.isolation_offset) <= instrument.offset_max, "隔离偏移超出此机型的可选范围。"),
        (1 <= settings.microscans <= 10, "微扫描次数须在 1–10 之间。"),
        (0.01 <= settings.runtime <= instrument.time_max, "方法总时长超出此机型的可选范围。"),
        (agc_valid, "AGC 靶值超出此机型的可选范围。"),
    ]
    low, high = instrument.fragment_range
    if settings.first_mass is not None:
        first_max = 2500.0 if instrument.exploris and settings.last_mass is None else high
        rules.append(
            (low <= settings.first_mass <= first_max, "碎片起始 m/z 超出此机型的可选范围。")
        )
    if settings.last_mass is not None:
        rules.append(
            (
                instrument.exploris
                and settings.first_mass is not None
                and settings.first_mass < settings.last_mass <= high,
                "碎片 m/z 范围超出此机型的可选范围。",
            )
        )
    for valid, message in rules:
        if not valid:
            raise ValueError(message)
    parse_collision_energy(",".join(map(str, settings.hcd)), instrument)
    if targets.empty:
        raise ValueError("请选择至少一个采集离子。")
    low, high = instrument.precursor_range
    valid_mz = targets["mz"].between(low, high)
    if not valid_mz.all():
        ids = ", ".join(targets.loc[~valid_mz, "feature_id"].astype(str).head(5))
        raise ValueError(f"前体 m/z 超出此机型的可选范围：{ids}")
    charge = targets["charge"]
    if not (charge.between(0 if instrument.exploris else 1, 100) & charge.eq(charge.round())).all():
        raise ValueError("请检查所选离子的电荷数。")
    if settings.scheduled:
        start, stop = targets["start"], targets["stop"]
        # Values are written with four decimals; validate at that precision.
        if not (
            start.ge(0)
            & stop.le(settings.runtime)
            & start.round(4).ge(0)
            & stop.round(4).le(round(settings.runtime, 4))
            & stop.round(4).gt(start.round(4))
        ).all():
            raise ValueError("每个离子的采集时间须满足 0 ≤ 开始 < 结束 ≤ 方法总时长。")


def _csv(columns, rows):
    buffer = StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(columns)
    writer.writerows(rows)
    return buffer.getvalue()


def _compound_label(ion):
    feature = " ".join(str(ion.feature_id).split())
    raw_name = (
        ""
        if ion.name is None or (isinstance(ion.name, float) and ion.name != ion.name)
        else str(ion.name)
    )
    name = " ".join(raw_name.split())
    label = f"{feature} - {name}" if name else feature
    return "SCMM " + label if label.startswith(("=", "+", "-", "@")) else label


def _target_csv(settings, targets):
    instrument = INSTRUMENTS[settings.model]
    if instrument.exploris:
        columns = ["Compound", "Formula", "Adduct", "m/z", "z"]
        if settings.scheduled:
            columns.extend(["t start (min)", "t stop (min)"])
    else:
        # The Q Exactive isolation-list format used by Skyline and Thermo's import workflow.
        columns = [
            "Compound",
            "Mass [m/z]",
            "Formula [M]",
            "Species",
            "CS [z]",
            "Polarity",
            "Start [min]",
            "End [min]",
            "NCE",
        ]
    rows = []
    nce = (
        f"{settings.hcd[0]:g}"
        if settings.hcd_mode == "Normalized" and len(settings.hcd) == 1
        else ""
    )
    for ion in targets.itertuples(index=False):
        name = _compound_label(ion)
        times = [f"{ion.start:.4f}", f"{ion.stop:.4f}"] if settings.scheduled else ["", ""]
        if instrument.exploris:
            row = [name, "", "", f"{ion.mz:.6f}", int(ion.charge)]
            rows.append(row + times if settings.scheduled else row)
        else:
            rows.append(
                [name, f"{ion.mz:.5f}", "", "", int(ion.charge), settings.polarity, *times, nce]
            )
    return _csv(columns, rows)


def export_prm(settings, targets):
    """Package the instrument import list and the parameters used to build the scan."""
    validate_method(settings, targets)
    instrument = INSTRUMENTS[settings.model]
    scan = "tMS2" if instrument.exploris else "PRM"
    parameters = asdict(settings)
    agc_unit = {"Absolute": "ions", "Standard": None, "Custom": "%"}[settings.agc_mode]
    parameters.update(
        instrument=instrument.label,
        scan=scan,
        agc_mode=settings.agc_mode,
        agc_unit=agc_unit,
        isolation_unit="m/z",
        max_it_unit="ms",
        hcd_unit="NCE"
        if settings.hcd_mode == "Normalized"
        else ("V" if instrument.exploris else "eV"),
        runtime_unit="min",
        manual=instrument.manual,
    )
    timing = (
        f" Set Time Mode to {'Start/End Time' if settings.scheduled else 'Unscheduled'}."
        if instrument.exploris
        else ""
    )
    agc_text = {
        "Absolute": "",
        "Standard": " Set AGC Target to Standard.",
        "Custom": " Set AGC Target to Custom and enter the normalized percentage.",
    }[settings.agc_mode]
    steps = (
        f"1. Open a {scan} experiment for the selected instrument in Thermo Method Editor.\n"
        f"2. Apply the polarity, runtime and scan settings in acquisition_parameters.csv.{timing}{agc_text}\n"
        f"3. Import targets.csv into the {'tMS2 Mass List' if instrument.exploris else 'PRM Inclusion List'} and check the target count and settings.\n"
        "4. Save the instrument method (.meth) in Thermo Method Editor.\n"
    )
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("targets.csv", _target_csv(settings, targets))
        archive.writestr(
            "acquisition_parameters.csv",
            _csv(
                ["Parameter", "Value"],
                (
                    (
                        key,
                        ", ".join(map(str, value)) if isinstance(value, (tuple, list)) else value,
                    )
                    for key, value in parameters.items()
                ),
            ),
        )
        archive.writestr("acquisition_parameters.json", json.dumps(parameters, indent=2))
        archive.writestr("README.txt", f"{instrument.label} | {scan}\n\n{steps}")
    return buffer.getvalue()
