"""Burned-in subtitle evidence, using the shared OCR service and bounded batches.

Scanning never publishes text. Repeated observations form an evidence track; a
reviewed final transcript is a separate asset, leaving ASR and user edits intact.
"""
import json
import subprocess
import tempfile
import time
from pathlib import Path
from backend.core.video_study import study_directory, study_media_path
from backend.core.temp_paths import codeyun_temp_root
from backend.core.video_study_bilibili_import import write_asset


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


def scan_burned_subtitles(video_id: str, *, fps: float = 2, crop=None, skip_unchanged: bool = True, progress=print) -> dict:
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
    source=study_media_path(video_id)
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    probe=subprocess.run(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=width,height','-of','json',str(source)],check=True,capture_output=True,timeout=30,creationflags=flags)
    dimensions=json.loads(probe.stdout)['streams'][0]
    crop=full_width_subtitle_band(dimensions['width'],dimensions['height'],crop)
    signature=[source.stat().st_size,source.stat().st_mtime_ns]
    name='ocr-observations-gated' if skip_unchanged else 'ocr-observations'
    cache=directory/(name+'.json')
    state=json.loads(cache.read_text(encoding='utf-8')) if cache.exists() else {'signature':signature,'fps':fps,'crop':list(crop),'observations':[],'ocr_frames':0,'gate_version':'glyph-edges-v1'}
    if (state['signature'],state['fps'],state['crop']) != (signature,fps,list(crop)): raise ValueError('OCR source or scan settings changed')
    started=time.perf_counter();x,y,w,h=crop
    def recognize(paths):
        results=run_paddle_ocr_batch(paths,shape_type='rectangle',options={'use_doc_orientation_classify':False,'use_doc_unwarping':False,'use_textline_orientation':False})
        output=[]
        for result in results:
            payload=result.get('document',{}).get('flags',{}).get('paddleocr_payload',{})
            # No horizontal clipping or center-only filtering: long/left-aligned
            # Chinese subtitle lines must reach OCR and review in full.
            lines=[v for v in extract_ocr_spatial_document(payload).get('lines',[]) if v.get('score',0)>=.85 and sum('\u4e00'<=c<='\u9fff' for c in v['text'])>=2]
            output.append([{'text':v['text'],'score':v['score']} for v in lines])
        state['ocr_frames']=state.get('ocr_frames',0)+len(paths)
        return output
    with tempfile.TemporaryDirectory(dir=codeyun_temp_root('video-ocr-scan')) as temporary:
        root=Path(temporary)
        subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(source),'-vf',f'fps={fps},crop={w}:{h}:{x}:{y}',str(root/'%06d.png')],check=True,capture_output=True,timeout=300,creationflags=flags)
        frames=sorted(root.glob('*.png'))
        groups=plan_subtitle_ocr_frames(frames,verify_frames=max(1,round(3*fps))) if skip_unchanged else [[i] for i in range(len(frames))]
        groups=[g for g in groups if g[-1]>=len(state['observations'])]
        if groups and groups[0][0]!=len(state['observations']):raise ValueError('OCR checkpoint does not end at a visual group boundary')
        for begin in range(0,len(groups),8):
            batch=groups[begin:begin+8]
            anchors=recognize([frames[g[0]] for g in batch])
            recognized={g[0]:lines for g,lines in zip(batch,anchors)}
            uncertain=[i for g,lines in zip(batch,anchors) if not lines or min(v['score'] for v in lines)<.97 for i in g[1:]]
            for start in range(0,len(uncertain),8):
                indices=uncertain[start:start+8]
                recognized.update(zip(indices,recognize([frames[i] for i in indices])))
            for group in batch:
                for index in group:
                    fresh=index in recognized
                    state['observations'].append({'time':(index+.5)/fps,'lines':recognized[index] if fresh else recognized[group[0]],
                                                   'recognition':'ocr' if fresh else 'reused','ocr_frame':index if fresh else group[0]})
            state['processing_seconds']=time.perf_counter()-started
            state['reused_frames']=sum(r.get('recognition')=='reused' for r in state['observations'])
            write_asset(directory,name,state)
            progress(f'OCR samples {len(state["observations"])}/{len(frames)}, recognized {state["ocr_frames"]}')
    return state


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

def build_reviewed_ocr_track(video_id: str, *, speech_end: float, text_edits: dict[str,str]) -> list[dict]:
    """Apply explicit frame-review decisions to OCR runs and retain genuine CTC anchors.

    Space-only OCR flicker is one cue. The speech/credits boundary is a review
    decision, never inferred merely because text appears in the subtitle band.
    """
    import re
    from backend.core.video_study_timing import timed_fragments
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
