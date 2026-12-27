#!/usr/bin/env bash
# scratch probe for #66 only
cd "$(dirname "$0")/review_room"
python3 -I -m unittest discover -v -s . -p test_page.py -k test_probe 2>&1
exit 1
