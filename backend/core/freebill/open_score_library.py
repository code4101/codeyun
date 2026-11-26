from __future__ import annotations

import json
from io import BytesIO
import time
from zipfile import ZipFile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from backend.core.settings import get_settings


OPEN_SCORE_PARSER_VERSION = 2


@dataclass(frozen=True)
class OpenScoreWork:
    id: str
    title: str
    composer: str
    level: str
    form: str
    instrumentation: list[str]
    description: str
    listen_focus: list[str]
    source_name: str
    license_label: str
    source_url: str
    midi_url: str
    pdf_url: str
    part_names: list[str]
    part_roles: list[str]
    study_kind: str = "完整曲目"


# Shared by the Node catalog endpoint and the Python MIDI parser.
OPEN_SCORE_CATALOG_PATH = Path(__file__).with_name("open_score_catalog.json")
OPEN_SCORE_WORKS: tuple[OpenScoreWork, ...] = tuple(
    OpenScoreWork(**record) for record in json.loads(OPEN_SCORE_CATALOG_PATH.read_text(encoding="utf-8"))
)


class MidiParseError(RuntimeError):
    pass


def list_open_score_works() -> list[dict[str, Any]]:
    return [_work_summary(work) for work in OPEN_SCORE_WORKS]


def get_open_score_work(work_id: str) -> dict[str, Any]:
    work = _find_work(work_id)
    parsed = _load_parsed_work(work)
    return {
        **_work_summary(work),
        "tempo_bpm": parsed["tempo_bpm"],
        "duration": parsed["duration"],
        "ticks_per_beat": parsed["ticks_per_beat"],
        "parts": parsed["parts"],
        "cached_at": parsed["cached_at"],
        "midi_size": parsed["midi_size"],
    }


def _find_work(work_id: str) -> OpenScoreWork:
    for work in OPEN_SCORE_WORKS:
        if work.id == work_id:
            return work
    raise KeyError(work_id)


def _work_summary(work: OpenScoreWork) -> dict[str, Any]:
    return {
        "id": work.id,
        "title": work.title,
        "composer": work.composer,
        "level": work.level,
        "form": work.form,
        "instrumentation": work.instrumentation,
        "description": work.description,
        "listen_focus": work.listen_focus,
        "source_name": work.source_name,
        "license_label": work.license_label,
        "source_url": work.source_url,
        "midi_url": work.midi_url,
        "pdf_url": work.pdf_url,
        "study_kind": work.study_kind,
        "part_count": len(work.part_names),
    }


def open_score_cache_directory() -> Path:
    """Directory of versioned MIDI projections shared with the website reader."""
    return get_settings().data_dir / "music-tools" / "open-score-cache"


def _read_parsed_work(midi_path: Path, parsed_path: Path) -> dict[str, Any] | None:
    if midi_path.is_file() and parsed_path.is_file() and parsed_path.stat().st_mtime >= midi_path.stat().st_mtime:
        try:
            payload = json.loads(parsed_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            payload = None
        if isinstance(payload, dict) and payload.get("parser_version") == OPEN_SCORE_PARSER_VERSION and isinstance(payload.get("parts"), list):
            return payload
    return None


def has_cached_open_score(work_id: str) -> bool:
    """Check for an existing current projection without starting a download or parsing."""
    work = _find_work(work_id)
    root = open_score_cache_directory()
    try:
        parsed = _read_parsed_work(root / f"{work.id}.mid", root / f"{work.id}.json")
    except (OSError, UnicodeError):
        return False
    return parsed is not None and all(field in parsed for field in (
        "tempo_bpm", "duration", "ticks_per_beat", "parts", "cached_at", "midi_size",
    ))


def _load_parsed_work(work: OpenScoreWork) -> dict[str, Any]:
    root = open_score_cache_directory()
    root.mkdir(parents=True, exist_ok=True)
    midi_path = root / f"{work.id}.mid"
    parsed_path = root / f"{work.id}.json"
    cached = _read_parsed_work(midi_path, parsed_path)
    if cached is not None:
        return cached
    if not midi_path.is_file():
        _download_file(work.midi_url, midi_path)
    parsed = parse_midi_score(midi_path.read_bytes(), work)
    parsed["cached_at"] = time.time()
    parsed["midi_size"] = midi_path.stat().st_size
    parsed_path.write_text(json.dumps(parsed, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return parsed


def _download_file(url: str, path: Path) -> None:
    request = Request(url, headers={"User-Agent": "CodeYun open-score-study"})
    with urlopen(request, timeout=45) as response:
        data = response.read()
    if data.startswith(b"PK"):
        data = _select_midi_from_zip(data)
    if not data.startswith(b"MThd"):
        raise MidiParseError("Downloaded file is not a MIDI file")
    tmp_path = path.with_suffix(".mid.tmp")
    tmp_path.write_bytes(data)
    tmp_path.replace(path)


def _select_midi_from_zip(data: bytes) -> bytes:
    with ZipFile(BytesIO(data)) as archive:
        names = [name for name in archive.namelist() if name.lower().endswith((".mid", ".midi"))]
        if not names:
            raise MidiParseError("MIDI zip contains no MIDI files")
        names.sort(key=lambda name: (0 if "score" in Path(name).stem.lower() else 1, -archive.getinfo(name).file_size, name))
        return archive.read(names[0])


def parse_midi_score(data: bytes, work: OpenScoreWork) -> dict[str, Any]:
    parser = _MidiReader(data)
    header = parser.read_chunk()
    if header[0] != b"MThd" or len(header[1]) < 6:
        raise MidiParseError("Invalid MIDI header")
    ticks_per_beat = int.from_bytes(header[1][4:6], "big")
    if ticks_per_beat & 0x8000:
        raise MidiParseError("SMPTE MIDI timing is not supported")

    raw_tracks: list[dict[str, Any]] = []
    tempo_events: list[tuple[int, int]] = [(0, 500000)]
    while not parser.done:
        chunk_type, payload = parser.read_chunk()
        if chunk_type != b"MTrk":
            continue
        track = _parse_track(payload)
        raw_tracks.append(track)
        tempo_events.extend(track["tempo_events"])

    tempo_map = _build_tempo_map(tempo_events, ticks_per_beat)
    note_tracks = [track for track in raw_tracks if track["notes"]]
    parts: list[dict[str, Any]] = []
    for index, track in enumerate(note_tracks):
        fallback_name = work.part_names[index] if index < len(work.part_names) else f"Part {index + 1}"
        role = work.part_roles[index] if index < len(work.part_roles) else "声部"
        name = _clean_track_name(track["name"]) or fallback_name
        if len(note_tracks) == len(work.part_names):
            name = fallback_name
        notes = [
            {
                "pitch": note["pitch"],
                "start": round(_tick_to_seconds(note["start_tick"], tempo_map), 4),
                "duration": round(max(0.04, _tick_to_seconds(note["end_tick"], tempo_map) - _tick_to_seconds(note["start_tick"], tempo_map)), 4),
                "velocity": note["velocity"],
            }
            for note in track["notes"]
            if note["end_tick"] > note["start_tick"]
        ]
        if not notes:
            continue
        parts.append(
            {
                "name": name,
                "role": role,
                "program": track["program"],
                "channel": track["channel"],
                "note_count": len(notes),
                "range": [_midi_to_name(min(note["pitch"] for note in notes)), _midi_to_name(max(note["pitch"] for note in notes))],
                "notes": notes,
                "_order": index,
            }
        )

    parts.sort(key=lambda part: (0 if part["role"] == "独奏主角" else 1, part["_order"]))
    for part in parts:
        part.pop("_order", None)
    duration = max((note["start"] + note["duration"] for part in parts for note in part["notes"]), default=0)
    return {
        "parser_version": OPEN_SCORE_PARSER_VERSION,
        "tempo_bpm": round(60000000 / tempo_events[0][1], 2),
        "duration": round(duration, 3),
        "ticks_per_beat": ticks_per_beat,
        "parts": parts,
    }


class _MidiReader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.index = 0

    @property
    def done(self) -> bool:
        return self.index >= len(self.data)

    def read_chunk(self) -> tuple[bytes, bytes]:
        if self.index + 8 > len(self.data):
            raise MidiParseError("Unexpected end of MIDI file")
        chunk_type = self.data[self.index : self.index + 4]
        length = int.from_bytes(self.data[self.index + 4 : self.index + 8], "big")
        start = self.index + 8
        end = start + length
        if end > len(self.data):
            raise MidiParseError("Invalid MIDI chunk length")
        self.index = end
        return chunk_type, self.data[start:end]


def _parse_track(data: bytes) -> dict[str, Any]:
    index = 0
    tick = 0
    status: int | None = None
    name = ""
    program: int | None = None
    channel: int | None = None
    tempo_events: list[tuple[int, int]] = []
    active: dict[tuple[int, int], list[tuple[int, int]]] = {}
    notes: list[dict[str, Any]] = []

    while index < len(data):
        delta, index = _read_varlen(data, index)
        tick += delta
        event = data[index]
        if event < 0x80:
            if status is None:
                raise MidiParseError("Running status without prior status")
            event_type = status
            first_data: int | None = event
            index += 1
        else:
            event_type = event
            index += 1
            first_data = None
            if event_type < 0xF0:
                status = event_type

        if event_type == 0xFF:
            meta_type = data[index]
            index += 1
            length, index = _read_varlen(data, index)
            payload = data[index : index + length]
            index += length
            if meta_type == 0x03:
                name = payload.decode("utf-8", errors="replace").strip()
            elif meta_type == 0x51 and len(payload) == 3:
                tempo_events.append((tick, int.from_bytes(payload, "big")))
            elif meta_type == 0x2F:
                break
            continue

        if event_type in (0xF0, 0xF7):
            length, index = _read_varlen(data, index)
            index += length
            continue

        command = event_type & 0xF0
        event_channel = event_type & 0x0F
        size = 1 if command in (0xC0, 0xD0) else 2
        values: list[int] = []
        if first_data is not None:
            values.append(first_data)
        while len(values) < size:
            values.append(data[index])
            index += 1

        if channel is None and command in (0x80, 0x90, 0xA0, 0xB0, 0xC0, 0xE0):
            channel = event_channel
        if command == 0xC0:
            program = values[0]
        elif command == 0x90 and len(values) == 2:
            pitch, velocity = values
            key = (event_channel, pitch)
            if velocity > 0:
                active.setdefault(key, []).append((tick, velocity))
            else:
                _close_note(active, notes, key, tick)
        elif command == 0x80 and len(values) == 2:
            pitch = values[0]
            _close_note(active, notes, (event_channel, pitch), tick)

    for key, starts in active.items():
        for start_tick, velocity in starts:
            if tick > start_tick:
                notes.append({"pitch": key[1], "start_tick": start_tick, "end_tick": tick, "velocity": velocity})

    notes.sort(key=lambda item: (item["start_tick"], item["pitch"], item["end_tick"]))
    return {"name": name, "program": program, "channel": channel, "tempo_events": tempo_events, "notes": notes}


def _close_note(active: dict[tuple[int, int], list[tuple[int, int]]], notes: list[dict[str, Any]], key: tuple[int, int], end_tick: int) -> None:
    starts = active.get(key)
    if not starts:
        return
    start_tick, velocity = starts.pop(0)
    if not starts:
        active.pop(key, None)
    if end_tick > start_tick:
        notes.append({"pitch": key[1], "start_tick": start_tick, "end_tick": end_tick, "velocity": velocity})


def _read_varlen(data: bytes, index: int) -> tuple[int, int]:
    value = 0
    while True:
        if index >= len(data):
            raise MidiParseError("Unexpected end of variable length value")
        byte = data[index]
        index += 1
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            return value, index


def _build_tempo_map(tempo_events: list[tuple[int, int]], ticks_per_beat: int) -> list[dict[str, float]]:
    events = sorted(set(tempo_events), key=lambda item: item[0])
    if not events or events[0][0] != 0:
        events.insert(0, (0, 500000))
    segments: list[dict[str, float]] = []
    elapsed = 0.0
    last_tick = events[0][0]
    last_tempo = events[0][1]
    segments.append({"tick": float(last_tick), "seconds": elapsed, "tempo": float(last_tempo), "ticks_per_beat": float(ticks_per_beat)})
    for tick, tempo in events[1:]:
        if tick < last_tick:
            continue
        elapsed += ((tick - last_tick) * last_tempo) / ticks_per_beat / 1_000_000
        last_tick = tick
        last_tempo = tempo
        segments.append({"tick": float(tick), "seconds": elapsed, "tempo": float(tempo), "ticks_per_beat": float(ticks_per_beat)})
    return segments


def _tick_to_seconds(tick: int, tempo_map: list[dict[str, float]]) -> float:
    segment = tempo_map[0]
    for item in tempo_map:
        if item["tick"] > tick:
            break
        segment = item
    return segment["seconds"] + ((tick - segment["tick"]) * segment["tempo"]) / segment["ticks_per_beat"] / 1_000_000


def _clean_track_name(name: str) -> str:
    cleaned = " ".join(name.replace(":", " ").split())
    return cleaned[:40]


def _midi_to_name(pitch: int) -> str:
    names = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
    return f"{names[pitch % 12]}{pitch // 12 - 1}"
