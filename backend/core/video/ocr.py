"""Burned-in subtitle evidence, using the shared OCR service and bounded batches.

Scanning never publishes text. Repeated observations form an evidence track; a
reviewed final transcript is a separate asset, leaving ASR and user edits intact.
"""
import json
import math
import re
import subprocess
import tempfile
import time
from difflib import SequenceMatcher
from pathlib import Path
from backend.core.video.study import study_directory, study_media_path
from backend.core.temp_paths import codeyun_temp_root
from backend.core.video.bilibili_import import write_asset


def bilibili_ocr_input(video_id: str) -> dict:
    """Resolve video-only range input for OCR; never persist signed URLs/cookies.

    Only short windows of subtitle-band images are decoded. Full video downloads
    are unnecessary, and the existing logged-in playback provider owns access.
    """
    from xml.etree import ElementTree
    from backend.core.video.bilibili_stream import resolve_bilibili_stream
    result = resolve_bilibili_stream(video_id, quality=80)
    ns = {'d': 'urn:mpeg:dash:schema:mpd:2011'}
    root = ElementTree.fromstring(result['manifest'])
    video = root.find('.//d:AdaptationSet[@contentType="video"]/d:Representation', ns)
    if video is None:
        raise ValueError('B 站没有返回可用于画面校对的视频流')
    url = video.findtext('d:BaseURL', namespaces=ns)
    width, height = int(video.get('width', 0)), int(video.get('height', 0))
    if not url or min(width, height) <= 0 or max(width, height) > 8192:
        raise ValueError('B 站画面尺寸或视频流无效')
    media = json.loads((study_directory(video_id) / 'media.json').read_text(encoding='utf-8'))
    return {'source': url, 'width': width, 'height': height,
            'signature': ['bilibili', video_id, media.get('cid'), result['quality'], width, height],
            'options': ['-rw_timeout', '20000000', '-headers',
                        'Referer: https://www.bilibili.com/\r\nUser-Agent: Mozilla/5.0\r\n']}


def full_width_subtitle_band(width: int, height: int, crop=None) -> tuple[int,int,int,int]:
    """Never truncate long lines horizontally; unknown layouts reserve bottom 25%."""
    if crop is None:
        y=int(height*.75)
        return (0,y,width,height-y)
    x,y,w,h=crop
    if x != 0 or w != width or y < 0 or h <= 0 or y+h > height:
        raise ValueError('字幕 OCR 必须保留完整画面宽度，且字幕带不能越界')
    return tuple(crop)


def subtitle_visual_features(image):
    """Cheap full-width glyph-edge signature, retaining native resolution.

    It tolerates a 1px compression fringe; it does not shrink a long line into a
    global perceptual hash, where changing one character could be drowned out.
    """
    import numpy as np
    from PIL import Image,ImageFilter
    gray=image.convert('L')
    ink=(np.asarray(gray)>=180)&(np.asarray(gray.filter(ImageFilter.MinFilter(5)))<=100)
    expanded=np.asarray(Image.fromarray(ink.astype('uint8')*255).filter(ImageFilter.MaxFilter(3)))>0
    return ink,expanded


def subtitle_visual_same(previous, current) -> bool:
    import numpy as np
    ink,expanded=current;old,old_expanded=previous
    if ink.shape != old.shape or min(int(ink.sum()),int(old.sum())) <= 200:
        return False  # Tiny/low-contrast text is too uncertain to skip OCR.
    novel=int(np.count_nonzero(ink & ~old_expanded))+int(np.count_nonzero(old & ~expanded))
    return novel <= 8


def plan_subtitle_ocr_frames(frames: list[Path], *, verify_frames: int = 6) -> list[list[int]]:
    """Group visually stable samples; compare to the anchor to avoid gradual drift."""
    from PIL import Image
    groups=[];anchor=None
    for index,path in enumerate(frames):
        with Image.open(path) as image: current=subtitle_visual_features(image)
        if groups and index-groups[-1][0] < verify_frames and subtitle_visual_same(anchor,current):
            groups[-1].append(index)
        else:
            groups.append([index]);anchor=current
    return groups


def scan_burned_subtitles(video_id: str, *, fps: float = 2, crop=None, skip_unchanged: bool = True,
                          budget_seconds: float | None = None, should_pause=None, progress=print,
                          on_checkpoint=None) -> dict:
    """Lightweight change detection precedes OCR, with bounded batches and checkpoints.

    OCR always receives the full-width band. Only image comparison is cheap;
    low-confidence anchors cause the entire visual group to be recognized. Reused
    frames explicitly cite their OCR anchor and are not independent OCR votes.
    Dense mode remains available for regression checks without touching finals.
    """
    from backend.core.ocr.preview import run_paddle_ocr_batch
    from backend.core.ocr.spatial_document import extract_ocr_spatial_document
    directory=study_directory(video_id)
    if not .5 <= fps <= 4: raise ValueError('OCR sampling rate out of bounds')
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    input_options=[];remote=False
    try:
        source=study_media_path(video_id)
    except FileNotFoundError:
        if not video_id.startswith('BV'):
            raise
        remote=True
        resolved=bilibili_ocr_input(video_id)
        source=resolved['source'];input_options=resolved['options']
        dimensions=resolved;signature=resolved['signature']
    else:
        probe=subprocess.run(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=width,height','-of','json',str(source)],check=True,capture_output=True,timeout=30,creationflags=flags)
        dimensions=json.loads(probe.stdout)['streams'][0]
        signature=[source.stat().st_size,source.stat().st_mtime_ns]
    crop=full_width_subtitle_band(dimensions['width'],dimensions['height'],crop)
    name='ocr-observations-gated' if skip_unchanged else 'ocr-observations'
    cache=directory/(name+'.json')
    state=json.loads(cache.read_text(encoding='utf-8')) if cache.exists() else {'signature':signature,'fps':fps,'crop':list(crop),'observations':[],'ocr_frames':0,'gate_version':'glyph-edges-v1'}
    # A changed source or scan contract invalidates the checkpoint. Restarting is
    # safer than repeatedly failing on stale crops, frame rates or media bytes.
    if (state.get('signature'),state.get('fps'),state.get('crop')) != (signature,fps,list(crop)):
        state={'signature':signature,'fps':fps,'crop':list(crop),'observations':[],'ocr_frames':0,'gate_version':'glyph-edges-v1'}
    duration=float(json.loads((directory/'media.json').read_text(encoding='utf-8'))['duration'])
    total_frames=math.ceil(duration*fps)
    state.setdefault('total_frames',total_frames)
    state.setdefault('next_frame',len(state['observations']))
    state['complete']=state['next_frame']>=state['total_frames']
    state['yielded']=False
    started=time.perf_counter();x,y,w,h=crop
    if state['complete']:
        write_asset(directory,name,state)
        return state
    def recognize(paths):
        results=run_paddle_ocr_batch(paths,shape_type='rectangle',options={'use_doc_orientation_classify':False,'use_doc_unwarping':False,'use_textline_orientation':False})
        output=[]
        for result in results:
            payload=result.get('document',{}).get('flags',{}).get('paddleocr_payload',{})
            # No horizontal clipping or center-only filtering: long/left-aligned
            # Chinese subtitle lines must reach OCR and review in full.
            lines = [line for line in extract_ocr_spatial_document(payload).get('lines', [])
                     if line.get('score', 0) >= .85 and sum(char.isalpha() for char in line['text']) >= 2]
            output.append([{'text':v['text'],'score':v['score']} for v in lines])
        state['ocr_frames']=state.get('ocr_frames',0)+len(paths)
        return output
    def should_yield():
        return ((budget_seconds is not None and time.perf_counter()-started >= budget_seconds)
                or bool(should_pause and should_pause()))
    # Keep only a short window of decoded samples on disk. Extracting every frame
    # of a two-hour lesson first would consume several gigabytes before the first
    # OCR checkpoint could be written.
    window_frames=max(8,round(30*fps if budget_seconds is not None else 120*fps))
    while state['next_frame'] < state['total_frames'] and not should_yield():
        first_frame=state['next_frame']
        frame_count=min(window_frames,state['total_frames']-first_frame)
        with tempfile.TemporaryDirectory(dir=codeyun_temp_root('video-ocr-scan')) as temporary:
            root=Path(temporary)
            try:
                subprocess.run([
                    'ffmpeg','-nostdin','-v','error',*input_options,'-ss',f'{first_frame/fps:.9f}',
                    '-i',str(source),'-t',f'{frame_count/fps:.9f}',
                    '-vf',f'fps={fps},crop={w}:{h}:{x}:{y}',
                    str(root/'%06d.png')],check=True,capture_output=True,timeout=300,creationflags=flags)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                if remote:
                    raise RuntimeError('B 站画面取样失败或超时，保留进度等待重试') from None
                raise
            frames=sorted(root.glob('*.png'))
            if not frames:
                if first_frame/fps < duration-1.5:
                    raise ValueError('视频提前结束或没有取到画面，不能判定画面无字幕')
                state['total_frames']=first_frame
                state['complete']=True
                write_asset(directory,name,state)
                break
            groups=(plan_subtitle_ocr_frames(frames,verify_frames=max(1,round(3*fps)))
                    if skip_unchanged else [[i] for i in range(len(frames))])
            for begin in range(0,len(groups),8):
                batch=groups[begin:begin+8]
                batch_started=time.perf_counter()
                anchors=recognize([frames[g[0]] for g in batch])
                recognized={g[0]:lines for g,lines in zip(batch,anchors)}
                uncertain=[i for g,lines in zip(batch,anchors) if not lines or min(v['score'] for v in lines)<.97 for i in g[1:]]
                for offset in range(0,len(uncertain),8):
                    indices=uncertain[offset:offset+8]
                    recognized.update(zip(indices,recognize([frames[i] for i in indices])))
                for group in batch:
                    for local_index in group:
                        index=first_frame+local_index
                        fresh=local_index in recognized
                        state['observations'].append({
                            'time':(index+.5)/fps,
                            'lines':recognized[local_index] if fresh else recognized[group[0]],
                            'recognition':'ocr' if fresh else 'reused',
                            'ocr_frame':index if fresh else first_frame+group[0]})
                state['next_frame']=first_frame+batch[-1][-1]+1
                state['processing_seconds']=state.get('processing_seconds',0)+time.perf_counter()-batch_started
                state['reused_frames']=sum(r.get('recognition')=='reused' for r in state['observations'])
                state['complete']=state['next_frame']>=state['total_frames']
                write_asset(directory,name,state)
                progress(f'OCR samples {len(state["observations"])}/{state["total_frames"]}, recognized {state["ocr_frames"]}')
                if on_checkpoint is not None:
                    on_checkpoint(state)
                if should_yield() and not state['complete']:
                    state['yielded']=True
                    break
            if state.get('yielded'):
                break
            state['next_frame']=first_frame+len(frames)
            state['complete']=state['next_frame']>=state['total_frames']
            write_asset(directory,name,state)
    return state


OCR_RECONCILE_ALGORITHM = 'burned-cue-reconcile-v2'


def _prefer_spoken_lines(observations: list[dict], segments: list[dict], fps: float) -> list[dict]:
    """Keep wrapped subtitles, but drop unrelated lines from the same frame."""
    from backend.core.video.punctuation import content

    normalized = []
    for frame in observations:
        lines = frame['lines']
        if len(lines) > 1:
            nearby = [content(s['text']) for s in segments
                      if s['start'] < frame['time'] + .5 / fps and s['end'] > frame['time'] - .5 / fps]
            if nearby and any(nearby):
                references = [*nearby, ''.join(nearby)]
                def similarity(text):
                    return max(SequenceMatcher(None, content(text), speech, autojunk=False).ratio()
                               for speech in references if speech)
                best = max(lines, key=lambda line: similarity(line['text']))
                best_score = similarity(best['text'])
                if best_score >= .5 and best_score >= similarity(''.join(line['text'] for line in lines)) + .04:
                    lines = [best]
        normalized.append({**frame, 'lines': lines})
    return normalized


def _split_overlapping_cue(text: str, originals: list[str]) -> tuple[float, list[str]]:
    """Split an OCR cue at aligned speech boundaries, preserving original timestamps."""
    if len(originals) < 2 or not all(originals):
        return 0, []
    alignment = SequenceMatcher(None, ''.join(originals), text, autojunk=False)
    strongest = max(SequenceMatcher(None, original, text, autojunk=False).ratio() for original in originals)
    score = alignment.ratio()
    if score < max(.58, strongest + .08):
        return 0, []
    offsets, offset = [0], 0
    for original in originals[:-1]:
        offset += len(original)
        for _, start, end, target_start, target_end in alignment.get_opcodes():
            if start < offset <= end:
                position = target_start + round((offset - start) * (target_end - target_start) / (end - start))
                offsets.append(position)
                break
    offsets.append(len(text))
    parts = [text[start:end] for start, end in zip(offsets, offsets[1:])]
    return (score, parts) if len(parts) == len(originals) and all(parts) else (0, [])


def reconcile_burned_subtitles(raw: dict, observations: list[dict], *, fps: float, duration: float) -> tuple[dict, dict]:
    """Use stable burned-in cues to revise text while retaining speech segments.

    Align a visual line across speech boundaries when its wording supports the split.
    Cues outside spoken bounds, low-confidence UI text and text unrelated to the
    ASR are excluded. The result is a constrained correction rather than a second
    unaligned transcript.
    """
    from backend.core.video.timing import timed_fragments
    # Automatic evidence may revise text but must never remove or reorder a
    # speech segment: personal subtitle revisions are addressed by segment index.
    segments=[dict(item) for item in raw.get('segments',[])]
    if not segments:
        return {'segments':[],'source':'ocr-candidate+asr'}, {
            'cues':0,'accepted_cues':0,'segments':0,'accepted_segments':0,
            'segment_ratio':0,'coverage_ratio':0,'confidence':0,'changed_segments':0,
            'auto_publish':False}
    speech_end=max(float(item['end']) for item in segments)
    cues=[cue for cue in subtitle_track(_prefer_spoken_lines(observations, segments, fps),fps)
          if cue['start'] < speech_end and cue['start'] < duration]
    assignments=[[] for _ in segments]
    accepted=[]
    for cue in cues:
        text=re.sub(r'\s+','',cue['text']).strip()
        if not text or len(text)>5000 or sum('\u4e00'<=c<='\u9fff' for c in text)<1:
            continue
        overlaps=[]
        for index,segment in enumerate(segments):
            overlap=max(0,min(cue['end'],float(segment['end']))-max(cue['start'],float(segment['start'])))
            if overlap>0:
                overlaps.append((overlap,index))
        if not overlaps:
            continue
        overlap,index=max(overlaps)
        if cue.get('score',0)<.90:
            continue
        touching = sorted(i for amount, i in overlaps if amount >= .18)
        centers = touching.index(index) if index in touching else -1
        texts = [re.sub(r'\s+', '', str(segments[i]['text'])) for i in touching]
        parts, split_at, score = [], 0, 0
        if centers >= 0:
            for left in range(centers + 1):
                for right in range(max(left + 2, centers + 1), len(touching) + 1):
                    strength, pieces = _split_overlapping_cue(text, texts[left:right])
                    if strength > score:
                        score, parts, split_at = strength, pieces, left
        if parts:
            for i, part in zip(touching[split_at:], parts):
                assignments[i].append((cue, part))
            accepted.append(cue)
            continue
        original=re.sub(r'\s+','',str(segments[index]['text']))
        if not original:
            continue
        similarity=SequenceMatcher(None,text,original,autojunk=False).ratio()
        length_ratio=len(text)/max(1,len(original))
        if similarity<.18 or not .25<=length_ratio<=2.5:
            continue
        assignments[index].append((cue,text))
        accepted.append(cue)
    corrected=[];changed=0;covered_seconds=0.0
    from backend.core.video.punctuation import content, preserve_source_punctuation
    for index, (segment, selected) in enumerate(zip(segments, assignments)):
        text=''.join(item[1] for item in selected) if selected else str(segment['text'])
        if selected and index > 0:
            previous = segments[index - 1]
            first_cue = selected[0][0]
            # Frame sampling can put the beginning of a line just after a speech boundary.
            if previous['start'] < segment['start'] and first_cue['start'] <= previous['end'] + .5 / fps:
                left, original = content(previous['text']), content(segment['text'])
                for length in range(min(len(left), len(text) - 1), 1, -1):
                    prefix = left[-length:]
                    if text.startswith(prefix) and not original.startswith(prefix):
                        text = text[length:].lstrip()
                        break
        if selected and (not text.strip() or not .25<=len(text)/max(1,len(str(segment['text'])))<=2.5):
            text=str(segment['text']);selected=[]
        # A matching substring alone does not justify deleting observable speech.
        if selected and content(text) in content(str(segment['text'])):
            text=str(segment['text'])
        text=preserve_source_punctuation(str(segment['text']),text)
        updated={**segment,'text':text}
        tokens=updated.get('tokens',[]);timestamps=updated.get('timestamps',[])
        updated['fragments']=(timed_fragments(text,tokens,timestamps,float(updated['end']))
                              if tokens and timestamps else [])
        if selected:
            updated['ocr_evidence']={
                'source':'burned-in-ocr','samples':sum(item[0]['samples'] for item in selected),
                'ocr_samples':sum(item[0].get('ocr_samples',0) for item in selected),
                'score':min(item[0]['score'] for item in selected),
            }
            covered_seconds+=sum(max(0,min(item[0]['end'],float(segment['end']))-max(item[0]['start'],float(segment['start'])))
                                 for item in selected)
        if text!=segment['text']:
            changed+=1
        corrected.append(updated)
    accepted_cues=len(accepted)
    speech_seconds=sum(max(0,float(item['end'])-float(item['start'])) for item in segments)
    metrics={
        'cues':len(cues),'accepted_cues':accepted_cues,'segments':len(segments),
        'accepted_segments':sum(bool(items) for items in assignments),
        'segment_ratio':sum(bool(items) for items in assignments)/len(segments),
        'coverage_ratio':min(1.0,covered_seconds/max(.001,speech_seconds)),
        'confidence':(sum(float(cue['score']) for cue in accepted)/accepted_cues if accepted_cues else 0),
        'changed_segments':changed,
    }
    metrics['auto_publish']=bool(accepted_cues>=3 and metrics['segment_ratio']>=.45
                                 and metrics['coverage_ratio']>=.55 and metrics['confidence']>=.93)
    return {'source':'ocr-corrected+asr','algorithm':OCR_RECONCILE_ALGORITHM,'segments':corrected},metrics


def subtitle_track(observations: list[dict], fps: float = 2) -> list[dict]:
    """Keep stable text runs, including single-frame candidates for manual review.

    Blank frames and differing characters split runs; do not silently normalize
    visually similar characters into assumed truth.
    """
    track=[]
    for row in observations:
        text=''.join(v['text'] for v in row['lines'])
        if not text: continue
        if track and text==track[-1]['text'] and row['time']-track[-1]['last_seen'] <= 1.5/fps:
            track[-1]['end']=row['time']+.5/fps;track[-1]['last_seen']=row['time'];track[-1]['samples']+=1;track[-1]['ocr_samples']+=row.get('recognition')!='reused'
        else:
            track.append({'start':max(0,row['time']-.5/fps),'end':row['time']+.5/fps,'last_seen':row['time'],'text':text,'samples':1,'ocr_samples':int(row.get('recognition')!='reused'),'score':min(v['score'] for v in row['lines'])})
    return track


def publish_reviewed_subtitles(video_id: str, segments: list[dict], *, review_notes: list[str]) -> dict:
    """Publish an explicitly reviewed OCR/ASR transcript; preserve immutable ASR.

    A changed source invalidates the derived final. Existing personal revisions
    block timeline replacement rather than silently reindexing someone's edits.
    """
    import hashlib
    from filelock import FileLock
    directory=study_directory(video_id)
    with FileLock(str(directory/'reviewed-subtitles.lock')):
        for path in directory.glob('my-subtitles-*.json'):
            if json.loads(path.read_text(encoding='utf-8')).get('revision',0)>0:
                raise ValueError('已有人工修订，需先迁移修订时间轴，不能直接发布新分段')
        media=json.loads((directory/'media.json').read_text(encoding='utf-8'))
        previous_end=0.0
        for segment in segments:
            if not (previous_end-.01 <= segment['start'] < segment['end'] <= media['duration']+.01):
                raise ValueError('校对字幕时间轴无效或重叠')
            if not segment['text'].strip() or len(segment['text'])>5000:
                raise ValueError('校对字幕文本无效')
            fragments=segment.get('fragments', [])
            if fragments:
                cursor=0
                for fragment in fragments:
                    if fragment['from'] != cursor or not cursor < fragment['to'] <= len(segment['text']):
                        raise ValueError('定位片段必须完整覆盖字幕文字')
                    cursor=fragment['to']
                if cursor != len(segment['text']): raise ValueError('定位片段遗漏文字')
            previous_end=segment['end']
        if not segments: raise ValueError('不能发布空的校对稿')
        data={'source':'ocr-reviewed+sensevoice','base_sha256':hashlib.sha256((directory/'subtitles.json').read_bytes()).hexdigest(),
              'review_notes':review_notes,'segments':segments}
        write_asset(directory,'reviewed-subtitles',data)
        return {'id':video_id,'segments':len(segments),'source':data['source']}


def publish_ocr_correction(video_id: str, candidate: dict, metrics: dict, *,
                           incremental: bool = False, verified_through: float | None = None) -> dict:
    """Publish a high-confidence OCR correction without changing the raw ASR.

    Segment boundaries and user revision indices remain stable. Any manual or
    reviewed transcript wins over this automatic derivative.
    """
    import hashlib
    from filelock import FileLock
    directory=study_directory(video_id)
    with FileLock(str(directory/'ocr-corrected.lock')):
        if (directory/'reviewed-subtitles.json').exists():
            return {'id':video_id,'status':'reviewed-preserved'}
        for path in directory.glob('my-subtitles-*.json'):
            if json.loads(path.read_text(encoding='utf-8')).get('revision',0)>0:
                return {'id':video_id,'status':'user-revision-preserved'}
        data={
            **candidate,
            'base_sha256':hashlib.sha256((directory/'subtitles.json').read_bytes()).hexdigest(),
            'metrics':metrics,
            'review_notes':['稳定画面字幕高置信度自动校正；原始 ASR 与人工修订均保留'],
        }
        if incremental:
            data['incremental']=True
            data['review_notes']=['画面校验进行中，已同步已验证分段的高置信度校正；原始 ASR 与人工修订均保留']
            if verified_through is not None:
                data['verified_through']=float(verified_through)
        write_asset(directory,'ocr-corrected-subtitles',data)
        return {'id':video_id,'status':'corrected' if not incremental else 'partial','segments':len(data['segments'])}


def build_reviewed_ocr_track(video_id: str, *, speech_end: float, text_edits: dict[str,str]) -> list[dict]:
    """Apply explicit frame-review decisions to OCR runs and retain genuine CTC anchors.

    Space-only OCR flicker is one cue. The speech/credits boundary is a review
    decision, never inferred merely because text appears in the subtitle band.
    """
    import re
    from backend.core.video.timing import timed_fragments
    directory=study_directory(video_id)
    state=json.loads((directory/'ocr-observations.json').read_text(encoding='utf-8'))
    raw=json.loads((directory/'subtitles.json').read_text(encoding='utf-8'))
    tokens=[];times=[]
    for s in raw['segments']:
        tokens.extend(s.get('tokens',[]));times.extend(s.get('timestamps',[]))
    normalized=[]
    for row in state['observations']:
        normalized.append({**row,'lines':[{**v,'text':re.sub(r'\s+','',v['text'])} for v in row['lines']]})
    track=[s for s in subtitle_track(normalized,state['fps']) if s['start']<speech_end]
    final=[]
    for cue in track:
        text=text_edits.get(cue['text'],cue['text'])
        if not text: continue
        end=min(cue['end'],speech_end)
        selected=[(t,s) for t,s in zip(tokens,times) if cue['start'] <= s < end]
        fragments=timed_fragments(text,[t for t,s in selected],[s for t,s in selected],end)
        final.append({'start':cue['start'],'end':end,'text':text,'fragments':fragments,
                      'evidence':{'source':'burned-in-ocr+frame-review','samples':cue['samples'],'ocr_score':cue['score']}})
    return final
