#!/public/vhost/g/gutenberg/local/bin/python3.9
#  -*- mode: python; indent-tabs-mode: nil; -*- coding: UTF8 -*-

from datetime import datetime
import subprocess

start = datetime(2026, 12, 8, 22)
test = datetime.now()
elapsed = test - start
pgstart = 79995
todo = pgstart + elapsed.days * 12 + elapsed.seconds // 7200
subprocess.call(["ebookconverter", "-v", "-v", "--build=bluesky", "--build=facebook", "--build=mastodon", "--range=%s" % todo]) 