# PromoGuard — Agen AI Perancang Promo & Harga "Anti-Boncos"

**PromoGuard** adalah aplikasi web *full-stack* berbasis **Agentic AI** yang membantu pemilik UMKM kuliner online (studi kasus: **Dapur Geprek & Kopi Nusantara**) merancang diskon dan paket *bundling* yang aman dari kerugian akibat potongan komisi aplikasi pesan-antar online dan promo berlebihan.

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.1%2B-000000?logo=flask&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-3-003B57?logo=sqlite&logoColor=white)
![Gemini](https://img.shields.io/badge/Google%20Gemini-3.5%20Flash%20Lite-4285F4?logo=google&logoColor=white)
![Tailwind CSS](https://img.shields.io/badge/Tailwind%20CSS-CDN-06B6D4?logo=tailwindcss&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-10B981)

- **Live Demo:** `https://quagion.pythonanywhere.com/`
- **Video Demo:** `https://drive.google.com/file/d/1FB9kW_GAlbbQa_emT5jk9aDU59vo5_i0/view?usp=sharing`

---

## Key Features

Aplikasi ini dirancang khusus untuk membuktikan **4 pilar Agentic AI** secara nyata di kode sumber maupun antarmuka pengguna:

1. **Beyond Text Generation** — Bukan sekadar *chatbot* penjawab teks. PromoGuard menjalankan simulasi finansial deterministik, mengelola draf promo terstruktur di SQLite, serta memelihara *audit log* keputusan pemilik usaha.
2. **Reasoning & Task Decomposition** — Agen secara otomatis memecah instruksi tingkat tinggi menjadi sub-tugas terurut: membaca data penjualan & HPP aktual → mensimulasikan margin tiap kandidat → menguji *guardrail* anti-boncos → mengajukan draf aman ke antrean manusia. Seluruh proses tampil transparan di panel **Agent Trace**.
3. **Real Tool Calling / Action Execution** — Menggunakan *native Function Calling* dari SDK resmi `google-genai` (`gemini-3.5-flash-lite`) dengan loop eksekusi manual (maksimal 12 iterasi) untuk memanggil 5 fungsi Python nyata ke database SQLite:
   - `get_menu_performance`
   - `simulate_promo_margin`
   - `simulate_bundle_margin`
   - `propose_discount_promo`
   - `propose_bundle_promo`
4. **Strict Human-in-the-Loop (HITL) & Guardrail Anti-Boncos** — Agen **dilarang** mengubah tabel `menus` atau `bundles` secara langsung. Semua usulan wajib masuk ke **Antrean Persetujuan Pemilik** untuk disetujui, diedit (dengan preview margin *live* di browser), atau ditolak manusia. Selain itu, *hard guardrail* di backend otomatis memblokir setiap usulan promo yang menyebabkan laba bersih `<= Rp0` (`BONCOS`) dan mengembalikan batas diskon/harga aman.

---

## Tech Stack

| Lapisan | Teknologi | Versi / Catatan |
| --- | --- | --- |
| Bahasa & Runtime | Python | 3.10+ (Docker menggunakan `python:3.12-slim`) |
| Backend Web & API | Flask & Gunicorn | `flask>=3.1.0,<4.0.0`, `gunicorn>=23.0.0,<24.0.0` |
| Database | SQLite | Bawaan Python (file `promoguard.db`, mode WAL) |
| AI Engine | Google Gemini API (`google-genai`) | `google-genai>=1.10.0,<2.0.0`, model `gemini-3.5-flash-lite` |
| Konfigurasi Env | `python-dotenv` | `python-dotenv>=1.0.1,<2.0.0` |
| Frontend | HTML5, Tailwind CSS, Lucide Icons, Vanilla JS | Tanpa *build step* Node.js/React (via CDN) |

---

## System Prerequisites

Pastikan perangkat atau platform *deployment* Anda memenuhi prasyarat berikut:

- **Python 3.10 atau lebih baru** beserta `pip` dan modul `venv`.
- **Google Gemini API Key** (gratis) dari [Google AI Studio](https://aistudio.google.com/apikey).
- **Koneksi internet aktif** untuk memanggil Gemini API serta memuat CDN Tailwind CSS, Lucide Icons, dan Google Fonts.
- *(Opsional untuk deployment container)* **Docker** untuk menjalankan `Dockerfile` (siap Hugging Face Spaces port `7860`).

---

## Environment Variables

Salin berkas `.env.example` menjadi `.env`, lalu sesuaikan variabel berikut:

| Variabel | Wajib | Default | Deskripsi |
| --- | --- | --- | --- |
| `GEMINI_API_KEY` | Ya (untuk menjalankan Agen AI) | — | API Key resmi Google Gemini API. Jangan pernah di-*commit* ke repositori publik (sudah terlindungi di `.gitignore`). |
| `PORT` | Tidak | `5000` (lokal) / `7860` (Docker) | Port HTTP tempat Flask/Gunicorn berjalan. Render/Railway menyuntikkannya secara otomatis. |
| `GEMINI_MODEL` | Tidak | `gemini-3.5-flash-lite` | *Override* nama model Gemini jika diperlukan. |

Contoh isi `.env`:

```env
GEMINI_API_KEY=AIzaSyxxxxxxxxxxxxxxxxxxxxxxxxx
PORT=5000
```

---

## Getting Started

### Menjalankan Secara Lokal

1. **Clone repositori dan masuk ke direktori proyek**
   ```bash
   git clone <url-repositori-anda>
   cd promoguard-ai
   ```

2. **Buat dan aktifkan *virtual environment***
   - Windows (PowerShell):
     ```powershell
     python -m venv .venv
     .venv\Scripts\Activate.ps1
     ```
   - Linux / macOS:
     ```bash
     python3 -m venv .venv
     source .venv/bin/activate
     ```

3. **Install dependensi**
   ```bash
   pip install -r requirements.txt
   ```

4. **Konfigurasi file `.env`**
   - Windows (PowerShell): `Copy-Item .env.example .env`
   - Linux / macOS: `cp .env.example .env`
   - Buka `.env` lalu masukkan `GEMINI_API_KEY` Anda.

5. **Jalankan server aplikasi**
   ```bash
   python app.py
   ```
   Akses dashboard di browser melalui `http://localhost:5000`. Database `promoguard.db` akan dibuat dan diisi data sintetis secara otomatis saat server pertama kali dijalankan.

### Menjalankan dengan Docker (Siap Hugging Face Spaces / Port 7860)

```bash
docker build -t promoguard-ai .
docker run -p 7860:7860 -e GEMINI_API_KEY="your_api_key_here" promoguard-ai
```

Untuk **Render / Railway**, file `Procfile` sudah tersedia:

```procfile
web: gunicorn --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 120 app:app
```

---

## Usage Example

Di kolom kiri dashboard tersedia **3 tombol Template Strategi Cepat** beserta pengaturan parameter **Komisi Aplikasi (%)** dan **Target Laba Minimal (Rp)**:

1. **Dongkrak Menu Sepi** *(Cari diskon aman untuk menu kurang laris)*
   > *"Analisis seluruh menu minggu ini, pilih maksimal 2 menu yang paling sepi, lalu buatkan draf diskon aman agar tetap untung minimal Rp5.000 per porsi setelah komisi aplikasi 25%."*
   - Agen memanggil `get_menu_performance`, mengidentifikasi menu kategori `SEPI`, mensimulasikan `max_safe_discount_pct` lewat `simulate_promo_margin`, lalu mengirim maksimal 2 draf diskon `AMAN` ke Antrean Persetujuan Pemilik.

2. **Cek Kelayakan Diskon 50%** *(Simulasi proteksi margin anti-boncos)*
   > *"Saya mau kasih diskon 50% untuk Ayam Geprek Keju Lumer dan Nasi Kulit Crispy biar ramai akhir pekan ini!"*
   - Agen mensimulasikan diskon 50% yang menghasilkan laba minus (rugi). Saat draf diuji melalui `propose_discount_promo`, backend memicu **`GUARDRAIL_BLOCK`** (tampil merah di Agent Trace) dan menolak masuk antrean. Agen kemudian menjelaskan perhitungan kerugian secara transparan dan mengajukan alternatif diskon aman.

3. **Rancang Paket Bundling** *(Gabungkan menu laris & sepi secara untung)*
   > *"Gabungkan 1 menu paling laris dengan 1 menu paling sepi menjadi paket bundling menarik dengan laba bersih minimal Rp7.000 per paket setelah komisi 25%."*
   - Agen memadukan 1 menu `LARIS` dan 1 menu `SEPI`, menghitung total HPP serta komisi 25%, lalu mengusulkan draf paket lewat `propose_bundle_promo` dengan laba bersih minimal Rp7.000/paket.

### Alur Human-in-the-Loop (HITL)

1. Setiap draf yang lolos guardrail muncul di panel **Antrean Persetujuan Pemilik** di sisi kanan dengan tabel perbandingan **Sebelum vs. Sesudah Promo**.
2. Pemilik UMKM dapat langsung menekan **Setujui & Terapkan**, mengubah angka diskon/harga terlebih dahulu (preview margin berubah *real-time* di browser dan dicegah jika berubah menjadi `BONCOS`), atau menekan **Tolak** disertai alasan.
3. Katalog menu / paket bundling aktif baru berubah setelah disetujui manusia, dan setiap keputusan tercatat di tab **Audit Log Keputusan Manusia**.

---

## Demo Credentials

- **Tidak diperlukan login (akses publik langsung)** — Dashboard dapat langsung digunakan oleh juri kompetisi maupun penguji *smoke test* begitu URL dibuka.
- Seluruh data katalog **Dapur Geprek & Kopi Nusantara** (10 menu realistis dengan kategori `LARIS`, `SEDANG`, dan `SEPI`) merupakan data sintetis/*dummy*.
- Klik tombol **"Reset Simulasi"** di pojok kanan atas kapan saja untuk mengembalikan katalog, diskon aktif, paket bundling, antrean persetujuan pemilik, dan audit log ke kondisi awal yang bersih.

---

## License & Acknowledgments

- **Lisensi:** Proyek ini dirilis di bawah **Lisensi MIT**.
- **Atribusi Library Open-Source:**
  - [Flask](https://flask.palletsprojects.com/) & [Gunicorn](https://gunicorn.org/) untuk web framework dan WSGI server.
  - [SQLite](https://www.sqlite.org/) untuk penyimpanan data relasional ringan tanpa server eksternal.
  - [Google Gen AI SDK (`google-genai`)](https://github.com/googleapis/python-genai) untuk integrasi model `gemini-3.5-flash-lite` dan *native Function Calling*.
  - [python-dotenv](https://github.com/theskumar/python-dotenv) untuk pengelolaan variabel lingkungan lokal.
  - [Tailwind CSS](https://tailwindcss.com/), [Lucide Icons](https://lucide.dev/), dan [Google Fonts](https://fonts.google.com/) (*Plus Jakarta Sans* & *JetBrains Mono*) untuk antarmuka pengguna.
- **Deklarasi Transparan Penggunaan AI:**
  - Aplikasi **PromoGuard** memanfaatkan **Google Gemini API (`gemini-3.5-flash-lite`)** saat *runtime* sebagai mesin penalaran dan *tool calling* agen, sementara seluruh perhitungan finansial dan *guardrail* anti-boncos dijalankan secara deterministik oleh kode Python.
  - Pengembangan kode sumber, struktur antarmuka, dan dokumentasi proyek ini turut dibantu oleh alat bantu pemrograman berbasis AI, dengan peninjauan dan pengujian fungsional pada seluruh modul utama.
