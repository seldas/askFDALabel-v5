"""
Import FDA UNII chemical structures (UNII -> SMILES / InChIKey / MF) into
PostgreSQL `labeling.unii_chem_struct` for local RDKit structure search.

Source: https://precision.fda.gov/uniisearch/archive/latest/UNII_Data.zip
Target: data/downloads/unii/UNII_Data.zip -> labeling.unii_chem_struct
"""

import csv
import io
import os
import sys
import urllib.request
import zipfile
from pathlib import Path
from psycopg2.extras import execute_values

current_dir = Path(__file__).resolve().parent
repo_root = current_dir
for parent in [current_dir] + list(current_dir.parents):
    if (parent / '.env').exists() or (parent / '.env.template').exists():
        repo_root = parent
        break

if (repo_root / 'backend').exists():
    sys.path.append(str(repo_root / 'backend'))
else:
    sys.path.append(str(repo_root))

sys.path.append(str(current_dir))

if os.path.exists('/data'):
    data_dir = Path('/data')
else:
    data_dir = repo_root / 'data'

from pg_utils import PGUtils

UNII_DATA_URL = "https://precision.fda.gov/uniisearch/archive/latest/UNII_Data.zip"


def ensure_zip(zip_path: Path, force_download: bool = False) -> Path:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    if zip_path.exists() and not force_download:
        return zip_path
    print(f"Downloading FDA UNII archive from {UNII_DATA_URL} -> {zip_path} ...")
    req = urllib.request.Request(UNII_DATA_URL, headers={"User-Agent": "askFDALabel-UNII/1.0"})
    with urllib.request.urlopen(req, timeout=120) as resp, open(zip_path, "wb") as out:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
    print(f"Downloaded {zip_path.stat().st_size / (1024 * 1024):.2f} MB.")
    return zip_path


def import_unii_structures(force_download: bool = False):
    zip_path = data_dir / "downloads" / "unii" / "UNII_Data.zip"
    ensure_zip(zip_path, force_download=force_download)

    conn = PGUtils.get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("""
            CREATE TABLE IF NOT EXISTS labeling.unii_chem_struct (
                unii TEXT PRIMARY KEY,
                preferred_term TEXT,
                smiles TEXT NOT NULL,
                inchikey TEXT,
                mf TEXT,
                substance_type TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_unii_chem_struct_inchikey "
                "ON labeling.unii_chem_struct(inchikey);"
            )
        conn.commit()

        rows = []
        with zipfile.ZipFile(zip_path, "r") as zf:
            records_name = next(
                (n for n in zf.namelist() if "UNII_Records" in n and n.endswith(".txt")),
                None,
            )
            if not records_name:
                raise RuntimeError(f"Could not find UNII_Records*.txt inside {zip_path}")
            print(f"Reading {records_name} from {zip_path} ...")
            with zf.open(records_name, "r") as raw:
                text_stream = io.TextIOWrapper(raw, encoding="utf-8", errors="replace", newline="")
                reader = csv.DictReader(text_stream, delimiter="\t")
                for rec in reader:
                    unii = (rec.get("UNII") or "").strip()
                    smiles = (rec.get("SMILES") or "").strip()
                    if not unii or not smiles:
                        continue
                    rows.append((
                        unii,
                        (rec.get("DISPLAY_NAME") or rec.get("UTF8_DISPLAY_NAME") or "").strip(),
                        smiles,
                        (rec.get("INCHIKEY") or "").strip() or None,
                        (rec.get("MF") or "").strip() or None,
                        (rec.get("SUBSTANCE_TYPE") or "").strip() or None,
                    ))

        print(f"Parsed {len(rows)} UNII records with SMILES. Upserting into labeling.unii_chem_struct ...")
        batch_size = 5000
        with conn.cursor() as cur:
            for start in range(0, len(rows), batch_size):
                batch = rows[start:start + batch_size]
                execute_values(
                    cur,
                    """
                    INSERT INTO labeling.unii_chem_struct
                        (unii, preferred_term, smiles, inchikey, mf, substance_type)
                    VALUES %s
                    ON CONFLICT (unii) DO UPDATE SET
                        preferred_term = EXCLUDED.preferred_term,
                        smiles = EXCLUDED.smiles,
                        inchikey = EXCLUDED.inchikey,
                        mf = EXCLUDED.mf,
                        substance_type = EXCLUDED.substance_type,
                        updated_at = CURRENT_TIMESTAMP
                    """,
                    batch,
                )
        conn.commit()

        with conn.cursor() as cur:
            cur.execute("""
                SELECT
                    count(*) AS total_struct,
                    count(*) FILTER (
                        WHERE EXISTS (
                            SELECT 1 FROM labeling.active_ingredients_map m
                            WHERE m.unii = u.unii AND m.is_active = 1
                        )
                    ) AS linked_to_spl
                FROM labeling.unii_chem_struct u
            """)
            row = cur.fetchone()
            total_struct = row["total_struct"] if isinstance(row, dict) else row[0]
            linked_to_spl = row["linked_to_spl"] if isinstance(row, dict) else row[1]
            print(
                f"[SUCCESS] labeling.unii_chem_struct ready: "
                f"{total_struct} total structures, {linked_to_spl} directly linked to active SPL ingredients."
            )
    finally:
        conn.close()


if __name__ == "__main__":
    import_unii_structures(force_download="--download" in sys.argv)
