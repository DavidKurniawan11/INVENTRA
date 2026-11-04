"""Demo agen INVENTRA di terminal tanpa server/database.

Pakai:  python demo_cli.py
"""
from app.agent import jalankan_agen

DATA = [
    {"id_barang": 1, "nama_barang": "Beras", "jumlah_stok": 8, "batas_minimum": 10},
    {"id_barang": 2, "nama_barang": "Minyak Goreng", "jumlah_stok": 15, "batas_minimum": 5},
    {"id_barang": 3, "nama_barang": "Gula Pasir", "jumlah_stok": 4, "batas_minimum": 4},
    {"id_barang": 4, "nama_barang": "Kopi", "jumlah_stok": None, "batas_minimum": 5},
]

hasil, rekom = jalankan_agen(DATA)
print("=== HASIL PEMERIKSAAN ===")
for h in hasil:
    print(f"[{h.status:<16}] {h.nama_barang or '(tanpa nama)':<15} {h.pesan}")
print("\n=== REKOMENDASI PENGADAAN ===")
for r in rekom:
    print(f"- {r.nama_barang}: saran beli ±{r.jumlah_saran:g}")
if not rekom:
    print("Tidak ada rekomendasi.")
print("\nCatatan: rekomendasi hanya bahan pertimbangan; keputusan akhir di tangan pengguna.")
