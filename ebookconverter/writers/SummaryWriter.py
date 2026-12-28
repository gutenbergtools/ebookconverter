#!/usr/bin/env python
#  -*- mode: python; indent-tabs-mode: nil; -*- coding: utf-8 -*-

# Writes a short summary of a book into the database (attribute 520).
#
# Process per book:
#   1. Book has a Wikipedia-based, staff-edited or untagged summary -> leave it alone.
#   2. Book has no summary at all                  -> look for a Wikipedia article
#      (stored link, else Google search validated by Claude) and use its English intro
#      if that has at least MIN_WIKI_INTRO_WORDS words.
#   3. Otherwise (no summary and no long enough Wikipedia intro, or an existing summary that
#      was made from the book text) -> feed the entire book to a large-context model.
#      Books too long even for that are skipped, leaving whatever summary exists.
# Read the prompts in Prompts.py for a better understanding of step 3.

# One thing to realise is that what we're looking to put on the Gutenberg page is not
# an exhaustive summary of all the content of a book, but rathern an impression of it
# so that users can decide whether try a book or not. Kind of like a trailer to a movie.
# In that sense "summary" is not actually a very accurate term.

# Provenance is encoded by a sentence appended to the stored summary text:
#   LLM_TAG    " (This is an automatically generated summary.)"  composed by AI
#   WIKI_TAG   " (This summary is from Wikipedia.)"              taken from Wikipedia
#   EDITED_TAG " (Summary by Project Gutenberg staff.)"          written by us
# Caveat: WIKI_TAG is recent. Older Wikipedia-based summaries were written by AI from the
# article and carry LLM_TAG. Their sign is a 500-field note starting with WIKI_CAPTION
# ('Wikipedia page about this book: <url>') plus a short text (see MAX_WIKI_BASED_WORDS):
# some books have the note but a long, older summary made from the book text.


import os
import requests
import re

from sqlalchemy import and_
from urllib.parse import unquote

from libgutenberg.DublinCore import check_wikipedia_url
from libgutenberg.GutenbergDatabase import DatabaseError
from libgutenberg.Logger import exception, error, info, warning
from libgutenberg.Models import Attribute, Book
from ebookmaker.writers import TxtWriter
from ebookmaker.parsers.boilerplate import strip_headers_from_txt
from ebookconverter.writers.Prompts import WholeBook, WikipediaValidator

from openai import APIError, OpenAI
import anthropic
import tiktoken

# calls take well under a minute; without a timeout here, a stuck one would wait 10 minutes per try
openai_client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"), max_retries=4, timeout=180)
OPENAI_MODEL = "gpt-6-luna"
# Skip books longer than this (the model's context is ~1M tokens; leave room for prompt and
# output). Very few books are affected; they keep whatever summary they already have.
MAX_INPUT_TOKENS = 800_000
TOKENIZER = tiktoken.get_encoding("o200k_base") # tokenizer of the GPT-5 family

anthropic_client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
ANTHROPIC_MODEL = "claude-sonnet-4-5-20250929"

# the prompt asks for 80-90 words; anything much shorter is a refusal or an error, not a summary,
# and anything much longer has the model's notes mixed in
MIN_SUMMARY_WORDS = 35
MAX_SUMMARY_WORDS = 150
# shorter Wikipedia intros probably say less about the book than a summary made from its text
MIN_WIKI_INTRO_WORDS = 100
# older summaries made from Wikipedia have ~100 words at most (tag included), those made from the book 125+
MAX_WIKI_BASED_WORDS = 120

LLM_TAG = " (This is an automatically generated summary.)"
WIKI_TAG = " (This summary is from Wikipedia.)"
EDITED_TAG = " (Summary by Project Gutenberg staff.)"
WIKI_CAPTION = 'Wikipedia page about this book'

def is_non_text(book):
    """True for audio, images, data etc. that have no text to summarise."""
    return book.categories != []

def is_long_enough_intro(wiki_intro):
    """True if a Wikipedia intro is long enough to serve as the summary."""
    return len(wiki_intro.split()) >= MIN_WIKI_INTRO_WORDS

class Writer (TxtWriter.Writer):
    """ Summary Writer Class. """

    def __init__(self):
        super (Writer, self).__init__ ()
        self.wiki_request_headers = {
            "User-Agent": "Project-Gutenberg-Summarizer/0.0 (https://www.gutenberg.org/)",
        }

    def get_wikis(self, job):
        """Return (lang, page_title) for every Wikipedia link stored in the book's 500 notes."""
        marcnotes = [marc for marc in job.dc.marcs if marc.code == '500']
        wikis = []
        for marc in marcnotes:
            if marc.text.startswith(WIKI_CAPTION):
                wiki_tuple = check_wikipedia_url(marc.text)
                if wiki_tuple:
                    wikis.append(wiki_tuple)
        return wikis

    def build(self, job):
        '''Write summary to database.'''
        id = job.dc.project_gutenberg_id
        if is_non_text(job.dc.book):

            info ("SummaryWriter: Non-Text Job, Skipping Writing for %d" % id)
            return
        self.dc = job.dc

        summary_type, existing_summary_marc = self.get_existing_summary()
        title_and_authors = job.dc.make_pretty_title()
        wikis = self.get_wikis(job)
        has_wiki_note = any(marc.code == '500' and marc.text.startswith(WIKI_CAPTION) for marc in job.dc.marcs)
        if existing_summary_marc:
            # Never touch a Wikipedia-based, staff-edited or untagged summary. The 500-note check
            # matters because older Wikipedia summaries carry LLM_TAG (see header).
            # Check the note itself, not the parsed link (some links are filtered out, e.g. 'sco' wikis).
            word_count = len(existing_summary_marc.text.split())
            is_short = word_count <= MAX_WIKI_BASED_WORDS
            if summary_type in ("WIKI", "EDITED", "UNTAGGED") or (has_wiki_note and is_short):
                kind = "Wikipedia-based" if summary_type == "LLM" else summary_type
                info ("SummaryWriter: kept %s summary (%d words): %d" % (kind, word_count, id))
                return
        # Only books with no summary get the Wikipedia search: for the rest it was
        # already done once, and repeating it costs Serper + Claude calls.
        elif self.summarise_from_wikipedia(id, wikis, title_and_authors):
            return

        # Summarise from the book text: either there is no summary and no long enough
        # Wikipedia intro, or the existing summary was made from the book text and gets redone.
        try:
            # the parser was already run by our TxtWriter base class; reuse its parsed text
            parser = TxtWriter.ParserFactory.ParserFactory.parsers[job.url]
            # drop the Project Gutenberg license header/footer before feeding the model
            book_content, _, _ = strip_headers_from_txt(parser.unicode_content())

        except KeyError as kerr:
            error ("SummaryWriter: Couldn't Access Text: %s" % kerr)
            return
        except UnicodeError as uerr:
            error ("SummaryWriter: Bad Text Content: %s" % uerr)
            return
        if len(TOKENIZER.encode(book_content, disallowed_special=())) > MAX_INPUT_TOKENS:
            info ("SummaryWriter: Book too long for %s, Skipping Writing for %d" % (OPENAI_MODEL, id))
            return
        try:
            # the default 80-char title can end in "…" or fall back to surnames; give the model the full one
            content_summary = self.summarise_book(book_content, job.dc.make_pretty_title(size=200))
        except Exception as unkerr:
            error ("SummaryWriter: AI Request Failed for %d: %s" % (id, unkerr))
            return
        if not MIN_SUMMARY_WORDS <= len(content_summary.split()) <= MAX_SUMMARY_WORDS:
            error ("SummaryWriter: AI Error, Skipping Writing for %d. Summary: %s" % (id, content_summary))
            return

        # updates the existing 520 row in place, or creates one if there is none
        self.insert_into_pg_database(id, content_summary + LLM_TAG, existing_summary_marc, "the book")

    def summarise_from_wikipedia(self, id, wikis, title_and_authors):
        """Store a Wikipedia summary from a stored link or a validated search hit; True if stored."""
        # any failure here (network, Serper, Wikipedia API) falls through to the LLM summary
        try:
            # a Wikipedia link already recorded in the 500 notes needs no validation
            for wiki_lang, page_title in wikis:
                wiki_summary = self.get_wikipedia_article_summary(page_title, wiki_lang)
                if is_long_enough_intro(wiki_summary):
                    self.insert_into_pg_database(id, wiki_summary + WIKI_TAG, None, "Wikipedia")
                    return True
            if wikis: # searching would only find the same article again
                # 0 words means there is no English article
                info ("SummaryWriter: Wikipedia intro too short (%d words): %d" % (len(wiki_summary.split()), id))
                return False

            # otherwise Google for one and let Claude confirm the article is about this book
            urls = self.google_search_with_serper(title_and_authors + " wikipedia")
            for lang, page_title in filter(None, map(check_wikipedia_url, urls)):
                wiki_summary = self.get_wikipedia_article_summary(page_title, lang)
                if wiki_summary and self.validate_with_claude(wiki_summary, title_and_authors):
                    # the link is useful to readers even if the intro doesn't become the summary
                    self.add_wiki_url_to_database(id, page_title, lang)
                    if not is_long_enough_intro(wiki_summary):
                        info ("SummaryWriter: Wikipedia intro too short (%d words): %d" % (len(wiki_summary.split()), id))
                        return False
                    self.insert_into_pg_database(id, wiki_summary + WIKI_TAG, None, "Wikipedia")
                    return True
            info ("SummaryWriter: no matching Wikipedia article: %d" % id)
        except Exception as e:
            error("SummaryWriter: Wikipedia lookup failed for %d, using book text: %s" % (id, e))
        return False

    def get_existing_summary(self):
        """Return (provenance, 520 row) of the stored summary, or (None, None) if there is none."""
        summarymarcs = [marc for marc in self.dc.book.attributes if marc.fk_attriblist == 520]
        for marc in summarymarcs:
            if LLM_TAG in marc.text:
                return ['LLM', marc]
            elif WIKI_TAG in marc.text:
                return ['WIKI', marc]
            elif EDITED_TAG in marc.text:
                return ['EDITED', marc]
        # a summary without any tag has unknown origin: keep it rather than add a second one
        if summarymarcs:
            return ['UNTAGGED', summarymarcs[0]]
        return None, None

    def insert_into_pg_database(self, id, db_summary, existing_summary_marc, source):
        """Replace the text of an existing 520 row, or add a new one. The source is only logged."""
        session = self.dc.get_my_session()
        try:
            if existing_summary_marc:
                existing_summary_marc.text = db_summary
                session.commit()
                info ("SummaryWriter: replaced summary from %s: %d" % (source, id))
                return
            self.dc.book.attributes.append(Attribute(
                fk_attriblist=520, text=db_summary, nonfiling=0))
            session.commit()
            info ("SummaryWriter: created summary from %s: %d" % (source, id))

        except DatabaseError as dberr:
            exception ('SummaryWriter: could not add summary to database: %s' % (dberr))


    def add_wiki_url_to_database(self, id, wiki_title, wiki_lang):
        """Record the Wikipedia link as a 500 note."""
        marctext = f"{WIKI_CAPTION}: https://{wiki_lang}.wikipedia.org/wiki/{wiki_title}"
        try:
            self.dc.book.attributes.append(Attribute(
                fk_attriblist=500, nonfiling=len(WIKI_CAPTION) + 2, text=marctext))
            self.dc.get_my_session().commit()
            info("SummaryWriter: Added Wikipedia URL to database")
        except DatabaseError as dberr:
            exception ('SummaryWriter: Could not add Wikipedia URL to database: %s' % (dberr))



    def get_wikipedia_article_summary(self, wiki_title, lang):
        '''Return the English Wikipedia intro of the article, or '' if there is none.'''
        wiki_summary_api_url = f"https://{lang}.wikipedia.org/w/api.php"
        params = {
            "format": "json",
            "action": "query",
            "indexpageids": True,
            "redirects": True,
            "prop": "extracts|langlinks",
            "lllang": "en",
            "exintro": True,
            "explaintext": True,
            "titles": unquote(wiki_title), # links store accents as %C3%A9 etc.
        }

        response = requests.get(wiki_summary_api_url, headers=self.wiki_request_headers, params=params, timeout=30)
        try:
            response.raise_for_status()
        except requests.HTTPError as httperr:
            error("Could not reach MediaWiki API: %s" % httperr)
            return ""

        summary_res = response.json()
        page_id = summary_res["query"]["pageids"][0]

        page = summary_res["query"]["pages"][page_id]

        # otherwise e.g. a French book would get a French summary: use the English version, if any
        if lang != "en":
            langlinks = page.get("langlinks")
            return self.get_wikipedia_article_summary(langlinks[0]["*"], "en") if langlinks else ""

        return page.get("extract") or ""

    def google_search_with_serper(self, query):
        """Searches Google via Serper API and returns list of URLs."""
        headers = {
            'X-API-KEY': os.getenv("SERPER_API_KEY"),
            'Content-Type': 'application/json'
        }
        # serper is 3rd party google search API (paid for ~50k searches)
        # if broken, add more uses or replace with official google search API
        response = requests.post(
            "https://google.serper.dev/search",
            headers=headers,
            json={"q": query, "num": 20},
            timeout=30
        )
        results = []
        box = response.json().get("answerBox") # sometimes relevant wiki article is in answer box instead of search results
        if box:
            results.append(box["link"])
        results.extend([result["link"] for result in response.json()["organic"]])
        return results

    def validate_with_claude(self, wiki_summary, title_and_authors):
        """Validate if Wikipedia summary (intro + explain) matches the book using Claude."""
        wiki_validator = WikipediaValidator(wiki_summary, title_and_authors)
        try:
            response = anthropic_client.messages.create(
                model=ANTHROPIC_MODEL,
                max_tokens=4000, # includes the model's thinking
                system=wiki_validator.system_prompt["content"],
                messages=[wiki_validator.main_prompt]
            )

            # newer models put a thinking block before the text
            answer = "".join(block.text for block in response.content if block.type == "text")
            verdict_match = re.search(r'VERDICT:\W*(YES|NO)\b', answer, re.IGNORECASE)
            if not verdict_match:
                warning("SummaryWriter: No verdict from %s (stop reason: %s)" % (ANTHROPIC_MODEL, response.stop_reason))
                return False
            return verdict_match.group(1).upper() == "YES"
        except Exception as e:
            error('SummaryWriter: ' + str(e))
            return False

    def get_pubinfo(self):
        """Catalog publication info (MARC 260, never PG's release date), or '' if missing or malformed."""
        try:
            return str(self.dc.pubinfo).strip()
        except Exception as e:
            warning("SummaryWriter: Ignoring malformed publication info: %s" % e)
            return ""

    def summarise_book(self, book_content, title_and_author):
        """Generate a summary of the entire book using the WholeBook prompt."""
        pubinfo = self.get_pubinfo()
        pubinfo_line = ". Publication info: %s" % pubinfo if pubinfo else ""
        # one user message: instructions, then the whole book, then a closing reminder
        user_message = "%s\n\n%s\n\n%s" % (
            WholeBook.user.format(title_and_author=title_and_author, pubinfo_line=pubinfo_line),
            book_content, WholeBook.after)
        # the prompt's "first recall the book" step relies on reasoning; with none, the notes would end up in the summary
        # flex is half price, but can be full and is being phased out by OpenAI
        for tier in ("flex", "default"):
            try:
                response = openai_client.responses.create(
                    model=OPENAI_MODEL, instructions=WholeBook.system, input=user_message,
                    reasoning={"effort": "medium"}, service_tier=tier)
                break
            except APIError as err:
                if tier == "default":
                    raise
                warning ("SummaryWriter: flex tier failed, using the normal price: %s" % err)
        if response.usage:
            info ("SummaryWriter: %s (%s tier) used %s tokens in, %s out" % (
                OPENAI_MODEL, response.service_tier, response.usage.input_tokens, response.usage.output_tokens))
        return response.output_text.strip()
