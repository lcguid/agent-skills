#!/usr/bin/env bash
# scratch probe for #66 only
cd "$(dirname "$0")/review_room"
python3 -I -m unittest -v test_page.ReviewPage.test_probe_a test_page.ReviewPage.test_probe_b test_page.ReviewPage.test_probe_c test_page.ReviewPage.test_probe_d 2>&1
exit 1
