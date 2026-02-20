# tg-scheduler-bot

This bot is generated using Alice AI LLM

# Config Example

```
BOT_TOKEN = "<token>"
CHANNEL_ID = "-1235567834353"
SCHEDULE_FILE = "<path-to-file>"
CHECK_INTERVAL = 60
ALLOWED_USER_IDS = [123456789, 123456780]  # Admiin user ID in Telegram
```

# Schedule file format

```
messages:
- date: '2026-02-19 08:51:00'
  message: Hi
  repeat_days: 1
- date: '2026-02-19 09:54:00'
  message: hi 2
  repeat_days: 1
- date: '2026-02-19 10:51:00'
  message: Hi 4
  repeat_days: 1
- date: '2026-02-21 12:24:00'
  message: test2
  repeat_days: 4

```
