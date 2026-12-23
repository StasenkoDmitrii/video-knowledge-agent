#BOT_TOKEN
#ADMIN_ID
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from . import users
from . import subjects
from .screens import Screen, router, main_menu_kb


@router.message()
async def fallback_handler(message: Message, state: FSMContext):
    data = await state.get_data()
    if "group_id" not in data:
        await message.answer("Для начала работы с ботом введите команду /start")
        return
    await state.set_state(Screen.main_menu)
    await message.answer("Неизвестная команда. Используйте кнопки меню или нажмите /start",
                         reply_markup=main_menu_kb())
