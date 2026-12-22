import signal

from django.core.management.base import BaseCommand

from events.consumer import run_forever


class Command(BaseCommand):
    help = "Consume sensor events from RabbitMQ and store them in the database (runs until stopped)"

    def handle(self, *args, **options):
        def stop(signum, frame):
            raise KeyboardInterrupt  # docker stop sends SIGTERM: leave the loop cleanly

        signal.signal(signal.SIGTERM, stop)
        try:
            run_forever()
        except KeyboardInterrupt:
            self.stdout.write("consumer stopped")
