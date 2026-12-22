"""Turn bounded speech windows into natural subtitle cues and paragraphs.

Recognition windows are capped so CPU memory stays flat, but that cap must not
become a sentence boundary. SenseVoice tokens retain punctuation and real CTC
times, so each window can be split into natural sentence cues without another
recognition pass. Platform subtitles already arrive as cue timelines and are
left untouched.
"""
from __future__ import annotations

from difflib import SequenceMatcher
import json
import re
from pathlib import Path

from backend.core.video.timing import timed_fragments

LOCAL_TRANSCRIPT_SOURCE = 'local-sensevoice-int8:sentence-cues-v3'
LOCAL_TRANSCRIPT_TIMING = 'token-sentence-boundaries'
MAX_CUE_CHARS = 72
WINDOW_CONTEXT_SECONDS = 0.8
_OVERLAP_TOLERANCE = 0.35

_SENTENCE_END = re.compile(
    r'[。！？!?…]+[”’」』）】》\]]*'
    r'|(?<!\d)[.．](?!\d)[”’」』）】》\]]*(?=\s|$)'
)
_TERMINAL_END = re.compile(
    r'[。！？!?…]+[”’」』）】》\]]*\s*$'
    r'|(?<!\d)[.．](?!\d)[”’」』）】》\]]*\s*$'
)
_CLAUSE_END = re.compile(r'[，,；;：:、]+[”’」』）】》\]]*')


def _visible(text: str, start: int, end: int) -> int:
    return sum(char.isalnum() for char in text[start:end])


def _anchors(text: str, tokens: list[str], times: list[float]) -> dict[int, float]:
    """Map aligned text character positions to recognizer emission times."""
    if not tokens or len(tokens) != len(times):
        return {}
    raw = ''.join(tokens)
    stamps: list[float] = []
    for token, stamp in zip(tokens, times):
        stamps.extend([float(stamp)] * len(token))
    if raw == text:
        return {index: stamps[index] for index, char in enumerate(text) if char.isalnum()}
    result = {}
    for block in SequenceMatcher(None, raw, text, autojunk=False).get_matching_blocks():
        for offset in range(block.size):
            raw_index, text_index = block.a + offset, block.b + offset
            if text[text_index].isalnum():
                result[text_index] = stamps[raw_index]
    return result


def _inside_ascii_word(text: str, index: int) -> bool:
    left = text[index - 1] if index else ''
    right = text[index] if index < len(text) else ''
    return left.isascii() and left.isalnum() and right.isascii() and right.isalnum()


def _split_long_span(text: str, start: int, end: int, pause_cuts: list[int]) -> list[tuple[int, int]]:
    if _visible(text, start, end) <= MAX_CUE_CHARS:
        return [(start, end)]
    candidates = [match.end() for match in _CLAUSE_END.finditer(text, start, end)
                  if _visible(text, start, match.end()) >= 12 and _visible(text, match.end(), end) >= 12]
    candidates.extend(cut for cut in pause_cuts
                      if start + 10 <= cut <= end - 10
                      and _visible(text, start, cut) >= 10 and _visible(text, cut, end) >= 10)
    target = (start + end) / 2
    if candidates:
        cut = min(candidates, key=lambda position: abs(position - target))
    else:
        positions = [index for index in range(start + 10, end - 10) if not _inside_ascii_word(text, index)]
        cut = min(positions, key=lambda position: abs(position - target)) if positions else int(target)
    if not start < cut < end:
        return [(start, end)]
    return (_split_long_span(text, start, cut, pause_cuts)
            + _split_long_span(text, cut, end, pause_cuts))


def _sentence_spans(text: str, anchors: dict[int, float]) -> list[tuple[int, int]]:
    ordered = sorted(anchors)
    pause_cuts = [right for left, right in zip(ordered, ordered[1:])
                  if anchors[right] - anchors[left] >= .9]
    spans: list[tuple[int, int]] = []
    start = 0
    for match in _SENTENCE_END.finditer(text):
        if match.end() > start:
            spans.extend(_split_long_span(text, start, match.end(), pause_cuts))
            start = match.end()
    if start < len(text):
        spans.extend(_split_long_span(text, start, len(text), pause_cuts))
    return spans or [(0, len(text))]


def _token_ranges(text: str, tokens: list[str]) -> list[tuple[int, int]]:
    """Approximate each recognizer token's text span for cue-local token slices."""
    raw = ''.join(tokens)
    spans: list[tuple[int, int]] = []
    position = 0
    for token in tokens:
        spans.append((position, position + len(token)))
        position += len(token)
    if raw == text:
        return spans
    mapping = {}
    for block in SequenceMatcher(None, raw, text, autojunk=False).get_matching_blocks():
        for offset in range(block.size):
            mapping[block.a + offset] = block.b + offset
    result: list[tuple[int, int]] = []
    for start, end in spans:
        mapped = [mapping[index] for index in range(start, end) if index in mapping]
        result.append((min(mapped), max(mapped) + 1) if mapped else (-1, -1))
    return result


def _split_segment(segment: dict) -> list[dict]:
    tokens = segment.get('tokens') or []
    times = segment.get('timestamps') or []
    text = str(segment.get('text') or '')
    if not text or not tokens or len(tokens) != len(times):
        return [dict(segment)]
    anchors = _anchors(text, tokens, times)
    if not anchors:
        return [dict(segment)]
    spans = _sentence_spans(text, anchors)
    start_time, end_time = float(segment['start']), float(segment['end'])
    raw_starts, raw_ends = [], []
    for left, right in spans:
        matched = [anchors[index] for index in range(left, right) if index in anchors]
        if matched:
            raw_starts.append(min(matched))
            raw_ends.append(max(matched))
        else:
            total = max(1, len(text))
            raw_starts.append(start_time + (end_time - start_time) * left / total)
            raw_ends.append(start_time + (end_time - start_time) * right / total)
    starts = [start_time]
    for index in range(1, len(spans)):
        starts.append(max(starts[-1] + .04, raw_starts[index] - .06))
    if starts[-1] >= end_time - .04:
        total = max(1, len(text))
        starts = [start_time + (end_time - start_time) * spans[index][0] / total
                  for index in range(len(spans))]
    ends = []
    for index, start in enumerate(starts):
        if index == len(starts) - 1:
            end = end_time
        else:
            end = min(starts[index + 1], max(start + .04, raw_ends[index] + .24))
        ends.append(max(start + .01, end))
    token_ranges = _token_ranges(text, tokens)
    extra = {key: value for key, value in segment.items()
             if key not in {'start', 'end', 'text', 'tokens', 'timestamps', 'fragments'}}
    cues = []
    for index, ((left, right), start, end) in enumerate(zip(spans, starts, ends)):
        cue_tokens, cue_times = [], []
        for token, stamp, (token_left, token_right) in zip(tokens, times, token_ranges):
            if token_left < 0:
                continue
            middle = (token_left + token_right) / 2
            if left <= middle < right:
                cue_tokens.append(token)
                cue_times.append(float(stamp))
        cue = {**extra, 'start': start, 'end': end, 'text': text[left:right]}
        if cue_tokens:
            cue['tokens'] = cue_tokens
            cue['timestamps'] = cue_times
        cues.append(cue)
    return cues


def _slice_tokens(segment: dict, left: int, right: int) -> tuple[list[str], list[float]]:
    """Keep recognizer tokens whose mapped text spans intersect ``[left, right)``."""
    text = str(segment.get('text') or '')
    tokens = list(segment.get('tokens') or [])
    times = list(segment.get('timestamps') or [])
    if not tokens or len(tokens) != len(times):
        return [], []
    if left <= 0 and right >= len(text):
        return tokens, [float(stamp) for stamp in times]
    kept_tokens, kept_times = [], []
    for token, stamp, (token_left, token_right) in zip(tokens, times, _token_ranges(text, tokens)):
        if token_left < 0:
            continue
        if token_right > left and token_left < right:
            kept_tokens.append(token)
            kept_times.append(float(stamp))
    return kept_tokens, kept_times


def _anchor_span_time(anchors: dict[int, float], left: int, right: int) -> float | None:
    stamps = sorted(anchors[index] for index in range(left, right) if index in anchors)
    return stamps[len(stamps) // 2] if stamps else None


def _overlap_cut(prev: dict, current: dict, shared_left: float, shared_right: float):
    """Find the boundary between two overlapping decodes inside shared audio.

    Both windows heard the same audio in ``[shared_left, shared_right]``. The
    right window has right-hand context for the boundary word, so align on the
    longest reliable shared span and keep it once: prev keeps up to the span,
    current keeps the continuation after it. This drops the fabricated terminal
    punctuation of the hard cap and allows ``还。`` + ``还快`` to heal into
    ``还快``.
    """
    prev_text, cur_text = prev['text'], current['text']
    prev_anchors = _anchors(prev_text, prev.get('tokens') or [], prev.get('timestamps') or [])
    cur_anchors = _anchors(cur_text, current.get('tokens') or [], current.get('timestamps') or [])
    low, high = shared_left - _OVERLAP_TOLERANCE, shared_right + _OVERLAP_TOLERANCE
    # Compare only the text heard inside the shared audio window. Whole-window
    # matching can prefer a later repeated phrase over the boundary word.
    prev_near = [index for index, stamp in prev_anchors.items() if stamp >= low]
    cur_near = [index for index, stamp in cur_anchors.items() if stamp <= high]
    if not prev_near or not cur_near:
        return None
    prev_from = max(0, min(prev_near) - 2)
    cur_to = min(len(cur_text), max(cur_near) + 3)
    candidates = []
    for block in SequenceMatcher(None, prev_text[prev_from:], cur_text[:cur_to], autojunk=False).get_matching_blocks():
        if not block.size:
            continue
        prev_a, cur_b = prev_from + block.a, block.b
        visible = _visible(prev_text, prev_a, prev_a + block.size)
        if not visible:
            continue
        prev_time = _anchor_span_time(prev_anchors, prev_a, prev_a + block.size)
        cur_time = _anchor_span_time(cur_anchors, cur_b, cur_b + block.size)
        if prev_time is None or cur_time is None:
            continue
        if not (low <= prev_time <= high and low <= cur_time <= high):
            continue
        candidates.append((visible >= 2, visible, block.size,
                           prev_a + block.size, cur_b + block.size))
    if not candidates:
        return None
    strong = [row for row in candidates if row[0]]
    _, _, _, prev_cut, cur_cut = max(strong or candidates, key=lambda row: (row[1], row[2], row[3]))
    return prev_cut, cur_cut


def merge_recognized_windows(windows: list[dict], *, context_seconds: float = WINDOW_CONTEXT_SECONDS) -> list[dict]:
    """Join bounded ASR windows that decode a left-context overlap.

    Each window after the first starts ``context_seconds`` before its speech
    range so a word crossing the 15s inference cap has both sides. Overlapping
    text is removed using real shared anchors; only when alignment fails does
    it fall back to dropping the already covered prefix by timestamp.
    """
    result: list[dict] = []
    for raw in windows:
        current = {
            **raw,
            'start': float(raw['start']),
            'end': float(raw['end']),
            'context_start': float(raw.get('context_start', raw['start'])),
            'text': str(raw.get('text') or ''),
            'tokens': list(raw.get('tokens') or []),
            'timestamps': [float(stamp) for stamp in (raw.get('timestamps') or [])],
        }
        if not result:
            result.append(current)
            continue
        prev = result[-1]
        shared_left = max(prev['context_start'], current['context_start'])
        shared_right = min(prev['end'], current['end'])
        if shared_right <= shared_left or current['context_start'] >= prev['end']:
            result.append(current)
            continue
        prev_text, cur_text = prev['text'], current['text']
        cut = _overlap_cut(prev, current, shared_left, shared_right)
        if cut is None:
            anchors = _anchors(cur_text, current['tokens'], current['timestamps'])
            first = min((index for index, stamp in anchors.items() if stamp >= prev['end']), default=len(cur_text))
            cut = len(prev_text), first
        prev_cut, cur_cut = cut
        if cur_cut >= len(cur_text):
            continue
        prev_tokens, prev_times = _slice_tokens(prev, 0, prev_cut)
        cur_tokens, cur_times = _slice_tokens(current, cur_cut, len(cur_text))
        prev['text'] = prev_text[:prev_cut]
        prev['tokens'], prev['timestamps'] = prev_tokens, prev_times
        current['text'] = cur_text[cur_cut:]
        current['tokens'], current['timestamps'] = cur_tokens, cur_times
        if cur_times:
            boundary = min(cur_times)
        elif prev_times:
            boundary = max(prev_times) + .04
        else:
            boundary = current['start']
        if prev['text']:
            prev['end'] = max(prev['start'] + .01, min(current['end'] - .01, boundary))
            current['start'] = prev['end']
        else:
            result.pop()
            current['start'] = max(current['context_start'],
                                   min(current['end'] - .01, boundary))
        result.append(current)
    for segment in result:
        segment.pop('context_start', None)
    return result


def split_recognized_segments(segments: list[dict]) -> list[dict]:
    """Split bounded ASR windows into sentence cues, preserving every character.

    Hard 15s inference caps can land inside a sentence even after the boundary
    word is recovered, so adjacent windows without terminal punctuation are
    rejoined for sentence splitting. A long pause still separates utterances.
    """
    groups: list[dict] = []
    current = None
    for segment in segments:
        tokens = list(segment.get('tokens') or [])
        times = [float(stamp) for stamp in (segment.get('timestamps') or [])]
        if current is not None:
            gap = float(segment.get('start', 0)) - float(current.get('end', 0))
            previous_text = str(current.get('text') or '').strip()
            joined_ok = (not _TERMINAL_END.search(previous_text) and gap <= .8
                         and current.get('tokens') and tokens
                         and len(current['tokens']) == len(current.get('timestamps') or [])
                         and len(tokens) == len(times))
            if joined_ok:
                current['text'] = str(current.get('text') or '') + str(segment.get('text') or '')
                current['tokens'] = list(current['tokens']) + tokens
                current['timestamps'] = list(current.get('timestamps') or []) + times
                current['end'] = float(segment.get('end', current['end']))
                continue
            groups.append(current)
        current = {**segment, 'tokens': tokens, 'timestamps': times}
    if current is not None:
        groups.append(current)
    result: list[dict] = []
    for segment in groups:
        result.extend(_split_segment(segment))
    for current, following in zip(result, result[1:]):
        if current['end'] > following['start'] > current['start'] + .01:
            current['end'] = following['start']
    for cue in result:
        tokens, times = cue.get('tokens') or [], cue.get('timestamps') or []
        fragments = timed_fragments(cue['text'], tokens, times, float(cue['end'])) if tokens and times else []
        if fragments:
            cue['fragments'] = fragments
        else:
            cue.pop('fragments', None)
    return result


def migrate_local_subtitle_segments(video_id: str) -> dict:
    """Upgrade one legacy local transcript without rescanning video frames.

    User-edited or explicitly reviewed documents are never replaced. Existing
    complete OCR observations are replayed against the new sentence cues so the
    already verified glyph corrections survive without another OCR scan.
    """
    from filelock import FileLock, Timeout
    from backend.core.video.bilibili_import import write_asset
    from backend.core.video.study import study_directory, study_media_path

    directory: Path = study_directory(video_id)
    with FileLock(str(directory / 'subtitle-segmentation.lock'), timeout=10):
        if any(directory.glob('my-subtitles-*.json')):
            return {'id': video_id, 'status': 'personal-document-preserved'}
        if (directory / 'reviewed-subtitles.json').exists():
            return {'id': video_id, 'status': 'reviewed-preserved'}
        path = directory / 'subtitles.json'
        raw = json.loads(path.read_text(encoding='utf-8'))
        if not str(raw.get('source') or '').startswith('local-sensevoice'):
            return {'id': video_id, 'status': 'platform-preserved'}
        before = raw.get('segments') or []
        after = split_recognized_segments(before)
        upgraded = (raw.get('source') != LOCAL_TRANSCRIPT_SOURCE
                    or raw.get('timing') != LOCAL_TRANSCRIPT_TIMING)
        if after == before and not upgraded:
            return {'id': video_id, 'status': 'unchanged', 'segments': len(before)}
        raw['source'] = LOCAL_TRANSCRIPT_SOURCE
        raw['timing'] = LOCAL_TRANSCRIPT_TIMING
        raw['segments'] = after
        write_asset(directory, 'subtitles', raw)

        from backend.core.video.ocr_jobs import _read_json, _source_signature, audit_completed_ocr
        media_path = None
        try:
            media_path = study_media_path(video_id)
        except FileNotFoundError:
            pass
        signature = _source_signature(video_id, directory, media_path)
        scan = _read_json(directory / 'ocr-observations-gated.json', {}) or {}
        ocr_status = 'pending'
        if (scan.get('complete') and scan.get('total_frames')
                and len(scan.get('observations') or []) >= scan['total_frames']):
            stored_signature = scan.get('signature')
            stat = media_path.stat() if media_path else None
            if stat and (not stored_signature or list(stored_signature) == [stat.st_size, stat.st_mtime_ns]):
                try:
                    with FileLock(str(directory / 'ocr-audit.lock')).acquire(timeout=0.5):
                        ocr_status = audit_completed_ocr(video_id, signature, scan).get('status', 'pending')
                except Timeout:
                    ocr_status = 'deferred'
        return {'id': video_id, 'status': 'migrated' if after != before else 'upgraded',
                'before': len(before),
                'after': len(after), 'ocr': ocr_status}
