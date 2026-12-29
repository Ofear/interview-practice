"""The camera reader. A small fake program takes the place of the real one."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from robin.interview.look import LookReader, data_folder, python_folders, reader_command
from tests.practice_room import PracticeRoom

FAKE_READER = """
import json, sys
print(json.dumps({"ready": True}), flush=True)
while size := sys.stdin.buffer.read(4):
    picture = sys.stdin.buffer.read(int.from_bytes(size, "big"))
    if picture.endswith(b"stop"): break
    print(json.dumps({"face": True, "side": len(picture), "down": 1.5}), flush=True)
"""
PICTURE = b"\xff\xd8 a small picture"


@unittest.skipUnless(shutil.which("bwrap"), "needs Bubblewrap")
class LookTests(PracticeRoom):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.program = program = Path(folder.name) / "reader.py"
        program.write_text(FAKE_READER)
        for name, value in (("READER", program), ("reader_files", lambda: (Path(sys.executable), program))):
            change = patch(f"robin.interview.look.{name}", value)
            change.start()
            self.addCleanup(change.stop)
        super().setUp()

    def send(self, picture, **more):
        return self.client.post("/room/look", data=picture, headers=self.headers, **{"content_type": "application/octet-stream", **more})

    def test_a_picture_becomes_a_direction(self):
        reader = LookReader()
        self.addCleanup(reader.close)
        self.assertEqual(reader.read(PICTURE), {"face": True, "side": len(PICTURE), "down": 1.5})
        process = reader.process
        reader.read(PICTURE)
        self.assertIs(reader.process, process)

    def test_the_reader_has_no_network_and_cannot_write(self):
        real_file = self.program.parent / "written"
        self.program.write_text(f"""
import json, socket
def works(action):
    try: action(); return True
    except OSError: return False
print("{{}}", flush=True)
print(json.dumps({{"net": works(lambda: socket.create_connection(("1.1.1.1", 53), 2)), "home": works(lambda: open({str(Path.home() / ".bashrc")!r}))}}), flush=True)
works(lambda: open({str(real_file)!r}, "w"))
""")
        reader = LookReader()
        self.addCleanup(reader.close)
        self.assertEqual(reader.read(PICTURE), {"net": False, "home": False})
        reader.process.wait(5)
        self.assertFalse(real_file.exists())

    def test_the_box_never_shows_your_own_files(self):
        link = self.program.parent / "home" / "bin" / "python3"
        link.parent.mkdir(parents=True)
        link.symlink_to(sys.executable)
        with patch.dict("os.environ", {"XDG_DATA_HOME": str(link.parents[1] / "share")}):
            self.assertNotIn(str(link.parents[1]), python_folders(link))
            with patch("robin.interview.look.reader_files", lambda: (link, self.program)):
                self.assertNotIn(str(link.parents[1]), reader_command())
            self.assertTrue(data_folder().is_relative_to(link.parents[1]))

    def test_a_stuck_reader_is_stopped(self):
        for first_line in ("print('{}', flush=True)", ""):
            self.program.write_text(f"import time\n{first_line}\ntime.sleep(60)")
            reader = LookReader()
            self.addCleanup(reader.close)
            with patch("robin.interview.look.LONGEST_READ", .5), self.assertRaises(OSError):
                reader.read(PICTURE)

    def test_the_reader_starts_again_after_it_stopped(self):
        reader = LookReader()
        self.addCleanup(reader.close)
        with self.assertRaises(OSError):
            reader.read(PICTURE + b"stop")
        self.assertTrue(reader.read(PICTURE)["face"])

    def test_the_room_offers_it_and_it_is_off_at_first(self):
        page = self.client.get(self.job + "/room").get_data(as_text=True)
        self.assertIn('<input type="checkbox" id="watch-look">', page)
        self.assertEqual(self.send(PICTURE).json["down"], 1.5)

    def test_only_small_pictures_are_read(self):
        self.assertEqual(self.send(b"GIF89a").status_code, 400)
        self.assertEqual(self.send(PICTURE, content_type="image/jpeg").status_code, 415)
        self.assertEqual(self.send(PICTURE + bytes(130_000)).status_code, 413)

    def test_a_broken_reader_does_not_stop_the_interview(self):
        self.assertEqual(self.send(PICTURE + b"stop").status_code, 503)

    def test_it_can_be_switched_off(self):
        self.app.config["LOOK"] = False
        self.assertNotIn("watch-look", self.client.get(self.job + "/room").get_data(as_text=True))
        self.assertEqual(self.send(PICTURE).status_code, 404)
