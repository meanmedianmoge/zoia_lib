/* Raw opt[7] values shared by the firmware and host SDK. Keep saved IDs
 * stable and never reuse a retired ID. Each enum suffix names a module
 * directory in uppercase. Add fork modules inside the reserved range. */
#ifndef ZOIB_ZFID_H
#define ZOIB_ZFID_H

#define ZOIB_FID_LOCAL_FIRST 192
#define ZOIB_FID_LOCAL_LAST 223
#define ZOIB_RETIRED_FIDS 0, 1, 6, 7, 8, 13

enum zoib_fid {
    ZOIB_FID_REPITCH = 2,
    ZOIB_FID_TRANSPORT = 3,
    ZOIB_FID_SYNC_LFO = 4,
    ZOIB_FID_CONV = 9,
    ZOIB_FID_NAM = 14,
    ZOIB_FID_IQ = 15,
    ZOIB_FID_SYNCGATE = 16,
    ZOIB_FID_BUFFER = 17,
    ZOIB_FID_HEAD = 18,

    ZOIB_FID_SLOPE = 192,
    ZOIB_FID_PITCHCV = 193,
};

#endif
