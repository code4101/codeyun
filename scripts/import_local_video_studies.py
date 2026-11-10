"""Plan a small local-video pilot; --execute transcribes exactly that bounded plan."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    import xlproject.loadenv  # noqa: F401 -- deployment environment authority
    from backend.core.video_study_import import plan_local_import, import_local_video
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--max-videos', type=int, default=3)
    parser.add_argument('--max-video-seconds', type=float, default=120)
    parser.add_argument('--max-total-seconds', type=float, default=300)
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    plan = plan_local_import(args.root, max_videos=args.max_videos,
                             max_video_seconds=args.max_video_seconds,
                             max_total_seconds=args.max_total_seconds)
    print(json.dumps({'plan': plan}, ensure_ascii=False), flush=True)
    if args.execute:
        for item in plan['selected']:
            result = import_local_video(Path(item['path']), root=args.root, max_seconds=args.max_video_seconds)
            print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
