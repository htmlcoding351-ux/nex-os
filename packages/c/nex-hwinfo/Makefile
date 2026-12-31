CC      ?= gcc
VERSION ?= 0.13.0
CFLAGS  ?= -O2 -g0
HARDEN   = -std=gnu17 -Wall -Wextra -Wpedantic -Wformat=2 -Wconversion -Wshadow -Werror \
           -fstack-protector-strong -fstack-clash-protection -fcf-protection -fPIE
LDHARDEN = -s -pie -Wl,-z,relro,-z,now,-z,noexecstack

nex-hwinfo: nex-hwinfo.c
	$(CC) $(CFLAGS) $(HARDEN) -D_FORTIFY_SOURCE=3 -DNEX_VERSION='"$(VERSION)"' $< -o $@ $(LDHARDEN)

check: nex-hwinfo
	$(CC) -O1 -g $(HARDEN) -fsanitize=address,undefined -fno-sanitize-recover=all $(CFLAGS_TEST) nex-hwinfo.c -o nex-hwinfo-asan
	./nex-hwinfo-asan > /dev/null
	./nex-hwinfo-asan --json | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["cpu"][0]["threads"]; assert len(d)==11, len(d)'
	./nex-hwinfo --bad 2>/dev/null; test $$? -eq 2
	./nex-hwinfo > /dev/full 2>/dev/null; test $$? -eq 1
	@echo "nex-hwinfo: all checks passed"

clean:
	rm -f nex-hwinfo nex-hwinfo-asan
.PHONY: check clean
