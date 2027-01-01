# Standalone source SDK. The archive retains the project's source manifests.
include shared/Makefile
include host/libzoib/Makefile

CFLAGS ?= -O2 -Wall -Wextra -Werror
.DELETE_ON_ERROR:

lib/libzoib.so: $(SDK_SRC) $(SDK_HEADERS) include/zoib.h include/zoib_result.h include/zfid.h $(MAKEFILE_LIST)
	mkdir -p $(@D)
	$(CC) $(CPPFLAGS) $(CFLAGS) -std=c11 -Iinclude -Ihost/libzoib -Ishared \
	    -fvisibility=hidden -ffunction-sections -fPIC -shared -Wl,-z,defs,--gc-sections \
	    $(SDK_SRC) $(LDFLAGS) -lz -lm -o $@

.PHONY: clean
clean:
	rm -f lib/libzoib.so
