#BOT_TOKEN
#ADMIN_ID

from app.database import queries
from app.ml.pipeline import ml_generate_answer, ml_process_video, ml_make_notes
from app.bot.downloader import download_video_from_message
from app.config import BOT_TOKEN, ADMIN_ID
import asyncio
from datetime import date, datetime
import logging
import html
from pathlib import Path
from tempfile import TemporaryDirectory
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram import Bot, Dispatcher, F, Router
from aiogram.enums import ParseMode
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

router = Router()
transcription_lock = asyncio.Lock()

BTN_BACK = "Назад"
BTN_FAQ = "Ответы на вопросы"
BTN_SUBJECTS = "Выбор предмета"
BTN_HEADMAN = "Запросить права старосты"
BTN_RULES = "Регламент"
BTN_ASK = "Задать вопрос по материалам"
BTN_VIDEO = "Добавить видео"
BTN_LECTURES = "Лекции"
BTN_NOTES = "Конспекты"
BTN_LECTURE = "Лекция"
BTN_PRACTICE = "Практика"

class Screen(StatesGroup):
    waiting_group = State()     # ввод учебной группы
    main_menu = State()         # главное меню
    faq = State()               # FAQ
    headman = State()           # заявка на права старосты
    subjects = State()          # выбор предмета
    actions = State()           # действия по предмету
    dates = State()             # выбор даты лекции/конспекта
    asking = State()            # вопрос по материалам
    video = State()             # ожидание видео
    video_title = State()       # ввод названия лекции
    video_date = State()        # ввод даты занятия
    video_kind = State()        # выбор: лекция или практика
    rules_subject = State()     # /rules: выбор предмета
    rules_text = State()        # /rules: ввод текста регламента

def make_kb(rows: list[list[str]]) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=t) for t in row] for row in rows],
        resize_keyboard=True,
    )

def main_menu_kb() -> ReplyKeyboardMarkup:
    return make_kb([[BTN_SUBJECTS], [BTN_FAQ, BTN_HEADMAN]])


def back_kb() -> ReplyKeyboardMarkup:
    return make_kb([[BTN_BACK]])


def actions_kb() -> ReplyKeyboardMarkup:
    return make_kb([
        [BTN_ASK, BTN_RULES],
        [BTN_LECTURES, BTN_NOTES],
        [BTN_VIDEO],
        [BTN_BACK],
    ])


def list_kb(titles: list[str], per_row: int = 1) -> ReplyKeyboardMarkup:
    rows = [titles[i:i + per_row] for i in range(0, len(titles), per_row)]
    return make_kb(rows + [[BTN_BACK]])


async def go_main_menu(message: Message, state: FSMContext):
    await state.set_state(Screen.main_menu)
    await message.answer("Главное меню", reply_markup=main_menu_kb())


async def go_subjects(message: Message, state: FSMContext):
    data = await state.get_data()
    subjects = await queries.db_get_subjects(data["group_id"])
    await state.update_data(subjects_map={s["name"]: s["id"] for s in subjects})
    await state.set_state(Screen.subjects)
    await message.answer("Выберите предмет:",
                         reply_markup=list_kb([s["name"] for s in subjects], per_row=2))


async def go_actions(message: Message, state: FSMContext):
    data = await state.get_data()
    await state.set_state(Screen.actions)
    await message.answer(f"{data['subject_name']}\nВыберите действие:", reply_markup=actions_kb())


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    await queries.db_register_user(message.from_user.id, message.from_user.username,
                                   message.from_user.full_name)
    await state.set_state(Screen.waiting_group)
    await message.answer(
        "Это ИИ-агент базы знаний для студентов.\n"
        "Помогу найти лекции, конспекты и ответить на вопросы по материалам.\n\n"
        "Для начала введите номер вашей учебной группы(заглушка, только демо-01):",
        reply_markup=ReplyKeyboardRemove(),
    )


async def is_faq_answer(message: Message):
    if not message.from_user or message.from_user.id != ADMIN_ID:
        return False
    if not message.text or not message.reply_to_message:
        return False
    pending = await queries.db_get_pending_question(message.reply_to_message.message_id)
    return {"pending": pending} if pending else False


@router.message(is_faq_answer)
async def admin_faq_answer(message: Message, bot: Bot, pending: dict):
    text = message.text.strip()
    publish = text.endswith("!")
    if publish:
        text = text.rstrip("!").rstrip() + "."

    await queries.db_answer_question(pending["id"], text, publish)

    intro = ("Администратор ответил на ваш вопрос. Он добавлен в раздел «Ответы на вопросы»:"
             if publish else "Администратор ответил на ваш вопрос:")
    try:
        await bot.send_message(
            pending["user_id"],
            f"{intro}\n\n"
            f"<b>{html.escape(pending['question'])}</b>\n"
            f"{html.escape(text)}",
        )
    except TelegramAPIError:
        logging.exception("Не удалось отправить ответ пользователю %s", pending["user_id"])

    if publish:
        await message.answer("Ответ отправлен пользователю и добавлен в раздел «Ответы на вопросы».")
    else:
        await message.answer("Ответ отправлен только пользователю, в раздел «Ответы на вопросы» "
                             "он не добавлен.")


@router.message(Command("kick"))
async def cmd_kick(message: Message, command: CommandObject, bot: Bot):
    if message.from_user.id != ADMIN_ID:
        await message.answer("Команда доступна только администратору.")
        return

    args = (command.args or "").split()
    if not args or not args[0].startswith("@") or len(args[0]) < 2:
        await message.answer("Использование: /kick @username")
        return

    username = args[0].lstrip("@")
    user = await queries.db_find_user_by_username(username)
    if user is None:
        await message.answer(f"Пользователь @{html.escape(username)} не найден. ")
        return
    if not user["is_headman"]:
        await message.answer(f"@{html.escape(username)} не является старостой.")
        return

    await queries.db_revoke_headman_rights(user["user_id"])
    try:
        await bot.send_message(user["user_id"], "Администратор снял с вас права старосты.")
    except TelegramAPIError:
        logging.exception("Не удалось уведомить пользователя %s", user["user_id"])
    await message.answer(f"С @{html.escape(username)} сняты права старосты.")


async def show_rules_subjects(message: Message, state: FSMContext):
    data = await state.get_data()
    subjects = await queries.db_get_subjects(data["group_id"])
    await state.update_data(rules_subjects_map={s["name"]: s["id"] for s in subjects})
    await state.set_state(Screen.rules_subject)
    await message.answer("Для какого предмета вы хотите указать регламент?",
                         reply_markup=list_kb([s["name"] for s in subjects], per_row=2))


@router.message(Command("rules"))
async def cmd_rules(message: Message, state: FSMContext):
    if not await queries.db_user_has_upload_rights(message.from_user.id):
        await message.answer("Команда доступна только старостам.")
        return
    data = await state.get_data()
    if "group_id" not in data:
        await message.answer("Сначала нажмите /start и выберите свою группу.")
        return
    await show_rules_subjects(message, state)


@router.message(Screen.rules_subject, F.text == BTN_BACK)
async def rules_subject_back(message: Message, state: FSMContext):
    await go_main_menu(message, state)


@router.message(Screen.rules_subject, F.text)
async def rules_choose_subject(message: Message, state: FSMContext):
    data = await state.get_data()
    subject_id = data["rules_subjects_map"].get(message.text)
    if subject_id is None:
        await message.answer("Выберите предмет с помощью кнопок внизу.")
        return
    await state.update_data(rules_subject_id=subject_id, rules_subject_name=message.text)
    await state.set_state(Screen.rules_text)

    current = await queries.db_get_rules(data["group_id"], subject_id)
    note = "\n\nРегламент для этого предмета уже есть, новый текст заменит его." if current else ""
    await message.answer(
        f"Напишите регламент предмета «{html.escape(message.text)}» одним сообщением "
        "(домашние задания, сроки сдачи, требования). Студенты увидят его по кнопке "
        f"«Регламент».{note}",
        reply_markup=back_kb(),
    )


@router.message(Screen.rules_text, F.text == BTN_BACK)
async def rules_text_back(message: Message, state: FSMContext):
    await show_rules_subjects(message, state)


@router.message(Screen.rules_text, F.text)
async def rules_save(message: Message, state: FSMContext):
    if not await queries.db_user_has_upload_rights(message.from_user.id):
        await message.answer("У вас больше нет прав старосты.")
        await go_main_menu(message, state)
        return
    data = await state.get_data()
    await queries.db_set_rules(data["group_id"], data["rules_subject_id"],
                               message.text.strip(), message.from_user.id)
    await message.answer("Регламент сохранён. Теперь он показывается по кнопке «Регламент» "
                         f"у предмета «{html.escape(data['rules_subject_name'])}» в вашей группе.")
    await go_main_menu(message, state)


@router.message(Screen.waiting_group, F.text)
async def process_group(message: Message, state: FSMContext):
    group = await queries.db_find_group(message.text)
    if group is None:
        await message.answer("Группа не найдена. Проверьте название и попробуйте ещё раз:")
        return
    await queries.db_set_user_group(message.from_user.id, group["id"])
    await state.update_data(group_id=group["id"], group_name=group["name"])
    await message.answer(f"Группа {group['name']} найдена.")
    await go_main_menu(message, state)


@router.message(Screen.main_menu, F.text == BTN_FAQ)
async def menu_faq(message: Message, state: FSMContext):
    faq = await queries.db_get_faq()
    text = "<b>Ответы на вопросы</b>\n\n" + "\n\n".join(
        f"<b>{i}. {html.escape(item['q'])}</b>\n{html.escape(item['a'])}"
        for i, item in enumerate(faq, 1)
    )
    text += ("\n\nНе нашли ответ? Напишите свой вопрос следующим сообщением, "
             "он уйдёт администратору.")
    await state.set_state(Screen.faq)
    await message.answer(text, reply_markup=back_kb())


@router.message(Screen.main_menu, F.text == BTN_SUBJECTS)
async def menu_subjects(message: Message, state: FSMContext):
    await go_subjects(message, state)


@router.message(Screen.main_menu, F.text == BTN_HEADMAN)
async def menu_headman(message: Message, state: FSMContext):
    await state.set_state(Screen.headman)
    await message.answer(
        "Введите ваши ФИО и группу одним сообщением.\n"
        "Например: <i>Иванов Иван Иванович, БПИ-231</i>",
        reply_markup=back_kb(),
    )


@router.message(Screen.faq, F.text == BTN_BACK)
async def faq_back(message: Message, state: FSMContext):
    await go_main_menu(message, state)


@router.message(Screen.faq, F.text)
async def faq_new_question(message: Message, state: FSMContext, bot: Bot):
    if not ADMIN_ID:
        await message.answer("Администратор бота не настроен, вопрос отправить нельзя.")
        await go_main_menu(message, state)
        return

    user = message.from_user
    author = f"@{user.username}" if user.username else user.full_name
    try:
        sent = await bot.send_message(
            ADMIN_ID,
            f"Новый вопрос от {html.escape(author)} (id {user.id}):\n\n"
            f"{html.escape(message.text)}\n\n"
            "Чтобы ответить, ответьте на это сообщение.\n"
            "Ответ, оканчивающийся на «!», попадёт в раздел «Ответы на вопросы» "
            "Без «!» ответ получит только автор вопроса.",
        )
    except TelegramAPIError:
        logging.exception("Не удалось отправить вопрос администратору")
        await message.answer("Не удалось отправить вопрос администратору. Попробуйте позже.")
        await go_main_menu(message, state)
        return

    await queries.db_save_pending_question(user.id, message.text, sent.message_id)
    await message.answer(
        "Ваш вопрос отправлен администратору. Как только он ответит, вопрос и ответ "
        "появятся в разделе «Ответы на вопросы», а я пришлю вам уведомление."
    )
    await go_main_menu(message, state)


@router.message(Screen.headman, F.text == BTN_BACK)
async def headman_back(message: Message, state: FSMContext):
    await go_main_menu(message, state)


@router.message(Screen.headman, F.text)
async def headman_request(message: Message, state: FSMContext, bot: Bot):
    if not ADMIN_ID:
        await message.answer("Администратор бота не настроен, заявку отправить нельзя.")
        await go_main_menu(message, state)
        return

    request_id = await queries.db_save_headman_request(message.from_user.id, message.text)
    kb = InlineKeyboardBuilder()
    kb.button(text="Одобрить", callback_data=f"admin:approve:{request_id}")
    kb.button(text="Отклонить", callback_data=f"admin:reject:{request_id}")
    kb.adjust(2)
    await bot.send_message(
        ADMIN_ID,
        f"Заявка на права старосты №{request_id}\n"
        f"От: @{message.from_user.username or 'без username'} (id {message.from_user.id})\n"
        f"Данные: {message.text}",
        reply_markup=kb.as_markup(),
    )
    await message.answer("Заявка отправлена на модерацию администратору бота.")
    await go_main_menu(message, state)


@router.callback_query(F.data.startswith("admin:"))
async def admin_decision(call: CallbackQuery, bot: Bot):
    if call.from_user.id != ADMIN_ID:
        await call.answer("Недостаточно прав", show_alert=True)
        return
    _, decision, request_id = call.data.split(":")
    request_id = int(request_id)
    if decision not in {"approve", "reject"}:
        await call.answer("Неизвестное действие", show_alert=True)
        return
    user_id = await queries.db_decide_headman_request(request_id, decision == "approve")
    if user_id is None:
        await call.answer("Заявка уже обработана или не найдена", show_alert=True)
        return
    if decision == "approve":
        await bot.send_message(user_id, "Ваша заявка одобрена: вам выданы права старосты.")
        await call.message.edit_text(call.message.text + "\n\nОдобрено")
    else:
        await bot.send_message(user_id, "Ваша заявка на права старосты отклонена.")
        await call.message.edit_text(call.message.text + "\n\nОтклонено")
    await call.answer()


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
async def process_question(message: Message, state: FSMContext):
    data = await state.get_data()
    wait = await message.answer("Ищу ответ в материалах...")
    try:
        fragments = await queries.db_search_fragments(data["group_id"], data["subject_id"], message.text)
    except Exception:
        logging.exception("Ошибка поиска по материалам")
        await wait.edit_text("Не удалось выполнить поиск по материалам. Попробуйте позже.")
        return
    answer = await ml_generate_answer(message.text, fragments)
    await wait.edit_text(answer)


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
        try:
            await bot.send_video(
                chat_id=message.chat.id,
                video=video["file_id"],
                parse_mode=None,
                caption=f"{video['kind']}: {video['title']}\n{video['lecture_date']:%d.%m.%Y}",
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


@router.message(Screen.actions, F.text == BTN_VIDEO)
async def act_video(message: Message, state: FSMContext):
    if not await queries.db_user_has_upload_rights(message.from_user.id):
        await message.answer("Нет прав старосты или администратора.")
        return
    await state.set_state(Screen.video)
    await message.answer("Отправьте видео лекции или практики:",
                         reply_markup=back_kb())


@router.message(Screen.video, F.text == BTN_BACK)
async def video_back(message: Message, state: FSMContext):
    await go_actions(message, state)


@router.message(
    Screen.video,
    F.video | (F.document & F.document.mime_type.startswith("video/"))
)
async def receive_video(message: Message, state: FSMContext):
    file_id = message.video.file_id if message.video else message.document.file_id

    await state.update_data(
        pending_file_id=file_id,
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
    await go_actions(message, state)


@router.message(Screen.video_title, F.text)
async def video_title(message: Message, state: FSMContext):
    await state.update_data(pending_title=message.text.strip())
    await state.set_state(Screen.video_date)
    await message.answer("Введите дату занятия в формате ДД.ММ.ГГГГ, например 10.09.2026:",
                         reply_markup=back_kb())


@router.message(Screen.video_date, F.text == BTN_BACK)
async def video_date_back(message: Message, state: FSMContext):
    await go_actions(message, state)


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
    await go_actions(message, state)


@router.message(Screen.video_kind, F.text.in_({BTN_LECTURE, BTN_PRACTICE}))
async def video_kind(message: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    kind = message.text
    title = data["pending_title"]
    lecture_date = date.fromisoformat(data["pending_date"])

    video_id = await queries.db_save_video(
        group_id=data["group_id"],
        subject_id=data["subject_id"],
        kind=kind,
        title=title,
        lecture_date=lecture_date,
        file_id=data["pending_file_id"],
        uploaded_by=message.from_user.id,
        channel_message_id=message.message_id,
    )

    await queries.db_set_video_status(video_id, "processing")
    await message.answer("Видео сохранено. Начинаю расшифровку.")
    await go_actions(message, state)
    try:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "lecture"
            saved_path = await download_video_from_message(
                chat_id=data["pending_chat_id"],
                message_id=data["pending_message_id"],
                destination=path,
            )
            async with transcription_lock:
                chunks = await asyncio.to_thread(ml_process_video, saved_path)
        await queries.db_save_fragments(video_id, data["subject_id"], chunks)
        await queries.db_set_video_status(video_id, "done")
    except Exception:
        logging.exception("Ошибка расшифровки видео %s", video_id)
        await queries.db_set_video_status(video_id, "error")
        await message.answer("Видео сохранено, но получить расшифровку не удалось.")
        return
    await message.answer(f"Расшифровка завершена. Фрагментов: {len(chunks)}.")
    try:
        notes = await ml_make_notes(chunks)
    except Exception:
        logging.exception("Ошибка создания конспекта для видео %s", video_id)
        await message.answer("Расшифровка сохранена, но создать конспект не удалось.")
        return
    if notes:
        await queries.db_save_note(
            data["subject_id"], video_id, lecture_date, title, notes
        )
        await message.answer("Конспект готов. Он доступен в разделе «Конспекты».")



@router.message(Screen.video_kind)
async def video_kind_wrong(message: Message):
    await message.answer("Выберите тип занятия кнопками внизу.")
