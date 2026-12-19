import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile

import package


class PackageTests(unittest.TestCase):
    def test_file_kind_gate(self):
        b = b"MZ" + bytes(58) + struct.pack("<I", 64)
        p = bytearray(b"PE\0\0" + struct.pack("<H", 0x8664) + bytes(20))
        p[22:26] = struct.pack("<HH", 2, 0x20b)
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "packer"
            f.write_bytes(b + p)
            package.validate_packer(f)
            p[22:26] = struct.pack("<HH", 0x2002, 0x20b)
            f.write_bytes(b + p)
            with self.assertRaises(ValueError):
                package.validate_packer(f)
            f.write_bytes(b"\x7fELF" + bytes(100))
            with self.assertRaises(ValueError):
                package.validate_packer(f)

    @unittest.skipUnless(os.environ.get("STIM_TEST_PACKER"), "requires built PS2 ELF and Windows packer")
    def test_cli_build_and_extract_distribution(self):
        packer = Path(os.environ["STIM_TEST_PACKER"]).resolve()
        zip_path = package.OUT / "Stim-Link.zip"
        subprocess.run([sys.executable, "package.py", "--packer", packer],
                       cwd=package.ROOT, check=True, capture_output=True)
        with zipfile.ZipFile(zip_path) as z, tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(z.testzip())
            z.extractall(tmp)
            app = Path(tmp) / "Stim Link"
            self.assertEqual((app / "PS2/APPS/StimLink/link.elf").read_bytes(),
                             (package.OUT / "link.elf").read_bytes())
            self.assertTrue((app / "PS2/APPS/StimLink/title.cfg").is_file())
            self.assertIn(b"link.elf", (app / "PS2/APPS/StimLink/title.cfg").read_bytes())
            package.validate_packer(app / "nuld-av/tools/psvpack.exe")
            record = json.loads((app / "BUILD-INFO.json").read_text(encoding="utf-8"))
            self.assertRegex(record["source_head"], r"^[0-9a-f]{40}$")
            self.assertEqual(len(record["files"]), 3)
            for name, info in record["files"].items():
                artifact = (app / name).read_bytes()
                self.assertEqual(info["sha256"], hashlib.sha256(artifact).hexdigest())
                self.assertEqual(info["bytes"], len(artifact))
            self.assertFalse((app / "nuld/config.ini").exists())
            with zipfile.ZipFile(app / "Fuentes.zip") as sources:
                self.assertIsNone(sources.testzip())
                self.assertIn("Stim Link/nuld-av/tools/psvpack.c", sources.namelist())
            for script in ("link/server/link.py", "nuld-av/tools/export_ab.py"):
                p = subprocess.run([sys.executable, app / script, "--help"],
                                   cwd=app, capture_output=True, check=True)
                self.assertIn(b"usage:", p.stdout)
            old = zip_path.read_bytes()
            reject = subprocess.run([sys.executable, "package.py", "--packer", package.OUT / "link.elf"],
                                    cwd=package.ROOT, capture_output=True)
            self.assertNotEqual(reject.returncode, 0)
            self.assertEqual(zip_path.read_bytes(), old)


if __name__ == "__main__":
    unittest.main()
