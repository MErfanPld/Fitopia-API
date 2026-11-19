"""Import / update the global exercise library from the bundled public-domain free-exercise-db.

    python manage.py import_exercise_library            # idempotent upsert, images via CDN
    python manage.py import_exercise_library --download-media   # also copy images into MEDIA storage
"""
import json
from pathlib import Path
from urllib.request import urlopen

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand
from django.db import transaction

from coach_panel.exercise_library import SOURCE, map_record
from coach_panel.models import Exercise

DATA = Path(__file__).resolve().parents[2] / "data" / "free_exercise_db.json"


class Command(BaseCommand):
    help = "Import the public-domain exercise library (free-exercise-db) into the global Exercise table."

    def add_arguments(self, parser):
        parser.add_argument("--download-media", action="store_true", help="Download images from the CDN into MEDIA storage.")
        parser.add_argument("--media-dir", help="Copy images from a local free-exercise-db checkout (its `exercises/` folder) into MEDIA storage.")

    def handle(self, *args, **opts):
        records = json.loads(DATA.read_text(encoding="utf-8"))
        existing = {e.source_id: e for e in Exercise.objects.filter(source=SOURCE, gym__isnull=True)}
        created = updated = 0
        with transaction.atomic():
            for rec in records:
                data = map_record(rec)
                if opts.get("media_dir"):
                    data["images"] = [self._copy(Path(opts["media_dir"]) / rel, rec["id"], i) for i, rel in enumerate(rec.get("images") or [])]
                elif opts["download_media"]:
                    data["images"] = [self._store(url, rec["id"], i) for i, url in enumerate(data["images"])]
                obj = existing.get(data["source_id"])
                if obj is None:
                    Exercise.objects.create(gym=None, coach=None, **data)
                    created += 1
                else:
                    for k, v in data.items():
                        setattr(obj, k, v)
                    obj.save()
                    updated += 1
        named = Exercise.objects.filter(source=SOURCE).exclude(name_fa="").count()
        self.stdout.write(self.style.SUCCESS(f"library: {created} created, {updated} updated, {named} with Persian names"))

    def _copy(self, src: Path, ex_id, i):
        path = f"exercises/{ex_id}/{i}.jpg"
        if not default_storage.exists(path):
            default_storage.save(path, ContentFile(src.read_bytes()))
        return default_storage.url(path)

    def _store(self, url, ex_id, i):
        path = f"exercises/{ex_id}/{i}.jpg"
        if not default_storage.exists(path):
            with urlopen(url, timeout=30) as r:  # noqa: S310 (pinned public CDN URL)
                default_storage.save(path, ContentFile(r.read()))
        return default_storage.url(path)
