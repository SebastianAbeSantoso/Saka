# Saka

Saka membantu mahasiswa Universitas Lambung Mangkurat memantau tenggat tugas di Moodle dan jadwal presensi di Portal Akademik. Dari satu dasbor di komputer sendiri, kamu bisa melihat tugas baru, perubahan tenggat, dan presensi yang sedang dibuka.

**[Unduh ZIP](https://github.com/SebastianAbeSantoso/ULM-simari-checker/archive/refs/heads/main.zip)** · [Mulai di Windows](#mulai-di-windows) · [Jadwal otomatis](#jadwal-otomatis) · [Pemecahan masalah](#pemecahan-masalah)

## Mulai di Windows

Pasang [Python 3.10 atau versi yang lebih baru](https://www.python.org/downloads/windows/) beserta pip. Pastikan Chrome atau Edge tersedia.

1. Ekstrak berkas ZIP, lalu klik dua kali **[Saka.bat](Saka.bat)**. Saka akan memasang paket yang belum tersedia dan membuka dasbor di peramban.
2. Buka **Pengaturan → Akun SIMARI → Masuk manual**. Masuk ke SIMARI di jendela yang muncul.
3. Pilih **Periksa sekarang**, lalu buka **Riwayat**. Saka menyimpan hasil pertama sebagai acuan dan menampilkan perubahan pada pemeriksaan berikutnya.

> [!TIP]
> Untuk mencoba Saka tanpa masuk ke SIMARI, pilih **Lihat contoh** di bawah judul halaman. Pilih **Kembali** untuk melihat datamu lagi. Jadwal yang sudah aktif tetap berjalan selama kamu melihat contoh.

## Jadwal otomatis

Buka **Pengaturan → Pemeriksaan otomatis**. Saka mengatur jadwal langsung dari dasbor.

| Tujuan | Langkah |
| --- | --- |
| Mengaktifkan jadwal | Aktifkan **Jalankan sesuai jadwal**, pilih selang waktu pada **Periksa setiap**, lalu pilih **Simpan pengaturan**. |
| Menyesuaikan hari dan jam kuliah | Aktifkan **Batasi hari pemeriksaan** atau **Batasi jam pemeriksaan**. Pilih **+ Tambah rentang waktu** jika perlu, lalu simpan. |
| Menjeda pemeriksaan | Nonaktifkan **Jalankan sesuai jadwal**, lalu simpan. Aktifkan kembali dan simpan untuk melanjutkan. |
| Menghapus jadwal | Pilih **Hapus jadwal** dan konfirmasikan. Hari, jam, dan selang pemeriksaan kembali ke setelan awal, termasuk pemeriksaan tambahan untuk presensi. Akun, notifikasi, dan riwayat tetap tersimpan. |

Misalnya, pilih **30 menit**, tandai **Sen** sampai **Jum**, lalu atur jam **07.00–17.00**. Saka akan memeriksa setiap setengah jam pada hari kerja, mulai pukul 07.00 hingga 16.30. Zona waktu bawaan adalah WITA.

**Biarkan jendela terminal terbuka dan pastikan komputer tetap menyala tanpa masuk ke mode tidur.** Kamu boleh menutup tab peramban. Jika terminal ditutup atau komputer dimulai ulang, jalankan kembali `Saka.bat` untuk melanjutkan jadwal tersimpan.

## Menu utama

| Menu | Kegunaan |
| --- | --- |
| **Ringkasan** | Melihat waktu pemeriksaan berikutnya, tenggat terdekat, dan presensi yang sedang dibuka. |
| **Aktivitas** | Mencari tugas, menyaring aktivitas berdasarkan status, dan mengekspor hasil ke CSV. |
| **Presensi** | Melihat jadwal pertemuan, catatan kehadiran, dan sisa waktu untuk mengisi presensi. |
| **Riwayat** | Membandingkan tenggat lama dan baru, meninjau kendala, serta mengekspor perubahan atau hasil pemeriksaan. |
| **Pengaturan** | Mengelola akun SIMARI, jadwal, Moodle, presensi, notifikasi komputer, dan Discord. |

> [!IMPORTANT]
> Secara bawaan, **Saka hanya membaca data presensi**. Fitur eksperimental untuk menandai **Hadir** memerlukan konfirmasi pada setiap pertemuan yang kamu ikuti. Menjeda atau menghapus jadwal tidak membatalkan konfirmasi yang masih aktif. Pilih **Batalkan konfirmasi** sebelum Saka mencoba mengisi presensi. Selalu periksa hasilnya di Portal Akademik.

## Pemecahan masalah

- **Tab tertutup?** Buka kembali tautan pribadi yang tertera di terminal. Jika terminal juga tertutup, jalankan `Saka.bat` lagi.
- **Sesi berakhir?** Buka **Pengaturan → Akun SIMARI → Masuk manual**, masuk kembali, lalu pilih **Periksa sekarang**.
- **Tugas atau pertemuan belum muncul?** Periksa pesan di **Riwayat**. Jika pemeriksaan gagal, dasbor masih bisa menampilkan data dari pemeriksaan terakhir yang berhasil.
- **Menggunakan macOS atau Linux?** Ikuti [panduan menjalankan Saka dari terminal](#menjalankan-saka-dari-terminal).

Saka adalah proyek mahasiswa dan bukan aplikasi resmi ULM. Jaga kerahasiaan tautan dasbor dan isi folder proyek. Jika disimpan, kata sandi, URL kalender, dan URL webhook Discord tersimpan tanpa enkripsi di `.env`. Kamu bisa mengosongkan kata sandi jika memilih **Masuk manual**.

## Menjalankan Saka dari terminal

Di Windows, macOS, atau Linux, buka terminal di folder proyek. Gunakan Python 3.10 atau versi yang lebih baru. Jika perintah Python di komputermu adalah `python3`, ganti `python` dengan `python3`.

```sh
python -m pip install -r requirements.txt
python dashboard.py
```

Jika Chrome dan Edge tidak tersedia, pasang Chromium dengan `python -m playwright install chromium`. Untuk menghentikan Saka, tekan **Ctrl+C**. Jalankan satu penjadwal saja untuk setiap akun.

| Perintah | Kegunaan |
| --- | --- |
| `python check.py --demo` | Membandingkan dua hasil pemeriksaan dengan data contoh tanpa koneksi internet. |
| `python check.py --login` | Masuk ke SIMARI melalui peramban. |
| `python check.py` | Memeriksa Moodle dan Portal Akademik serta menampilkan perubahan. |
| `python check.py --all` | Menyertakan agenda mendatang. |
| `python check.py --only presensi` | Memeriksa presensi saja. Gunakan `--only elearning` untuk Moodle. |
| `python check.py --notify` | Menampilkan notifikasi di komputer untuk pemeriksaan ini. |
| `python check.py --json` | Menampilkan hasil dalam format JSON. |
| `python check.py --forget-login` | Menghapus berkas sesi tersimpan. Profil peramban dan kata sandi tetap tersimpan. |
| `python -m unittest discover -s tests -v` | Menjalankan pengujian dengan data contoh. |
