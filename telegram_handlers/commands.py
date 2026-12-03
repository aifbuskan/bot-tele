"""Telegram command adapter split from command orchestration."""

import asyncio
import html
import logging
import time

from telegram import Update

from ai_service import GroqNotConfiguredError, GroqServiceError, ask_groq
from domain.formatting import ARCHIVE_MONTH_LABELS, format_task_date
from domain.parsing import parse_archive_period, parse_task_id
from services.rate_limiter import InMemoryRateLimiter
from services.task_service import TaskService

LOGGER = logging.getLogger(__name__)


class CommandHandlers:
    """Own Telegram command behavior and delegate data work to services."""

    def __init__(self, task_service: TaskService | None = None) -> None:
        self.tasks = task_service or TaskService()
        self.add_limiter = InMemoryRateLimiter()
        self.ask_limiter = InMemoryRateLimiter()

    async def cmd_start(self, update: Update, context) -> None:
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

    async def cmd_help(self, update: Update, context) -> None:
        await update.message.reply_text(
            "Perintah yang tersedia:\n"
            "<b>/add &lt;teks&gt;</b> — tambah task (maks. 500 karakter)\n"
            "<b>/list</b> — tampilkan semua task aktif\n"
            "<b>/done &lt;id&gt;</b> — tandai task selesai\n"
            "<b>/delete &lt;id&gt;</b> — hapus task\n"
            "<b>/archive [tahun] [bulan]</b> — arsip tahun ini; bulan bisa "
            "angka/nama, tahun opsional\n"
            "<b>/ask &lt;pertanyaan&gt;</b> — tanya Groq AI; prompt dikirim ke penyedia AI\n"
            "<b>/help</b> — tampilkan bantuan ini",
            parse_mode="HTML",
        )

    async def cmd_add(self, update: Update, context) -> None:
        text = " ".join(context.args).strip()
        user_id = update.effective_user.id
        if not self.add_limiter.allow(user_id, 10):
            await update.message.reply_text("Terlalu banyak /add. Coba lagi setelah 60 detik.")
            return
        if not text:
            await update.message.reply_text("Gunakan: /add <teks task>")
            return
        if len(text) > 500:
            await update.message.reply_text("Teks task maksimal 500 karakter.")
            return
        task_id = self.tasks.add_once(user_id, text, update.update_id)
        if task_id is None:
            LOGGER.info("task_add_duplicate user_id=%s update_id=%s", user_id, update.update_id)
            return
        LOGGER.info("task_added user_id=%s task_id=%s", user_id, task_id)
        await update.message.reply_text(
            f"✅ Task ditambahkan dengan ID #{task_id}.\nGunakan /list untuk melihatnya."
        )

    async def cmd_list(self, update: Update, context) -> None:
        user_id = update.effective_user.id
        tasks = self.tasks.list_active(user_id)
        if not tasks:
            await update.message.reply_text("Belum ada task. Tambah dengan /add <teks>")
            return
        lines = ["📋 Semua task aktif:"]
        for task in tasks:
            status = "✅" if task["status"] == "done" else "⬜"
            lines.append(
                f"{status} #{task['id']} [{format_task_date(task['created_at'])}] "
                f"{html.escape(task['task_text'])}"
            )
        await update.message.reply_text("\n".join(lines), parse_mode="HTML")

    async def cmd_done(self, update: Update, context) -> None:
        user_id = update.effective_user.id
        task_id = parse_task_id(" ".join(context.args))
        if task_id is None:
            await update.message.reply_text("ID task harus berupa angka. Contoh: /done 3")
            return
        if not self.tasks.mark_done(user_id, task_id):
            await update.message.reply_text("Task tidak ditemukan atau bukan milik kamu.")
            return
        await update.message.reply_text(f"✅ Task #{task_id} berhasil ditandai selesai.")

    async def cmd_delete(self, update: Update, context) -> None:
        user_id = update.effective_user.id
        task_id = parse_task_id(" ".join(context.args))
        if task_id is None:
            await update.message.reply_text("ID task harus berupa angka. Contoh: /delete 3")
            return
        if not self.tasks.delete(user_id, task_id):
            LOGGER.warning("task_delete_missed user_id=%s task_id=%s", user_id, task_id)
            await update.message.reply_text("Task tidak ditemukan atau bukan milik kamu.")
            return
        await update.message.reply_text(f"🗑️ Task #{task_id} berhasil dihapus.")

    async def cmd_archive(self, update: Update, context) -> None:
        text = " ".join(context.args).strip()
        try:
            year, month = parse_archive_period(text, time.localtime().tm_year)
        except ValueError as exc:
            await update.message.reply_text(str(exc))
            return
        user_id = update.effective_user.id
        if month is None:
            period_label = str(year)
            tasks = self.tasks.list_archive_year(user_id, year)
        else:
            period_label = f"{ARCHIVE_MONTH_LABELS[month - 1]} {year}"
            tasks = self.tasks.list_archive_month(user_id, f"{year:04d}-{month:02d}")
        if not tasks:
            await update.message.reply_text(f"Tidak ada arsip untuk {period_label}.")
            return
        lines = [f"🗄️ Arsip {period_label}:"]
        for task in tasks:
            status = "✅" if task["status"] == "done" else "⬜"
            lines.append(
                f"{status} #{task['original_id']} [{format_task_date(task['created_at'])}] "
                f"{html.escape(task['task_text'])}"
            )
        await update.message.reply_text("\n".join(lines), parse_mode="HTML")

    async def cmd_ask(self, update: Update, context) -> None:
        prompt = " ".join(context.args).strip()
        if not prompt:
            await update.message.reply_text("Gunakan: /ask <pertanyaan>")
            return
        if len(prompt) > 1000:
            await update.message.reply_text("Pertanyaan AI maksimal 1000 karakter.")
            return
        user_id = update.effective_user.id
        if not self.ask_limiter.allow(user_id, 5):
            await update.message.reply_text("Batas /ask tercapai. Coba lagi setelah 60 detik.")
            return
        current_prefix = time.strftime("%Y-%m", time.localtime())
        tasks = [
            task
            for task in self.tasks.list_active(user_id)
            if task["created_at"][:7] == current_prefix and task["status"] == "pending"
        ]
        completed_tasks = self.tasks.list_done(user_id)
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

    async def cmd_unknown(self, update: Update, context) -> None:
        await update.message.reply_text("Gunakan /help untuk melihat daftar command.")

    async def cmd_ping(self, update: Update, context) -> None:
        await update.message.reply_text("pong")
