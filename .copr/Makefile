# SPDX-License-Identifier: GPL-3.0-or-later
# COPR's "make srpm" method runs this in a checkout:
#   make -f .copr/Makefile srpm outdir=DIR
# It works the same by hand. Only committed files end up in the package.
spec := packaging/ringconvert.spec
outdir ?= dist
version := $(shell sed -n 's/^Version: *//p' $(spec))

.PHONY: srpm
srpm:
	command -v git >/dev/null || dnf install -y git-core
	command -v rpmbuild >/dev/null || dnf install -y rpm-build
	mkdir -p $(outdir)
	git -c safe.directory='*' archive --prefix=RingConvert-$(version)/ \
	    -o $(outdir)/ringconvert-$(version).tar.gz HEAD
	rpmbuild -bs --define "_sourcedir $(abspath $(outdir))" --define "_srcrpmdir $(abspath $(outdir))" $(spec)
