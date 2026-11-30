# Tugas: Bangun Bot Telegram To-Do List untuk PythonAnywhere Free Tier

Baca `AGENTS.md` di root repository sebelum mulai. Dokumen itu mengikat.

Bangun bot webhook berbasis Flask dan `python-telegram-bot>=20` untuk command `/start`, `/help`, `/add`, `/list`, `/done`, `/delete`, dan `/archive`. Gunakan SQLite pada `data/todo.db`, jangan polling atau memanggil `setWebhook()` saat startup, dan pisahkan script operasi manual dari app WSGI. Buat dokumentasi deployment PythonAnywhere, unit test, dan konfigurasi lengkap.