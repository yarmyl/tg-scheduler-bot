import logging
import yaml
from datetime import datetime, timedelta

from config import BOT_TOKEN, CHANNEL_ID, SCHEDULE_FILE, CHECK_INTERVAL, ALLOWED_USER_IDS

from telegram import Bot, Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    JobQueue,
    MessageHandler,
    filters,
)

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Хранилище состояния диалога (user_id → stage, data)
user_state = {}

async def send_message(bot: Bot, text: str):
    """Отправляет сообщение в канал."""
    try:
        await bot.send_message(chat_id=CHANNEL_ID, text=text)
        logger.info(f"Отправлено: {text}")
    except Exception as e:
        logger.error(f"Ошибка отправки: {e}")

async def load_schedule() -> list:
    """Читает schedule.yaml и возвращает список задач: (первое_время, сообщение, интервал_мин, последнее_отправлено)."""
    try:
        with open(SCHEDULE_FILE, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        if not data or "messages" not in data:
            return []

        schedule = []
        for item in data["messages"]:
            try:
                first_dt = datetime.strptime(item["date"].strip(), "%Y-%m-%d %H:%M:%S")
                msg = item["message"].strip()
                repeat_days = item.get("repeat_days", 0)  # 0 = без повторов
                schedule.append({
                    "date": first_dt,
                    "message": msg,
                    "repeat_days": repeat_days
                })
            except (KeyError, ValueError) as e:
                logger.warning(f"Ошибка в записи расписания: {item} | {e}")
        return schedule
    except FileNotFoundError:
        logger.error(f"Файл {SCHEDULE_FILE} не найден!")
        return []
    except Exception as e:
        logger.error(f"Ошибка чтения YAML: {e}")
        return []

async def save_schedule(schedule: list):
    """Сохраняет актуальное расписание обратно в YAML (с обновлённым last_sent)."""
    data = {"messages": []}
    for task in schedule:
        data["messages"].append({
            "date": task["date"].strftime("%Y-%m-%d %H:%M:%S"),
            "message": task["message"],
            "repeat_days": task["repeat_days"]
        })
    try:
        with open(SCHEDULE_FILE, "w", encoding="utf-8") as f:
            yaml.dump(data, f, default_style=False, sort_keys=False, allow_unicode=True)
    except Exception as e:
        logger.error(f"Ошибка сохранения YAML: {e}")

async def check_schedule_job(context: ContextTypes.DEFAULT_TYPE):
    """Фоновая задача: проверяет расписание и отправляет сообщения (включая повторы)."""
    bot = context.bot
    schedule = await load_schedule()
    now = datetime.now()
    updated_schedule = []

    for task in schedule:
        first_dt = task["date"]
        msg = task["message"]
        repeat_days = task["repeat_days"]

        if first_dt <= now:
            await send_message(bot, msg)
            if repeat_days > 0:
                next_repeat = first_dt + timedelta(days=repeat_days)
                task["date"] = next_repeat  # обновляем время последнего отправления
            else:
                continue

        updated_schedule.append(task)

    # Сохраняем обновлённое расписание
    await save_schedule(updated_schedule)

async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обрабатывает команду /status — отвечает, что бот жив."""
    await update.message.reply_text("Bot is alive ✅")

async def next_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /next: показывает следующее запланированное событие."""

    user_id = update.effective_user.id
    
    if user_id not in ALLOWED_USER_IDS:
        await update.message.reply_text(
            "Доступ запрещён. Вы не авторизованы для использования этого бота."
        )
        return

    schedule = await load_schedule()

    candidates = [(task["date"], task["message"], task["repeat_days"]) for task in schedule]
        
    if not candidates:
        await update.message.reply_text("No scheduled messages.")
        return

    # Находим ближайшее событие
    next_event = min(candidates, key=lambda x: x[0])
    next_time, next_msg, next_interval = next_event
    # Формируем ответ
    response = (
        "Next message:\n"
        f"DateTime: {next_time.strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"Text: {next_msg}"
    )
    await update.message.reply_text(response)

async def all_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /next: показывает следующее запланированное событие."""
    user_id = update.effective_user.id
    
    if user_id not in ALLOWED_USER_IDS:
        await update.message.reply_text(
            "Доступ запрещён. Вы не авторизованы для использования этого бота."
        )
        return

    schedule = await load_schedule()

    if not schedule:
        await update.message.reply_text("No scheduled messages.")
        return

    response = ""

    sorted_items = sorted(schedule, key=lambda t: t["date"])

    for item in sorted_items:
        response += (
            f"DateTime: {item['date'].strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"Text: {item['message']}\n"
            f"Repeat Days: {item['repeat_days']}\n\n"
        )
    await update.message.reply_text(response)

async def add_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Запускает диалог добавления задачи."""
    user_id = update.effective_user.id
    
    if user_id not in ALLOWED_USER_IDS:
        await update.message.reply_text(
            "Доступ запрещён. Вы не авторизованы для использования этого бота."
        )
        return
    
    user_state[user_id] = {"stage": "awaiting_date"}
    prompt = (
        "Введите дату и время отправки (формат: YYYY-MM-DD HH:MM:SS):\n"
        "Пример: 2025-12-25 10:00:00"
    )
    await update.message.reply_text(prompt)

async def handle_add_conversation(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обрабатывает шаги диалога /add."""
    user_id = update.effective_user.id
    text = update.message.text.strip()

    if user_id not in user_state:
        return  # не в диалоге

    stage = user_state[user_id]["stage"]

    # Шаг 1: ждём дату
    if stage == "awaiting_date":
        try:
            date = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
            user_state[user_id]["date"] = date
            user_state[user_id]["stage"] = "awaiting_message"
            await update.message.reply_text("Введите текст сообщения:")
        except ValueError:
            await update.message.reply_text(
                "Неверный формат даты. Используйте: ГГГГ-ММ-ДД ЧЧ:ММ:СС\n"
                "Пример: 2025-12-25 10:00:00\n"
                "Попробуйте ещё раз:"
            )

    # Шаг 2: ждём сообщение
    elif stage == "awaiting_message":
        if not text:
            await update.message.reply_text("Сообщение не может быть пустым. Введите текст:")
            return
        user_state[user_id]["message"] = text
        user_state[user_id]["stage"] = "awaiting_repeat_days"
        await update.message.reply_text(
            "Введите интервал повтора в днях (0 = без повтора):\n"
            "Пример: 7 (раз в неделю)"
        )

    # Шаг 3: ждём repeat_days
    elif stage == "awaiting_repeat_days":
        try:
            repeat_days = int(text)
            if repeat_days < 0:
                await update.message.reply_text("Число должно быть ≥ 0. Попробуйте ещё раз:")
                return
            # Собираем задачу
            new_task = {
                "date": user_state[user_id]["date"],
                "message": user_state[user_id]["message"],
                "repeat_days": repeat_days
            }
            # Сохраняем
            schedule = await load_schedule()
            schedule.append(new_task)
            await save_schedule(schedule)
            # Ответ пользователю
            await update.message.reply_text(
                f"Сообщение добавлено:\n"
                f"Время: {new_task['date'].strftime('%Y-%m-%d %H:%M:%S')}\n"
                f"Текст: {new_task['message']}\n"
                f"Повторять каждые: {new_task['repeat_days']} дней"
            )
            # Завершаем диалог
            del user_state[user_id]
        except ValueError:
            await update.message.reply_text("Введите целое число ≥ 0. Попробуйте ещё раз:")

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Отвечает на /help — выводит справку по командам."""
    help_text = (
        "*Доступные команды:*\n\n"
        
        "/status — проверить, что бот работает.\n\n"

        "/next — показать следующее запланированное сообщение.\n\n"

        "/all — показать все запланированные сообщения (отсортировано по времени).\n\n"


        "/add — добавить новое сообщение.\n"
        "После команды бот попросит ввести:\n"
        "1. Дату и время (формат: ГГГГ-ММ-ДД ЧЧ:ММ:СС)\n"
        "2. Текст сообщения\n"
        "3. Интервал повтора в днях (0 = без повтора)\n\n"

        "*Примеры:*\n"
        "- 2026-01-01 12:00:00\n"
        "- Привет! С Новым годом!\n"
        "- 365\n\n"

        "Бот подтвердит добавление после всех шагов."
    )
    await update.message.reply_text(help_text, parse_mode="Markdown")


def main():
    # Инициализируем бота и приложение
    application = Application.builder().token(BOT_TOKEN).build()

    # Добавляем обработчик команды /status
    application.add_handler(CommandHandler("status", status_command))
    application.add_handler(CommandHandler("next", next_command))  # новая команда
    application.add_handler(CommandHandler("all", all_command))  # новая команда
    application.add_handler(CommandHandler("add", add_command))
    application.add_handler(CommandHandler("help", help_command))  # новая команда


    # Обработчик текстовых сообщений в диалоге /add
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_add_conversation))

    # Настраиваем фоновое задание: запускать check_schedule_job каждые CHECK_INTERVAL секунд
    job_queue: JobQueue = application.job_queue
    job_queue.run_repeating(
        callback=check_schedule_job,
        interval=CHECK_INTERVAL,
        first=10  # первая проверка через 10 сек после запуска
    )

    # Запускаем polling
    logger.info("Бот запущен. Ожидание команд и фоновая проверка расписания...")
    application.run_polling(poll_interval=1.0)


if __name__ == "__main__":
    main()
