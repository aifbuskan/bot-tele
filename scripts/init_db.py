"""Inisialisasi database SQLite."""

# sys dan Path dipakai untuk memastikan modul root proyek dapat diimport.
import sys
from pathlib import Path

# ROOT menunjuk ke direktori proyek, bukan ke folder scripts.
ROOT = Path(__file__).resolve().parents[1]
# Tambahkan root ke PYTHONPATH hanya bila belum tersedia.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Import database setelah root ditambahkan agar eksekusi langsung script aman.
from database import db_init_database  # noqa: E402


def main() -> int:
    """Inisialisasi database dan kembalikan exit code."""
    # Buat tabel dan index secara idempoten; aman dijalankan berulang.
    db_init_database()
    return 0


if __name__ == "__main__":
    # Exit 0 ketika sukses dan exit non-nol bila ada exception.
    raise SystemExit(main())
