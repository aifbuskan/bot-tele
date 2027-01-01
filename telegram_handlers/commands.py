"""Telegram command adapter split from command orchestration."""

import asyncio
import html
import logging
import re
import time
from datetime import date

from telegram import Update

from ai_service import (
    GroqNotConfiguredError,
    GroqServiceError,
    ask_groq,
    create_monthly_recap,
    summarize_daily_stories,
)
from config import ADD_RATE_LIMIT, ASK_RATE_LIMIT, RATE_LIMIT_WINDOW_SECONDS
from domain.formatting import (
    ARCHIVE_MONTH_LABELS,
    ARCHIVE_MONTH_NAMES,
    format_task_date,
    format_task_day,
    format_task_done_at,
    format_task_month,
    format_task_time,
    task_date_key,
)
from domain.parsing import (
    parse_archive_period,
    parse_recap_month,
    parse_story_command,
    parse_task_id,
)
from services.rate_limiter import InMemoryRateLimiter
from services.story_service import StoryService
from services.task_service import TaskService
from telemetry import log_timing

LOGGER = logging.getLogger(__name__)


class CommandHandlers:
    """Own Telegram command behavior and delegate data work to services."""

    def __init__(
        self,
        task_service: TaskService | None = None,
        story_service: StoryService | None = None,
    ) -> None:
        self.tasks = task_service or TaskService()
        self.stories = story_service or StoryService()
        self.add_limiter = InMemoryRateLimiter()
        self.ask_limiter = InMemoryRateLimiter()

    async def cmd_start(self, update: Update, context) -> None:
        await update.message.reply_text(
            "Halo! Saya siap membantu mengatur task dan menyimpan story harianmu.\n\n"
            "Task: /add, /list, /pending, /done, /edit, /delete, /stats\n"
            "Story: /story <teks> — simpan momen hari ini\n"
            "Ringkas story: /story ai [YYYY | YYYY-MM | YYYY-MM-DD]\n"
            "Arsip: /archive [YYYY] | [YYYY-MM] | [bulan/nama bulan]\n"
            "AI: /ask <pertanyaan>, /recap [YYYY-MM]\n"
            "Ketik /help untuk panduan lengkap."
        )

    async def cmd_help(self, update: Update, context) -> None:
        await update.message.reply_text(
            "<b>Task</b>\n"
            "/add &lt;task&gt;[, &lt;task&gt;] [--due YYYY-MM-DD] — tambah hingga 10 task; "
            "maksimal 500 karakter per task\n"
            "/list — lihat semua task aktif\n"
            "/pending — lihat task yang belum selesai\n"
            "/done &lt;id&gt; [id ...] — tandai satu atau beberapa task selesai\n"
            "/edit &lt;id&gt; &lt;teks&gt; — ubah task\n"
            "/delete &lt;id&gt; — hapus task\n"
            "/stats — lihat ringkasan task\n\n"
            "<b>Story</b>\n"
            "/story &lt;teks&gt; — simpan story hari ini (maks. 3000 karakter)\n"
            "/story — hari ini; /story YYYY-MM-DD; /story YYYY-MM; /story YYYY; /story Mar\n"
            "/story edit &lt;id&gt; &lt;teks&gt; — ubah story\n"
            "/story delete &lt;id&gt; — hapus story\n"
            "/story ai [YYYY | YYYY-MM | YYYY-MM-DD | nama bulan] — ringkas; data dikirim ke AI\n\n"
            "<b>Arsip</b>\n"
            "/archive [YYYY] — satu tahun; /archive YYYY-MM atau YYYY bulan\n"
            "/archive Mar — bulan pada tahun berjalan\n\n"
            "<b>AI</b>\n"
            "/ask &lt;pertanyaan&gt; — minta saran AI; prompt dan task terkait\n"
            "dikirim ke penyedia AI\n"
            "/recap [YYYY] — tahunan; /recap [YYYY-MM] atau /recap Mar — bulanan; data dikirim\n"
            "ke penyedia AI. Contoh: /recap 2026-03\n\n"
            "<b>Info</b>\n"
            "/start — mulai menggunakan bot\n"
            "/ping — periksa apakah bot merespons\n"
            "/help — tampilkan panduan ini",
            parse_mode="HTML",
        )

    async def cmd_add(self, update: Update, context) -> None:
        args = list(context.args)
        user_id = update.effective_user.id
        if not self.add_limiter.allow(user_id, ADD_RATE_LIMIT, RATE_LIMIT_WINDOW_SECONDS):
            await update.message.reply_text(
                "Batas 10 penambahan per menit tercapai. Coba lagi dalam 60 detik."
            )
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
                await update.message.reply_text(
                    "Tanggal tenggat tidak valid. Gunakan format YYYY-MM-DD."
                )
                return
            if due_date != due_text:
                await update.message.reply_text(
                    "Tanggal tenggat tidak valid. Gunakan format YYYY-MM-DD."
                )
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
        pending_tasks = [task for task in tasks if task["status"] == "pending"]
        done_tasks = [task for task in tasks if task["status"] == "done"]
        lines = []
        if pending_tasks:
            lines.extend(
                [
                    "",
                    f"⬜ <b>BELUM SELESAI · {len(pending_tasks)}</b>",
                ]
            )
            for month, date_groups in _group_tasks_by_date(pending_tasks, "created_at"):
                lines.extend(["", f"<b>{month}</b>"])
                for date_key, day_tasks in date_groups:
                    lines.append(f"<b>{format_task_day(date_key)}</b>")
                    for task in day_tasks:
                        lines.append(
                            f"• <b>#{task['id']}</b> {html.escape(task['task_text'])}"
                            f"{_format_due_date(task.get('due_date'))}"
                        )
        if done_tasks:
            lines.extend(
                [
                    "",
                    f"✅ <b>SUDAH SELESAI · {len(done_tasks)}</b>",
                ]
            )
            for month, date_groups in _group_tasks_by_date(
                done_tasks, "done_at", fallback_key="created_at"
            ):
                lines.extend(["", f"<b>{month}</b>"])
                for date_key, day_tasks in date_groups:
                    lines.append(f"<b>{format_task_day(date_key)}</b>")
                    for task in day_tasks:
                        lines.append(
                            f"• <b>#{task['id']}</b> {html.escape(task['task_text'])}"
                            f" · {format_task_time(task.get('done_at'))}"
                            f"{_format_due_date(task.get('due_date'))}"
                        )
        title = f"📋 <b>TASK AKTIF · {len(tasks)}</b>"
        for message in _chunk_message_lines(title, lines):
            await update.message.reply_text(message, parse_mode="HTML")

    async def cmd_pending(self, update: Update, context) -> None:
        """Tampilkan task aktif berstatus pending milik pengguna."""
        user_id = update.effective_user.id
        tasks = self.tasks.list_pending(user_id)
        if not tasks:
            await update.message.reply_text(
                "Belum ada task yang perlu diselesaikan. Tambahkan dengan /add <teks>."
            )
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
        """Tandai satu atau beberapa task milik pengguna sebagai selesai."""
        user_id = update.effective_user.id
        raw_ids = " ".join(context.args).replace(",", " ").split()
        if not raw_ids:
            await update.message.reply_text("Gunakan: /done <id> atau /done <id1> <id2> <id3>")
            return

        task_ids = [parse_task_id(token) for token in raw_ids]
        if any(task_id is None for task_id in task_ids):
            await update.message.reply_text(
                "ID harus berupa angka. Contoh: /done 3 atau /done 1 3 5."
            )
            return

        unique_ids = list(dict.fromkeys(task_id for task_id in task_ids if task_id is not None))
        if hasattr(self.tasks, "mark_many_done"):
            result = self.tasks.mark_many_done(user_id, unique_ids)
            done_ids = result["done"]
            not_found_ids = result["not_found"]
        else:
            done_ids = []
            not_found_ids = []
            for task_id in unique_ids:
                if self.tasks.mark_done(user_id, task_id):
                    done_ids.append(task_id)
                else:
                    not_found_ids.append(task_id)

        if len(done_ids) == 1 and not not_found_ids:
            await update.message.reply_text(
                f"✅ Task <b>#{done_ids[0]}</b> ditandai selesai.", parse_mode="HTML"
            )
            return

        lines = []
        if done_ids:
            done_labels = ", ".join(f"#{task_id}" for task_id in done_ids)
            lines.append(f"✅ Task {done_labels} ditandai selesai.")
        if not_found_ids:
            not_found_labels = ", ".join(f"#{task_id}" for task_id in not_found_ids)
            lines.append(f"⚠️ Task {not_found_labels} tidak ditemukan atau bukan milikmu.")
        await update.message.reply_text("\n".join(lines), parse_mode="HTML")

    async def cmd_edit(self, update: Update, context) -> None:
        """Edit teks task aktif milik pengguna."""
        args = context.args
        if not args:
            await update.message.reply_text("Gunakan: /edit <id> <teks baru>")
            return
        task_id = parse_task_id(args[0])
        if task_id is None:
            await update.message.reply_text("ID harus berupa angka. Contoh: /edit 3 Belajar.")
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
            await update.message.reply_text("Task tidak ditemukan atau bukan milikmu.")
            return
        await update.message.reply_text(
            f"✏️ Task <b>#{task_id}</b> berhasil diperbarui.", parse_mode="HTML"
        )

    async def cmd_delete(self, update: Update, context) -> None:
        user_id = update.effective_user.id
        task_id = parse_task_id(" ".join(context.args))
        if task_id is None:
            await update.message.reply_text("ID harus berupa angka. Contoh: /delete 3.")
            return
        if not self.tasks.delete(user_id, task_id):
            LOGGER.warning("task_delete_missed user_id=%s task_id=%s", user_id, task_id)
            await update.message.reply_text("Task tidak ditemukan atau bukan milikmu.")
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
            "<b>TASK AKTIF</b>\n"
            f"⬜ Belum selesai  <b>{stats['active_pending']}</b>\n"
            f"✅ Selesai   <b>{stats['active_done']}</b>\n"
            f"Jumlah      <b>{active_total}</b>\n\n"
            "<b>TASK DIARSIPKAN</b>\n"
            f"⬜ Belum selesai  <b>{stats['archive_pending']}</b>\n"
            f"✅ Selesai   <b>{stats['archive_done']}</b>\n"
            f"Jumlah      <b>{archive_total}</b>\n\n"
            f"🎯 Progres selesai: <b>{progress}%</b>\n"
            f"<code>{progress_bar}</code>  {completed_total}/{total} task",
            parse_mode="HTML",
        )

    async def cmd_story(self, update: Update, context) -> None:
        """Create, read, edit, or delete a user's dated stories."""
        user_id = update.effective_user.id
        try:
            command = parse_story_command(
                list(context.args), default_year=self.stories.today().year
            )
            if command.action == "summarize":
                today = self.stories.today()
                if command.story_date is not None:
                    story_date = command.story_date
                    if story_date > today:
                        await update.message.reply_text(
                            "Ringkasan untuk tanggal mendatang belum tersedia."
                        )
                        return
                    stories = self.stories.list(user_id, story_date)
                    period_label = story_date.strftime("%d-%m-%Y")
                elif command.story_period is not None:
                    period = command.story_period
                    if len(period) == 4:
                        if int(period) > today.year:
                            await update.message.reply_text(
                                "Ringkasan untuk tahun mendatang belum tersedia."
                            )
                            return
                        period_label = period
                    else:
                        period_start = date.fromisoformat(f"{period}-01")
                        if period_start > today.replace(day=1):
                            await update.message.reply_text(
                                "Ringkasan untuk bulan mendatang belum tersedia."
                            )
                            return
                        period_label = (
                            f"{ARCHIVE_MONTH_NAMES[period_start.month - 1]} {period_start.year}"
                        )
                    stories = self.stories.list_period(user_id, period)
                else:
                    story_date = today
                    period_label = story_date.strftime("%d-%m-%Y")
                    stories = self.stories.list(user_id, story_date)
                if not stories:
                    await update.message.reply_text(
                        f"Belum ada story untuk {period_label} yang bisa diringkas."
                    )
                    return
                if not self.ask_limiter.allow(user_id, ASK_RATE_LIMIT, RATE_LIMIT_WINDOW_SECONDS):
                    await update.message.reply_text(
                        f"Batas {ASK_RATE_LIMIT} permintaan AI per menit tercapai. Coba lagi nanti."
                    )
                    return
                await update.message.reply_text(
                    f"Saya akan mengirim story periode {period_label} "
                    "ke Groq untuk merangkum hal baik, hal buruk/tantangan, dan langkah berikutnya."
                )
                ai_started = time.perf_counter()
                log_timing(
                    "ai_start",
                    date=period_label,
                    story_count=len(stories),
                )
                try:
                    ai_period = (
                        command.story_date.isoformat()
                        if command.story_date is not None
                        else (
                            today.isoformat()
                            if command.action == "summarize" and command.story_period is None
                            else period_label
                        )
                    )
                    answer = await asyncio.to_thread(
                        summarize_daily_stories,
                        ai_period,
                        stories,
                    )
                except GroqNotConfiguredError:
                    log_timing(
                        "ai_end",
                        (time.perf_counter() - ai_started) * 1000,
                        status="not_configured",
                    )
                    await update.message.reply_text("Fitur AI belum dikonfigurasi oleh admin.")
                    return
                except GroqServiceError:
                    log_timing(
                        "ai_end",
                        (time.perf_counter() - ai_started) * 1000,
                        status="error",
                    )
                    await update.message.reply_text(
                        "Ringkasan AI sedang tidak tersedia. Coba lagi nanti."
                    )
                    return
                log_timing(
                    "ai_end",
                    (time.perf_counter() - ai_started) * 1000,
                    status="ok",
                )
                if len(answer) > 4000:
                    answer = answer[:3990].rstrip() + "..."
                await update.message.reply_text(answer)
                return
            if command.action == "add":
                story_date = self.stories.today()
                story_id = self.stories.add(user_id, story_date, command.text)
                await update.message.reply_text(
                    f"✨ Story hari ini tersimpan (#{story_id}).",
                )
                return
            if command.action == "edit":
                if command.story_id is None:
                    raise ValueError("ID story harus berupa angka.")
                if not self.stories.edit(user_id, command.story_id, command.text):
                    await update.message.reply_text("ID tidak ditemukan atau bukan milikmu.")
                    return
                await update.message.reply_text(f"✏️ Story #{command.story_id} berhasil diperbarui.")
                return
            if command.action == "delete":
                if command.story_id is None:
                    raise ValueError("ID story harus berupa angka.")
                if not self.stories.delete(user_id, command.story_id):
                    await update.message.reply_text("ID tidak ditemukan atau bukan milikmu.")
                    return
                await update.message.reply_text(f"🗑️ Story #{command.story_id} dihapus.")
                return

            if command.action == "read_year":
                stories = self.stories.list_period(user_id, command.story_period or "")
                title = f"📖 STORY · TAHUN {command.story_period}"
            elif command.action == "read_month":
                stories = self.stories.list_period(user_id, command.story_period or "")
                month_period = date.fromisoformat(f"{command.story_period}-01")
                title = (
                    f"📖 STORY · {ARCHIVE_MONTH_NAMES[month_period.month - 1]} {month_period.year}"
                )
            else:
                story_date = command.story_date or self.stories.today()
                stories = self.stories.list(user_id, story_date)
                title = f"📖 STORY · {story_date.strftime('%d-%m-%Y')}"
            if not stories:
                if command.action == "read_today":
                    date_label = "hari ini"
                elif command.action == "read_year":
                    date_label = f"tahun {command.story_period}"
                elif command.action == "read_month":
                    date_label = title.removeprefix("📖 STORY · ").lower()
                else:
                    date_label = (command.story_date or self.stories.today()).strftime("%d-%m-%Y")
                await update.message.reply_text(
                    f"Belum ada story untuk {date_label}. Tulis dengan /story <teks>."
                )
                return
            lines = [f"📖 #{story['id']} · {story['note_text']}" for story in reversed(stories)]
            for message in _chunk_message_lines(title, lines):
                await update.message.reply_text(message)
        except ValueError as exc:
            await update.message.reply_text(str(exc))

    async def cmd_note(self, update: Update, context) -> None:
        """Keep /note as a temporary compatibility alias for /story."""
        await update.message.reply_text(
            "Perintah /note telah diganti dengan /story. Mulai sekarang gunakan /story."
        )
        await self.cmd_story(update, context)

    async def cmd_archive(self, update: Update, context) -> None:
        text = " ".join(context.args).strip()
        user_id = update.effective_user.id
        if not text:
            tasks = self.tasks.list_all_archive(user_id)
            if not tasks:
                await update.message.reply_text("Belum ada arsip yang tersimpan.")
                return

            lines = ["<b>ARSIP TASK</b>", "Semua tahun · terbaru dahulu"]
            previous_year = None
            previous_period = None
            for task in tasks:
                year = int(task["created_at"][:4])
                month = int(task["created_at"][5:7])
                period = (year, month)
                if year != previous_year:
                    lines.extend(["", "━━━━━━━━━━━━━━━━", f"<b>TAHUN {year}</b>"])
                    previous_year = year
                if period != previous_period:
                    lines.append(f"──── {ARCHIVE_MONTH_NAMES[month - 1]} ────")
                    previous_period = period
                status = "Selesai" if task["status"] == "done" else "Belum selesai"
                lines.append(
                    f"<b>{status} · #{task['original_id']}</b> · "
                    f"{html.escape(task['task_text'])}\n"
                    f"   Dibuat {format_task_date(task['created_at'])}"
                    f"{_format_done_at(task)}"
                    f"{_format_archive_due_date(task.get('due_date'))}"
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
        lines = [f"<b>ARSIP {html.escape(period_label.upper())}</b>", "━━━━━━━━━━━━━━━━"]
        for task in tasks:
            status = "Selesai" if task["status"] == "done" else "Belum selesai"
            lines.append(
                f"<b>{status} · #{task['original_id']}</b> · {html.escape(task['task_text'])}\n"
                f"   Dibuat {format_task_date(task['created_at'])}"
                f"{_format_done_at(task)}"
                f"{_format_archive_due_date(task.get('due_date'))}"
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
        if not self.ask_limiter.allow(user_id, ASK_RATE_LIMIT, RATE_LIMIT_WINDOW_SECONDS):
            await update.message.reply_text(
                "Batas 5 pertanyaan per menit tercapai. Coba lagi dalam 60 detik."
            )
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
        ai_started = time.perf_counter()
        log_timing(
            "ai_start",
            pending_task_count=len(tasks),
            completed_task_count=len(completed_tasks),
        )
        try:
            answer = await asyncio.to_thread(ask_groq, prompt, tasks, completed_tasks)
        except GroqNotConfiguredError:
            log_timing(
                "ai_end",
                (time.perf_counter() - ai_started) * 1000,
                status="not_configured",
            )
            await update.message.reply_text("Fitur AI belum dikonfigurasi oleh admin.")
            return
        except GroqServiceError:
            log_timing(
                "ai_end",
                (time.perf_counter() - ai_started) * 1000,
                status="error",
            )
            LOGGER.warning("groq_request_failed user_id=%s", user_id)
            await update.message.reply_text("AI sedang tidak tersedia. Coba lagi nanti.")
            return
        log_timing(
            "ai_end",
            (time.perf_counter() - ai_started) * 1000,
            status="ok",
        )
        if len(answer) > 4000:
            answer = answer[:3990].rstrip() + "..."
        await update.message.reply_text(answer)

    async def cmd_recap(self, update: Update, context) -> None:
        """Create an AI recap from the user's tasks and stories for one month."""
        today = self.stories.today()
        try:
            month = parse_recap_month(list(context.args), today)
        except ValueError as exc:
            await update.message.reply_text(str(exc))
            return

        user_id = update.effective_user.id
        recap = self.tasks.monthly_recap_data(user_id, month, today)
        stats = recap["stats"]
        if not recap["tasks"] and not recap["stories"]:
            await update.message.reply_text(
                f"Belum ada data task atau story untuk periode {month}. "
                "Tambahkan task atau story, lalu coba lagi dengan /recap YYYY atau /recap YYYY-MM."
            )
            return

        if not self.ask_limiter.allow(user_id, ASK_RATE_LIMIT, RATE_LIMIT_WINDOW_SECONDS):
            await update.message.reply_text(
                f"Batas {ASK_RATE_LIMIT} permintaan AI per menit tercapai. Coba lagi nanti."
            )
            return

        month_label = (
            month if len(month) == 4 else f"{ARCHIVE_MONTH_NAMES[int(month[-2:]) - 1]} {month[:4]}"
        )
        await update.message.reply_text(
            f"Saya akan mengirim statistik dan data task/story bulan {month_label} ke Groq "
            "untuk membuat rekap. Teks konteks dibatasi agar permintaan tetap ringkas; "
            "statistik tetap dihitung dari seluruh data bulan tersebut."
        )
        ai_started = time.perf_counter()
        log_timing(
            "ai_start",
            month=month,
            task_count=len(recap["tasks"]),
            story_count=len(recap["stories"]),
        )
        try:
            answer = await asyncio.to_thread(
                create_monthly_recap,
                month,
                stats,
                recap["tasks"],
                recap["stories"],
            )
        except GroqNotConfiguredError:
            log_timing(
                "ai_end",
                (time.perf_counter() - ai_started) * 1000,
                status="not_configured",
            )
            await update.message.reply_text("Fitur AI belum dikonfigurasi oleh admin.")
            return
        except GroqServiceError:
            log_timing(
                "ai_end",
                (time.perf_counter() - ai_started) * 1000,
                status="error",
            )
            LOGGER.warning("groq_recap_failed user_id=%s month=%s", user_id, month)
            await update.message.reply_text("Rekap AI sedang tidak tersedia. Coba lagi nanti.")
            return
        log_timing(
            "ai_end",
            (time.perf_counter() - ai_started) * 1000,
            status="ok",
        )
        formatted_answer = _format_recap_answer(answer, month_label, stats)
        title = f"📅 <b>REKAP {html.escape(month_label.upper())}</b>"
        for chunk in _chunk_message_lines(title, formatted_answer):
            await update.message.reply_text(chunk, parse_mode="HTML")

    async def cmd_unknown(self, update: Update, context) -> None:
        message = update.effective_message
        if message and message.text and message.text.split(maxsplit=1)[0].split("@")[0] == "/note":
            await update.message.reply_text(
                "Perintah /note telah diganti dengan /story. Gunakan /story <teks>."
            )
            return
        if message and message.text and message.text.startswith("/"):
            await update.message.reply_text("Perintah tidak dikenali. Gunakan /help untuk panduan.")
            return
        await update.message.reply_text("Gunakan /help untuk melihat panduan perintah.")

    async def cmd_ping(self, update: Update, context) -> None:
        await update.message.reply_text("pong")


def _format_recap_answer(answer: str, month_label: str, stats: dict[str, int]) -> list[str]:
    """Format a monthly AI answer as compact, Telegram-safe HTML lines."""
    del month_label
    lines = ["━━━━━━━━━━━━━━━━", "📊 <b>RINGKASAN</b>"]
    lines.append(
        "• <b>{created}</b> task dibuat · <b>{pending}</b> belum selesai · "
        "<b>{completed}</b> selesai · <b>{stories}</b> story".format(
            created=stats.get("tasks_created", 0),
            pending=stats.get("tasks_pending", 0),
            completed=stats.get("tasks_completed", 0),
            stories=stats.get("stories_count", 0),
        )
    )
    lines.extend(["", "✨ <b>SOROTAN BULAN INI</b>"])

    previous_blank = False
    for raw_line in answer.strip().splitlines():
        line = raw_line.strip()
        if not line:
            if not previous_blank:
                lines.append("")
                previous_blank = True
            continue
        previous_blank = False

        escaped = html.escape(line)
        escaped = re.sub(r"^#{1,6}\s*(.+)$", r"<b>\1</b>", escaped)
        escaped = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped)
        escaped = re.sub(r"__(.+?)__", r"<b>\1</b>", escaped)
        escaped = re.sub(r"^[-*]\s+", "• ", escaped)
        escaped = re.sub(r"^>\s*", "", escaped)
        lines.append(escaped)

    return lines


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


def _format_due_date(due_date: str | None) -> str:
    """Format an ISO deadline as a compact optional label."""
    if not due_date:
        return ""
    return f"  ·  ⏰ Tenggat {format_task_date(due_date)}"


def _format_done_at(task: dict) -> str:
    """Show completion time only for completed tasks."""
    if task.get("status") != "done":
        return ""
    return f" · Selesai {format_task_done_at(task.get('done_at'))}"


def _format_archive_due_date(due_date: str | None) -> str:
    """Format an archive deadline without decorative icons."""
    if not due_date:
        return ""
    return f" · Tenggat {format_task_date(due_date)}"


def _group_tasks_by_date(
    tasks: list[dict], timestamp_key: str, fallback_key: str | None = None
) -> list[tuple[str, list[tuple[str, list[dict]]]]]:
    """Group tasks by local month and day, newest periods first."""
    grouped: dict[str, dict[str, list[dict]]] = {}
    for task in tasks:
        timestamp = task.get(timestamp_key) or task.get(fallback_key or "")
        if not timestamp:
            continue
        date_key = task_date_key(timestamp)
        month_key = date_key[:7]
        grouped.setdefault(month_key, {}).setdefault(date_key, []).append(task)

    return [
        (
            format_task_month(f"{month_key}-01"),
            [
                (
                    date_key,
                    sorted(
                        day_tasks,
                        key=lambda task: (
                            task.get(timestamp_key) or "",
                            task["id"],
                        ),
                        reverse=timestamp_key == "done_at",
                    ),
                )
                for date_key, day_tasks in sorted(days.items(), reverse=True)
            ],
        )
        for month_key, days in sorted(grouped.items(), reverse=True)
    ]
