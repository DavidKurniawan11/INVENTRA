# INVENTRA — Intelligent Inventory & Stock Assistant for Daily Goods

![tests](https://github.com/USERNAME/inventra/actions/workflows/tests.yml/badge.svg)

Agen cerdas pengelolaan persediaan barang kebutuhan sehari-hari untuk warung dan usaha kecil.
INVENTRA mencatat stok, memeriksa kondisi persediaan berdasarkan aturan bisnis, menandai
**stok rendah**, dan menyajikan **rekomendasi pengadaan kembali**. Keputusan pembelian
tetap berada di tangan pemilik warung.

> Proyek mata kuliah Kecerdasan Buatan — Program Studi Informatika, Fakultas Ilmu Komputer,
> Universitas Bhayangkara Jakarta Raya (2026).
> Penyusun: David Kurniawan (202410715143) · Naufal Fadhil (202410715156)
> Dosen pengampu: Dr. Herlawati, S.Si., M.M., M.Kom

## Fitur

| Kode | Fitur |
| --- | --- |
| FR-01/02 | Kelola data barang dan perbarui stok (lengkap dengan riwayat perubahan) |
| FR-03 | Pemeriksaan stok semua barang |
| FR-04 | Identifikasi stok rendah (stok ≤ batas minimum) |
| FR-05 | Rekomendasi pengadaan kembali beserta jumlah saran |
| FR-07 | Dashboard web sederhana (terang/gelap otomatis) |

Aturan bisnis agen (BR-01 – BR-08) diterapkan di `app/agent.py`:

- Data tidak lengkap/tidak valid → status **Data Tidak Valid**, tanpa rekomendasi (BR-01, BR-06).
- Stok ≤ batas minimum → **Stok Rendah** + rekomendasi (BR-03, BR-04).
- Stok > batas minimum → **Stok Mencukupi**.
- Setiap perubahan data memicu pemeriksaan ulang (BR-08).
- Agen tidak pernah membeli otomatis (BR-07).

**Jumlah saran pembelian** = `batas_minimum × 2 − stok` (konstanta `TARGET_MULTIPLIER`
di `app/agent.py`, mudah diubah). Ini aturan sederhana buatan proyek, bukan hasil peramalan.

## Struktur proyek

```
inventra/
├── app/
│   ├── agent.py        # Agen cerdas berbasis aturan (murni, mudah diuji)
│   ├── service.py      # Penghubung database ↔ agen
│   ├── database.py     # SQLite + skema sesuai proposal
│   ├── schemas.py      # Validasi input (Pydantic)
│   ├── main.py         # REST API FastAPI
│   └── static/index.html   # Dashboard web
├── tests/              # Uji unit (agen) & integrasi (API)
├── seed.py             # Data contoh warung
├── demo_cli.py         # Demo agen di terminal
└── requirements.txt
```

## Menjalankan

Butuh Python 3.10+.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python demo_cli.py               # demo agen di terminal
python seed.py                   # (opsional) isi data contoh
uvicorn app.main:app --reload    # jalankan server
```

Buka <http://127.0.0.1:8000> untuk dashboard, dan <http://127.0.0.1:8000/docs> untuk dokumentasi API interaktif.
Database disimpan di `inventra.db` (ubah lewat variabel lingkungan `INVENTRA_DB`).

## API

| Metode | Endpoint | Fungsi |
| --- | --- | --- |
| GET | `/api/barang` | Daftar barang |
| POST | `/api/barang` | Tambah barang baru |
| PUT | `/api/barang/{id}` | Perbarui data barang / batas minimum |
| PUT | `/api/stok/{id}` | Perbarui jumlah stok |
| GET | `/api/stok` | Informasi persediaan |
| GET | `/api/stok/{id}/riwayat` | Riwayat perubahan stok |
| GET | `/api/pemeriksaan-stok` | Hasil pemeriksaan kondisi stok |
| GET | `/api/rekomendasi` | Rekomendasi pengadaan |

Contoh:

```bash
curl -X POST localhost:8000/api/barang -H "Content-Type: application/json" \
  -d '{"nama_barang":"Beras","satuan":"kg","jumlah_stok":8,"batas_minimum":10}'
curl localhost:8000/api/rekomendasi
```

## Pengujian

```bash
python -m pytest -q
```

Skenario mengikuti Rencana Pengujian proposal: input data, validasi, stok mencukupi,
stok rendah, pembaruan stok, rekomendasi, dan tampilan hasil.

## Batasan saat ini

- Belum ada autentikasi pengguna (NFR-04 dan tabel `pengguna`/`aturan_bisnis` pada proposal belum diimplementasikan).
- Belum ada peramalan permintaan atau integrasi kasir/pemasok (di luar ruang lingkup awal).
- Rekomendasi hanya bahan pertimbangan.

## Rencana pengembangan

- Autentikasi dan hak akses
- Peramalan kebutuhan stok dari riwayat penjualan
- Pencadangan data dan deployment (Docker)

## Lisensi

MIT — lihat [LICENSE](LICENSE).
