sources := asset.c cc.c display.c error.c metrics.c monitor.c panel.c ir.c nam.c nam_json.c render.c sd.c session.c \
           transfer.c patch/graph.c patch/patch.c

SDK_SRC := $(addprefix host/libzoib/,$(sources)) $(LINK_SRC) $(ZPK_SRC)
SDK_HEADERS := host/libzoib/internal.h host/libzoib/display.h host/libzoib/asset.h host/libzoib/ir.h host/libzoib/nam.h host/libzoib/patch/snapshot.h \
               shared/zint.h shared/zmod_variant.h shared/zir.h shared/znam_engine.h shared/znam_model.h \
               shared/zpk/metadata.h shared/zpk/zpk.h \
               $(addprefix shared/wire/,monitor.h powf.h sram.h panel.h patchmid.h sdmidi.h zbytes.h zchunk.h zlink.h)
