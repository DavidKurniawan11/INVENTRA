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

- Dashboard responsif untuk persediaan, transaksi cepat, stok rendah, rekomendasi,
  riwayat operasional, dan aktivitas terbaru.
- Autentikasi berbasis sesi, pergantian password wajib, serta role `ADMIN` dan `OPERATOR`.
- Assistant inventory deterministik yang menjawab berdasarkan data SQLite dan aturan agent.
- Reporting Center dengan pratinjau dan ekspor CSV/XLSX.
- Audit event untuk autentikasi dan tindakan penting, termasuk ekspor laporan.
- Pembatasan login berbasis riwayat UTC per akun dan alamat IP, dengan status cooldown dari server.
- Penghapusan akun pengguna secara lunak; sesi dicabut dan identitas historis tetap tersedia di audit.
- Password awal minimal 8 karakter, di-hash Argon2id, serta tidak pernah disertakan dalam respons API.
- Ilustrasi warung sembako lokal untuk login, ringkasan dashboard, dan kondisi kosong. Background dashboard/login dapat memakai `app/static/assets/warung-background.webp` atau `.png`; SVG lokal digunakan sebagai fallback.
- Migrasi SQLite aditif dan idempoten; tabel serta data lama dipertahankan.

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
│   ├── agent.py           # Agen berbasis aturan
│   ├── assistant_api.py   # Endpoint percakapan per pengguna
│   ├── assistant_service.py
│   ├── auth_api.py        # Login, sesi, profil, dan password
│   ├── create_admin.py    # Bootstrap administrator interaktif
│   ├── database.py        # SQLite dan migrasi aditif
│   ├── report_api.py      # Pratinjau dan ekspor CSV/XLSX
│   ├── security.py        # Hash password, sesi, CSRF, dan role
│   ├── user_api.py        # Pengguna dan audit admin
│   ├── main.py            # REST API FastAPI
│   └── static/
│       ├── assets/README.md # Petunjuk menambahkan gambar background
│       ├── index.html       # UI responsif
│       └── warung.svg       # Ilustrasi fallback
├── tests/                 # Unit dan integrasi
├── seed.py             # Data contoh warung
├── demo_cli.py         # Demo agen di terminal
└── requirements.txt
```

## Menjalankan

Butuh Python 3.10+.

```bash
python -m venv .venv

   # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt

python -m app.create_admin       # buat administrator pertama (password dimasukkan interaktif)
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Buka <http://127.0.0.1:8000> untuk dashboard. Login pertama dengan administrator yang dibuat oleh perintah
di atas; pengguna baru dan pengguna yang password-nya direset wajib mengganti password saat login.
Dokumentasi API tersedia di <http://127.0.0.1:8000/docs>.

Database default berada di `inventra.db`; atur `INVENTRA_DB` sebelum menjalankan server untuk memakai
lokasi berbeda. Saat aplikasi mulai, skema baru ditambahkan secara idempoten tanpa menghapus tabel
atau catatan lama. Tetap buat dan verifikasi backup database sebelum deployment atau upgrade.
Untuk deployment HTTPS, aktifkan cookie `Secure` dengan variabel lingkungan `INVENTRA_COOKIE_SECURE=1`.
Cookie sesi juga diberi `HttpOnly` dan `SameSite=Lax`; browser UI mengirim token CSRF untuk setiap
request yang mengubah data.

Jalankan `python demo_cli.py` untuk demo agent lokal. `python seed.py` hanya untuk mengisi database
contoh; jangan jalankan pada database operasional tanpa memeriksa isi skrip terlebih dahulu.
UI harus diakses melalui server FastAPI, bukan membuka file HTML langsung atau memakai Live Server.

## API

| Metode | Endpoint | Fungsi |
| --- | --- | --- |
| GET | `/api/barang` | Daftar barang |
| POST | `/api/barang` | Tambah barang baru |
| PUT | `/api/barang/{id}` | Perbarui data barang / batas minimum |
| DELETE | `/api/barang/{id}` | Hapus barang dan data stok terkait |
| PUT | `/api/stok/{id}` | Perbarui jumlah stok |
| POST | `/api/stok/{id}/transaksi` | Catat penjualan atau restok masuk berdasarkan jumlah unit |
| GET | `/api/stok` | Informasi persediaan |
| GET | `/api/stok/{id}/riwayat` | Riwayat perubahan stok |
| GET | `/api/ringkasan-operasional` | Ringkasan penjualan, restok, dan aktivitas hari ini |
| GET | `/api/analitik/pergerakan?days=7` | Agregat transaksi dan total stok harian dari histori |
| GET | `/api/aktivitas` | Cari dan filter riwayat aktivitas (`tanggal`, `jenis`, `q`, `limit`) |
| POST | `/api/aktivitas/reset-hari-ini` | Reset ringkasan harian tanpa menghapus riwayat |
| GET | `/api/pemeriksaan-stok` | Hasil pemeriksaan kondisi stok |
| GET | `/api/rekomendasi` | Rekomendasi pengadaan |
| GET/POST | `/api/auth/...` | Status bootstrap, login, sesi, logout, dan ganti password |
| GET | `/api/auth/login-status?username=...` | Status cooldown dan waktu tunggu server (publik) |
| PATCH | `/api/auth/profile` | Ubah nama tampilan sendiri |
| GET/POST/PATCH | `/api/users` | Daftar, buat, dan kelola pengguna (admin) |
| DELETE | `/api/users/{id}` | Nonaktifkan dan tandai akun sebagai dihapus (admin) |
| POST | `/api/users/{id}/reset-password` | Reset password pengguna (admin) |
| GET | `/api/audit-events` | Peristiwa audit (admin) |
| GET/POST/DELETE | `/api/assistant/...` | Percakapan assistant per pengguna |
| GET | `/api/reports/preview` | Pratinjau laporan |
| GET | `/api/reports/{jenis}.{csv\|xlsx}` | Ekspor laporan |

Penjualan dan restok masuk memperbarui stok serta dicatat sebagai aktivitas terpisah. Aktivitas penambahan barang, penyesuaian stok manual, dan perubahan batas minimum juga tercatat. Reset harian hanya mengatur ulang titik awal ringkasan; semua catatan aktivitas dan data barang tetap tersimpan.
Menghapus barang menghapus stok, riwayat stok, hasil pemeriksaan, dan rekomendasi yang terkait. Catatan aktivitas tetap disimpan sebagai arsip dengan nama barang.

Semua endpoint API selain login dan status bootstrap membutuhkan sesi aktif. Request `POST`, `PUT`,
`PATCH`, dan `DELETE` juga membutuhkan header `X-CSRF-Token` yang diberikan oleh endpoint login atau
`/api/auth/me`. `ADMIN` dapat mengelola pengguna, menghapus barang, mereset ringkasan, dan membaca
audit; `OPERATOR` dapat mengelola transaksi dan barang serta membaca laporan.

Password pembuatan akun, reset, dan pergantian password minimal 8 karakter tanpa aturan komposisi
karakter. Saat pengguna dibuat atau password direset, admin memasukkan password sementara; UI
menampilkannya sekali setelah berhasil dan menyediakan salin. Password disimpan sebagai hash Argon2id.
Penghapusan pengguna adalah soft-delete agar relasi dan histori audit tetap utuh; akun yang dihapus
tidak dapat diaktifkan kembali melalui endpoint pengelolaan biasa.

Endpoint publik `GET /api/auth/login-status?username=...` memberikan `can_attempt` dan
`retry_after_seconds` berdasarkan waktu backend UTC. Login dibatasi setelah lima kegagalan dalam jendela
15 menit per akun dan IP; kegagalan dari username berbeda pada IP yang sama tetap dihitung bersama.
Status akun nonaktif baru ditampilkan setelah kredensialnya benar, sementara login gagal tetap memakai
pesan generik. Aktivasi kembali memulai ulang hitungan khusus akun tanpa menghapus audit percobaan.

Assistant bukan LLM dan tidak menghubungi provider eksternal. Jawabannya ditentukan oleh aturan agent,
data inventori saat ini, serta riwayat transaksi yang tersimpan. Rekomendasi pengadaan adalah saran,
bukan pembelian otomatis atau peramalan permintaan. Ekspor XLSX/CSV mengikutkan seluruh baris yang
sesuai filter; pratinjau membatasi tampilan hingga 20 baris. Laporan persediaan dan rekomendasi adalah
snapshot saat ini, bukan laporan historis.

Contoh endpoint API dapat dicoba setelah login melalui UI atau `/docs`. Jangan menaruh password atau
token sesi di command history atau membagikan token CSRF/session.

## Pengujian

```bash
python -m pytest -q
```

Suite mencakup validasi stok, transaksi, migrasi/autentikasi, role, assistant, laporan,
dan ekspor.

## Batasan saat ini

- Assistant menggunakan aturan deterministik; belum ada LLM atau integrasi eksternal.
- Belum ada peramalan permintaan, integrasi kasir/pemasok, atau ekspor PDF.
- Harga beli tidak tersedia pada skema barang saat ini.
- Rekomendasi hanya bahan pertimbangan dan tidak melakukan pembelian otomatis.

## Lisensi

MIT — lihat [LICENSE](LICENSE).
