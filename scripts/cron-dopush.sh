#!/bin/bash

if [ -f /tmp/ebookconverter.pid ] ; then
    echo "$0: Cannot run, because /tmp/ebookconverter.pid exists"
    /bin/ls -l /tmp/ebookconverter.pid
    exit 1
fi

# echo "cron-dopush: checking for files ..."

cd /export/sunsite/users/gutenbackend/ebc
VENV=.local/share/virtualenvs/ebc-6JkExA0l

# First check whether there are any .trig files in 
#  /public/vhost/g/gutenberg/private/logs/dopush/
LIST=`/bin/ls -1 /public/vhost/g/gutenberg/private/logs/dopush/ | grep .trig | sed 's/\.zip.trig//'`

# No .trig files? Exit:
if [ "${LIST}x" = x ] ; then
#   echo DEBUG: empty list is $LIST .. exiting
    exit 0
fi

# echo DEBUG: non-empty list is $LIST 
# exit 0

# This does the basic identification of files and metadata,
# extracted from the .zip files identified by the .trig files:
${VENV}/pipenv --bare run fileinfo

# We have work to do! 
# echo "do_push: making files ..."


# gbn 2020-04-03: "goback-24" runs the last 24 hours. Instead, we
# will expicitly rebuild every item in the LIST:
# ~/.local/bin/pipenv run ebookconverter -v --range=1- --goback=24 --build=all
for i in ${LIST}; do
    ${VENV}/pipenv run ebookconverter -v --range=${i} --build=all --validate --notify
done

${VENV}/pipenv run run autorebuild
