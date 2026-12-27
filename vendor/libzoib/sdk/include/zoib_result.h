#ifndef ZOIB_RESULT_H
#define ZOIB_RESULT_H

/* Stable ZoiB result codes, independent of platform errno values. */
typedef enum zoib_result {
    ZOIB_OK         = 0,
    ZOIB_EINVAL     = 1,
    ZOIB_ENOMEM     = 2,
    ZOIB_EIO        = 3,
    ZOIB_ETIMEDOUT  = 4,
    ZOIB_EBUSY      = 5,
    ZOIB_ENOENT     = 6,
    ZOIB_ENOTSUP    = 7,
    ZOIB_ESTALE     = 8,
    ZOIB_EBADMSG    = 9,
    ZOIB_EMISSING   = 10, /* Missing interface */
    ZOIB_EABI       = 11, /* Incompatible interface */
    ZOIB_EPROVIDER  = 12, /* Competing provider */
    ZOIB_EINTEGRITY = 13,
    ZOIB_EGUARD     = 14, /* Live hook guard refused */
    ZOIB_EREBOOT    = 15, /* Recovery or replacement requires reboot */
    ZOIB_ERESIDENT  = 16, /* Wrong resident */
    ZOIB_EDECODE    = 17,
    ZOIB_ENOSERVICE = 18, /* Unregistered service */
    ZOIB_EVERSION   = 19, /* Unsupported service wire version */
    ZOIB_EEXIST     = 20,
    ZOIB_ENOTREADY  = 21, /* Card or volume not ready */
    ZOIB_ELIMIT     = 22, /* Size limit or counter exhausted */
    ZOIB_EQUARANTINED = 23, /* SD service stopped until reboot */
    ZOIB_ETICKET    = 24, /* Stale job, file or transfer token */
    ZOIB_EMODULE    = 25,
    ZOIB_EOPTIONS   = 26,
    ZOIB_EWIRING    = 27,
    ZOIB_ECAPTURE   = 28,
    ZOIB_ERESTORED  = 29,
    ZOIB_ELOST      = 30,
    ZOIB_ESUPERSEDED = 31,
    ZOIB_ECONFLICT  = 32,
    ZOIB_EREVISION  = 33,
    ZOIB_EPLACEMENT = 34,
    ZOIB_ECONNECTED = 35,
    ZOIB_EEDIT      = 36,
} zoib_result;

/* Last defined result for initializer validation, not a limit on wire errors. */
#define ZOIB_RESULT_LAST ZOIB_EEDIT

#endif
