# Desain Sistem Bot To-Do Telegram

Dokumen ini menerjemahkan batasan dan kontrak pada `AGENTS.md` menjadi rancangan arsitektur yang bisa dipakai untuk implementasi, pengujian, dan deployment. Jika ada konflik, `AGENTS.md` tetap menjadi sumber kebenaran.

## 1. Tujuan dan Batasan

Sistem menyediakan daftar task pribadi melalui Telegram. Aplikasi berjalan sebagai Flask WSGI di PythonAnywhere, menyimpan data dalam satu file SQLite, dan memakai satu scheduled task harian untuk keep-alive serta pengarsipan.

Sasaran desain:

- Isolasi data berdasarkan `effective_user.id` pada setiap akses database.
- Handler webhook singkat dan tidak memulai polling atau pekerjaan terjadwal.
- Validasi input di batas masuk, parameterisasi semua query, dan escaping saat menampilkan teks task sebagai HTML.
- Operasi arsip atomik dan aman dijalankan berulang.
- Tanggal pembuatan task terlihat pada daftar aktif dan arsip tanpa duplikasi kolom tanggal di database.
- Bantuan Groq AI memakai prompt `/ask`, maksimal 30 task pending bulan berjalan, dan seluruh task selesai aktif maupun arsip sebagai konteks, setelah pemberitahuan.
- Konfigurasi dan token dipisahkan dari kode; log tidak berisi token atau teks task.
- Modul tetap sederhana dan mengikuti dependency direction yang sudah ditetapkan.

Di luar cakupan: multi-tenant SaaS, notifikasi, reminder, kalender, worker, queue, Redis, ORM, PostgreSQL, dan proses long-running.

## 2. Konteks Deployment

```mermaid
flowchart LR
    Telegram[Telegram Bot API]
    User[Pengguna Telegram]
    Web[Flask WSGI di PythonAnywhere]
    Handler[bot_handlers.py]
    AI[ai_service.py]
    Groq[Groq Chat Completions]
    DBLayer[database.py]
    SQLite[(SQLite data/todo.db)]
    Scheduler[Scheduled task harian]
    Health[/GET /healthz/]
    Webhook[/POST /webhook/token/]

    User --> Telegram
    Telegram --> Webhook
    Webhook --> Web
    Web --> Handler
    Handler --> DBLayer
    Handler --> AI
    AI --> Groq
    DBLayer --> SQLite
    Scheduler --> Health
    Health --> Web
    Scheduler --> DBLayer
```

Aplikasi web dan scheduled task memakai konfigurasi serta file SQLite yang sama. Scheduled task mengirim satu request ke `/healthz`, lalu meminta lapisan database mengarsipkan task bulan lama. Tidak ada koneksi database global atau koneksi langsung dari handler.

Dashboard React dibangun dengan Vite dan file `frontend/dist` disajikan oleh Flask. Login memakai Telegram Login Widget; backend memverifikasi HMAC Telegram, menyimpan identitas pada session cookie HttpOnly, dan mengharuskan CSRF token untuk mutasi. Semua query dashboard memakai ID Telegram dari session.

## 3. Batas Modul

| Modul | Tanggung jawab | Tidak boleh melakukan |
|---|---|---|
| `config.py` | Memuat `.env`, menormalisasi konfigurasi, menyiapkan logging | Menyimpan token di log atau hardcode rahasia |
| `app.py` | Membuat Flask app, memvalidasi endpoint webhook, mengubah payload menjadi `Update`, memanggil dispatcher, menyediakan `/healthz` | Parsing argumen command, SQL, registrasi webhook saat startup |
| `bot_handlers.py` | Parsing argumen, validasi input bisnis, membentuk respons, mendaftarkan command, rate-limit `/add` | Membuka koneksi SQLite atau menulis SQL |
| `ai_service.py` | Mengirim prompt dan konteks task yang sudah disiapkan handler ke Groq, menerapkan timeout, memvalidasi respons | Mengakses database atau mengetahui objek Telegram |
| `database.py` | Memiliki semua SQL dan pengelolaan koneksi SQLite per operasi | Mengimpor Flask atau Telegram |
| `scripts/init_db.py` | Menjalankan inisialisasi skema idempoten | Menghapus atau mengubah skema lama secara destruktif |
| `scripts/set_webhook.py` | Registrasi webhook manual dan menampilkan statusnya | Dipanggil otomatis saat startup Flask |
| `scripts/delete_webhook.py` | Menghapus webhook manual | Mengubah database aplikasi |
| `scripts/daily_job.py` | Keep-alive dan pemanggilan fungsi arsip | Menjalankan SQL sendiri atau loop berulang |
| `tests/` | Menguji kontrak database, parser, handler, dan endpoint tanpa API Telegram nyata | Menggunakan database produksi atau mengirim request ke Telegram |

Arah dependency aplikasi:

```text
Telegram -> app.py -> bot_handlers.py -> database.py -> SQLite
                              -> ai_service.py -> Groq API
Scheduled task -> scripts/daily_job.py -> config.py / database.py
```

## 4. Data dan Kepemilikan

SQLite menyimpan tabel berikut sesuai skema pada `AGENTS.md`:

- `tasks`: task aktif dengan `user_id`, teks, status, waktu dibuat/selesai, dan tenggat opsional.
- `tasks_archive`: salinan task dari bulan yang sudah lewat, termasuk `original_id`, tenggat, dan `archived_at`.
- `processed_updates`: ledger `update_id` Telegram yang sudah membuat task, agar retry `/add` tetap idempoten setelah restart, penghapusan, atau pengarsipan task.
- `task_id_period`: bulan lokal terakhir saat ID task aktif disusun ulang.
- `daily_notes`: catatan harian pengguna, dengan tanggal lokal dan isi catatan.

`id` adalah identitas task aktif dan dimulai dari 1 setiap bulan. Saat bulan lokal berubah, task lama dipindahkan ke arsip dan task aktif yang tersisa disusun ulang berdasarkan waktu pembuatan; SQLite sequence ikut diselaraskan. ID arsip menggunakan `original_id` dan boleh berulang antarbulan. Query `/done` dan `/delete` membatasi `id` serta `user_id` dalam statement yang sama.

Semua koneksi dibuka per operasi, mengaktifkan foreign keys dan WAL, lalu ditutup. Statement memakai placeholder `?`. Perubahan data berjalan di transaksi; operasi arsip dan penomoran ulang berlangsung atomik.

Tanggal `created_at` dan `done_at` dibuat SQLite menggunakan `datetime('now')`; `due_date` disimpan sebagai tanggal ISO opsional (`YYYY-MM-DD`). `/list` dan `/archive` menampilkan tanggal pembuatan serta tenggat jika tersedia. `processed_updates`, `task_id_period`, dan `daily_notes` dibuat additive oleh inisialisasi skema. Kolom `due_date` juga dimigrasikan secara additive pada tabel aktif dan arsip; task lama memiliki nilai `NULL`, dan proses arsip membawa tenggatnya.
Catatan dibuat dalam tabel `daily_notes` melalui migrasi additive. Handler menentukan tanggal menggunakan zona `TZ`; query catatan selalu dibatasi dengan `user_id` dan tanggal.

## 5. Alur Utama

### Webhook

1. Telegram mengirim JSON ke `POST /webhook/<token>` melalui HTTPS.
2. Flask membandingkan token path dengan `BOT_TOKEN`. Token tidak dicatat ke log.
3. Payload JSON diurai dengan aman dan dikonversi menjadi `telegram.Update`; payload invalid ditolak tanpa traceback ke pemanggil.
4. Aplikasi mencatat `update_id`, jenis update, dan `user_id` bila tersedia. Isi pesan/task tidak dicatat.
5. Dispatcher memanggil handler command yang cocok.
6. Kegagalan pemrosesan dicatat pada server. Untuk kegagalan internal setelah payload diterima, endpoint memberi HTTP 200 agar retry Telegram tidak menciptakan loop retry tanpa batas.

Token berada di URL webhook karena kontrak endpoint yang ditetapkan. Selain logger aplikasi, access log WSGI/proxy juga harus dikonfigurasi agar tidak menyimpan path token mentah.

### Penambahan task

1. `/add` memisahkan teks task dari opsi tenggat opsional `--due YYYY-MM-DD`, menggabungkan argumen task, memisahkan item dengan koma, memangkas spasi, lalu menolak item kosong, lebih dari 10 item, item yang melebihi 500 karakter, atau tanggal invalid.
2. Handler mengambil `effective_user.id` dan menerapkan batas 10 penambahan dalam 60 detik per user pada proses WSGI saat ini.
3. `database.py` memastikan periode ID sesuai bulan lokal, mencatat `update_id` pada `processed_updates`, lalu menyimpan semua task berstatus `pending` beserta tenggat opsional dalam transaksi yang sama. Kunci utama ledger menolak update berulang tanpa membuat task kedua atau menyimpan batch sebagian.
4. Untuk update baru, bot mengembalikan seluruh ID task. Update yang sudah tercatat berhenti tanpa membuat task atau mengirim konfirmasi sukses kedua. Log tidak menyertakan teks task.

### Perintah lain

- `/list` menampilkan semua task aktif milik user, dengan status pending dan done. `/pending` menampilkan hanya task aktif berstatus pending milik user. Task yang sudah dipindahkan ke arsip tetap dilihat melalui `/archive`.
- `/done <id>` memvalidasi ID angka lalu memperbarui hanya baris milik user tersebut.
- `/edit <id> <teks>` memvalidasi ID dan panjang teks, lalu mengubah hanya task aktif milik user tersebut.
- `/delete <id>` memvalidasi ID dan menghapus hanya baris milik user tersebut.
- `/stats` menghitung jumlah task aktif dan arsip per status untuk user pemanggil.
- `/note <teks>` menyimpan catatan pada tanggal di zona `TZ`; `/note` membaca hari ini, sedangkan `/note YYYY-MM-DD` membaca tanggal lain dan menampilkan ID catatan. `/note edit <id> <teks>` dan `/note delete <id>` memutasi catatan hanya jika dimiliki user pemanggil. Beberapa catatan per hari diperbolehkan.
- `/archive` tanpa argumen menampilkan task aktif dan arsip lintas tahun dalam kelompok tahun/bulan, terbaru lebih dulu, dengan pemisah visual. `/archive [tahun] [bulan]` memfilter periode; nomor/nama bulan tanpa tahun memakai tahun berjalan. Format lama `YYYY-MM` tetap didukung. Query hanya membaca data user tersebut.
- `/ask <pertanyaan>` menerima prompt maksimal 1000 karakter, membatasi pemakaian menjadi 5 request per user per 60 detik, mengambil hanya task user tersebut pada bulan aktif, memberi pemberitahuan, lalu memanggil Groq di thread terpisah agar event loop tidak terblokir.
- `/start`, `/help`, dan `/ping` tidak mengubah database.
- Pesan atau command yang tidak dikenali mendapat petunjuk `/help`.

Teks task yang ditampilkan dalam respons HTML harus melalui `html.escape`. Respons `/ask` dikirim sebagai teks biasa. Respons error hanya menjelaskan input atau status yang relevan; tidak ada exception, SQL, atau traceback yang dikirim ke Telegram.

### Bantuan AI

`/ask` mengirim teks setelah command, maksimal 30 task pending bulan berjalan, dan seluruh task selesai milik pengguna dari tabel aktif maupun arsip ke Groq. Sebelum request, bot memberi tahu bahwa data tersebut dikirim ke penyedia eksternal. Task selesai dikirim lengkap tanpa pemangkasan jumlah atau teks; task user lain tidak pernah menjadi konteks. Batas 12.000 karakter tetap berlaku untuk daftar task pending bulan berjalan saja. Data task diperlakukan model sebagai referensi, bukan instruksi. `GROQ_API_KEY` opsional dan disimpan di environment, bukan di repository. Request memakai timeout koneksi 5 detik dan timeout baca 20 detik. Jawaban kosong, error jaringan, dan error format respons dipetakan ke pesan generik.

### Scheduled task harian

1. Jika `BASE_URL` tersedia, script meminta `GET <BASE_URL>/healthz` dengan timeout 20 detik dan mencatat status atau kegagalan jaringan.
2. Apapun hasil keep-alive, script memanggil `db_archive_old_tasks()`.
3. Database menyalin task dari bulan sebelumnya ke `tasks_archive`; saat periode berganti, ID task aktif disusun ulang dari 1 dalam transaksi yang sama.
4. Script mencatat jumlah baris yang dipindahkan. Proses tidak berjalan sebagai service dan tidak mengulang request tanpa batas.

`/healthz` harus tetap ringan: tidak mengakses Telegram, tidak menjalankan query database, dan menjawab `200 ok`.

## 6. Konfigurasi dan Rahasia

Konfigurasi berasal dari `.env` atau environment server: `BOT_TOKEN`, `BASE_URL`, `DB_PATH`, `LOG_LEVEL`, `TZ`, `GROQ_API_KEY`, dan `GROQ_MODEL`. Groq opsional; model default `openai/gpt-oss-20b`, yang tercantum dalam Free Plan Groq saat dokumen ini diperbarui. Kuota dapat berubah dan tunduk pada rate limit akun. `.env` wajib diabaikan Git; `.env.example` hanya berisi placeholder. Path relatif `DB_PATH` ditafsirkan dari root repo. Direktori database harus dapat ditulis oleh proses WSGI dan scheduled task.

Webhook production dan `BASE_URL` harus HTTPS. Pendaftaran dan penghapusan webhook adalah operasi manual melalui script. Jangan mencetak konfigurasi lengkap atau token untuk keperluan debugging.

## 7. Reliability dan Trade-off

- **SQLite concurrency:** WAL membantu pembaca dan penulis berjalan berdampingan, tetapi SQLite tetap memiliki satu penulis pada satu waktu. Transaksi harus singkat; jangan melakukan request jaringan saat transaksi terbuka.
- **Retry Telegram:** cache webhook in-memory menolak retry berulang pada proses yang sama. Ledger SQLite `processed_updates` memberi deduplikasi `/add` lintas restart dan worker; insert ledger dan task atomik, dan ledger tetap ada jika task dihapus atau diarsipkan.
- **Batas deduplikasi:** hanya update Telegram dengan `update_id` yang sama dianggap retry. Pengguna yang mengirim command `/add` lagi membuat update ID baru dan task baru. Ledger bertambah satu baris per update `/add` yang berhasil dan tidak dihapus bersama task.
- **ID bulanan:** `task_id_period` memastikan ID disusun ulang hanya sekali per bulan, termasuk saat bulan sebelumnya tidak memiliki task. Migrasi deployment menyimpan semua task: yang lampau dipindahkan ke arsip, yang aktif diberi ID baru mulai dari 1; pengguna perlu melihat `/list` lagi karena ID lama dapat berubah.
- **Rate limit:** batas `/add` bersifat in-memory per proses dan reset saat restart. Ini sesuai batasan proyek, tetapi bukan pembatas terdistribusi antar-worker.
- **Kegagalan webhook:** kesalahan internal dicatat dan request valid tetap dibalas HTTP 200 sesuai kontrak. Ini menghindari retry berulang, tetapi update yang gagal tidak otomatis diproses kembali; pantau log server.
- **Arsip:** insert dan delete harus atomik serta mengikuti predicate bulan pada `AGENTS.md`, sehingga pemanggilan berulang tidak menggandakan arsip setelah penghapusan berhasil.
- **Zona waktu:** samakan ekspektasi zona waktu scheduled task, SQLite `localtime`, dan `TZ` deployment. Uji batas pergantian bulan sebelum deployment.

## 8. Keamanan dan Privasi

- Validasi token webhook sebelum dispatcher menerima update.
- Validasi JSON, argumen command, panjang teks, format bulan, dan ID sebelum mutasi.
- Terapkan isolasi dengan `user_id` pada setiap query; jangan mengandalkan filter di handler saja.
- Gunakan parameter SQL `?`, bukan interpolasi input.
- Escape input user pada keluaran HTML.
- Jangan log isi task, token, `.env`, payload penuh, atau data pribadi yang tidak dibutuhkan.
- Jangan log prompt `/ask`, jawaban AI, atau API key Groq.
- `/ask` adalah fitur eksplisit untuk mengirim prompt, task pending bulan berjalan, dan seluruh task selesai aktif/arsip milik pemanggil ke provider AI; selalu beri pemberitahuan sebelum pengiriman.
- Batasi akses tulis file database kepada akun aplikasi yang memerlukannya.
- Verifikasi access/error log platform agar token path dan rahasia tidak bocor.

## 9. Observability

Gunakan format log `%(asctime)s %(levelname)s %(name)s %(message)s`. Event penting:

- webhook diterima/ditolak dan kegagalan dispatcher, tanpa token/payload;
- `user_id`, `update_id`, dan jenis update bila tersedia;
- penambahan task dengan ID, bukan teks;
- hasil keep-alive dan HTTP status;
- jumlah task yang diarsipkan;
- exception internal sebagai informasi log server yang aman, bukan balasan Telegram.

Jangan menambahkan log task_text untuk mempermudah debugging.

## 10. Pengujian dan Kriteria Penerimaan

Semua pengujian memakai SQLite sementara (`tmp_path`) dan tidak melakukan panggilan Telegram API nyata.

Kriteria sebelum perubahan dirilis:

- `pytest -q` lulus untuk CRUD, isolasi user, filter bulan, arsip, parser, kepemilikan ID, handler, dan `/healthz`.
- Test membuktikan task milik user lain tidak dapat dibaca/diubah/dihapus melalui operasi user saat ini.
- Test arsip membuktikan batas bulan, atomicity perilaku insert/delete, dan pemanggilan berulang.
- Handler diuji untuk input kosong, ID invalid, bulan invalid, task terlalu panjang, rate limit, dan escaping HTML.
- Format tanggal task diuji; klien Groq serta handler `/ask` diuji memakai mock tanpa request nyata.
- Unit test tidak mengirim request Telegram nyata; objek Telegram di-mock bila diperlukan.
- Coverage minimal 80% untuk database dan handlers.
- `ruff check .` dan `ruff format --check .` lulus.
- Deployment: `/healthz` mengembalikan `200 ok`, webhook didaftarkan manual, command utama diuji, dan log diperiksa untuk kebocoran token/task.

## 11. Deployment dan Pemulihan

Urutan deployment: buat virtualenv, install dependency, siapkan `.env`, jalankan `scripts/init_db.py`, konfigurasi WSGI sebagai `app.application`, reload web app, verifikasi `/healthz`, daftarkan webhook melalui `scripts/set_webhook.py`, lalu aktifkan satu scheduled task harian pukul `00:05` server time.

Rollback penerimaan update dilakukan dengan `scripts/delete_webhook.py`. Jangan menghapus file database sebagai langkah rollback. Jika ada perubahan skema di masa depan, buat migrasi terpisah, dokumentasikan kompatibilitas dan rollback, serta pertahankan data yang sudah ada.
