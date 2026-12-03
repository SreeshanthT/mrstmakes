"""Re-fit the instant estimate to the current print profiles (production/calibration.py; slicer/README.md)."""
import json

from django.core.management.base import BaseCommand, CommandError

from apps.core.exceptions import DomainError
from apps.production import calibration


class Command(BaseCommand):
    help = ("Slice the calibration panels with the current default print profiles and fit the instant-estimate "
            "settings again. Run it where the slicer is (the slicer worker).")

    def add_arguments(self, parser):
        parser.add_argument("product", choices=calibration.PRODUCTS)
        parser.add_argument("--dry-run", action="store_true", help="Fit and show the result without saving it")

    def handle(self, *args, product, dry_run, **options):
        try:
            report = calibration.calibrate(product, dry_run=dry_run, log=self.stdout.write)
        except DomainError as exc:
            raise CommandError(exc.message) from exc
        self.stdout.write(json.dumps(report["settings"], indent=2))
        self.stdout.write(f"Estimate error on {report['slices']} panels: grams {report['grams_error_pct']}, "
                          f"minutes {report['minutes_error_pct']} (percent, mean and max)")
        if report["failed"]:
            self.stdout.write(self.style.WARNING("Left out: " + "; ".join(report["failed"])))
        self.stdout.write(self.style.SUCCESS("Saved." if report["saved"] else "Dry run: nothing saved."))
