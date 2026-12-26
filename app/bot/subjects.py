import asyncio
import asyncpg
import logging
import html
import imageio_ffmpeg
from app.database import queries
from app.ml import ml_generate_answer, ml_process_video, ml_make_notes
from app.bot.downloader import download_video_from_message
from app.timing import measure_time
from time import perf_counter
from datetime import date, datetime
from itertools import groupby
from pathlib import Path
from tempfile import TemporaryDirectory
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram import Bot, F
from aiogram.filters import Command, CommandObject
from aiogram.types import BufferedInputFile, FSInputFile, InputMediaDocument, InputMediaVideo, Message

from .screens import (
    router,
    BTN_BACK,
    BTN_RULES,
    BTN_ASK,
    BTN_VIDEO,
    BTN_LECTURES,
    BTN_NOTES,
    BTN_LECTURE,
    BTN_PRACTICE,
    BTN_HEADMAN_MENU,
    BTN_DEL_VIDEO,
    BTN_STATS,
    BTN_ALL_NOTES,
    BTN_MANAGE_SUBJECTS,
    BTN_ADD_SUBJECT,
    BTN_DEL_SUBJECT,
    BTN_CONFIRM_DEL,
    Screen,
    make_kb,
    back_kb,
    list_kb,
    go_main_menu,
    go_subjects,
    go_actions,
    go_headman_menu,
    go_subjects_menu,
    send_long,
)


transcription_lock = asyncio.Lock()


async def can_manage_subjects(message: Message, state: FSMContext) -> bool:
    if not await queries.db_user_has_upload_rights(message.from_user.id):
        await message.answer("Нет прав старосты или администратора.")
        await go_main_menu(message, state)
        return False
    return True


@router.message(Command("subjects"))
async def cmd_subjects(message: Message, state: FSMContext):
    if not await queries.db_user_has_upload_rights(message.from_user.id):
        await message.answer("Команда доступна только старостам и администратору.")
        return
    data = await state.get_data()
    if "group_id" not in data:
        await message.answer("Сначала нажмите /start и выберите свою группу.")
        return
    await go_subjects_menu(message, state)


@router.message(Screen.headman_menu, F.text == BTN_MANAGE_SUBJECTS)
async def headman_manage_subjects(message: Message, state: FSMContext):
    if await can_manage_subjects(message, state):
        await go_subjects_menu(message, state)


@router.message(Screen.subjects_menu, F.text == BTN_BACK)
async def subjects_menu_back(message: Message, state: FSMContext):
    await go_subjects(message, state)


@router.message(Screen.subjects_menu, F.text == BTN_ADD_SUBJECT)
async def subject_add_start(message: Message, state: FSMContext):
    if not await can_manage_subjects(message, state):
        return
    await state.set_state(Screen.subject_add)
    await message.answer("Введите название предмета:", reply_markup=back_kb())


@router.message(Screen.subject_add, F.text == BTN_BACK)
async def subject_add_back(message: Message, state: FSMContext):
    await go_subjects_menu(message, state)


@router.message(Screen.subject_add, F.text)
async def subject_add(message: Message, state: FSMContext):
    if not await can_manage_subjects(message, state):
        return
    data = await state.get_data()
    name = message.text.strip()
    if not name or len(name) > 200 or name.startswith("/"):
        await message.answer("Название должно быть не длиннее 200 символов и не начинаться с «/».")
        return
    subjects = await queries.db_get_subjects(data["group_id"])
    if any(s["name"].lower() == name.lower() for s in subjects):
        await message.answer("Такой предмет уже есть. Введите другое название.")
        return
    try:
        await queries.db_create_subject(data["group_id"], name)
    except asyncpg.UniqueViolationError:
        await message.answer("Такой предмет уже есть. Введите другое название.")
        return
    await message.answer(f"Предмет «{html.escape(name)}» добавлен.")
    await go_subjects_menu(message, state)


@router.message(Screen.subjects_menu, F.text == BTN_DEL_SUBJECT)
async def subject_del_list(message: Message, state: FSMContext):
    if not await can_manage_subjects(message, state):
        return
    data = await state.get_data()
    subjects = await queries.db_get_subjects(data["group_id"])
    if not subjects:
        await message.answer("В вашей группе пока нет предметов.")
        return
    await state.update_data(del_subjects_map={s["name"]: s["id"] for s in subjects})
    await state.set_state(Screen.subject_del)
    await message.answer("Выберите предмет для удаления:",
                         reply_markup=list_kb([s["name"] for s in subjects], per_row=2))


@router.message(Screen.subject_del, F.text == BTN_BACK)
async def subject_del_back(message: Message, state: FSMContext):
    await go_subjects_menu(message, state)


@router.message(Screen.subject_del, F.text)
async def subject_del_choose(message: Message, state: FSMContext):
    data = await state.get_data()
    subject_id = data["del_subjects_map"].get(message.text)
    if subject_id is None:
        await message.answer("Выберите предмет с помощью кнопок внизу.")
        return
    await state.update_data(del_subject_id=subject_id, del_subject_name=message.text)
    await state.set_state(Screen.subject_del_confirm)
    await message.answer(
        f"Удалить предмет «{html.escape(message.text)}»? Вместе с ним безвозвратно удалятся "
        "все его видео, конспекты, расшифровки и регламент.",
        reply_markup=make_kb([[BTN_CONFIRM_DEL], [BTN_BACK]]),
    )


@router.message(Screen.subject_del_confirm, F.text == BTN_BACK)
async def subject_del_confirm_back(message: Message, state: FSMContext):
    await go_subjects_menu(message, state)


@router.message(Screen.subject_del_confirm, F.text == BTN_CONFIRM_DEL)
async def subject_del_confirm(message: Message, state: FSMContext):
    if not await can_manage_subjects(message, state):
        return
    data = await state.get_data()
    subject = await queries.db_get_subject(data["del_subject_id"])
    if (subject and subject["group_id"] == data["group_id"]
            and await queries.db_delete_subject(subject["id"])):
        await message.answer(f"Предмет «{html.escape(data['del_subject_name'])}» удалён.")
    else:
        await message.answer("Предмет не найден или уже удалён.")
    await go_subjects_menu(message, state)


@router.message(Screen.subject_del_confirm)
async def subject_del_confirm_wrong(message: Message):
    await message.answer("Подтвердите удаление или нажмите «Назад».")


@router.message(Screen.subjects, F.text == BTN_BACK)
async def subjects_back(message: Message, state: FSMContext):
    await go_main_menu(message, state)


@router.message(Screen.subjects, F.text)
async def choose_subject(message: Message, state: FSMContext):
    data = await state.get_data()
    subject_id = data["subjects_map"].get(message.text)
    if subject_id is None:
        await message.answer("Выберите предмет с помощью кнопок внизу.")
        return
    await state.update_data(subject_id=subject_id, subject_name=message.text)
    await go_actions(message, state)


@router.message(Screen.actions, F.text == BTN_BACK)
async def actions_back(message: Message, state: FSMContext):
    await go_subjects(message, state)


@router.message(Screen.actions, F.text == BTN_RULES)
async def act_rules(message: Message, state: FSMContext):
    data = await state.get_data()
    rules = await queries.db_get_rules(data["group_id"], data["subject_id"])
    if not rules:
        await message.answer("Регламент для этого предмета пока не добавлен. "
                             "Староста может добавить его командой /rules.")
        return
    await message.answer(f"<b>Регламент: {html.escape(data['subject_name'])}</b>\n\n"
                         f"{html.escape(rules)}")


@router.message(Screen.actions, F.text == BTN_ASK)
async def act_ask(message: Message, state: FSMContext):
    await state.set_state(Screen.asking)
    await message.answer("Напишите свой вопрос по материалам предмета свободным текстом:",
                         reply_markup=back_kb())


@router.message(Screen.asking, F.text == BTN_BACK)
async def ask_back(message: Message, state: FSMContext):
    await go_actions(message, state)


@router.message(Screen.asking, F.text)
async def process_question(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    wait = await message.answer("Ищу ответ в материалах...")
    try:
        fragments = await queries.db_search_fragments(data["group_id"], data["subject_id"], message.text)
        where_matches = await queries.db_search_words(data["group_id"], data["subject_id"], message.text)
    except Exception:
        logging.exception("Ошибка поиска по материалам")
        await wait.edit_text("Не удалось выполнить поиск по материалам. Попробуйте позже.")
        return

    try:
        answer, sources = await ml_generate_answer(message.text, fragments)
    except Exception:
        logging.exception("Ошибка обращения к сервису ответов")
        await wait.edit_text("Сервис ответов недоступен. Попробуйте позже.")
        return

    parts = [answer]
    if where_matches:
        exact_lines = [
            f"• [{html.escape(r['subject_name'])}] {html.escape(r['video_title'])} ({r['timecode']})"
            for r in where_matches[:3]
        ]
        parts.append("<b>Точные совпадения по словам:</b>\n" + "\n".join(exact_lines))
        for row in where_matches:
            if row.get("file_id"):
                sources.setdefault(row["file_id"], row.get("is_document"))
    answer = "\n\n".join(parts)

    caption = answer if len(answer) <= 1024 else None
    if caption and sources:
        await wait.delete()
    elif len(answer) <= 4096:
        await wait.edit_text(answer)
        caption = None
    else:
        await wait.delete()
        await send_long(message, parts, separator="\n\n")

    await send_materials(bot, message, sources, caption)


async def send_materials(bot: Bot, message: Message, sources: dict, caption: str | None):
    # Telegram разрешает группировать документы только с другими документами.
    batches = (list(group) for _, group in groupby(sources, key=sources.get))
    for ids in (batch[i:i + 10] for batch in batches for i in range(0, len(batch), 10)):
        is_document = sources[ids[0]]
        try:
            if len(ids) == 1 or is_document is None:
                for fid in ids:
                    await send_recording(bot, message.chat.id, fid, is_document, caption)
                    caption = None
            else:
                media_type = InputMediaDocument if is_document else InputMediaVideo
                media = [media_type(media=fid, caption=caption if i == 0 else None)
                         for i, fid in enumerate(ids)]
                await bot.send_media_group(chat_id=message.chat.id, media=media)
                caption = None
        except TelegramAPIError:
            logging.exception("Не удалось отправить материалы к ответу")
            if caption:
                await message.answer(caption)
                caption = None


async def send_recording(
    bot: Bot, chat_id: int, file_id: str, is_document: bool | None,
    caption: str | None, parse_mode: str | None = ParseMode.HTML,
) -> None:
    if not is_document:
        try:
            await bot.send_video(chat_id=chat_id, video=file_id, caption=caption, parse_mode=parse_mode)
            return
        except TelegramBadRequest:
            if is_document is not None:
                raise
            # У старых записей тип загрузки неизвестен.
    await bot.send_document(chat_id=chat_id, document=file_id, caption=caption, parse_mode=parse_mode)


async def show_dates(message: Message, state: FSMContext, kind: str):
    data = await state.get_data()
    dates = await queries.db_get_dates(data["group_id"], data["subject_id"], kind)
    await state.update_data(dates_kind=kind, dates_map={d["title"]: d["id"] for d in dates})
    await state.set_state(Screen.dates)
    title = "Лекции" if kind == "lectures" else "Конспекты"
    await message.answer(f"{title}\nВыберите дату (тему):",
                         reply_markup=list_kb([d["title"] for d in dates]))


@router.message(Screen.actions, F.text == BTN_LECTURES)
async def act_lectures(message: Message, state: FSMContext):
    await show_dates(message, state, "lectures")


@router.message(Screen.actions, F.text == BTN_NOTES)
async def act_notes(message: Message, state: FSMContext):
    await show_dates(message, state, "notes")


@router.message(Screen.dates, F.text == BTN_BACK)
async def dates_back(message: Message, state: FSMContext):
    await go_actions(message, state)


@router.message(Screen.dates, F.text)
async def choose_date(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    item_id = data["dates_map"].get(message.text)
    if item_id is None:
        await message.answer("Выберите дату с помощью кнопок внизу.")
        return
    kind = data["dates_kind"]

    if kind == "lectures":
        video = await queries.db_get_video(item_id)
        if video is None:
            await message.answer("Видео не найдено.")
            return
        kind_labels = {
            "lecture": "Лекция",
            "practice": "Практика",
            "seminar": "Семинар",
            "other": "Другое",
        }
        kind_ru = kind_labels.get(video["kind"], video["kind"])
        try:
            await send_recording(
                bot, message.chat.id, video["file_id"], video["is_document"],
                caption=f"{kind_ru}: {video['title']}\n{video['lecture_date']:%d.%m.%Y}",
                parse_mode=None,
            )
        except TelegramAPIError:
            logging.exception("Не удалось переслать видео %s", item_id)
            await message.answer("Не удалось получить видео. Попробуйте позже.")
        return

    note = await queries.db_get_note(item_id)
    if note:
        filename = f"{note['title']}.txt"
        doc = BufferedInputFile(note["text"].encode("utf-8"), filename=filename)
        await message.answer_document(doc)


async def send_group_stats(message: Message, group_id: int, group_name: str):
    stats = await queries.db_get_group_subjects_stats(group_id)
    if not stats:
        await message.answer("По вашей группе пока нет предметов.")
        return

    lines = [f"<b>Статистика группы {html.escape(group_name)}:</b>\n"]
    for row in stats:
        last_date = row["last_lecture_date"].strftime("%d.%m.%Y") if row["last_lecture_date"] else "нет"
        lines.append(
            f"• <b>{html.escape(row['subject_name'])}</b>: "
            f"видео — {row['videos_count']}, конспектов — {row['notes_count']} "
            f"(последнее занятие: {last_date})"
        )
    await send_long(message, lines)


async def send_all_group_notes(message: Message, group_id: int):
    notes = await queries.db_get_group_notes_subquery(group_id)
    if not notes:
        await message.answer("В вашей группе пока нет загруженных конспектов.")
        return

    lines = ["<b>Все конспекты группы:</b>\n"]
    for n in notes:
        lines.append(f"• {n['lecture_date']:%d.%m.%Y} — {html.escape(n['title'])} (id {n['id']})")
    await send_long(message, lines)


async def send_where_search_results(message: Message, group_id: int, term: str):
    rows = await queries.db_get_fragments_where_three_tables(group_id, term)
    if not rows:
        await message.answer("Совпадений не найдено.")
        return

    lines = [f"<b>Найдено фрагментов: {len(rows)}</b>\n"]
    for r in rows[:5]:
        snippet = html.escape(r["fragment_text"][:150])
        lines.append(
            f"• [{html.escape(r['subject_name'])}] {html.escape(r['video_title'])} "
            f"({r['timecode']}): <i>{snippet}...</i>"
        )
    await send_long(message, lines)


@router.message(Screen.actions, F.text == BTN_HEADMAN_MENU)
async def act_headman_menu(message: Message, state: FSMContext):
    if not await queries.db_user_has_upload_rights(message.from_user.id):
        await message.answer("Нет прав старосты или администратора.")
        return
    await go_headman_menu(message, state)


@router.message(Screen.headman_menu, F.text == BTN_BACK)
async def headman_menu_back(message: Message, state: FSMContext):
    await go_actions(message, state)


@router.message(Screen.headman_menu, F.text == BTN_VIDEO)
async def headman_add_video(message: Message, state: FSMContext):
    if not await queries.db_user_has_upload_rights(message.from_user.id):
        await message.answer("Нет прав старосты или администратора.")
        await go_actions(message, state)
        return
    await state.set_state(Screen.video)
    await message.answer("Отправьте видео лекции или практики:",
                         reply_markup=back_kb())


@router.message(Screen.headman_menu, F.text == BTN_DEL_VIDEO)
async def headman_del_video_list(message: Message, state: FSMContext):
    if not await queries.db_user_has_upload_rights(message.from_user.id):
        await message.answer("Нет прав старосты или администратора.")
        await go_actions(message, state)
        return
    data = await state.get_data()
    videos = await queries.db_get_dates(data["group_id"], data["subject_id"], "lectures")
    if not videos:
        await message.answer("По этому предмету пока нет загруженных видео.")
        return
    await state.update_data(del_videos_map={v["title"]: v["id"] for v in videos})
    await state.set_state(Screen.del_video)
    await message.answer("Выберите видео для удаления:",
                         reply_markup=list_kb([v["title"] for v in videos]))


@router.message(Screen.del_video, F.text == BTN_BACK)
async def del_video_back(message: Message, state: FSMContext):
    await go_headman_menu(message, state)


@router.message(Screen.del_video, F.text)
async def del_video_confirm(message: Message, state: FSMContext):
    data = await state.get_data()
    video_id = data["del_videos_map"].get(message.text)
    if video_id is None:
        await message.answer("Выберите видео с помощью кнопок внизу.")
        return
    deleted = await queries.db_delete_video(video_id)
    if deleted:
        await message.answer("Видео удалено.")
    else:
        await message.answer("Видео не найдено или уже удалено.")
    await go_headman_menu(message, state)


@router.message(Screen.headman_menu, F.text == BTN_STATS)
async def headman_stats(message: Message, state: FSMContext):
    data = await state.get_data()
    await send_group_stats(message, data["group_id"], data["group_name"])


@router.message(Screen.headman_menu, F.text == BTN_ALL_NOTES)
async def headman_all_notes(message: Message, state: FSMContext):
    data = await state.get_data()
    await send_all_group_notes(message, data["group_id"])


@router.message(Command("stats"))
async def cmd_stats(message: Message, state: FSMContext):
    if not await queries.db_user_has_upload_rights(message.from_user.id):
        await message.answer("Команда доступна только старостам и администратору.")
        return
    data = await state.get_data()
    if "group_id" not in data:
        await message.answer("Сначала нажмите /start и выберите свою группу.")
        return
    await send_group_stats(message, data["group_id"], data["group_name"])


@router.message(Command("all_notes"))
async def cmd_all_notes(message: Message, state: FSMContext):
    if not await queries.db_user_has_upload_rights(message.from_user.id):
        await message.answer("Команда доступна только старостам и администратору.")
        return
    data = await state.get_data()
    if "group_id" not in data:
        await message.answer("Сначала нажмите /start и выберите свою группу.")
        return
    await send_all_group_notes(message, data["group_id"])


@router.message(Command("where_search"))
async def cmd_where_search(message: Message, command: CommandObject, state: FSMContext):
    if not await queries.db_user_has_upload_rights(message.from_user.id):
        await message.answer("Команда доступна только старостам и администратору.")
        return
    data = await state.get_data()
    if "group_id" not in data:
        await message.answer("Сначала нажмите /start и выберите свою группу.")
        return
    term = (command.args or "").strip()
    if not term:
        await message.answer("Использование: /where_search <слово>")
        return
    await send_where_search_results(message, data["group_id"], term)


@router.message(Screen.video, F.text == BTN_BACK)
async def video_back(message: Message, state: FSMContext):
    await go_headman_menu(message, state)


VIDEO_EXTENSIONS = {
    ".mp4", ".mov", ".mkv", ".avi",
    ".webm", ".m4v", ".wmv", ".mpeg",
    ".mpg", ".ts", ".3gp", ".flv",
}


def is_video_message(message: Message) -> bool:
    if message.video:
        return True

    if not message.document:
        return False

    mime_type = (message.document.mime_type or "").lower()
    extension = Path(message.document.file_name or "").suffix.lower()

    return (
        mime_type.startswith("video/")
        or (
            mime_type in {"", "application/octet-stream"}
            and extension in VIDEO_EXTENSIONS
        )
    )


@router.message(Screen.video, is_video_message)
async def receive_video(message: Message, state: FSMContext):
    file_id = message.video.file_id if message.video else message.document.file_id

    await state.update_data(
        pending_file_id=file_id,
        pending_is_document=message.video is None,
        pending_chat_id=message.chat.id,
        pending_message_id=message.message_id,
    )
    await state.set_state(Screen.video_title)
    await message.answer(
        "Введите название лекции (практики), например: Типы данных",
        reply_markup=back_kb()
    )

@router.message(Screen.video)
async def video_wrong_type(message: Message):
    await message.answer("Пожалуйста, отправьте именно видео-файл.")


@router.message(Screen.video_title, F.text == BTN_BACK)
async def video_title_back(message: Message, state: FSMContext):
    await go_headman_menu(message, state)


@router.message(Screen.video_title, F.text)
async def video_title(message: Message, state: FSMContext):
    await state.update_data(pending_title=message.text.strip())
    await state.set_state(Screen.video_date)
    await message.answer("Введите дату занятия в формате ДД.ММ.ГГГГ, например 10.09.2026:",
                         reply_markup=back_kb())


@router.message(Screen.video_date, F.text == BTN_BACK)
async def video_date_back(message: Message, state: FSMContext):
    await go_headman_menu(message, state)


@router.message(Screen.video_date, F.text)
async def video_date(message: Message, state: FSMContext):
    try:
        lecture_date = datetime.strptime(message.text.strip(), "%d.%m.%Y").date()
    except ValueError:
        await message.answer("Неверный формат даты. Пример: 10.09.2026")
        return
    await state.update_data(pending_date=lecture_date.isoformat())
    await state.set_state(Screen.video_kind)
    await message.answer("Это лекция или практика?",
                         reply_markup=make_kb([[BTN_LECTURE, BTN_PRACTICE], [BTN_BACK]]))


@router.message(Screen.video_kind, F.text == BTN_BACK)
async def video_kind_back(message: Message, state: FSMContext):
    await go_headman_menu(message, state)


async def update_processing_status(message: Message, text: str):
    try:
        await message.edit_text(text)
    except TelegramAPIError:
        logging.exception("Не удалось обновить статус обработки видео")


async def convert_to_mp4(bot: Bot, chat_id: int, video_id: int, saved_path: Path, title: str) -> Path:
    """Перекодировать в MP4, отправить как обычное видео и запомнить новый file_id."""
    mp4_path = saved_path.with_suffix(".mp4")
    if mp4_path != saved_path:
        proc = await asyncio.create_subprocess_exec(
            imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-i", str(saved_path),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
            "-c:a", "aac", "-movflags", "+faststart", str(mp4_path),
        )
        await proc.communicate()
        if proc.returncode != 0 or not mp4_path.exists():
            return saved_path

    reader = imageio_ffmpeg.read_frames(str(mp4_path))
    width, height = next(reader)["size"]
    reader.close()

    sent_mp4 = await bot.send_video(
        chat_id=chat_id,
        video=FSInputFile(mp4_path),
        width=width,
        height=height,
        caption=f"Видео в формате MP4: {html.escape(title)}",
    )
    if sent_mp4.video:
        await queries.db_update_video_file_id(video_id, sent_mp4.video.file_id)
    return mp4_path


@router.message(Screen.video_kind, F.text.in_({BTN_LECTURE, BTN_PRACTICE}))
async def video_kind(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    kind_map = {
        BTN_LECTURE: "lecture",
        BTN_PRACTICE: "practice",
    }
    kind = kind_map[message.text]
    title = data["pending_title"]
    lecture_date = date.fromisoformat(data["pending_date"])

    video_id = await queries.db_save_video(
        group_id=data["group_id"],
        subject_id=data["subject_id"],
        kind=kind,
        title=title,
        lecture_date=lecture_date,
        file_id=data["pending_file_id"],
        is_document=data["pending_is_document"],
        uploaded_by=message.from_user.id,
        channel_message_id=message.message_id,
    )

    await queries.db_set_video_status(video_id, "processing")
    progress = await message.answer("Видео сохранено. Скачиваю файл...")
    await go_headman_menu(message, state)

    try:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "lecture"

            with measure_time("download", video_id):
                saved_path = await download_video_from_message(
                    chat_id=data["pending_chat_id"],
                    message_id=data["pending_message_id"],
                    destination=path,
                )

            if saved_path.suffix.lower() != ".mp4" or data.get("pending_is_document"):
                await update_processing_status(
                    progress, "Видео скачано. Конвертирую в MP4..."
                )
                try:
                    with measure_time("convert to MP4", video_id):
                        saved_path = await convert_to_mp4(
                            bot, message.chat.id, video_id, saved_path, title
                        )
                except Exception:
                    # Без MP4 расшифровать всё равно можно,
                    # запись останется в исходном виде
                    logging.exception(
                        "Не удалось сконвертировать видео %s", video_id
                    )

            await update_processing_status(
                progress, "Ожидаю начала обработки..."
            )

            queued_at = perf_counter()

            async with transcription_lock:
                logging.info(
                    "Video %s | queue wait | %.2f sec",
                    video_id,
                    perf_counter() - queued_at,
                )

                await update_processing_status(
                    progress,
                    "Извлекаю аудиодорожку и обрабатываю расшифровку..."
                )

                with measure_time("process video", video_id):
                    chunks = await ml_process_video(saved_path, video_id=video_id)

        await update_processing_status(
            progress, "Расшифровка получена. Сохраняю фрагменты..."
        )

        with measure_time("index and save fragments", video_id):
            await queries.db_save_fragments(
                video_id, data["subject_id"], chunks
            )

        await queries.db_set_video_status(video_id, "done")

    except Exception:
        logging.exception("Ошибка расшифровки видео %s", video_id)
        await queries.db_set_video_status(video_id, "error")
        await update_processing_status(
            progress,
            "Видео сохранено, но получить расшифровку не удалось."
        )
        return

    await update_processing_status(
        progress,
        f"Расшифровка завершена. Фрагментов: {len(chunks)}.\n"
        "Создаю конспект..."
    )

    try:
        with measure_time("generate notes", video_id):
            notes = await ml_make_notes(chunks)

            if not notes:
                raise RuntimeError("Получен пустой конспект")

        with measure_time("save notes", video_id):
            await queries.db_save_note(
                data["subject_id"], video_id,
                lecture_date, title, notes
            )

    except Exception:
        logging.exception(
            "Ошибка создания конспекта для видео %s", video_id
        )
        await update_processing_status(
            progress,
            "Расшифровка сохранена, но создать конспект не удалось."
        )
        return

    await update_processing_status(
        progress,
        f"Видео успешно обработано.\n"
        f"Фрагментов: {len(chunks)}.\n"
        "Конспект готов. Он доступен в разделе «Конспекты»."
    )


@router.message(Screen.video_kind)
async def video_kind_wrong(message: Message):
    await message.answer("Выберите тип занятия кнопками внизу.")