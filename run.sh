#!/bin/sh
# nekozame-start, from cron every minute: keep the settings service running, keep data/
# and the program itself up to date, then check everything and write the page.
# Copyright (C) 2026 purplekairi1312  SPDX-License-Identifier: GPL-3.0-or-later
PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
export PATH
here=$(cd "$(dirname "$0")" && pwd) || exit 1
cd "$here" || exit 1

case $(date +%M) in
00|15|30|45)
	# data/ kept in git: bring in what was changed elsewhere and send on what was saved on the page.
	# Never throws a change away: the page's own goes on top of what came in, and when the two
	# can't be joined the page's own copy stays as it is.
	if [ -d data/.git ] && git -C data remote get-url origin >/dev/null 2>&1; then
		git -C data pull -q --rebase origin main 2>/dev/null || git -C data rebase --abort 2>/dev/null
		[ -n "$(git -C data rev-list origin/main..HEAD 2>/dev/null)" ] && git -C data push -q origin HEAD:main 2>/dev/null
	fi ;;
esac

# The program updates itself once a day, at a minute that differs from one install to the next.
# Only forward, only when nothing here was changed by hand, and a version that doesn't even
# start is put back at once. An empty file data/no-update switches this off.
if [ -d .git ] && [ ! -e data/no-update ] && [ "$(date +%H%M)" = "$(printf '04%02d' $(( $(hostname | cksum | cut -d' ' -f1) % 60 )))" ]; then
	was=$(git rev-parse HEAD 2>/dev/null)
	if [ -n "$was" ] && [ -z "$(git status --porcelain --untracked-files=no 2>/dev/null)" ] && git pull -q --ff-only 2>/dev/null; then
		now=$(git rev-parse HEAD 2>/dev/null)
		if [ "$now" != "$was" ] && ! python3 -c 'import py_compile, sys; [py_compile.compile(f, doraise=True) for f in ("collect.py", "serve.py")]' 2>/dev/null; then
			git reset -q --hard "$was"
		fi
	fi
fi

# the settings service: a second copy ends at once when one already runs
nohup python3 "$here/serve.py" >/dev/null 2>&1 &

exec python3 "$here/collect.py"
