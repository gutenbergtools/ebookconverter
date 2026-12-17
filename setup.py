#
# ebookconverter distribution
#

from setuptools import setup

VERSION = '0.11.6'

setup (
    name = 'ebookconverter',
    version = VERSION,

    packages = [
        'ebookconverter',
        'ebookconverter.writers',
        'ebookconverter.utils'
    ],

    scripts = [
        'scripts/autodelete',
        'scripts/autorebuild',
        'scripts/cron-csv-catalog',
        'scripts/cron-dopush-social.sh',
        'scripts/cron-dopush.sh',
        'scripts/cron-latesttitles.sh',
        'scripts/cron-rdf-catalog',
        'scripts/cron-rebuild-files.sh',
        'scripts/cron-reindex.sh',
        'scripts/ebookconverter',
        'scripts/fileinfo',
        'scripts/make_csv',
        'scripts/pgmarc',
        'scripts/reload_workflow',
        'scripts/txt-tarball'
    ],

    install_requires = [
        'ebookmaker>=0.14.7',
        'setproctitle==1.1.10',
        'requests_oauthlib>=1.2.0',
        'rdflib>=4.2.2',
        'qrcode>=6.1',
        'libgutenberg[postgres]>=0.11.3',
        'pymarc>=5.2.3',
        'tiktoken>= 0.12.0',
        'openai>=2.9.0',
        'anthropic',
        'textstat>=0.7,<0.8',
        'rdflib>=7.6.0',
        'qrcode>=8.2',
        'sqlalchemy<2.1',
    ],
    
    package_data = {
    },

    data_files = [
        ('', ['CHANGES', 'README.md']),
    ],

    # metadata for upload to PyPI

    author = "Eric Hellman",
    author_email = "eric@hellman.org",
    description = "The Project Gutenberg tool to orchestrate ebook generation.",
    long_description = open ('README.md').read(),
    license = "GPL v3",
    url = "https://github.com/gutenbergtools/ebookconverter/",

    classifiers = [
        "License :: OSI Approved :: GNU General Public License (GPL)",
        "Environment :: Console",
        "Operating System :: OS Independent",
        "Intended Audience :: Other Audience",
        "Development Status :: 4 - Beta",
        "Programming Language :: Python",
        "Programming Language :: Python :: 3.9",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
    ],

    platforms = 'OS-independent'
)
