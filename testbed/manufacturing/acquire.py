"""Fetch only three DOI-v1 assets; never execute upstream code or publish raw data."""
import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path

ASSETS = {
    "README.txt": ("15cfd855-69df-418b-b767-2b5ae7e58f1f", 4487,
                   "123b25c62bcfab3e4506ae77ba391915f5ed5f236559e24435b17efb02077df9"),
    "Product.csv": ("0be2b552-260d-43f2-9e36-fb4a3e71f85d", 3977,
                    "416527e5260c17003177e1389fd48042d9790be9ef9cabe4c6c07e583e01eb2f"),
    "Customer_Order.csv": ("d08bf859-1fc8-4469-922f-13be7516a30c", 9460535,
                           "e28ae8ac9b368b9496b153fafb5af685bd94ba1530ffcb308dfcd5403601f325"),
}


def acquire(root):
    root.mkdir(parents=True, exist_ok=True)
    receipts = []
    for name, (file_id, size, digest) in ASSETS.items():
        target = root / name
        if target.is_symlink():
            raise ValueError("symlink")
        url = f"https://data.mendeley.com/public-files/datasets/pf2w725pw3/files/{file_id}/file_downloaded"
        if target.exists():
            raw = target.read_bytes()
        else:
            # Standard curl handles the public CDN redirect. No authenticated
            # endpoint, browser cookies, challenge bypass, or upstream execution.
            result = subprocess.run(
                ["curl", "-fLsS", "--proto", "=https", "--proto-redir", "=https",
                 "--max-time", "30", "--max-filesize", str(size), url],
                capture_output=True, check=True, timeout=35)
            raw = result.stdout
        if len(raw) != size or hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(f"source_integrity:{name}")
        if not target.exists():
            with target.open("xb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            target.chmod(0o400)
        receipts.append({"file": name, "bytes": size, "sha256": digest, "url": url})
    return {"doi": "10.17632/pf2w725pw3.1", "licence": "CC BY 4.0",
            "author": "Rodrigo Furlan de Assis", "version": 1,
            "classification": "publisher WMS extract, anonymized/randomized",
            "files": receipts}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    print(json.dumps(acquire(args.root), indent=2))
