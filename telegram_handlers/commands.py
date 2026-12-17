"""Telegram command adapter split from command orchestration."""

import asyncio
import html
import logging
import time
from datetime import date, datetime
from zoneinfo import ZoneInfo

from telegram import Update

from ai_service import GroqNotConfiguredError, GroqServiceError, ask_groq
from config import TZ
from domain.formatting import ARCHIVE_MONTH_LABELS, ARCHIVE_MONTH_NAMES, format_task_date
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
            "/add <teks>[, <teks>, ...] [--due YYYY-MM-DD] — tambah task, opsional tenggat\n"
            "/list — lihat semua task aktif\n"
            "/pending — lihat task yang belum selesai\n"
            "/done <id> — tandai task selesai\n"
            "/edit <id> <teks> — ubah task\n"
            "/delete <id> — hapus task\n"
            "/stats — ringkasan task\n"
            "/note <teks> — simpan; /note edit atau delete — kelola catatan\n"
            "/archive [tahun] [bulan] — lihat arsip semua tahun\n"
            "/ask <pertanyaan> — tanya Groq AI; prompt dikirim ke penyedia AI\n"
            "/help — tampilkan bantuan"
        )

    async def cmd_help(self, update: Update, context) -> None:
        await update.message.reply_text(
            "Perintah yang tersedia:\n"
            "<b>/add &lt;teks&gt;[, &lt;teks&gt;, ...] [--due YYYY-MM-DD]</b> — tambah hingga "
            "10 task dengan tenggat opsional yang sama; maks. 500 karakter per task\n"
            "<b>/list</b> — tampilkan semua task aktif\n"
            "<b>/pending</b> — tampilkan hanya task aktif yang belum selesai\n"
            "<b>/done &lt;id&gt;</b> — tandai task selesai\n"
            "<b>/edit &lt;id&gt; &lt;teks&gt;</b> — ubah task aktif (maks. 500 karakter)\n"
            "<b>/delete &lt;id&gt;</b> — hapus task\n"
            "<b>/stats</b> — ringkasan task aktif dan arsip\n"
            "<b>/note &lt;teks&gt;</b> — simpan catatan hari ini; /note untuk melihat, "
            "/note YYYY-MM-DD untuk tanggal tertentu; /note edit &lt;id&gt; &lt;teks&gt; "
            "atau /note delete &lt;id&gt; untuk mengubah/menghapus\n"
            "<b>/archive [tahun] [bulan]</b> — tanpa argumen tampilkan semua tahun "
            "per bulan; bulan bisa angka/nama, tahun opsional\n"
            "<b>/ask &lt;pertanyaan&gt;</b> — tanya Groq AI; prompt dikirim ke penyedia AI\n"
            "<b>/help</b> — tampilkan bantuan ini",
            parse_mode="HTML",
        )

    async def cmd_add(self, update: Update, context) -> None:
        args = list(context.args)
        user_id = update.effective_user.id
        if not self.add_limiter.allow(user_id, 10):
            await update.message.reply_text("Terlalu banyak /add. Coba lagi setelah 60 detik.")
            return
        due_date = None
        if "--due" in args:
            due_index = args.index("--due")
            if due_index != len(args) - 2 or args.count("--due") != 1:
                await update.message.reply_text(
                    "Format tenggat: /add tugas1, tugas2 --due YYYY-MM-DD"
                )
                return
            due_text = args[-1]
            try:
                due_date = date.fromisoformat(due_text).isoformat()
            except ValueError:
                await update.message.reply_text("Tenggat harus memakai format YYYY-MM-DD.")
                return
            if due_date != due_text:
                await update.message.reply_text("Tenggat harus memakai format YYYY-MM-DD.")
                return
            args = args[:due_index]
        text = " ".join(args).strip()
        if not text:
            await update.message.reply_text(
                "Gunakan: /add <task 1>, <task 2>, ... [--due YYYY-MM-DD]"
            )
            return
        task_texts = [item.strip() for item in text.split(",")]
        if any(not item for item in task_texts):
            await update.message.reply_text("Setiap task harus berisi teks dan dipisahkan koma.")
            return
        if len(task_texts) > 10:
            await update.message.reply_text("Maksimal 10 task dalam satu perintah /add.")
            return
        if any(len(item) > 500 for item in task_texts):
            await update.message.reply_text("Teks setiap task maksimal 500 karakter.")
            return
        task_ids = self.tasks.add_many_once(
            user_id, task_texts, update.update_id, due_date=due_date
        )
        if task_ids is None:
            LOGGER.info("task_add_duplicate user_id=%s update_id=%s", user_id, update.update_id)
            return
        LOGGER.info("tasks_added user_id=%s count=%s", user_id, len(task_ids))
        id_list = ", ".join(f"#{task_id}" for task_id in task_ids)
        deadline_note = f"\n⏰ Tenggat bersama: <b>{due_date}</b>" if due_date else ""
        await update.message.reply_text(
            "✨ <b>TASK DITAMBAHKAN</b>\n"
            "━━━━━━━━━━━━━━━━\n"
            f"📌 Jumlah: <b>{len(task_ids)}</b>\n"
            f"🆔 ID: {id_list}{deadline_note}\n\n"
            "Ketik /list untuk melihat daftar lengkap.",
            parse_mode="HTML",
        )

    async def cmd_list(self, update: Update, context) -> None:
        user_id = update.effective_user.id
        tasks = self.tasks.list_active(user_id)
        if not tasks:
            await update.message.reply_text("Belum ada task. Tambah dengan /add <teks>")
            return
        lines = ["📋 <b>TASK AKTIF</b>", "━━━━━━━━━━━━━━━━"]
        for task in tasks:
            status = "✅" if task["status"] == "done" else "⬜"
            lines.append(
                f"{status} <b>#{task['id']}</b> · {html.escape(task['task_text'])}\n"
                f"   🗓 Dibuat {format_task_date(task['created_at'])}"
                f"{_format_due_date(task.get('due_date'))}"
            )
        await update.message.reply_text("\n".join(lines), parse_mode="HTML")

    async def cmd_pending(self, update: Update, context) -> None:
        """Tampilkan task aktif berstatus pending milik pengguna."""
        user_id = update.effective_user.id
        tasks = self.tasks.list_pending(user_id)
        if not tasks:
            await update.message.reply_text("Tidak ada task pending. Semua task sudah selesai!")
            return
        lines = ["⬜ <b>TASK PENDING</b>", "━━━━━━━━━━━━━━━━"]
        for task in tasks:
            lines.append(
                f"⬜ <b>#{task['id']}</b> · {html.escape(task['task_text'])}\n"
                f"   🗓 Dibuat {format_task_date(task['created_at'])}"
                f"{_format_due_date(task.get('due_date'))}"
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
        await update.message.reply_text(
            f"✅ Task <b>#{task_id}</b> ditandai selesai.", parse_mode="HTML"
        )

    async def cmd_edit(self, update: Update, context) -> None:
        """Edit teks task aktif milik pengguna."""
        args = context.args
        if not args:
            await update.message.reply_text("Gunakan: /edit <id> <teks baru>")
            return
        task_id = parse_task_id(args[0])
        if task_id is None:
            await update.message.reply_text("ID task harus berupa angka. Contoh: /edit 3 Belajar")
            return
        text = " ".join(args[1:]).strip()
        if not text:
            await update.message.reply_text("Gunakan: /edit <id> <teks baru>")
            return
        if len(text) > 500:
            await update.message.reply_text("Teks task maksimal 500 karakter.")
            return
        user_id = update.effective_user.id
        if not self.tasks.edit(user_id, task_id, text):
            await update.message.reply_text("Task tidak ditemukan atau bukan milik kamu.")
            return
        await update.message.reply_text(
            f"✏️ Task <b>#{task_id}</b> berhasil diperbarui.", parse_mode="HTML"
        )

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
        await update.message.reply_text(
            f"🗑️ Task <b>#{task_id}</b> berhasil dihapus.", parse_mode="HTML"
        )

    async def cmd_stats(self, update: Update, context) -> None:
        """Tampilkan jumlah task aktif dan yang sudah diarsipkan."""
        stats = self.tasks.stats(update.effective_user.id)
        active_total = stats["active_pending"] + stats["active_done"]
        archive_total = stats["archive_pending"] + stats["archive_done"]
        completed_total = stats["active_done"] + stats["archive_done"]
        total = active_total + archive_total
        progress = round(completed_total * 100 / total) if total else 0
        bar_filled = round(progress / 10)
        progress_bar = "█" * bar_filled + "░" * (10 - bar_filled)
        await update.message.reply_text(
            "📊 <b>RINGKASAN TASK</b>\n"
            "━━━━━━━━━━━━━━━━\n"
            "<b>AKTIF</b>\n"
            f"⬜ Tertunda  <b>{stats['active_pending']}</b>\n"
            f"✅ Selesai   <b>{stats['active_done']}</b>\n"
            f"Jumlah      <b>{active_total}</b>\n\n"
            "<b>ARSIP</b>\n"
            f"⬜ Tertunda  <b>{stats['archive_pending']}</b>\n"
            f"✅ Selesai   <b>{stats['archive_done']}</b>\n"
            f"Jumlah      <b>{archive_total}</b>\n\n"
            f"🎯 Progres selesai: <b>{progress}%</b>\n"
            f"<code>{progress_bar}</code>  {completed_total}/{total} task",
            parse_mode="HTML",
        )

    async def cmd_note(self, update: Update, context) -> None:
        """Simpan catatan harian atau tampilkan catatan berdasarkan tanggal."""
        user_id = update.effective_user.id
        args = list(context.args)
        action = args[0].lower() if args else ""
        if action in {"edit", "delete"}:
            if len(args) < 2:
                await update.message.reply_text(
                    "Gunakan: /note edit <id> <teks> atau /note delete <id>"
                )
                return
            note_id = parse_task_id(args[1])
            if note_id is None:
                await update.message.reply_text("ID catatan harus berupa angka.")
                return
            if action == "delete":
                if len(args) != 2:
                    await update.message.reply_text("Gunakan: /note delete <id>")
                    return
                if not self.tasks.delete_daily_note(user_id, note_id):
                    await update.message.reply_text(
                        "Catatan tidak ditemukan atau bukan milik kamu."
                    )
                    return
                await update.message.reply_text(
                    f"🗑️ Catatan <b>#{note_id}</b> dihapus.", parse_mode="HTML"
                )
                return

            note_text = " ".join(args[2:]).strip()
            if not note_text:
                await update.message.reply_text("Gunakan: /note edit <id> <teks baru>")
                return
            if len(note_text) > 3000:
                await update.message.reply_text("Catatan maksimal 3000 karakter.")
                return
            if not self.tasks.edit_daily_note(user_id, note_id, note_text):
                await update.message.reply_text("Catatan tidak ditemukan atau bukan milik kamu.")
                return
            await update.message.reply_text(
                f"✏️ Catatan <b>#{note_id}</b> diperbarui.", parse_mode="HTML"
            )
            return

        text = " ".join(args).strip()
        requested_date = _parse_note_date(text) if text else None
        if not text or requested_date is not None:
            note_date = requested_date or datetime.now(ZoneInfo(TZ)).date()
            notes = self.tasks.list_daily_notes(user_id, note_date.isoformat())
            if not notes:
                await update.message.reply_text(
                    f"Belum ada catatan untuk {note_date.strftime('%d-%m-%Y')}."
                )
                return
            lines = [f"📝 <b>CATATAN HARIAN · {note_date.strftime('%d-%m-%Y')}</b>"]
            for note in reversed(notes):
                lines.append(f"📝 <b>#{note['id']}</b> · {html.escape(note['note_text'])}")
            for message in _chunk_message_lines(lines[0], lines[1:]):
                await update.message.reply_text(message, parse_mode="HTML")
            return

        if len(text) > 3000:
            await update.message.reply_text("Catatan maksimal 3000 karakter.")
            return
        note_date = datetime.now(ZoneInfo(TZ)).date()
        note_id = self.tasks.add_daily_note(user_id, note_date.isoformat(), text)
        await update.message.reply_text(
            "✨ <b>CATATAN TERSIMPAN</b>\n"
            "━━━━━━━━━━━━━━━━\n"
            f"🗓 {note_date.strftime('%d-%m-%Y')}  ·  ID <b>#{note_id}</b>",
            parse_mode="HTML",
        )

    async def cmd_archive(self, update: Update, context) -> None:
        text = " ".join(context.args).strip()
        user_id = update.effective_user.id
        if not text:
            tasks = self.tasks.list_all_archive(user_id)
            if not tasks:
                await update.message.reply_text("Belum ada arsip yang tersimpan.")
                return

            lines = ["🗄️ <b>ARSIP TASK</b>", "Menampilkan semua tahun · terbaru dahulu"]
            previous_year = None
            previous_period = None
            for task in tasks:
                year = int(task["created_at"][:4])
                month = int(task["created_at"][5:7])
                period = (year, month)
                if year != previous_year:
                    lines.extend(["", "━━━━━━━━━━━━━━━━", f"📅 <b>TAHUN {year}</b>"])
                    previous_year = year
                if period != previous_period:
                    lines.append(f"──── {ARCHIVE_MONTH_NAMES[month - 1]} ────")
                    previous_period = period
                status = "✅" if task["status"] == "done" else "⬜"
                lines.append(
                    f"{status} <b>#{task['original_id']}</b> · "
                    f"{html.escape(task['task_text'])}\n"
                    f"   🗓 Dibuat {format_task_date(task['created_at'])}"
                    f"{_format_due_date(task.get('due_date'))}"
                )

            for message in _chunk_archive_lines(lines):
                await update.message.reply_text(message, parse_mode="HTML")
            return

        try:
            year, month = parse_archive_period(text, time.localtime().tm_year)
        except ValueError as exc:
            await update.message.reply_text(str(exc))
            return
        if month is None:
            period_label = str(year)
            tasks = self.tasks.list_archive_year(user_id, year)
        else:
            period_label = f"{ARCHIVE_MONTH_LABELS[month - 1]} {year}"
            tasks = self.tasks.list_archive_month(user_id, f"{year:04d}-{month:02d}")
        if not tasks:
            await update.message.reply_text(f"Tidak ada arsip untuk {period_label}.")
            return
        lines = [f"🗄️ <b>ARSIP {html.escape(period_label.upper())}</b>", "━━━━━━━━━━━━━━━━"]
        for task in tasks:
            status = "✅" if task["status"] == "done" else "⬜"
            lines.append(
                f"{status} <b>#{task['original_id']}</b> · {html.escape(task['task_text'])}\n"
                f"   🗓 Dibuat {format_task_date(task['created_at'])}"
                f"{_format_due_date(task.get('due_date'))}"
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


def _chunk_archive_lines(lines: list[str], limit: int = 3800) -> list[str]:
    """Split archive output into Telegram-safe HTML messages."""
    return _chunk_message_lines(lines[0], lines[1:], limit)


def _chunk_message_lines(title: str, lines: list[str], limit: int = 3800) -> list[str]:
    """Split line-based output into Telegram-safe messages."""
    chunks = []
    current = [title]
    for line in lines:
        if len("\n".join([*current, line])) > limit and len(current) > 1:
            chunks.append("\n".join(current))
            current = [f"{title} (lanjutan)"]
        current.append(line)
    if len(current) > 1 or not chunks:
        chunks.append("\n".join(current))
    return chunks


def _parse_note_date(text: str) -> date | None:
    """Parse an exact ISO date argument, otherwise treat it as note text."""
    try:
        parsed_date = date.fromisoformat(text)
    except ValueError:
        return None
    return parsed_date if parsed_date.isoformat() == text else None


def _format_due_date(due_date: str | None) -> str:
    """Format an ISO deadline as a compact optional label."""
    if not due_date:
        return ""
    return f"  ·  ⏰ Tenggat {format_task_date(due_date)}"
