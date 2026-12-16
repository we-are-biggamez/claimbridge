"""
`python manage.py remove_demo` deletes the demonstration data before going live.

Without --yes it only shows what would be deleted. Demo data is everything owned
by an account on the reserved ".example" email domain (see core/demo.py);
real businesses, their sales and their customers are never touched.
"""

from django.core.management.base import BaseCommand, CommandError

from core.demo import demo_summary, remove_demo_data


class Command(BaseCommand):
    help = "Delete all demo businesses, users, sales and claims (accounts on the .example domain)."

    def add_arguments(self, parser):
        parser.add_argument("--yes", action="store_true", help="Really delete. Without it, only a summary is shown.")

    def handle(self, *args, **options):
        summary = demo_summary()
        if not summary["users"]:
            self.stdout.write(self.style.SUCCESS("No demo data found. Nothing to remove."))
            return
        self.stdout.write(
            f"Demo data found: {summary['businesses']} businesses, {summary['users']} users, "
            f"{summary['sales']} sales, {summary['claims']} claims."
        )
        if not options["yes"]:
            self.stdout.write(self.style.WARNING("Nothing deleted. Run again with --yes to delete it permanently."))
            return
        try:
            remove_demo_data()
        except ValueError as exc:
            raise CommandError(str(exc))
        self.stdout.write(self.style.SUCCESS("Demo data removed. Real businesses were not touched."))
