from app.database import queries
from aiogram.fsm.context import FSMContext
from aiogram import Router
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import KeyboardButton, Message, ReplyKeyboardMarkup


router = Router()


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
BTN_HEADMAN_MENU = "Управление материалами"
BTN_DEL_VIDEO = "Удалить видео"
BTN_STATS = "Статистика по предметам"
BTN_ALL_NOTES = "Все конспекты группы"
BTN_MANAGE_SUBJECTS = "Управление предметами"
BTN_ADD_SUBJECT = "Добавить предмет"
BTN_DEL_SUBJECT = "Удалить предмет"
BTN_CONFIRM_DEL = "Да, удалить"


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
    headman_menu = State()      # меню для старост
    del_video = State()         # выбор видео для удаления
    subjects_menu = State()
    subject_add = State()
    subject_del = State()
    subject_del_confirm = State()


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
        [BTN_HEADMAN_MENU],
        [BTN_BACK],
    ])


def headman_menu_kb() -> ReplyKeyboardMarkup:
    return make_kb([
        [BTN_VIDEO, BTN_DEL_VIDEO],
        [BTN_STATS, BTN_ALL_NOTES],
        [BTN_MANAGE_SUBJECTS],
        [BTN_BACK],
    ])


def subjects_menu_kb() -> ReplyKeyboardMarkup:
    return make_kb([[BTN_ADD_SUBJECT, BTN_DEL_SUBJECT], [BTN_BACK]])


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


async def go_headman_menu(message: Message, state: FSMContext):
    await state.set_state(Screen.headman_menu)
    await message.answer(f"{BTN_HEADMAN_MENU}:", reply_markup=headman_menu_kb())


async def go_subjects_menu(message: Message, state: FSMContext):
    await state.set_state(Screen.subjects_menu)
    await message.answer(f"{BTN_MANAGE_SUBJECTS}:", reply_markup=subjects_menu_kb())


async def send_long(message: Message, blocks: list[str], separator: str = "\n", reply_markup=None):
    parts = [""]
    for block in blocks:
        joined = parts[-1] + separator + block if parts[-1] else block
        if len(joined) <= 4096:
            parts[-1] = joined
        else:
            parts.append(block)
    for i, part in enumerate(parts, 1):
        await message.answer(part, reply_markup=reply_markup if i == len(parts) else None)
