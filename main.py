#!/usr/bin/env python3
import argparse
import subprocess
import collections
import traceback

from remarkable import Remarkable, RemarkableAuthError, REGISTER_URL

from sources.wapo import WapoSource
from sources.nyt import NytSource

from datetime import datetime

sources = {
    "wapo": WapoSource,
    "nyt": NytSource
}


class SourcesAllFailedError(Exception):
    """Every source we tried to fetch raised, so the run produced nothing."""

def parse_args():
    a = argparse.ArgumentParser(description="Writes daily newspaper PDFs to reMarkable cloud")
    a.add_argument('--sources', nargs='+', choices=list(sources.keys()), help='Sources to utilize')
    a.add_argument('--max-days', type=int, default=7, help='Maximum number of days for each source to keep')
    a.add_argument('--folder', default='Newspapers', help='Folder title to write to')
    a.add_argument('--only-front', action="store_true", help='Only fetch front page')
    a.add_argument('--dry-run', action="store_true", help='Dry run only, do not upload')
    a.add_argument('--skip-fetch', action="store_true", help='Skip fetching as dry run')
    a.add_argument('--date', default=None, help='override the current day used to fetch newspapers, in YYYYMMDD format')
    a.add_argument('--register-device-token',
                   help='For initial authentication: the 8-letter code from %s' % REGISTER_URL)
    a.add_argument('--relogin-command', help='Command to run when relogin is required to remarkable (e.g. send a notification)', default=None)
    return a.parse_args()


def relogin(args):
    if args.relogin_command:
        subprocess.run(['/bin/bash', '-c', args.relogin_command])


def main(args):
    try:
        rm = Remarkable()
        rm.auth_if_needed(args.register_device_token)
        # auth_if_needed only checks that a token exists; confirm it still works
        # so a revoked token notifies now rather than failing mid-upload.
        rm.verify_auth()
    except RemarkableAuthError as e:
        print("Authentication failed:", e)
        relogin(args)
        raise
    except SystemExit:
        relogin(args)
        raise
    except Exception:
        relogin(args)
        raise

    day = datetime.now()
    date = '{}{}{}'.format(day.year, '%02d'%day.month, '%02d'%day.day)
    if args.date:
        date = args.date

    source_prefixes = []
    for name in args.sources:
        src = sources[name](date, args.only_front)
        source_prefixes.append(src.name_prefix)

    try:
        entries = rm.documents(args.folder)
    except FileNotFoundError:
        print("Creating folder", args.folder)
        rm.mkdir(args.folder)
        entries = []

    files = [e['visibleName'] for e in entries]
    print("Files on reMarkable in %s: %s" % (args.folder, files))

    # visibleName -> id, so deletes can be addressed unambiguously by id
    ids_for_name = {e['visibleName']: e['id'] for e in entries}

    dates_for = collections.defaultdict(set)
    for f in files:
        for pfx in source_prefixes:
            if f.startswith(pfx):
                sfx = f[len(pfx)+1:]
                dates_for[pfx].add(sfx)

    pdfs = {}
    attempted = []
    failed = {}
    for name in args.sources:
        print(f'sources[{name=}]({date=}, {args.only_front=})')
        src = sources[name](date, args.only_front)
        if src.name_prefix in dates_for:
            if date in dates_for[src.name_prefix]:
                print("Skipping because already present on reMarkable for {}: {}".format(date, src.name_prefix))
                continue
        if not args.skip_fetch:
            print(f'get_pdf(sources[{name=}]({date=}, {args.only_front=}))')
            attempted.append(name)
            # One broken source must not cost us the others: a publisher can
            # pull a feed or change a format at any time, and that used to
            # abort the whole run -- including the retention pass below --
            # before a healthy source was even tried.
            try:
                pdf = src.get_pdf()
            except Exception as e:
                failed[name] = e
                print("Source {} failed: {}: {}".format(name, type(e).__name__, e))
                traceback.print_exc()
                continue
            if pdf:
                pdfs[src.name_prefix] = pdf

    # Only a total washout is a run failure -- reported at the end of main() so
    # that whatever did succeed still uploads and retention still runs.
    all_failed = bool(attempted) and len(failed) == len(attempted)
    if failed and not all_failed:
        print("Continuing without {} of {} source(s): {}".format(
            len(failed), len(attempted), ', '.join(sorted(failed))))

    for key, val in pdfs.items():
        if args.dry_run:
            print("Would write to reMarkable", key, val)
            continue

        print("Writing to reMarkable", key, val)

        rm.put(val, args.folder)

    if args.max_days > -1:
        date_to_files = collections.defaultdict(set)
        for pfx, sfxs in dates_for.items():
            for sfx in sfxs:
                date_to_files[sfx].add(pfx)
        
        max_count_for_paper = max([len(i) for i in dates_for.values()])
        if max_count_for_paper > args.max_days:
            print(f'{max_count_for_paper=}')

            all_dates = list(sorted(date_to_files.keys()))
            dates_to_delete = all_dates[:len(all_dates)-args.max_days]
            items_to_delete = []
            for sfx in dates_to_delete:
                for pfx in date_to_files[sfx]:
                    items_to_delete.append(pfx+" "+sfx)

            would = 'would delete' if args.dry_run else 'deleting'
            print("Since there are {} dates and max_days={}, {} {} dates: {}".format(max_count_for_paper, args.max_days, would, len(items_to_delete), dates_to_delete))
            print("Deleting items: {}".format(items_to_delete))

            if not args.dry_run:
                for item in items_to_delete:
                    # Delete by id, taken from the listing of args.folder above:
                    # this can only ever remove something we just enumerated in
                    # the target folder, and is immune to duplicate names.
                    item_id = ids_for_name.get(item)
                    if not item_id:
                        print("Skipping delete, not in listing: {}".format(item))
                        continue
                    rm.rm('id:' + item_id)
                    print("Deleted: {}".format(item))

    if all_failed:
        raise SourcesAllFailedError(
            "all {} attempted source(s) failed: {}".format(
                len(attempted),
                ', '.join('{}: {}'.format(n, failed[n]) for n in sorted(failed))))






if __name__ == '__main__':
    args = parse_args()
    main(args)