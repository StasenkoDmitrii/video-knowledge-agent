#BOT_TOKEN
#ADMIN_ID
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from app.config import BOT_TOKEN, ADMIN_ID
from app.database import queries

from .screens import (
    router,
    BTN_BACK,
    BTN_FAQ,
    BTN_SUBJECTS,
    BTN_HEADMAN,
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
    Screen,
    make_kb,
    main_menu_kb,
    back_kb,
    actions_kb,
    headman_menu_kb,
    list_kb,
    go_main_menu,
    go_subjects,
    go_actions,
    go_headman_menu,
)
from .users import (
    cmd_start,
    is_faq_answer,
    admin_faq_answer,
    cmd_kick,
    show_rules_subjects,
    cmd_rules,
    rules_subject_back,
    rules_choose_subject,
    rules_text_back,
    rules_save,
    process_group,
    menu_faq,
    menu_subjects,
    menu_headman,
    faq_back,
    faq_new_question,
    headman_back,
    headman_request,
    admin_decision,
)
from .subjects import (
    transcription_lock,
    subjects_back,
    choose_subject,
    actions_back,
    act_rules,
    act_ask,
    ask_back,
    process_question,
    show_dates,
    act_lectures,
    act_notes,
    dates_back,
    choose_date,
    send_group_stats,
    send_all_group_notes,
    send_where_search_results,
    act_headman_menu,
    headman_menu_back,
    headman_add_video,
    headman_del_video_list,
    del_video_back,
    del_video_confirm,
    headman_stats,
    headman_all_notes,
    cmd_stats,
    cmd_all_notes,
    cmd_where_search,
    video_back,
    receive_video,
    video_wrong_type,
    video_title_back,
    video_title,
    video_date_back,
    video_date,
    video_kind_back,
    video_kind,
    video_kind_wrong,
)


@router.message()
async def fallback_handler(message: Message, state: FSMContext):
    data = await state.get_data()
    if "group_id" not in data:
        await message.answer("Для начала работы с ботом введите команду /start")
        return
    await message.answer("Неизвестная команда. Используйте кнопки меню или нажмите /start")
