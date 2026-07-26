import collections
import io
import os
import tempfile
import zipfile
from datetime import datetime

import pypdf

from . import make_client

requests = make_client()

HEADERS = {"User-Agent": 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36'}

# The tablet edition moved hosts. The legacy wp-stat feed still serves back
# issues but stopped publishing new ones sometime between 2026-06-01 and
# 2026-07-01 (requests after that return an S3 NoSuchKey). The rainbowdatanet
# feed that replaced it only reaches back to 2026-02-01; earlier dates 403.
# So each feed is authoritative for its own era and we switch on the date.
NEW_FORMAT_START_DATE = '20260201'

LEGACY_BASE = 'https://www.washingtonpost.com/wp-stat/tablet/v1.1/{date}'
IPAD_BASE = 'https://rainbowdatanet-a.wpdigital.net/native/ipad-retina/{date}'

# A single page of an issue, normalized across both feed formats. section is
# None on the legacy feed, which addresses every page PDF individually.
Page = collections.namedtuple('Page', 'date section page_name hires_pdf thumb_300')


class WapoSource:
    def __init__(self, date, only_front):
        self.date = date
        self.only_front = only_front

    name_prefix = "Washington Post"

    @property
    def uses_section_zips(self):
        """True when this date comes from the rainbowdatanet feed.

        String comparison is safe here because both sides are zero-padded
        YYYYMMDD, which sorts lexicographically the same as chronologically.
        """
        return self.date >= NEW_FORMAT_START_DATE

    def get_json(self, date):
        if self.uses_section_zips:
            url = IPAD_BASE.format(date=date) + "/tablet.json"
        else:
            url = LEGACY_BASE.format(date=date) + "/tablet_{date}.json".format(date=date)

        r = requests.get(url, headers=HEADERS)
        # A missing issue answers with an S3 error document, and primp's
        # response is truthy even on a 4xx, so check the status explicitly --
        # otherwise .json() parses XML and raises.
        if r.status_code // 100 != 2:
            print("wapo: no issue for {} ({} from {})".format(date, r.status_code, url))
            return None
        return r.json()

    def parse_json(self, jsond, only_front=False):
        if self.uses_section_zips:
            pages = self._parse_ipad_json(jsond)
        else:
            pages = self._parse_legacy_json(jsond)

        if only_front:
            pages = [p for p in pages if p.page_name == 'A01']
        return pages

    def _parse_legacy_json(self, jsond):
        date = str(jsond["sections"]["pubdate"])
        pages = []
        for section in jsond["sections"]["section"]:
            for page in section["pages"]["page"]:
                pages.append(Page(date, None, page["page_name"],
                                  page["hires_pdf"], page["thumb_300"]))
        return pages

    def _parse_ipad_json(self, jsond):
        """Parse the rainbowdatanet shape.

        It nests one level less than the legacy feed -- issue.sections is a
        list of sections and section.pages a list of pages, where the legacy
        feed wrapped each in a singleton dict -- and adds section_letter, which
        names the per-section zip the page PDFs live in.
        """
        issue = jsond["issue"]
        date = str(issue["pubdate"])
        pages = []
        for section in issue["sections"]:
            letter = section["section_letter"]
            for page in section["pages"]:
                pages.append(Page(date, letter, page["page_name"],
                                  page["hires_pdf"], page["thumb_300"]))
        return pages

    def get_pdf_url(self, page):
        return LEGACY_BASE.format(date=page.date) + "/" + page.hires_pdf

    def get_section_zip_url(self, date, section):
        return IPAD_BASE.format(date=date) + "/{}.zip".format(section)

    def _fetch_legacy(self, pages):
        """Fetch each page PDF by its own URL."""
        out = []
        for page in pages:
            url = self.get_pdf_url(page)
            print("wapo: fetching", url)
            r = requests.get(url, headers=HEADERS)
            if r.status_code // 100 != 2:
                print("Error", r.status_code, url)
                return None
            out.append((page.hires_pdf, r.content))
        return out

    def _fetch_section_zips(self, pages):
        """Fetch one zip per section and read the page PDFs out of it.

        The individual PDFs are not served on this host -- requesting one
        directly answers 403 AccessDenied -- so the zip is the only way to get
        them. One request per section rather than per page, which also means
        --only-front costs a single section download instead of all of them.
        """
        by_section = collections.OrderedDict()
        for page in pages:
            by_section.setdefault(page.section, []).append(page)

        out = []
        for section, section_pages in by_section.items():
            url = self.get_section_zip_url(section_pages[0].date, section)
            print("wapo: fetching", url)
            r = requests.get(url, headers=HEADERS)
            if r.status_code // 100 != 2:
                print("Error", r.status_code, url)
                return None

            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                members = set(z.namelist())
                for page in section_pages:
                    if page.hires_pdf not in members:
                        # Skip rather than abandon the issue: one page missing
                        # from a zip still leaves a readable paper.
                        print("wapo: {} not in {}.zip, skipping page {}".format(
                            page.hires_pdf, section, page.page_name))
                        continue
                    out.append((page.hires_pdf, z.read(page.hires_pdf)))
        return out

    def get_pdf(self):
        date = self.date
        jsond = self.get_json(date)
        if not jsond:
            return None

        pages = self.parse_json(jsond, only_front=self.only_front)
        print("wapo: got JSON", pages)
        if not pages:
            print("wapo: no pages for", date)
            return None

        if self.uses_section_zips:
            fetched = self._fetch_section_zips(pages)
        else:
            fetched = self._fetch_legacy(pages)

        if not fetched:
            return None

        writer = pypdf.PdfWriter()
        for name, content in fetched:
            with io.BytesIO(content) as buf:
                writer.append_pages_from_reader(pypdf.PdfReader(buf))

        path = os.path.join(tempfile.gettempdir(),
                            "{} {}.pdf".format(self.name_prefix, date))
        with open(path, "wb") as output_file:
            writer.write(output_file)

        return path


if __name__ == "__main__":
    import argparse
    a = argparse.ArgumentParser(description="Download Washington Post pdf")
    a.add_argument('--date', default=datetime.now().strftime("%Y%m%d"), help='override the current day used to fetch newspapers, in YYYYMMDD format')
    a.add_argument('--only-front', action="store_true", help='Only fetch front page')
    args = a.parse_args()

    source = WapoSource(args.date, args.only_front)
    print(source.get_pdf())
