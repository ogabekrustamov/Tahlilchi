"""Export the opt-in training dataset to a folder: images/ + labels.jsonl.

    python -m scripts.export_dataset --out dataset/                 # every sample
    python -m scripts.export_dataset --out dataset/ --reviewed      # only labels a person checked

Each line of labels.jsonl:
    {"id", "image", "label_source", "edited_fields", "label", "model_output",
     "qr_raw", "fiscal_total", "model", "prompt_version", "created_at"}

`label` is the best known truth (use it as the target). `model_output` is what the
model returned, useful for measuring errors. No Telegram or user ids are exported;
images are renamed to the sample id. Needs SUPABASE_URL / SUPABASE_SERVICE_KEY in .env.
The output folder holds user photos: keep it private and out of git.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from core.db import DatabaseError, Repository, get_repository

REVIEWED = ["user_confirmed", "user_edited", "team_verified"]
EXPORT_FIELDS = ("label_source", "edited_fields", "label", "model_output", "qr_raw", "fiscal_total",
                 "model", "prompt_version", "created_at")


async def export(repo: Repository, out: Path, sources: list[str] | None = None) -> dict[str, int]:
    images = out / "images"
    images.mkdir(parents=True, exist_ok=True)
    counts = {"exported": 0, "missing_image": 0}
    with (out / "labels.jsonl").open("w", encoding="utf-8") as f:
        for sample in await repo.list_training_samples(sources):
            name = f"{sample['id']}.jpg"
            try:
                (images / name).write_bytes(await repo.download_image(sample["image_path"]))
            except (DatabaseError, KeyError):
                counts["missing_image"] += 1
                continue
            line = {"id": sample["id"], "image": f"images/{name}", **{k: sample.get(k) for k in EXPORT_FIELDS}}
            f.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
            counts["exported"] += 1
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=Path("dataset"))
    parser.add_argument("--reviewed", action="store_true", help="only samples a person confirmed, edited or verified")
    args = parser.parse_args()
    counts = asyncio.run(export(get_repository(), args.out, REVIEWED if args.reviewed else None))
    print(f"exported {counts['exported']} samples to {args.out}/ ({counts['missing_image']} without an image)")


if __name__ == "__main__":
    main()
