#!/usr/bin/env python3

from libgutenberg import DublinCoreMapping
from libgutenberg.DublinCore import (
    WIKIMATCH, WIKIPEDIA_URL_PREFIX, check_wikipedia_url, wikipedia_url,
)
from libgutenberg.Models import Attribute


def urls_in(text):
    urls = []
    for match in WIKIMATCH.finditer(text or ''):
        checked = check_wikipedia_url(match.group(0))
        if checked:
            urls.append(wikipedia_url(*checked))
    return urls


def is_bad(text):
    urls = urls_in(text)
    if not urls:
        return False
    if len(urls) > 1:
        return True
    return text != f'{WIKIPEDIA_URL_PREFIX}{urls[0]}'


def report(session, label):
    bad_format = 0
    multi_url = 0
    for att in session.query(Attribute).filter_by(fk_attriblist=500):
        urls = urls_in(att.text)
        if not urls:
            continue
        if len(urls) > 1:
            multi_url += 1
        elif att.text != f'{WIKIPEDIA_URL_PREFIX}{urls[0]}':
            bad_format += 1
    print(f'{label}: {bad_format} bad format, {multi_url} multi-url')


def main():
    session = DublinCoreMapping.DublinCoreObject().get_my_session()

    book_ids = sorted({
        att.fk_books
        for att in session.query(Attribute).filter_by(fk_attriblist=500)
        if is_bad(att.text)
    })
    print(f'{len(book_ids)} books need cleanup')
    report(session, 'before')

    for book_id in book_ids:
        dc = DublinCoreMapping.DublinCoreObject()
        dc.load_from_database(book_id, load_files=False)
        if not dc.book:
            continue
        session = dc.get_my_session()

        urls = set()
        for att in list(dc.book.attributes):
            if att.fk_attriblist != 500:
                continue
            found = urls_in(att.text)
            if not found:
                continue
            urls.update(found)
            session.delete(att)

        if not urls:
            continue

        try:
            session.flush()
            for url in urls:
                dc.book.attributes.append(
                    Attribute(fk_attriblist=500, text=f'{WIKIPEDIA_URL_PREFIX}{url}')
                )
            session.commit()
        except Exception as e:
            print('fail', book_id, e)
            session.rollback()

    report(session, 'after')


if __name__ == '__main__':
    main()