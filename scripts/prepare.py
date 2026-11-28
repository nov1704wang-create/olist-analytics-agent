"""Prepare Olist v2 CSVs and local PostgreSQL credentials using Python's standard library."""

import codecs
import hashlib
from pathlib import Path
import secrets
import shutil
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "work" / "downloads" / "olist-v2.zip"
SOURCE = "https://api.kaggle.com/v1/datasets/download/olistbr/brazilian-ecommerce?datasetVersionNumber=2"
SHA256 = "967e41e04fc306fe604e2a693f488995a8b41e5047418f8a5c8e4abd6deca784"
TABLE_FILES = (
    "olist_customers_dataset.csv",
    "olist_orders_dataset.csv",
    "olist_sellers_dataset.csv",
    "olist_products_dataset.csv",
    "olist_order_items_dataset.csv",
    "olist_order_payments_dataset.csv",
    "olist_order_reviews_dataset.csv",
    "olist_geolocation_dataset.csv",
    "product_category_name_translation.csv",
)


def verify_archive(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != SHA256:
        raise ValueError(f"Archive checksum differs from the Olist v2 snapshot: {path}")


def prepare():
    ARCHIVE.parent.mkdir(parents=True, exist_ok=True)
    if ARCHIVE.is_file():
        verify_archive(ARCHIVE)
    else:
        with TemporaryDirectory(dir=ARCHIVE.parent) as temp:
            download = Path(temp) / "download.zip"
            with urlopen(SOURCE, timeout=90) as response, download.open("wb") as dest:
                shutil.copyfileobj(response, dest)
            verify_archive(download)
            download.replace(ARCHIVE)

    raw = ROOT / "data" / "olist-v2"
    raw.mkdir(parents=True, exist_ok=True)
    # Stage complete files before replacing the generated CSVs.
    with ZipFile(ARCHIVE) as archive, TemporaryDirectory(dir=raw.parent) as temp:
        for filename in TABLE_FILES:
            staged = Path(temp) / filename
            with archive.open(filename) as source, staged.open("wb") as dest:
                # The category translation header starts with a UTF-8 BOM.
                prefix = source.read(len(codecs.BOM_UTF8))
                if prefix != codecs.BOM_UTF8:
                    dest.write(prefix)
                shutil.copyfileobj(source, dest)
            staged.replace(raw / filename)

    try:
        with (ROOT / ".env").open("x", encoding="ascii") as env:
            env.write(f"POSTGRES_PASSWORD={secrets.token_urlsafe(32)}\n")
    except FileExistsError:
        pass  # Keep the password associated with an existing database volume.
    print(f"Olist v2 ready: {len(TABLE_FILES)} CSVs in {raw}")


if __name__ == "__main__":
    prepare()
