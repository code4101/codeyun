"""Register the main Chan media tree without running speech inference."""
import sys
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parents[3] / 'xlproject' / 'src')]
import xlproject.loadenv
from backend.core.video.chan_transcription import register_chan_videos
import json
if __name__ == '__main__':
    print(json.dumps(register_chan_videos(), ensure_ascii=False), flush=True)
