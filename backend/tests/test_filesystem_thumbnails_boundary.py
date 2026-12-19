"""Thumbnail rendering fixtures use only generated temporary images and fake ffmpeg."""
import io
import subprocess
from types import SimpleNamespace
import pytest
from PIL import Image, ImageChops, ImageOps, ImageStat
from fastapi import HTTPException
from backend.core.resources import filesystem_thumbnails as core


def render(path,**kwargs):
    result=core.generate_thumbnail(absolute_path=str(path),**kwargs)
    return result.content,result.media_type


@pytest.mark.parametrize('mode,format,mime',[('RGB','JPEG','image/jpeg'),('RGBA','PNG','image/png'),('LA','PNG','image/png')])
def test_image_modes_and_aspect_ratio(tmp_path,mode,format,mime):
    path=tmp_path/'image.png';Image.new(mode,(400,200)).save(path)
    payload,media=render(path,max_edge=100)
    assert media==mime
    with Image.open(io.BytesIO(payload)) as output:
        assert output.format==format and output.size==(100,50)
        if mode in {'RGBA','LA'}:assert output.getextrema()[-1]==(0,0)


def test_palette_image_resizes_in_rgb_not_palette_indices(tmp_path):
    indices = Image.new('P', (120, 60))
    indices.putdata([x % 2 for _ in range(60) for x in range(120)])
    indices.putpalette([0, 0, 0, 255, 255, 255] + [0] * 762)
    path = tmp_path / 'palette.png'
    indices.save(path)
    payload, media = render(path, max_edge=64)
    assert media == 'image/jpeg'
    with Image.open(path) as source:
        expected = ImageOps.exif_transpose(source).convert('RGB')
        expected.thumbnail((64, 64), Image.Resampling.LANCZOS)
        with Image.open(io.BytesIO(payload)) as actual:
            assert actual.size == expected.size
            difference = ImageChops.difference(actual.convert('RGB'), expected)
            assert max(ImageStat.Stat(difference).mean) < 8


def test_cover_normalization_flattens_alpha_and_palette_on_white():
    from backend.core.devices.file_cover import normalize_cover_image_bytes
    transparent = Image.new('RGBA', (20, 10), (0, 0, 0, 0))
    buffer = io.BytesIO(); transparent.save(buffer, format='PNG')
    payload, mime = normalize_cover_image_bytes(buffer.getvalue())
    assert mime == 'image/jpeg'
    with Image.open(io.BytesIO(payload)) as cover:
        assert all(channel >= 250 for channel in cover.getpixel((5, 5))[:3])
    palette = Image.new('P', (20, 10), 0); palette.info['transparency'] = 0
    buffer = io.BytesIO(); palette.save(buffer, format='PNG')
    payload, _ = normalize_cover_image_bytes(buffer.getvalue())
    with Image.open(io.BytesIO(payload)) as cover:
        assert all(channel >= 250 for channel in cover.getpixel((5, 5))[:3])


def test_palette_transparency_and_exif_orientation(tmp_path):
    palette=tmp_path/'palette.png';img=Image.new('P',(100,50));img.info['transparency']=0;img.save(palette)
    payload,mime=render(palette);assert mime=='image/png'
    with Image.open(io.BytesIO(payload)) as image:assert image.mode=='RGBA'
    path=tmp_path/'oriented.jpg';img=Image.new('RGB',(80,40));exif=Image.Exif();exif[274]=6;img.save(path,exif=exif)
    payload,_=render(path)
    with Image.open(io.BytesIO(payload)) as image:assert image.size==(40,80)


def test_edge_and_quality_clamps_and_no_upscale(tmp_path,monkeypatch):
    path=tmp_path/'image.png';Image.new('RGB',(100,50)).save(path)
    original=Image.Image.save;seen=[]
    def save(image,fp,*args,**kwargs):seen.append(kwargs);return original(image,fp,*args,**kwargs)
    monkeypatch.setattr(Image.Image,'save',save)
    for edge,quality,size,clamped in [(1,1,(64,32),40),(9999,999,(100,50),95)]:
        payload,_=render(path,max_edge=edge,quality=quality)
        with Image.open(io.BytesIO(payload)) as image:assert image.size==size
        assert seen[-1]['quality']==clamped


@pytest.mark.parametrize('case,code',[('missing',404),('directory',400),('unsupported',400),('corrupt',400)])
def test_invalid_input(tmp_path,case,code):
    path=tmp_path/'missing.png'
    if case=='directory':path=tmp_path
    if case in {'unsupported','corrupt'}:
        path=tmp_path/('file.txt' if case=='unsupported' else 'file.png');path.write_bytes(b'not an image')
    with pytest.raises(HTTPException) as error:render(path)
    assert error.value.status_code==code


def test_decode_io_failure_then_recovery(tmp_path,monkeypatch):
    path=tmp_path/'image.png';Image.new('RGB',(80,40)).save(path);original=core.Image.open
    def fail(*a,**k):raise OSError('synthetic decode I/O')
    monkeypatch.setattr(core.Image,'open',fail)
    with pytest.raises(HTTPException) as error:render(path)
    assert error.value.status_code==500
    monkeypatch.setattr(core.Image,'open',original)
    assert render(path)[1]=='image/jpeg'


def test_video_command_timeout_failure_and_recovery(tmp_path,monkeypatch):
    path=tmp_path/'video.mp4';path.write_bytes(b'synthetic')
    monkeypatch.setattr(core.shutil,'which',lambda name:None)
    with pytest.raises(HTTPException) as error:render(path)
    assert error.value.status_code==501
    monkeypatch.setattr(core.shutil,'which',lambda name:'synthetic-ffmpeg')
    def timeout(*a,**k):raise subprocess.TimeoutExpired('synthetic',8)
    monkeypatch.setattr(core,'run_quiet',timeout)
    with pytest.raises(HTTPException) as error:render(path)
    assert error.value.status_code==504
    def fail(*a,**k):raise subprocess.CalledProcessError(1,'synthetic',stderr=b' decode failed ')
    monkeypatch.setattr(core,'run_quiet',fail)
    with pytest.raises(HTTPException) as error:render(path)
    assert error.value.status_code==500 and error.value.detail=='decode failed'
    calls=[]
    def run(command,**kwargs):calls.append((command,kwargs));return SimpleNamespace(stdout=b'fake-jpeg')
    monkeypatch.setattr(core,'run_quiet',run)
    assert render(path,max_edge=9000)==(b'fake-jpeg','image/jpeg')
    command,kwargs=calls[0];assert command[0]=='synthetic-ffmpeg' and str(path) in command
    assert 'scale=w=2048:h=2048:force_original_aspect_ratio=decrease' in command
    assert kwargs=={'capture_output':True,'check':True,'timeout':8}
