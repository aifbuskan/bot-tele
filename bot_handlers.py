"""Handler command dan dispatcher bot Telegram."""

# asyncio memindahkan request AI blocking ke thread tanpa menahan event loop.
import asyncio

# html digunakan untuk mengubah teks input agar aman saat ditampilkan sebagai HTML.
import html

# logging mencatat aktivitas bot tanpa menyertakan isi task.
import logging

# re dipakai untuk memvalidasi format bulan arsip.
import re

# time dipakai untuk bulan berjalan dan pembatasan jumlah /add.
import time

# defaultdict menyimpan timestamp /add per user dalam memori.
from collections import defaultdict

# Update mewakili pesan Telegram dan Application membangun dispatcher command.
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters

# Integrasi AI dipisahkan dari parsing dan respons command.
from ai_service import GroqNotConfiguredError, GroqServiceError, ask_groq

# Token dan operasi database dipisahkan agar handler tidak menulis SQL langsung.
from config import BOT_TOKEN
from database import (
    db_add_task,
    db_delete_task,
    db_done_task,
    db_list_archive,
    db_list_archive_year,
    db_list_done_tasks,
    db_list_tasks,
)

LOGGER = logging.getLogger(__name__)
# Dictionary ini bersifat in-memory dan reset saat proses aplikasi restart.
ADD_LIMIT = defaultdict(list)
ASK_LIMIT = defaultdict(list)


def parse_task_id(text: str) -> int | None:
    """Parse satu argumen numerik sebagai ID task."""
    # Hilangkan spasi di awal dan akhir input.
    text = text.strip()
    # Hanya menerima digit agar ID tidak berupa teks atau angka negatif.
    if not text.isdigit():
        return None
    # Ubah string menjadi integer untuk operasi database.
    return int(text)


ARCHIVE_MONTHS = {
    "jan": 1,
    "januari": 1,
    "january": 1,
    "feb": 2,
    "februari": 2,
    "february": 2,
    "mar": 3,
    "maret": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "mei": 5,
    "may": 5,
    "jun": 6,
    "juni": 6,
    "june": 6,
    "jul": 7,
    "juli": 7,
    "july": 7,
    "agu": 8,
    "agt": 8,
    "agustus": 8,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "okt": 10,
    "oct": 10,
    "oktober": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "des": 12,
    "dec": 12,
    "desember": 12,
    "december": 12,
}
ARCHIVE_MONTH_LABELS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "Mei",
    "Jun",
    "Jul",
    "Agu",
    "Sep",
    "Okt",
    "Nov",
    "Des",
)


def parse_archive_period(text: str, default_year: int) -> tuple[int, int | None]:
    """Parse tahun dan bulan arsip; bulan boleh berupa angka atau nama."""
    parts = text.strip().lower().replace(".", "").split()
    if not parts:
        return default_year, None

    # Tetap menerima format lama YYYY-MM.
    if len(parts) == 1 and re.fullmatch(r"\d{4}-\d{1,2}", parts[0]):
        year_text, month_text = parts[0].split("-")
        year = int(year_text)
        month = int(month_text)
        if not 1 <= month <= 12:
            raise ValueError("Bulan harus antara 1 dan 12")
        return year, month

    if len(parts) == 1:
        part = parts[0]
        if part.isdigit():
            value = int(part)
            if len(part) == 4 and 1 <= value <= 9999:
                return value, None
            if 1 <= value <= 12:
                return default_year, value
            raise ValueError("Bulan harus antara 1 dan 12, atau masukkan tahun 4 digit")
        month = ARCHIVE_MONTHS.get(part)
        if month is None:
            raise ValueError("Gunakan /archive [tahun] [nomor/nama bulan]")
        return default_year, month

    if len(parts) == 2 and parts[0].isdigit():
        year = int(parts[0])
        if not 1 <= year <= 9999:
            raise ValueError("Tahun tidak valid")
        month_text = parts[1]
        if month_text.isdigit():
            month = int(month_text)
            if not 1 <= month <= 12:
                raise ValueError("Bulan harus antara 1 dan 12")
        else:
            month = ARCHIVE_MONTHS.get(month_text)
            if month is None:
                raise ValueError("Nama bulan tidak dikenali")
        return year, month

    raise ValueError("Gunakan /archive [tahun] [nomor/nama bulan]")


def format_task_date(created_at: str) -> str:
    """Format tanggal pembuatan task sebagai DD-MM-YYYY."""
    year, month, day = created_at[:10].split("-")
    return f"{day}-{month}-{year}"


async def cmd_start(update: Update, context) -> None:
    """Balas sapaan awal beserta daftar command."""
    # Tanggapan sukses memastikan pengguna tahu bot menerima /start.
    await update.message.reply_text(
        "Halo! Saya bot to-do list.\n\n"
        "/add <teks> — tambah task\n"
        "/list — lihat semua task aktif\n"
        "/done <id> — tandai task selesai\n"
        "/delete <id> — hapus task\n"
        "/archive [tahun] [bulan] — lihat arsip\n"
        "/ask <pertanyaan> — tanya Groq AI; prompt dikirim ke penyedia AI\n"
        "/help — tampilkan bantuan"
    )


async def cmd_help(update: Update, context) -> None:
    """Tampilkan penjelasan command."""
    # HTML digunakan hanya untuk memformat judul dan tidak mencampur Markdown.
    await update.message.reply_text(
        "Perintah yang tersedia:\n"
        "<b>/add &lt;teks&gt;</b> — tambah task (maks. 500 karakter)\n"
        "<b>/list</b> — tampilkan semua task aktif\n"
        "<b>/done &lt;id&gt;</b> — tandai task selesai\n"
        "<b>/delete &lt;id&gt;</b> — hapus task\n"
        "<b>/archive [tahun] [bulan]</b> — arsip tahun ini; bulan bisa angka/nama, tahun opsional\n"
        "<b>/ask &lt;pertanyaan&gt;</b> — tanya Groq AI; prompt dikirim ke penyedia AI\n"
        "<b>/help</b> — tampilkan bantuan ini",
        parse_mode="HTML",
    )


async def cmd_add(update: Update, context) -> None:
    """Tambah task milik pengirim."""
    # Gabungkan seluruh argumen agar teks dapat memuat spasi.
    text = " ".join(context.args).strip()
    user_id = update.effective_user.id
    # Monotonic aman untuk mengukur jendela 60 detik meski jam sistem berubah.
    now = time.monotonic()
    # Buang timestamp yang sudah melewati batas 60 detik.
    timestamps = [value for value in ADD_LIMIT[user_id] if now - value < 60]
    ADD_LIMIT[user_id] = timestamps
    # Batasi maksimal 10 penambahan task per user dalam satu menit.
    if len(timestamps) >= 10:
        await update.message.reply_text("Terlalu banyak /add. Coba lagi setelah 60 detik.")
        return
    # Teks wajib ada dan tidak boleh lebih panjang dari 500 karakter.
    if not text:
        await update.message.reply_text("Gunakan: /add <teks task>")
        return
    if len(text) > 500:
        await update.message.reply_text("Teks task maksimal 500 karakter.")
        return
    # Catat request sebelum menyimpan task ke SQLite.
    timestamps.append(now)
    task_id = db_add_task(user_id, text)
    LOGGER.info("task_added user_id=%s task_id=%s", user_id, task_id)
    # Balasan sukses memberi ID yang dapat dipakai oleh /done dan /delete.
    await update.message.reply_text(
        f"✅ Task ditambahkan dengan ID #{task_id}.\nGunakan /list untuk melihatnya."
    )


async def cmd_list(update: Update, context) -> None:
    """Tampilkan semua task aktif milik pengirim."""
    user_id = update.effective_user.id
    # Database hanya mengembalikan task milik user saat ini.
    tasks = db_list_tasks(user_id)
    # Pesan kosong memberi petunjuk langsung untuk membuat task pertama.
    if not tasks:
        await update.message.reply_text("Belum ada task. Tambah dengan /add <teks>")
        return
    lines = ["📋 Semua task aktif:"]
    for task in tasks:
        # Simbol visual membedakan task pending dan selesai.
        status = "✅" if task["status"] == "done" else "⬜"
        # Escape task_text karena respons menggunakan mode HTML.
        created_date = format_task_date(task["created_at"])
        lines.append(f"{status} #{task['id']} [{created_date}] {html.escape(task['task_text'])}")
    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


async def cmd_done(update: Update, context) -> None:
    """Tandai task milik pengirim sebagai selesai."""
    user_id = update.effective_user.id
    task_id = parse_task_id(" ".join(context.args))
    # ID harus valid agar tidak mengirim nilai tak dikenal ke database.
    if task_id is None:
        await update.message.reply_text("ID task harus berupa angka. Contoh: /done 3")
        return
    # Task milik user lain juga akan menghasilkan False.
    if not db_done_task(user_id, task_id):
        await update.message.reply_text("Task tidak ditemukan atau bukan milik kamu.")
        return
    await update.message.reply_text(f"✅ Task #{task_id} berhasil ditandai selesai.")


async def cmd_delete(update: Update, context) -> None:
    """Hapus task milik pengirim."""
    user_id = update.effective_user.id
    task_id = parse_task_id(" ".join(context.args))
    # Pastikan argumen sudah berupa ID numerik.
    if task_id is None:
        await update.message.reply_text("ID task harus berupa angka. Contoh: /delete 3")
        return
    # Database memastikan delete hanya mengenai task milik user.
    if not db_delete_task(user_id, task_id):
        await update.message.reply_text("Task tidak ditemukan atau bukan milik kamu.")
        return
    await update.message.reply_text(f"🗑️ Task #{task_id} berhasil dihapus.")


async def cmd_archive(update: Update, context) -> None:
    """Tampilkan arsip setahun atau bulan tertentu."""
    text = " ".join(context.args).strip()
    try:
        year, month = parse_archive_period(text, time.localtime().tm_year)
    except ValueError as exc:
        await update.message.reply_text(str(exc))
        return
    if month is None:
        period_label = str(year)
        tasks = db_list_archive_year(update.effective_user.id, year)
    else:
        period_label = f"{ARCHIVE_MONTH_LABELS[month - 1]} {year}"
        tasks = db_list_archive(update.effective_user.id, f"{year:04d}-{month:02d}")
    if not tasks:
        await update.message.reply_text(f"Tidak ada arsip untuk {period_label}.")
        return
    lines = [f"🗄️ Arsip {period_label}:"]
    for task in tasks:
        status = "✅" if task["status"] == "done" else "⬜"
        created_date = format_task_date(task["created_at"])
        lines.append(
            f"{status} #{task['original_id']} [{created_date}] {html.escape(task['task_text'])}"
        )
    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


async def cmd_ask(update: Update, context) -> None:
    """Kirim pertanyaan eksplisit pengguna ke Groq AI."""
    prompt = " ".join(context.args).strip()
    if not prompt:
        await update.message.reply_text("Gunakan: /ask <pertanyaan>")
        return
    if len(prompt) > 1000:
        await update.message.reply_text("Pertanyaan AI maksimal 1000 karakter.")
        return

    user_id = update.effective_user.id
    now = time.monotonic()
    timestamps = [value for value in ASK_LIMIT[user_id] if now - value < 60]
    ASK_LIMIT[user_id] = timestamps
    if len(timestamps) >= 5:
        await update.message.reply_text("Batas /ask tercapai. Coba lagi setelah 60 detik.")
        return
    timestamps.append(now)

    current_prefix = time.strftime("%Y-%m", time.localtime())
    tasks = [
        task
        for task in db_list_tasks(user_id)
        if task["created_at"][:7] == current_prefix and task["status"] == "pending"
    ]
    completed_tasks = db_list_done_tasks(user_id)
    await update.message.reply_text(
        "Mengirim pertanyaan, task aktif bulan ini, dan seluruh task selesai termasuk arsip "
        "ke Groq untuk konteks."
    )

    try:
        answer = await asyncio.to_thread(ask_groq, prompt, tasks, completed_tasks)
    except GroqNotConfiguredError:
        await update.message.reply_text("Fitur AI belum dikonfigurasi oleh admin.")
        return
    except GroqServiceError:
        LOGGER.warning("groq_request_failed user_id=%s", user_id)
        await update.message.reply_text("AI sedang tidak tersedia. Coba lagi nanti.")
        return

    if len(answer) > 4000:
        answer = answer[:3990].rstrip() + "..."
    await update.message.reply_text(answer)


async def ping(update: Update, context) -> None:
    """Balas ping untuk memastikan bot masih aktif."""
    await update.message.reply_text("pong")


async def cmd_unknown(update: Update, context) -> None:
    """Balas pesan non-command dengan petunjuk bantuan."""
    # Pesan biasa maupun command Telegram yang tidak dikenali memakai hint yang sama.
    await update.message.reply_text("Gunakan /help untuk melihat daftar command.")


def build_application() -> Application:
    """Bangun aplikasi Telegram dan daftarkan semua handler."""
    # Token kosong dicegah sebelum application dibangun.
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN belum dikonfigurasi")
    application = Application.builder().token(BOT_TOKEN).build()
    # Daftarkan setiap command publik ke fungsi handler-nya.
    application.add_handler(CommandHandler("start", cmd_start))
    application.add_handler(CommandHandler("help", cmd_help))
    application.add_handler(CommandHandler("add", cmd_add))
    application.add_handler(CommandHandler("list", cmd_list))
    application.add_handler(CommandHandler("done", cmd_done))
    application.add_handler(CommandHandler("delete", cmd_delete))
    application.add_handler(CommandHandler("archive", cmd_archive))
    application.add_handler(CommandHandler("ask", cmd_ask))
    application.add_handler(CommandHandler("ping", ping))
    # Pesan teks biasa dan pesan yang diawali slash tanpa handler sama-sama ditanggapi.
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, cmd_unknown))
    application.add_handler(MessageHandler(filters.COMMAND, cmd_unknown))
    return application
