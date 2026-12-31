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
- Bantuan Groq AI memakai prompt `/ask`, ringkasan harian story `/story ai`, dan rekap bulanan `/recap`; semua alur memberi tahu pengguna sebelum mengirim data ke Groq.
- Konfigurasi dan token dipisahkan dari kode; log tidak berisi token atau teks task.
- Modul tetap sederhana dan mengikuti dependency direction yang sudah ditetapkan.

Di luar cakupan: multi-tenant SaaS, notifikasi, reminder, kalender, antrean persisten, worker terpisah, polling, Redis, ORM, dan PostgreSQL. Processor Telegram memakai satu thread event-loop selama proses WSGI; ini bukan worker terpisah dan tidak memulai polling.

## 2. Konteks Deployment

```mermaid
flowchart LR
    Telegram[Telegram Bot API]
    User[Pengguna Telegram]
    Web[Flask WSGI di PythonAnywhere]
    Processor[Processor per proses]
    Handler[telegram_handlers]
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
    Web --> Processor
    Processor --> Handler
    Handler --> DBLayer
    Handler --> AI
    AI --> Groq
    DBLayer --> SQLite
    Scheduler --> Health
    Health --> Web
    Scheduler --> DBLayer
```

Aplikasi web dan scheduled task memakai konfigurasi serta file SQLite yang sama. Scheduled task mengirim satu request ke `/healthz`, membuat backup SQLite konsisten, lalu meminta lapisan database mengarsipkan task bulan lama dan memangkas ledger retry. Tidak ada koneksi database global atau koneksi langsung dari handler.

Dashboard React dibangun dengan Vite dan file `frontend/dist` disajikan oleh Flask. Login memakai Telegram Login Widget; backend memverifikasi HMAC Telegram, menyimpan identitas pada session cookie HttpOnly, dan mengharuskan CSRF token untuk mutasi. Semua query dashboard memakai ID Telegram dari session.

## 3. Batas Modul

| Modul | Tanggung jawab | Tidak boleh melakukan |
|---|---|---|
| `config.py` | Memuat `.env`, menormalisasi konfigurasi, menyiapkan logging | Menyimpan token di log atau hardcode rahasia |
| `app.py` | Membuat Flask app, memvalidasi endpoint webhook, mengubah payload menjadi `Update`, memanggil dispatcher, menyediakan `/healthz` | Parsing argumen command, SQL, registrasi webhook saat startup |
| `telegram_handlers/processor.py` | Menyimpan satu `Application` dan event loop per proses WSGI; menginisialisasi sekali dan menjadwalkan update | Polling, antrean persisten, atau menunggu handler selesai sebelum ACK |
| `bot_handlers.py` | Parsing argumen, validasi input bisnis, membentuk respons, mendaftarkan command, rate-limit `/add` | Membuka koneksi SQLite atau menulis SQL |
| `telemetry.py` | Mengirim event timing terstruktur berisi fase, durasi, dan metadata aman | Merekam payload, teks task/story, prompt/jawaban AI, token, atau API key |
| `ai_service.py` | Mengirim prompt dan konteks task yang sudah disiapkan handler ke Groq, menerapkan timeout, memvalidasi respons | Mengakses database atau mengetahui objek Telegram |
| `database.py` | Memiliki semua SQL dan pengelolaan koneksi SQLite per operasi | Mengimpor Flask atau Telegram |
| `scripts/init_db.py` | Menjalankan inisialisasi skema idempoten | Menghapus atau mengubah skema lama secara destruktif |
| `scripts/set_webhook.py` | Registrasi webhook manual dan menampilkan statusnya | Dipanggil otomatis saat startup Flask |
| `scripts/delete_webhook.py` | Menghapus webhook manual | Mengubah database aplikasi |
| `scripts/daily_job.py` | Keep-alive, backup, arsip, dan pruning ledger melalui service/database | Menjalankan SQL sendiri atau loop berulang |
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
- `daily_notes`: penyimpanan kompatibel story harian pengguna; nama tabel lama tetap dipakai agar data tidak dipindahkan atau hilang.

`id` adalah identitas task aktif global dan dimulai dari 1 setiap bulan. Saat bulan lokal berubah, task lama dipindahkan ke arsip dan task aktif yang tersisa disusun ulang berdasarkan waktu pembuatan; SQLite sequence ikut diselaraskan. Penghapusan task aktif juga menyusun ulang semua ID aktif secara berurutan dalam transaksi yang sama, sehingga ID task user lain dapat ikut berubah. ID arsip menggunakan `original_id` dan boleh berulang antarbulan. Query `/done` dan `/delete` membatasi `id` serta `user_id` dalam statement yang sama.

Semua koneksi dibuka per operasi, mengaktifkan foreign keys dan WAL, lalu ditutup. Statement memakai placeholder `?`. Perubahan data berjalan di transaksi; operasi arsip dan penomoran ulang berlangsung atomik.

Tanggal `created_at` dan `done_at` dibuat SQLite menggunakan `datetime('now')` dalam UTC; `due_date` disimpan sebagai tanggal ISO opsional (`YYYY-MM-DD`). `/list` dan `/archive` menampilkan tanggal pembuatan, waktu penyelesaian task berstatus `done` yang dikonversi ke zona `TZ`, serta tenggat jika tersedia. Task lama dengan `done_at` kosong ditampilkan dengan keterangan bahwa tanggal selesai tidak tercatat. Pengulangan `/done` pada task yang sudah selesai tidak mengubah waktu selesai awal; perubahan status kembali ke pending mengosongkan `done_at`, dan penyelesaian berikutnya mencatat waktu baru.
Task dari periode `YYYY-MM` yang lebih lama dari periode lokal saat ini dipindahkan ke arsip oleh scheduled task harian. Logika perbandingan periode juga mencakup Desember ke Januari, sehingga pergantian tahun menggunakan alur arsip yang sama. Pemindahan mempertahankan status, `created_at`, `done_at`, dan tenggat dalam transaksi yang sama. `processed_updates`, `task_id_period`, dan `daily_notes` dibuat additive oleh inisialisasi skema. Kolom `due_date` juga dimigrasikan secara additive pada tabel aktif dan arsip; task lama memiliki nilai `NULL`, dan proses arsip membawa tenggatnya.
Story disimpan dalam tabel kompatibel `daily_notes`. Service menentukan tanggal menggunakan zona `TZ`; semua query story dibatasi dengan `user_id` dan tanggal. Story maksimal 3000 karakter dan semua baris lama di tabel tersebut ditampilkan melalui `/story`.

## 5. Alur Utama

### Webhook

1. Telegram mengirim JSON ke `POST /webhook/<token>` melalui HTTPS.
2. Flask membandingkan token path dengan `BOT_TOKEN`. Token tidak dicatat ke log.
3. Payload JSON diurai dengan aman dan dikonversi menjadi `telegram.Update`; payload invalid ditolak tanpa traceback ke pemanggil.
4. Aplikasi mencatat `update_id`, jenis update, dan `user_id` bila tersedia. Isi pesan/task tidak dicatat.
5. Update valid dijadwalkan ke processor per proses, lalu endpoint mengembalikan HTTP 200 tanpa menunggu handler atau Groq. Application PTB diinisialisasi satu kali per proses, bukan per request.
6. Dispatcher menjalankan handler dengan batas concurrency `TELEGRAM_UPDATE_CONCURRENCY` (default 5). Kegagalan pemrosesan setelah ACK ditulis ke log dan tidak menghasilkan retry Telegram; karena itu log error harus dipantau.

Token berada di URL webhook karena kontrak endpoint yang ditetapkan. Selain logger aplikasi, access log WSGI/proxy juga harus dikonfigurasi agar tidak menyimpan path token mentah.

### Penambahan task

1. `/add` memisahkan teks task dari opsi tenggat opsional `--due YYYY-MM-DD`, menggabungkan argumen task, memisahkan item dengan koma, memangkas spasi, lalu menolak item kosong, lebih dari 10 item, item yang melebihi 500 karakter, atau tanggal invalid.
2. Handler mengambil `effective_user.id` dan menerapkan batas 10 penambahan dalam 60 detik per user pada proses WSGI saat ini.
3. `database.py` memastikan periode ID sesuai bulan lokal, mencatat `update_id` pada `processed_updates`, lalu menyimpan semua task berstatus `pending` beserta tenggat opsional dalam transaksi yang sama. Kunci utama ledger menolak update berulang tanpa membuat task kedua atau menyimpan batch sebagian.
4. Untuk update baru, bot mengembalikan seluruh ID task. Update yang sudah tercatat berhenti tanpa membuat task atau mengirim konfirmasi sukses kedua. Log tidak menyertakan teks task.

### Perintah lain

- `/list` menampilkan task aktif milik user pada bagian belum selesai dan sudah selesai, tanpa mengulang tanggal pada setiap baris. Task pending dikelompokkan berdasarkan bulan dan tanggal dibuat lokal; task selesai dikelompokkan berdasarkan bulan dan tanggal selesai lokal, dengan yang paling baru lebih dahulu. Baris tugas memuat ID, teks, tenggat jika ada, dan waktu selesai jika relevan. `/pending` menampilkan hanya task aktif berstatus pending milik user. Task yang sudah dipindahkan ke arsip tetap dilihat melalui `/archive`.
- `/done <id> [id ...]` menerima satu atau beberapa ID dipisahkan spasi atau koma, memvalidasi semua ID sebagai angka, lalu memperbarui hanya baris milik user dalam satu transaksi. ID yang tidak ditemukan atau bukan milik user dilaporkan secara terpisah.
- `/edit <id> <teks>` memvalidasi ID dan panjang teks, lalu mengubah hanya task aktif milik user tersebut.
- `/delete <id>` memvalidasi ID dan menghapus hanya baris milik user tersebut, lalu merapatkan ID seluruh task aktif mulai dari 1 berdasarkan waktu pembuatan. Penghapusan dan penomoran ulang atomik; ID aktif milik user lain dapat berubah.
- `/stats` menghitung jumlah task aktif dan arsip per status untuk user pemanggil.
- `/story <teks>` menyimpan story pada tanggal hari ini di zona `TZ`; `/story` membaca hari ini, sedangkan `/story YYYY-MM-DD`, `/story YYYY-MM`, dan `/story YYYY` membaca satu hari, bulan, atau tahun. Nama atau singkatan bulan berdiri sendiri, seperti `Mar` atau `Maret`, memakai tahun berjalan. `/story edit <id> <teks>` dan `/story delete <id>` memutasi story hanya jika dimiliki user pemanggil. Beberapa story per hari diperbolehkan. `/story ai [YYYY-MM-DD | YYYY-MM | YYYY]` merangkum story pada periode tersebut menjadi hal baik, hal buruk/tantangan, dan langkah ringan berikutnya. `/note` sementara menjadi alias migrasi dan menampilkan arahan untuk memakai `/story`.
- `/archive` tanpa argumen menampilkan task aktif dan arsip lintas tahun dalam kelompok tahun/bulan, terbaru lebih dulu, dengan pemisah visual. `/archive [tahun] [bulan]` memfilter periode; nomor/nama bulan tanpa tahun memakai tahun berjalan. Format lama `YYYY-MM` tetap didukung. Query hanya membaca data user tersebut.
- `/ask <pertanyaan>` menerima prompt maksimal 1000 karakter, membatasi pemakaian menjadi 5 request per user per 60 detik, mengambil hanya task user tersebut pada bulan aktif, memberi pemberitahuan, lalu memanggil Groq di thread terpisah agar event loop tidak terblokir.
- `/recap [YYYY-MM | YYYY]` menggunakan bulan berjalan sampai hari ini bila tanpa argumen. Tahun atau bulan mengambil seluruh data periode itu; nama/singkatan bulan berdiri sendiri memakai tahun berjalan dan periode mendatang ditolak. Query recap mengambil task milik user yang dibuat pada periode itu atau selesai pada periode itu, beserta story dari `daily_notes` pada periode yang sama. Statistik agregat dihitung oleh SQLite; teks task/story yang dikirim ke Groq dibatasi 16.000 karakter dengan jumlah item yang tidak muat ditandai. Handler memberi pemberitahuan sebelum request dan menggunakan batas rate limit AI yang sama dengan `/ask`.
- `/start`, `/help`, dan `/ping` tidak mengubah database.
- Pesan atau command yang tidak dikenali mendapat petunjuk `/help`.

API dashboard menyediakan `/api/stories` sebagai nama endpoint utama dan mempertahankan `/api/notes` sebagai alias kompatibilitas. Keduanya mengakses data yang sama dan mengambil `user_id` hanya dari session Telegram terverifikasi. Respons list/create menyediakan properti `stories` dan `notes`. Endpoint lama hanya akan dipertimbangkan untuk dihapus dalam rilis breaking terpisah setelah klien lama bermigrasi dan ada pengumuman; belum ada tanggal penghapusan. Dashboard dan bot menggunakan `TZ` yang sama untuk menentukan hari ini.

Teks task yang ditampilkan dalam respons HTML harus melalui `html.escape`. Respons `/ask` dikirim sebagai teks biasa. Respons error hanya menjelaskan input atau status yang relevan; tidak ada exception, SQL, atau traceback yang dikirim ke Telegram.

### Bantuan AI

`/ask` mengirim teks setelah command, maksimal 30 task pending bulan berjalan, dan seluruh task selesai milik pengguna dari tabel aktif maupun arsip ke Groq. Sebelum request, bot memberi tahu bahwa data tersebut dikirim ke penyedia eksternal. Task selesai dikirim lengkap tanpa pemangkasan jumlah atau teks; task user lain tidak pernah menjadi konteks. Batas 12.000 karakter tetap berlaku untuk daftar task pending bulan berjalan saja.

`/story ai [YYYY-MM-DD | YYYY-MM | YYYY]` mengambil hanya story milik pengguna pada hari, bulan, atau tahun lokal yang dipilih; tanpa argumen memakai hari ini. Periode mendatang ditolak, lalu bot memberi pemberitahuan dan meminta Groq membuat ringkasan yang membedakan hal baik dan hal buruk/tantangan. Permintaan menggunakan rate limit AI yang sama dengan `/ask` dan dijalankan melalui `asyncio.to_thread()`.

`/recap [YYYY-MM | YYYY]` meminta wrap tahunan atau bulanan dari task dan story pada periode milik pengguna. Tanpa argumen, periode adalah bulan lokal berjalan hingga hari ini; bulan historis dipilih dalam format `YYYY-MM` dan tahun historis dalam format `YYYY`. Batas waktu task dikonversi dari zona `TZ` ke UTC sebelum query, sedangkan story memakai tanggal kalender lokal yang sama. Statistik task dibuat/pending/selesai dan jumlah story dihitung oleh aplikasi/database, bukan oleh model. Teks konteks dikirim ke Groq dengan batas 16.000 karakter; data yang tidak muat ditandai agar AI tidak mengklaim sudah membaca semuanya. Pengguna diberi tahu sebelum request bahwa statistik serta konteks task/story periode itu akan dikirim ke penyedia AI. Task/story diperlakukan sebagai data referensi, bukan instruksi. Data user lain tidak pernah dimuat. Fitur ini tidak mengubah schema; story tetap dibaca dari `daily_notes`. Kedua command AI memakai timeout koneksi 5 detik dan baca 20 detik, dan dijalankan melalui `asyncio.to_thread()`.

`GROQ_API_KEY` opsional dan disimpan di environment, bukan di repository. Jawaban kosong, error jaringan, dan error format respons dipetakan ke pesan generik.

### Scheduled task harian

1. Jika `BASE_URL` tersedia, script meminta `GET <BASE_URL>/healthz` dengan timeout 20 detik dan mencatat status atau kegagalan jaringan.
2. Script membuat `data/todo.db.backup` melalui SQLite backup API sebelum mengubah database. Backup diganti secara atomik sekali sehari dan hanya snapshot terbaru dipertahankan untuk membatasi penggunaan disk.
3. Apapun hasil keep-alive, database mengarsipkan task bulan lama; saat periode berganti, ID task aktif disusun ulang dari 1 dalam transaksi yang sama.
4. Script memangkas `processed_updates` lebih tua dari 90 hari dan mencatat ukuran backup serta jumlah row yang diarsipkan/dihapus. Proses tidak berjalan sebagai service dan tidak mengulang request tanpa batas.

`/healthz` harus tetap ringan: tidak mengakses Telegram, tidak menjalankan query database, dan menjawab `200 ok`.

## 6. Konfigurasi dan Rahasia

Konfigurasi berasal dari `.env` atau environment server: `BOT_TOKEN`, `BASE_URL`, `DB_PATH`, `LOG_LEVEL`, `TZ`, `GROQ_API_KEY`, `GROQ_MODEL`, `ADD_RATE_LIMIT`, `ASK_RATE_LIMIT`, `RATE_LIMIT_WINDOW_SECONDS`, dan `TELEGRAM_UPDATE_CONCURRENCY`. Rate limit default 10 `/add` dan 5 `/ask` per 60 detik per proses; concurrency webhook default 5. Groq opsional; model default `openai/gpt-oss-20b`, yang tercantum dalam Free Plan Groq saat dokumen ini diperbarui. Kuota dapat berubah dan tunduk pada rate limit akun. `.env` wajib diabaikan Git; `.env.example` hanya berisi placeholder. Path relatif `DB_PATH` ditafsirkan dari root repo. Direktori database harus dapat ditulis oleh proses WSGI dan scheduled task.

Webhook production dan `BASE_URL` harus HTTPS. Pendaftaran dan penghapusan webhook adalah operasi manual melalui script. Jangan mencetak konfigurasi lengkap atau token untuk keperluan debugging.

## 7. Reliability dan Trade-off

- **SQLite concurrency:** WAL membantu pembaca dan penulis berjalan berdampingan, tetapi SQLite tetap memiliki satu penulis pada satu waktu. Transaksi harus singkat; jangan melakukan request jaringan saat transaksi terbuka.
- **Koneksi SQLite:** sesuai kontrak proyek, setiap operasi membuka dan menutup koneksi sendiri. Koneksi memakai `busy_timeout=5000`, `synchronous=NORMAL`, foreign keys; WAL disetel saat inisialisasi. Durasi operasi DB dicatat per konteks update.
- **Retry Telegram:** cache webhook in-memory menolak retry berulang pada proses yang sama. Ledger SQLite `processed_updates` memberi deduplikasi `/add` lintas restart dan worker; insert ledger dan task atomik, dan ledger tetap ada jika task dihapus atau diarsipkan.
- **Batas deduplikasi:** hanya update Telegram dengan `update_id` yang sama dianggap retry. Pengguna yang mengirim command `/add` lagi membuat update ID baru dan task baru. Ledger bertambah satu baris per update `/add` yang berhasil dan tidak dihapus bersama task.
- **ID bulanan:** `task_id_period` memastikan ID disusun ulang hanya sekali per bulan, termasuk saat bulan sebelumnya tidak memiliki task. Migrasi deployment menyimpan semua task: yang lampau dipindahkan ke arsip, yang aktif diberi ID baru mulai dari 1; pengguna perlu melihat `/list` lagi karena ID lama dapat berubah.
- **Rate limit:** batas `/add` bersifat in-memory per proses dan reset saat restart. Ini sesuai batasan proyek, tetapi bukan pembatas terdistribusi antar-worker.
- **Konkurensi handler:** batas update default 5 dikendalikan `TELEGRAM_UPDATE_CONCURRENCY`. Counter pending, deduplikasi webhook, dan rate limiter bersifat per proses; jumlah worker WSGI harus diperiksa pada konfigurasi hosting karena tidak bisa disimpulkan dari satu proses.
- **ACK lebih awal:** Telegram menerima 200 sebelum handler tuntas untuk mencegah retry karena command lambat. Jika proses WSGI mati setelah ACK, update yang belum selesai tidak dijamin diputar ulang; pantau log dispatch dan status.
- **Kegagalan webhook:** kesalahan internal dicatat dan request valid tetap dibalas HTTP 200 sesuai kontrak. Ini menghindari retry berulang, tetapi update yang gagal tidak otomatis diproses kembali; pantau log server.
- **Arsip:** insert dan delete harus atomik serta mengikuti predicate bulan pada `AGENTS.md`, sehingga pemanggilan berulang tidak menggandakan arsip setelah penghapusan berhasil.
- **Zona waktu:** samakan ekspektasi zona waktu scheduled task, SQLite `localtime`, dan `TZ` deployment. Uji batas pergantian bulan sebelum deployment.

### Diagnosis latensi

`telemetry.py` mengirim log key-value berisi fase `webhook_received`, `update_parsed`, `handler_start`, `db_start`, `db_connection_opened`/`db_connection_closed`, `db_end`, `ai_start`/`ai_end`, `response_sent`, antrean dispatch, dan durasi total command. `response_sent` ditulis setelah handler selesai menunggu balasan Telegram yang digunakannya; durasinya dapat mencakup request Telegram outbound, bukan pengukuran jaringan terpisah. `update_id`, `user_id`, command, status, dan durasi boleh dicatat; payload, teks task/story, prompt, jawaban AI, token, dan API key tidak boleh masuk log.

Setelah deploy, gunakan log aplikasi untuk memisahkan waktu parsing/queue/handler/DB/AI, serta access log WSGI untuk durasi `POST /webhook/...` (pastikan access log tidak menyimpan token path). `scripts/set_webhook.py` menampilkan `pending_update_count`, `max_connections`, dan `allowed_updates` tanpa mencetak URL webhook. Script menetapkan `allowed_updates=["message"]` dan `max_connections=5`; opsional `--drop-pending-updates` akan menghapus update Telegram yang menunggu saat registrasi ulang. Pastikan webhook aktif melalui script dan tidak ada proses `run_polling()` lain yang hidup.

Jalankan `python scripts/diagnose_latency.py` untuk benchmark sintetis query `/list`, `/pending`, `/archive`, `/stats`, metadata ukuran DB/WAL, serta jumlah row ledger pada database yang dikonfigurasi. Benchmark ini bukan pengganti pengukuran request production dan tidak mengirim request ke Telegram/Groq. Catat worker WSGI yang dikonfigurasi di PythonAnywhere secara terpisah. Keep-alive harian menjaga `/healthz` tetap ringan, tetapi tidak membuktikan atau menjamin tidak adanya cold start di antara request pada Free Tier.

Tidak ada baseline production sebelum perubahan yang terekam di repository, dan belum ada log deployment pascaperubahan. Karena itu angka sebelum/sesudah production tidak dapat diklaim; kumpulkan distribusi durasi per command, webhook, dan error dari log deployment dalam kondisi sebanding. Sensasi lambat juga dapat berasal dari aplikasi Telegram, jaringan, atau perangkat pengguna, bukan hanya bot.

Untuk rollback processor, redeploy versi kode sebelumnya lalu reload WSGI; jangan hapus `processed_updates` atau file database. Backup harian terakhir tetap tersedia sebagai `data/todo.db.backup`. Untuk kembali ke dispatch lama setelah ACK sinkron, gunakan versi deployment sebelumnya dan uji webhook serta `/healthz`.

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
- fase timing webhook/handler/database/AI, durasi total command, durasi backup, ukuran DB/WAL, jumlah processed updates, dan pending count per proses;
- exception internal sebagai informasi log server yang aman, bukan balasan Telegram.

Jangan menambahkan log task_text untuk mempermudah debugging.

## 10. Pengujian dan Kriteria Penerimaan

Semua pengujian memakai SQLite sementara (`tmp_path`) dan tidak melakukan panggilan Telegram API nyata.

Kriteria sebelum perubahan dirilis:

- `pytest -q` lulus untuk CRUD, isolasi user, filter bulan, arsip, parser, kepemilikan ID, handler, dan `/healthz`.
- Test membuktikan task milik user lain tidak dapat dibaca/diubah/dihapus melalui operasi user saat ini.
- Test arsip membuktikan batas bulan, atomicity perilaku insert/delete, dan pemanggilan berulang.
- Handler diuji untuk input kosong, ID invalid, bulan invalid, task terlalu panjang, rate limit, dan escaping HTML.
- Format tanggal task diuji; klien Groq serta handler `/ask`, `/story ai`, dan `/recap` diuji memakai mock tanpa request nyata.
- Unit test tidak mengirim request Telegram nyata; objek Telegram di-mock bila diperlukan.
- Coverage minimal 80% untuk database dan handlers.
- `ruff check .` dan `ruff format --check .` lulus.
- Deployment: `/healthz` mengembalikan `200 ok`, webhook didaftarkan manual, command utama diuji, dan log diperiksa untuk kebocoran token/task.

## 11. Deployment dan Pemulihan

Urutan deployment: buat virtualenv, install dependency, siapkan `.env`, jalankan `scripts/init_db.py`, konfigurasi WSGI sebagai `app.application`, reload web app, verifikasi `/healthz`, daftarkan webhook melalui `scripts/set_webhook.py`, lalu aktifkan satu scheduled task harian pukul `00:05` server time.

Migrasi kompatibilitas story dijalankan manual dengan `python scripts/migrate_story_storage.py`. Script membuat backup SQLite melalui SQLite backup API sebelum menjalankan inisialisasi skema idempoten. Tidak ada perubahan skema atau pemindahan isi `daily_notes`; tabel tersebut tetap dipertahankan sebagai penyimpanan story.

Rollback kode dilakukan dengan redeploy versi sebelumnya; endpoint lama `/api/notes` dan tabel `daily_notes` tetap tersedia. Jangan hapus file database atau tabel tersebut sebagai langkah rollback. Jika backup perlu dipulihkan karena kerusakan data, hentikan web app dan scheduled task, pulihkan file `.bak` yang dibuat sebelum migrasi, lalu hidupkan kembali layanan.
