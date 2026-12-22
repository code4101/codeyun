"""Keep original transcript text and paragraph indices while enriching seek timing."""
import json
import re
from difflib import SequenceMatcher
from filelock import FileLock
from backend.core.video.study import study_directory, study_media_path

_SENTENCE_BREAK = re.compile(
    r'[。！？!?…]+[”’」』）】》\]]*'
    r'|(?<!\d)[.．](?!\d)[”’」』）】》\]]*(?=\s|$)'
)
_CLAUSE_BREAK = re.compile(r'[，,；;：:、]+[”’」』）】》\]]*')
_MAX_FRAGMENT_CHARS = 72
_MIN_FRAGMENT_ALNUM = 4
_PAUSE_SECONDS = 0.8


def timed_fragments(text: str, tokens: list[str], times: list[float], end: float) -> list[dict]:
    """Map matching recognizer characters to real CTC emission times, never guess times.

    Punctuation and ITN can differ from the saved text. Only matching characters
    anchor seeks; unaligned text stays attached to the previous reliable anchor.
    Boundaries follow sentence/clause punctuation and genuine pauses, never a
    fixed character count that cuts phrases in half.
    """
    if len(tokens) != len(times) or not tokens:
        return []
    raw, stamps = '', []
    for token, stamp in zip(tokens, times):
        raw += token
        stamps.extend([stamp] * len(token))
    anchors = {}
    for block in SequenceMatcher(None, text, raw, autojunk=False).get_matching_blocks():
        for k in range(block.size):
            if text[block.a+k].isalnum():
                anchors[block.a+k] = stamps[block.b+k]
    if not anchors or len(anchors) < sum(c.isalnum() for c in text) * .65:
        return []
    cuts = {0, len(text)}
    for pattern in (_SENTENCE_BREAK, _CLAUSE_BREAK):
        cuts.update(match.end() for match in pattern.finditer(text) if 0 < match.end() < len(text))
    ordered = sorted(anchors)
    for left, right in zip(ordered, ordered[1:]):
        preceding = max((cut for cut in cuts if cut <= right), default=0)
        if right - preceding >= _MIN_FRAGMENT_ALNUM and anchors[right] - anchors[left] >= _PAUSE_SECONDS:
            cuts.add(right)
    # Only very long unpunctuated stretches fall back to a balanced cut; short
    # subtitles and one-sentence cues remain a single seekable phrase.
    changed = True
    while changed:
        changed = False
        bounds = sorted(cuts)
        for left, right in zip(bounds, bounds[1:]):
            visible = sum(text[i].isalnum() for i in range(left, right))
            if visible <= _MAX_FRAGMENT_CHARS:
                continue
            inner = [i for i in ordered if left + 6 < i < right - 6]
            if not inner:
                continue
            target = (left + right) / 2
            cuts.add(min(inner, key=lambda i: abs(i - target)))
            changed = True
            break
    # Attach tiny greeting/filler fragments to a neighbour instead of exposing a
    # one- or two-character hover target.
    changed = True
    while changed:
        changed = False
        bounds = sorted(cuts)
        for left, middle, right in zip(bounds, bounds[1:], bounds[2:]):
            left_visible = sum(text[i].isalnum() for i in range(left, middle))
            right_visible = sum(text[i].isalnum() for i in range(middle, right))
            if (left_visible < _MIN_FRAGMENT_ALNUM or right_visible < _MIN_FRAGMENT_ALNUM) and left_visible + right_visible <= _MAX_FRAGMENT_CHARS:
                cuts.remove(middle)
                changed = True
                break
    bounds = sorted(cuts)
    result = []
    for left, right in zip(bounds, bounds[1:]):
        matching = [anchors[i] for i in range(left, right) if i in anchors]
        if not matching:
            if result:
                result[-1]['to'] = right
            continue
        if not result:
            left = 0
        result.append({'from': left, 'to': right, 'start': min(matching), 'end': min(end, max(matching) + .18)})
    # An unaligned leading clause must remain visible, attached to the first
    # genuine speech anchor rather than silently disappearing from the UI.
    if result:
        result[0]['from'] = 0
        result[-1]['to'] = len(text)
        result[0]['start'] = min(result[0]['start'], min(times))
    # Browser string offsets use UTF-16 code units (including emoji surrogate pairs).
    for fragment in result:
        for key in ('from', 'to'):
            fragment[key] = len(text[:fragment[key]].encode('utf-16-le')) // 2
    return result


def refine_study_timing(video_id: str, *, progress=lambda message: None) -> dict:
    """Backfill bounded audio windows; publish only timing, never replace source or edits."""
    from backend.core.settings import get_settings
    from backend.core.video.imports import transcribe_local_video
    from backend.core.video.bilibili_import import write_asset
    directory = study_directory(video_id)
    with FileLock(str(directory.parent/'bilibili-subtitles.lock')), FileLock(str(directory/'timing.lock')):
        original = json.loads((directory/'subtitles.json').read_text(encoding='utf-8'))
        if not original['source'].startswith('local-'):
            return {'id':video_id,'status':'platform-timing-retained'}
        path = study_media_path(video_id)
        media = json.loads((directory/'media.json').read_text(encoding='utf-8'))
        model = get_settings().data_dir/'models/wechat-sensevoice-int8-20240717'
        tokens, times = [], []
        for start in range(0, int(media['duration'])+1, 120):
            if start >= media['duration']: break
            progress(f'细化字幕时间轴 {start:.0f}/{media["duration"]:.0f} 秒')
            result = transcribe_local_video(path, model, start_seconds=start, duration_seconds=min(120,media['duration']-start))
            for segment in result['segments']:
                tokens.extend(segment.get('tokens',[]));times.extend(segment.get('timestamps',[]))
        aligned = []
        for segment in original['segments']:
            selected = [(t,s) for t,s in zip(tokens,times) if segment['start']-.15 <= s < segment['end']]
            aligned.append({'text':segment['text'],'fragments':timed_fragments(segment['text'],[t for t,s in selected],[s for t,s in selected],segment['end'])})
        write_asset(directory,'timing',{'source':'sensevoice-ctc','segments':aligned})
        return {'id':video_id,'aligned':sum(bool(s['fragments']) for s in aligned),'total':len(aligned)}
