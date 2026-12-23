import asyncpg
import logging
import html
from app.database import queries
from app.config import ADMIN_ID
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram import Bot, F
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.types import CallbackQuery, Message, ReplyKeyboardRemove

from .screens import (
    router,
    BTN_BACK,
    BTN_FAQ,
    BTN_SUBJECTS,
    BTN_HEADMAN,
    Screen,
    back_kb,
    list_kb,
    go_main_menu,
    send_long,
    go_subjects,
)


@router.message.outer_middleware()
async def restore_group(handler, message: Message, data: dict):
    state = data["state"]
    if message.from_user and await state.get_state() is None:
        group = await queries.db_get_user_group(message.from_user.id)
        if group:
            await state.update_data(group_id=group["id"], group_name=group["name"])
            await state.set_state(Screen.main_menu)
            data["raw_state"] = Screen.main_menu.state
    return await handler(message, data)


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    await queries.db_register_user(message.from_user.id, message.from_user.username,
                                   message.from_user.full_name)
    await state.set_state(Screen.waiting_group)
    await message.answer(
        "Это ИИ-агент базы знаний для студентов.\n"
        "Помогу найти лекции, конспекты и ответить на вопросы по материалам.\n\n"
        "Для начала введите номер вашей учебной группы.\n"
        "Например: БИВТ-25-6-1",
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
    blocks = ["<b>Ответы на вопросы</b>"]
    blocks += [
        f"<b>{i}. {html.escape(item['q'])}</b>\n{html.escape(item['a'])}"
        for i, item in enumerate(faq, 1)
    ]
    blocks.append("Не нашли ответ? Напишите свой вопрос следующим сообщением, "
                  "он уйдёт администратору.")
    await state.set_state(Screen.faq)
    await send_long(message, blocks, separator="\n\n", reply_markup=back_kb())


@router.message(Screen.main_menu, F.text == BTN_SUBJECTS)
async def menu_subjects(message: Message, state: FSMContext):
    await go_subjects(message, state)


@router.message(Screen.main_menu, F.text == BTN_HEADMAN)
async def menu_headman(message: Message, state: FSMContext):
    await state.set_state(Screen.headman)
    await message.answer(
        "Введите ваши ФИО и группу одним сообщением.\n"
        "Например: <i>Иванов Иван Иванович, БИВТ-25-6-1</i>",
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

    try:
        request_id = await queries.db_save_headman_request(message.from_user.id, message.text)
    except asyncpg.UniqueViolationError:
        await message.answer("У вас уже есть активная заявка на рассмотрении. Дождитесь решения администратора.")
        await go_main_menu(message, state)
        return

    kb = InlineKeyboardBuilder()
    kb.button(text="Одобрить", callback_data=f"admin:approve:{request_id}")
    kb.button(text="Отклонить", callback_data=f"admin:reject:{request_id}")
    kb.adjust(2)
    try:
        await bot.send_message(
            ADMIN_ID,
            f"Заявка на права старосты №{request_id}\n"
            f"От: @{message.from_user.username or 'без username'} (id {message.from_user.id})\n"
            f"Данные: {html.escape(message.text)}",
            reply_markup=kb.as_markup(),
        )
    except TelegramAPIError:
        logging.exception("Не удалось отправить заявку администратору")
        await queries.db_delete_headman_request(request_id)
        await message.answer("Не удалось отправить заявку. Попробуйте позже.")
        await go_main_menu(message, state)
        return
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

    try:
        user_id = await queries.db_decide_headman_request(request_id, decision == "approve")
    except asyncpg.CheckViolationError:
        await call.answer(
            "Нельзя одобрить: пользователь ещё не выбрал учебную группу.",
            show_alert=True,
        )
        return
    except asyncpg.UniqueViolationError:
        await call.answer(
            "Нельзя одобрить: в этой группе уже назначен староста.",
            show_alert=True,
        )
        return

    if user_id is None:
        await call.answer("Заявка уже обработана или не найдена", show_alert=True)
        return
    if decision == "approve":
        await bot.send_message(user_id, "Ваша заявка одобрена: вам выданы права старосты.")
        await call.message.edit_text(html.escape(call.message.text) + "\n\nОдобрено")
    else:
        await bot.send_message(user_id, "Ваша заявка на права старосты отклонена.")
        await call.message.edit_text(html.escape(call.message.text) + "\n\nОтклонено")
    await call.answer()
