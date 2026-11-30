"""Handler command bot Telegram."""

import html
import logging
import re
import time
from collections import defaultdict

from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters

from config import BOT_TOKEN
from database import (
    db_add_task,
    db_delete_task,
    db_done_task,
    db_list_archive,
    db_list_tasks,
)

LOGGER = logging.getLogger(__name__)
ADD_LIMIT = defaultdict(list)


def parse_task_id(text: str) -> int | None:
    """Parse satu argumen numerik sebagai ID task."""
    text = text.strip()
    if not text.isdigit():
        return None
    return int(text)


def parse_archive_month(text: str) -> str | None:
    """Parse format bulan YYYY-MM dan tolak nilai lain."""
    text = text.strip()
    if not text:
        return None
    if not re.fullmatch(r"\d{4}-\d{2}", text):
        raise ValueError("Format bulan harus YYYY-MM")
    year, month = map(int, text.split("-"))
    if month < 1 or month > 12:
        raise ValueError("Bulan harus antara 01 dan 12")
    return text


async def cmd_start(update: Update, context) -> None:
    """Balas sapaan awal beserta daftar command."""
    await update.message.reply_text(
        "Halo! Saya bot to-do list.\n"
        "/add <teks> — tambah task\n/list — lihat task\n/done <id> — selesai\n"
        "/delete <id> — hapus\n/archive [YYYY-MM] — lihat arsip\n/help — bantuan"
    )


async def cmd_help(update: Update, context) -> None:
    """Tampilkan penjelasan command."""
    await update.message.reply_text(
        "Perintah yang tersedia:\n"
        "<b>/add &lt;teks&gt;</b> — tambah task (maks. 500 karakter)\n"
        "<b>/list</b> — tampilkan task bulan ini\n"
        "<b>/done &lt;id&gt;</b> — tandai task selesai\n"
        "<b>/delete &lt;id&gt;</b> — hapus task\n"
        "<b>/archive [YYYY-MM]</b> — tampilkan arsip; default bulan lalu\n"
        "<b>/help</b> — tampilkan bantuan ini",
        parse_mode="HTML",
    )


async def cmd_add(update: Update, context) -> None:
    """Tambah task milik pengirim."""
    text = " ".join(context.args).strip()
    user_id = update.effective_user.id
    now = time.monotonic()
    timestamps = [value for value in ADD_LIMIT[user_id] if now - value < 60]
    ADD_LIMIT[user_id] = timestamps
    if len(timestamps) >= 10:
        await update.message.reply_text("Terlalu banyak /add. Coba lagi setelah 60 detik.")
        return
    if not text:
        await update.message.reply_text("Gunakan: /add <teks task>")
        return
    if len(text) > 500:
        await update.message.reply_text("Teks task maksimal 500 karakter.")
        return
    timestamps.append(now)
    task_id = db_add_task(user_id, text)
    LOGGER.info("task_added user_id=%s task_id=%s", user_id, task_id)
    await update.message.reply_text(f"Task #{task_id} ditambahkan.")


async def cmd_list(update: Update, context) -> None:
    """Tampilkan task aktif bulan berjalan."""
    user_id = update.effective_user.id
    tasks = db_list_tasks(user_id)
    current_prefix = time.strftime("%Y-%m", time.localtime())
    tasks = [task for task in tasks if task["created_at"][:7] == current_prefix]
    if not tasks:
        await update.message.reply_text("Belum ada task bulan ini. Tambah dengan /add <teks>")
        return
    lines = []
    for task in tasks:
        status = "✅" if task["status"] == "done" else "⬜"
        lines.append(f"{status} #{task['id']} {html.escape(task['task_text'])}")
    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


async def cmd_done(update: Update, context) -> None:
    """Tandai task milik pengirim sebagai selesai."""
    user_id = update.effective_user.id
    task_id = parse_task_id(" ".join(context.args))
    if task_id is None:
        await update.message.reply_text("ID task harus berupa angka. Contoh: /done 3")
        return
    if not db_done_task(user_id, task_id):
        await update.message.reply_text("Task tidak ditemukan atau bukan milik kamu.")
        return
    await update.message.reply_text(f"Task #{task_id} selesai ✅")


async def cmd_delete(update: Update, context) -> None:
    """Hapus task milik pengirim."""
    user_id = update.effective_user.id
    task_id = parse_task_id(" ".join(context.args))
    if task_id is None:
        await update.message.reply_text("ID task harus berupa angka. Contoh: /delete 3")
        return
    if not db_delete_task(user_id, task_id):
        await update.message.reply_text("Task tidak ditemukan atau bukan milik kamu.")
        return
    await update.message.reply_text(f"Task #{task_id} dihapus.")


async def cmd_archive(update: Update, context) -> None:
    """Tampilkan arsip bulan tertentu atau bulan lalu."""
    text = " ".join(context.args).strip()
    try:
        month = parse_archive_month(text)
    except ValueError as exc:
        await update.message.reply_text(str(exc))
        return
    if month is None:
        now = time.localtime()
        year = now.tm_year
        month_number = now.tm_mon - 1
        if month_number == 0:
            year -= 1
            month_number = 12
        month = f"{year:04d}-{month_number:02d}"
    tasks = db_list_archive(update.effective_user.id, month)
    if not tasks:
        await update.message.reply_text(f"Tidak ada arsip untuk {month}.")
        return
    lines = [f"Arsip {month}"]
    for task in tasks:
        status = "✅" if task["status"] == "done" else "⬜"
        lines.append(f"{status} #{task['original_id']} {html.escape(task['task_text'])}")
    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


async def cmd_unknown(update: Update, context) -> None:
    """Balas pesan non-command dengan petunjuk bantuan."""
    await update.message.reply_text("Gunakan /help untuk melihat daftar command.")


def build_application() -> Application:
    """Bangun aplikasi Telegram dan daftarkan semua handler."""
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN belum dikonfigurasi")
    application = Application.builder().token(BOT_TOKEN).build()
    application.add_handler(CommandHandler("start", cmd_start))
    application.add_handler(CommandHandler("help", cmd_help))
    application.add_handler(CommandHandler("add", cmd_add))
    application.add_handler(CommandHandler("list", cmd_list))
    application.add_handler(CommandHandler("done", cmd_done))
    application.add_handler(CommandHandler("delete", cmd_delete))
    application.add_handler(CommandHandler("archive", cmd_archive))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, cmd_unknown))
    return application
