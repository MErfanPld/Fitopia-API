import os
import tempfile
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase

from config.envfile import load_env_file, parse_env


class EnvFileTests(SimpleTestCase):
    def test_parse(self):
        d = parse_env('# c\nA=1\nexport B="two words"\nC=\'x\'\nD=val # note\nbad line\nBAD KEY=no\nE=a=b\n')
        self.assertEqual(d, {"A": "1", "B": "two words", "C": "x", "D": "val", "E": "a=b"})

    def test_real_env_wins_and_missing_file_ok(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / ".env"
            p.write_text("FP_T1=file\nFP_T2=file\n")
            with mock.patch.dict(os.environ, {"FP_T1": "real"}, clear=False):
                os.environ.pop("FP_T2", None)
                self.assertEqual(load_env_file(p), 1)
                self.assertEqual(os.environ["FP_T1"], "real")
                self.assertEqual(os.environ["FP_T2"], "file")
                os.environ.pop("FP_T2", None)
            self.assertEqual(load_env_file(Path(t) / "nope"), 0)

    def test_settings_pick_up_dotenv_key(self):
        import subprocess, sys
        from django.conf import settings
        with tempfile.TemporaryDirectory() as t:
            # کپی تمیز: .env موقت در BASE_DIR ساخته نمی‌شود؛ مسیر با تابع تست می‌شود
            p = Path(t) / ".env"
            p.write_text("MELIPAYAMAK_API_KEY=abc\nMELIPAYAMAK_FROM=5000\nDJANGO_DEBUG=false\nDJANGO_SECRET_KEY=" + "x" * 50 + "\n")
            code = ("import os;from config.envfile import load_env_file;load_env_file(%r);"
                    "os.environ['DJANGO_SETTINGS_MODULE']='config.settings';import django;django.setup();"
                    "from django.conf import settings as s;print(s.SMS_BACKEND, s.DEBUG)" % str(p))
            env = {k: v for k, v in os.environ.items() if not k.startswith(("MELIPAYAMAK", "SMS_BACKEND", "DJANGO_"))}
            env["DJANGO_SKIP_DOTENV"] = ""  # بارگذاری دستی فایل بالا
            r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, cwd=str(settings.BASE_DIR))
            self.assertEqual(r.stdout.strip(), "accounts.sms.melipayamak_backend False", r.stderr)
