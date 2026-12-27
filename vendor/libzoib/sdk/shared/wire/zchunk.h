/* Common chunk and fragment payload sizes for MONITOR, SDMIDI v2 and PATCHMID v3.
 * Each service owns its chunk buffers in package storage; these constants
 * do not allocate shared scratch or size the whole-file INSTALL staging. */
#ifndef ZCHUNK_H
#define ZCHUNK_H
#define ZTRANSFER_CHUNK 8192u
#define ZTRANSFER_FRAGMENT 80u
#endif
