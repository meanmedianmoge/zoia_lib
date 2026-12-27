sources := cc.c display.c error.c monitor.c panel.c render.c sd.c session.c transfer.c \
           patch/graph.c patch/patch.c

SDK_SRC := $(addprefix host/libzoib/,$(sources)) $(LINK_SRC) $(ZPK_SRC)
SDK_HEADERS := host/libzoib/internal.h host/libzoib/display.h host/libzoib/patch/snapshot.h \
               shared/zint.h shared/zmod_variant.h shared/zpk/metadata.h shared/zpk/zpk.h \
               $(addprefix shared/wire/,monitor.h panel.h patchmid.h sdmidi.h zbytes.h zchunk.h zlink.h)
