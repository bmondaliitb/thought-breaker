APP_ID := io.github.bmondaliitb.ThoughtBreaker
PREFIX ?= /usr
DATADIR := $(PREFIX)/share

.PHONY: all install check

all:

install:
	install -Dm0755 thought_breaker.py "$(DESTDIR)$(PREFIX)/bin/thought-breaker"
	install -Dm0644 data/$(APP_ID).desktop \
		"$(DESTDIR)$(DATADIR)/applications/$(APP_ID).desktop"
	install -Dm0644 data/$(APP_ID).metainfo.xml \
		"$(DESTDIR)$(DATADIR)/metainfo/$(APP_ID).metainfo.xml"
	install -Dm0644 data/icons/hicolor/512x512/apps/$(APP_ID).png \
		"$(DESTDIR)$(DATADIR)/icons/hicolor/512x512/apps/$(APP_ID).png"
	install -Dm0644 LICENSE \
		"$(DESTDIR)$(DATADIR)/licenses/thought-breaker/LICENSE"

check:
	desktop-file-validate data/$(APP_ID).desktop
	appstreamcli validate --no-net data/$(APP_ID).metainfo.xml
	python3 -m unittest discover -s tests -v
