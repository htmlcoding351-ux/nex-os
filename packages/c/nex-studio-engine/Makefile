# libobs comes from the Debian build folder of scripts/setup-build-env.sh, so that it is the version of the ISO.
CC       ?= gcc
SYSROOT  ?= ../../../build/chroot-trixie
CFLAGS   ?= -O2 -g0
HARDEN    = -std=gnu17 -Wall -Wextra -Wformat=2 -Wshadow -Werror -fstack-protector-strong -fstack-clash-protection -fcf-protection -fPIE
LDHARDEN  = -s -pie -Wl,-z,relro,-z,now,-z,noexecstack

nex-studio-engine: nex-studio-engine.c window.c window.h
	$(CC) --sysroot=$(SYSROOT) $(CFLAGS) $(HARDEN) -D_FORTIFY_SOURCE=3 -isystem $(SYSROOT)/usr/include/obs $(filter %.c,$^) -o $@ $(LDHARDEN) -lobs -lX11 -lxcb -lxcb-composite -lxcb-shm

clean:
	rm -f nex-studio-engine
.PHONY: clean
