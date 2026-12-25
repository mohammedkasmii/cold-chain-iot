"""Run the Telegram bot: python manage.py telegram_bot (in its own terminal, next to runserver)."""

import logging

import telebot
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from DHT import telegram_commands as commands
from DHT.chart_image import render_chart_png
from DHT.redaction import RedactingFormatter

logger = logging.getLogger("DHT.telegram")

MENU = [
    ("temp", "Mesure actuelle et tendance"),
    ("graphe", "Courbe : /graphe 1h, 24h ou 7d"),
    ("seuil", "Seuil de notification : /seuil 28"),
    ("silence", "Pause des alertes : /silence 30m, off"),
    ("lots", "État des lots suivis"),
    ("aide", "Liste des commandes"),
]


class Command(BaseCommand):
    help = "Run the Telegram bot (/temp, /graphe, /seuil, /silence, /lots)."

    def handle(self, *args, **options):
        if not settings.TELEGRAM_TOKEN or not settings.TELEGRAM_CHAT_ID:
            raise CommandError("TELEGRAM_TOKEN and TELEGRAM_CHAT_ID must be set in server/.env")

        for log_handler in telebot.logger.handlers:  # the library writes its own errors, addresses included
            log_handler.setFormatter(RedactingFormatter())
        bot = telebot.TeleBot(settings.TELEGRAM_TOKEN)
        allowed_chat = str(settings.TELEGRAM_CHAT_ID)

        def argument(message):
            parts = message.text.split(maxsplit=1)
            return parts[1] if len(parts) > 1 else ""

        def authorized(message):
            # Only the configured chat may read data or change settings.
            return str(message.chat.id) == allowed_chat

        def handler(*names):
            def register(func):
                def wrapped(message):
                    close_old_connections()  # long-running process: never reuse a dead DB connection
                    try:
                        func(message)
                    except Exception:
                        logger.exception("Telegram command failed")
                        bot.reply_to(message, "Erreur pendant la commande. Consultez la console du bot.")
                bot.message_handler(commands=list(names), func=authorized)(wrapped)
                return func
            return register

        @handler("start", "aide", "help")
        def on_help(message):
            bot.reply_to(message, commands.HELP)

        @handler("temp")
        def on_temp(message):
            bot.reply_to(message, commands.cmd_temp())

        @handler("seuil")
        def on_seuil(message):
            bot.reply_to(message, commands.cmd_seuil(argument(message)))

        @handler("silence")
        def on_silence(message):
            bot.reply_to(message, commands.cmd_silence(argument(message)))

        @handler("lots")
        def on_lots(message):
            bot.reply_to(message, commands.cmd_lots(settings.PUBLIC_BASE_URL), disable_web_page_preview=True)

        @handler("graphe", "graph")
        def on_graph(message):
            period = commands.parse_period(argument(message))
            if period is None:
                bot.reply_to(message, "Période inconnue. Exemples : /graphe 1h, /graphe 24h, /graphe 7d")
                return
            bot.send_chat_action(message.chat.id, "upload_photo")
            png = render_chart_png(period)
            if png is None:
                bot.reply_to(message, "Aucune mesure sur cette période.")
                return
            bot.send_photo(message.chat.id, png, reply_to_message_id=message.message_id)

        @bot.message_handler(func=lambda message: not authorized(message))
        def on_stranger(message):
            logger.warning("Ignored message from unauthorized chat %s", message.chat.id)
            bot.reply_to(message, "Accès refusé : ce bot est privé.")

        try:
            bot.set_my_commands([telebot.types.BotCommand(name, text) for name, text in MENU])
        except Exception as error:  # its message holds the token
            raise CommandError(f"Telegram injoignable ou jeton refusé ({type(error).__name__}).") from None
        self.stdout.write(self.style.SUCCESS("Bot Telegram démarré. Ctrl+C pour arrêter."))
        bot.infinity_polling(skip_pending=True, timeout=20)
