"""Capture WeChat frames and register annotated scenes (developer CLI).

    python -m backend.core.messaging.wechat_vision.annotate capture --account wxid_x
    python -m backend.core.messaging.wechat_vision.annotate add --image F.png --title 主窗口 \
        --window main --shapes shapes.json
    python -m backend.core.messaging.wechat_vision.annotate remove --title 旧场景
    python -m backend.core.messaging.wechat_vision.annotate check --account wxid_x

``capture`` holds the desktop GUI lease, fixes the main window to the standard
size and writes every visible window of the account to a temp directory.
``shapes.json`` is a list of ``{"title", "box": [x, y, w, h] (pixels),
"identity": off|required|decisive, "ocr": text, "mode": contains|exact,
"jump": scene number or "0", "tolerance", "jitter", "image": role,
"anchor": right|bottom|bottom-right, "mask": foreground}``.
``check`` prints the scenes recognized right now with timings.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np

from . import assets


@contextmanager
def session(account: str):
    from backend.core.runtime.resource_leases import DESKTOP_GUI_RESOURCE, hold_resource
    from .context import WeChatContext
    from .window import WeChatWindows
    with hold_resource(DESKTOP_GUI_RESOURCE, f'wechat-vision-annotate:{account}'):
        with WeChatWindows.open(account) as windows:
            yield WeChatContext(windows)


def save_frames(frames, directory: Path) -> list[dict]:
    directory.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime('%H%M%S')
    rows = []
    for index, frame in enumerate(frames):
        path = directory / f'{stamp}_{index}_{"main" if frame.main else "popup"}.png'
        cv2.imencode('.png', frame.image)[1].tofile(path)
        rows.append({'path': str(path), 'main': frame.main, 'class': frame.cls, 'title': frame.title,
                     'size': frame.size, 'client': frame.client})
    return rows


def add(image: Path, title: str, window: str, shapes_path: Path, folder: str, layer: int | None,
        description: str, root: Path | None = None, window_class: str = '') -> dict:
    frame = cv2.imdecode(np.fromfile(image, dtype=np.uint8), cv2.IMREAD_COLOR)
    if frame is None:
        raise FileNotFoundError(image)
    size = (frame.shape[1], frame.shape[0])
    specs = json.loads(shapes_path.read_text(encoding='utf-8'))
    tree = assets.load_tree(root)
    existing = next((node for node in assets.iter_images(tree) if node.get('title') == title), None)
    filename = existing['filename'] if existing else assets.store_image(frame, assets.next_number(tree, root), root)
    if existing:
        assets.store_image(frame, int(Path(filename).stem), root)
    shapes = [assets.make_shape(spec['title'], tuple(spec['box']), size, identity=spec.get('identity', 'off'),
                                image=spec.get('image'), ocr_text=spec.get('ocr', ''), ocr_mode=spec.get('mode', 'contains'),
                                tolerance=int(spec.get('tolerance', 20)), jitter=int(spec.get('jitter', 0)),
                                jump=str(spec.get('jump', '0')), anchor=spec.get('anchor', ''), mask=spec.get('mask', ''),
                                description=spec.get('description', ''))
              for spec in specs]
    node = assets.upsert_view(tree, title=title, filename=filename, size=size, window=window, shapes=shapes,
                              folder=folder, layer=layer, window_class=window_class,
                              description=description)
    assets.save_tree(tree, root)
    return {'title': title, 'filename': filename, 'shapes': len(shapes), 'id': node['id']}


def main(argv=None):
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    capture = commands.add_parser('capture')
    capture.add_argument('--account', required=True)
    capture.add_argument('--out', type=Path)
    register = commands.add_parser('add')
    register.add_argument('--image', type=Path, required=True)
    register.add_argument('--title', required=True)
    register.add_argument('--window', choices=['main', 'popup'], required=True)
    register.add_argument('--shapes', type=Path, required=True)
    register.add_argument('--folder', default='场景')
    register.add_argument('--layer', type=int)
    register.add_argument('--description', default='')
    register.add_argument('--window-class', default='', help='popup Win32 class-name suffix')
    remove = commands.add_parser('remove')
    remove.add_argument('--title', required=True)
    check = commands.add_parser('check')
    check.add_argument('--account', required=True)
    args = parser.parse_args(argv)
    if args.command == 'add':
        print(json.dumps(add(args.image, args.title, args.window, args.shapes, args.folder, args.layer,
                             args.description, window_class=args.window_class), ensure_ascii=False))
        return
    if args.command == 'remove':
        tree = assets.load_tree()
        filename = assets.remove_view(tree, args.title)
        assets.save_tree(tree)
        print(json.dumps({'removed': args.title, 'filename': filename}, ensure_ascii=False))
        return
    from backend.core.temp_paths import codeyun_temp_root
    with session(args.account) as context:
        started = time.perf_counter()
        frames = context.observe()
        captured = time.perf_counter()
        if args.command == 'capture':
            print(json.dumps(save_frames(frames, args.out or codeyun_temp_root('wechat-vision', 'captures')),
                             ensure_ascii=False, indent=1))
            return
        scenes = context.scenes()
        print(json.dumps({'capture_ms': round((captured - started) * 1000), 'match_ms': round((time.perf_counter() - captured) * 1000),
                          'windows': [{'class': frame.cls, 'main': frame.main, 'size': frame.size} for frame in frames],
                          'scenes': [{'title': view.title, 'id': view.id, 'main': frame.main} for view, frame in scenes]},
                         ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
