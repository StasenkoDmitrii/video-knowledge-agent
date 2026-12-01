import logging


async def ml_generate_answer(question: str, fragments: list[dict]) -> str:
    refs = "\n".join(
        f"• {f['lecture_date']}, таймкод {f['timecode']}" for f in fragments
    )
    return f"Поиск ответа на вопрос: «{question}» в конспектах (заглушка)\n\nИсточники:\n{refs}"


async def ml_process_video(video_id: int, file_id: str, channel_message_id: int) -> None:
    logging.info("Видео %s (сообщение %s в канале) передано агенту",
                 video_id, channel_message_id)
