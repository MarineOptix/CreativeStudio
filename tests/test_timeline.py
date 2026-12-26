import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "studio"))
import build


class TimelineTests(unittest.TestCase):
    def test_trim_and_fades(self):
        ff = build.find_ffmpeg()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i",
                            "color=black:s=90x160:r=24:d=2,drawbox=color=gray:t=fill:enable='gte(t,0.5)'",
                            str(root / "clip.mp4")], check=True)
            rows = [dict(id=str(i), kind="video", source="clip.mp4", source_in=.5, source_out=1.5,
                         start=i, end=i+1, transition=effect, crop=dict(x=0,y=0,w=90,h=160))
                    for i, effect in enumerate(["cut", "black", "white"])]
            job = dict(id="test", brand="passmuster", output="result.mp4", timeline=rows,
                       format=dict(width=90, height=160, duration=3, fps=24))
            path = root / "job.json"
            path.write_text(json.dumps(job))
            result = build.build(path, ff, None, True)
            pixels = subprocess.check_output([ff, "-v", "error", "-i", str(result), "-vf", "scale=1:1",
                                              "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1"])
            self.assertEqual(len(pixels), 72)
            self.assertLess(pixels[24], 20)
            self.assertGreater(pixels[48], 230)
            for i in [0, 12, 36, 60, 71]:
                self.assertTrue(100 < pixels[i] < 150)
